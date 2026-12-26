import os
import json
import math
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import matplotlib
try:
    matplotlib.use("TkAgg")
except ImportError:
    # Autorise l’import et les tests parser en environnement sans affichage ;
    # VOLCA CUT sous Windows utilise normalement TkAgg.
    pass
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure
from mpl_toolkits.mplot3d import Axes3D  # noqa: F401
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
from mpl_toolkits.mplot3d import proj3d
from matplotlib.transforms import Bbox
from matplotlib.projections import register_projection

from gcode_parser import parse_gcode


class WideAxes3D(Axes3D):
    """Utilise tout le rectangle disponible en conservant l’échelle de projection."""

    name = 'volca_wide_3d'

    def apply_aspect(self, position=None):
        if position is None:
            position = self.get_position(original=True)
        self._set_position(position, 'active')
        figure_box = self.get_figure().bbox
        ratio = max(position.width * figure_box.width, 1) / max(position.height * figure_box.height, 1)
        bounds = getattr(self, '_wide_bounds', (-0.05, -0.05, 0.05, 0.05))
        span = max((bounds[2]-bounds[0])/max(1, ratio),
                   (bounds[3]-bounds[1])/max(1, 1/ratio), 1e-6)
        span *= getattr(self, '_wide_zoom', 1.0)
        cx, cy = getattr(self, '_wide_center', ((bounds[0]+bounds[2])/2, (bounds[1]+bounds[3])/2))
        half_x, half_y = span*max(1, ratio)/2, span*max(1, 1/ratio)/2
        self.viewLim.set(Bbox.from_extents(cx-half_x, cy-half_y, cx+half_x, cy+half_y))

    def fit_projection(self, xs, ys, zs):
        px, py, _ = proj3d.proj_transform(xs, ys, zs, self.get_proj())
        x0, x1, y0, y1 = float(min(px)), float(max(px)), float(min(py)), float(max(py))
        pad = max(x1-x0, y1-y0, 1e-4)*0.07
        self._wide_bounds = (x0-pad, y0-pad, x1+pad, y1+pad)
        self._wide_center = ((x0+x1)/2, (y0+y1)/2)
        self._wide_zoom = 1.0


register_projection(WideAxes3D)


class GCodeVisualizer(tk.Frame):
    """Visualiseur G-code 2D/3D intégré à l'interface VOLCA CUT."""
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.master.winfo_toplevel().title("VOLCA CUT — Visualiseur G-code")
        self.current_segments = []
        self.playback_index = 0
        self.segment_elapsed = 0.0
        self.completed_playback_time = 0.0
        self.segment_durations = []
        self.total_playback_time = 0.0
        self.last_playback_time = None
        self.playback_job = None
        self.is_playing = False
        self.file_name = ""
        self.path_artists = {}
        self.tool_artist = None
        self.work_surface_z = None
        self.view_mode = tk.StringVar(value="3D")
        self.speed = tk.StringVar(value="1x")
        self.settings_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gcode_visualizer_settings.json")
        speed_settings = self._load_speed_settings()
        self.rapid_speed = tk.StringVar(value=speed_settings["rapid_speed"])
        self.cut_speed = tk.StringVar(value=speed_settings["cut_speed"])

        toolbar = ttk.Frame(self)
        toolbar.pack(side=tk.TOP, fill=tk.X)
        ttk.Button(toolbar, text="Ouvrir un fichier", command=self.open_file).pack(side=tk.LEFT, padx=6, pady=6)
        self.play_button = ttk.Button(toolbar, text="▶ Play", command=self.play, state=tk.DISABLED)
        self.play_button.pack(side=tk.LEFT, padx=(8, 2))
        self.pause_button = ttk.Button(toolbar, text="⏸ Pause", command=self.pause, state=tk.DISABLED)
        self.pause_button.pack(side=tk.LEFT, padx=2)
        self.stop_button = ttk.Button(toolbar, text="⏹ Stop", command=self.stop, state=tk.DISABLED)
        self.stop_button.pack(side=tk.LEFT, padx=2)
        ttk.Label(toolbar, text="Vitesse :").pack(side=tk.LEFT, padx=(8, 3))
        speed_selector = ttk.Combobox(
            toolbar,
            textvariable=self.speed,
            values=("0.25x", "0.5x", "1x", "2x", "5x", "10x"),
            width=6,
            state="readonly",
        )
        speed_selector.pack(side=tk.LEFT, padx=2)
        ttk.Radiobutton(toolbar, text="Vue 2D", variable=self.view_mode, value="2D", command=self.redraw).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Radiobutton(toolbar, text="Vue 3D", variable=self.view_mode, value="3D", command=self.redraw).pack(side=tk.LEFT)
        ttk.Button(toolbar, text="Réinitialiser la vue", command=self.fit_view).pack(side=tk.LEFT, padx=6)
        ttk.Label(toolbar, text="Affichage :").pack(side=tk.LEFT, padx=(12, 4))
        self.show_rapid = tk.BooleanVar(value=True)
        ttk.Checkbutton(toolbar, text="Trajets rapides", variable=self.show_rapid, command=self.redraw).pack(side=tk.LEFT)

        estimate_settings = ttk.Frame(self)
        estimate_settings.pack(side=tk.TOP, fill=tk.X, padx=7, pady=(0, 4))
        ttk.Label(estimate_settings, text="Estimation du temps — vitesses en mm/min :").pack(side=tk.LEFT, padx=(0, 8))
        ttk.Label(estimate_settings, text="Rapide G0").pack(side=tk.LEFT, padx=(0, 3))
        self.rapid_speed_entry = ttk.Spinbox(
            estimate_settings, textvariable=self.rapid_speed,
            from_=1, to=100000, increment=100, width=8,
        )
        self.rapid_speed_entry.pack(side=tk.LEFT, padx=(0, 10))
        ttk.Label(estimate_settings, text="Coupe G1").pack(side=tk.LEFT, padx=(0, 3))
        self.cut_speed_entry = ttk.Spinbox(
            estimate_settings, textvariable=self.cut_speed,
            from_=1, to=100000, increment=100, width=8,
        )
        self.cut_speed_entry.pack(side=tk.LEFT)
        for entry in (self.rapid_speed_entry, self.cut_speed_entry):
            entry.bind("<Return>", self._save_speed_settings)
            entry.bind("<FocusOut>", self._save_speed_settings)

        # Indicateurs essentiels toujours visibles en haut à droite du lecteur.
        status_top = ttk.Frame(toolbar)
        status_top.pack(side=tk.RIGHT, padx=(10, 8), pady=3)
        self.line_status = tk.StringVar(value="Ligne : —")
        self.time_status = tk.StringVar(value="Temps estimé : —")
        ttk.Label(status_top, textvariable=self.line_status, anchor=tk.E,
                  font=("Segoe UI", 9, "bold")).pack(anchor=tk.E)
        ttk.Label(status_top, textvariable=self.time_status, anchor=tk.E,
                  font=("Segoe UI", 9, "bold")).pack(anchor=tk.E)

        self.figure = Figure(figsize=(10, 7), facecolor="#111827")
        self.canvas = FigureCanvasTkAgg(self.figure, master=self)
        self.canvas.get_tk_widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.canvas.mpl_connect("scroll_event", self._on_scroll)
        self._drag_view = None
        self.canvas.mpl_connect("button_press_event", self._view_press)
        self.canvas.mpl_connect("motion_notify_event", self._view_motion)
        self.canvas.mpl_connect("button_release_event", self._view_release)
        self.toolbar = NavigationToolbar2Tk(self.canvas, self)
        self.toolbar.update()

        self.status = tk.StringVar(value="Aucun fichier chargé")
        status_bar = ttk.Frame(self)
        status_bar.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=4)
        ttk.Label(status_bar, textvariable=self.status, anchor=tk.E).pack(side=tk.RIGHT)
        self.rapid_speed.trace_add("write", self._on_rapid_speed_changed)
        self.cut_speed.trace_add("write", self._on_rapid_speed_changed)
        self.redraw()

    def _load_speed_settings(self) -> dict:
        """Restaure les vitesses d'estimation entrées lors de l'utilisation précédente."""
        defaults = {"rapid_speed": "7000", "cut_speed": "6000"}
        try:
            with open(self.settings_path, "r", encoding="utf-8") as source:
                saved = json.load(source)
        except (OSError, ValueError, TypeError):
            return defaults
        for key in defaults:
            try:
                value = float(saved.get(key, defaults[key]))
                if math.isfinite(value) and value > 0:
                    defaults[key] = f"{value:g}"
            except (AttributeError, TypeError, ValueError):
                pass
        return defaults

    def _save_speed_settings(self, _event=None) -> None:
        """Enregistre les vitesses valides quand l'utilisateur quitte un champ."""
        try:
            values = {
                "rapid_speed": float(self.rapid_speed.get()),
                "cut_speed": float(self.cut_speed.get()),
            }
            if any(not math.isfinite(value) or value <= 0 for value in values.values()):
                return
            with open(self.settings_path, "w", encoding="utf-8") as target:
                json.dump(values, target, indent=2)
        except (OSError, TypeError, ValueError):
            self.status.set("Vitesses non enregistrées : vérifiez les droits d’écriture du dossier VOLCA CUT.")

    def open_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Ouvrir un fichier G-code",
            filetypes=[("G-code", "*.gcode *.nc *.tap *.ngc"), ("Tous les fichiers", "*.*")]
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as source:
                segments = parse_gcode(source.read())
        except OSError as error:
            messagebox.showerror("Erreur", str(error))
            return
        self._cancel_playback()
        self.current_segments = segments
        self.playback_index = 0
        self.segment_elapsed = 0.0
        self.completed_playback_time = 0.0
        self.file_name = os.path.basename(path)
        self._calculate_estimated_time()
        self.master.winfo_toplevel().title(f"VOLCA CUT — Visualiseur G-code — {self.file_name}")
        self._update_playback_buttons()
        self._update_status()
        self.redraw()

    def load_file(self, path: str) -> None:
        """Charge un fichier G-code depuis le flux de génération VOLCA CUT."""
        with open(path, "r", encoding="utf-8", errors="replace") as source:
            segments = parse_gcode(source.read())
        if not segments:
            raise ValueError("Le fichier ne contient aucun déplacement G-code visualisable.")
        self._cancel_playback()
        self.current_segments = segments
        self.playback_index = 0
        self.segment_elapsed = 0.0
        self.completed_playback_time = 0.0
        self.file_name = os.path.basename(path)
        self._calculate_estimated_time()
        self._update_playback_buttons()
        self._update_status("Fichier chargé")
        self.redraw()

    def play(self) -> None:
        if not self.current_segments or self.is_playing:
            return
        if self.playback_index >= len(self.current_segments):
            self.playback_index = 0
            self.segment_elapsed = 0.0
            self.completed_playback_time = 0.0
        if not self.segment_durations:
            if not self._calculate_estimated_time():
                messagebox.showerror("Estimation impossible", self.estimate_error)
                return
        self.is_playing = True
        self.last_playback_time = time.monotonic()
        self._update_playback_buttons()
        self.playback_job = self.after(0, self._playback_tick)

    def pause(self) -> None:
        if not self.is_playing:
            return
        self._cancel_playback()
        self._update_playback_buttons()
        self._update_status("En pause")

    def stop(self) -> None:
        self._cancel_playback()
        self.playback_index = 0
        self.segment_elapsed = 0.0
        self.completed_playback_time = 0.0
        self.redraw(fit=False)
        self._update_status("Arrêté")
        self._update_playback_buttons()

    def _playback_tick(self) -> None:
        self.playback_job = None
        if not self.is_playing:
            return
        speed = float(self.speed.get().removesuffix("x"))
        now = time.monotonic()
        elapsed = (now - self.last_playback_time) * speed
        self.last_playback_time = now
        while self.playback_index < len(self.current_segments):
            remaining = self.segment_durations[self.playback_index] - self.segment_elapsed
            if elapsed < remaining:
                self.segment_elapsed += elapsed
                break
            elapsed -= remaining
            self.completed_playback_time += self.segment_durations[self.playback_index]
            self.playback_index += 1
            self.segment_elapsed = 0.0
        self._update_playback_artists()
        self._update_status("Lecture")
        if self.playback_index >= len(self.current_segments):
            self.is_playing = False
            self.last_playback_time = None
            self._update_playback_buttons()
            return
        self.playback_job = self.after(40, self._playback_tick)

    def _cancel_playback(self) -> None:
        self.is_playing = False
        if self.playback_job is not None:
            self.after_cancel(self.playback_job)
            self.playback_job = None
        self.last_playback_time = None

    def _update_playback_buttons(self) -> None:
        has_segments = bool(self.current_segments)
        self.play_button.configure(state=tk.NORMAL if has_segments and not self.is_playing else tk.DISABLED)
        self.pause_button.configure(state=tk.NORMAL if self.is_playing else tk.DISABLED)
        self.stop_button.configure(
            state=tk.NORMAL if has_segments and (self.is_playing or self.playback_index > 0) else tk.DISABLED
        )

    def _update_status(self, state: str = "") -> None:
        total = len(self.current_segments)
        if total:
            active_index = min(self.playback_index, total - 1)
            line_number = self.current_segments[active_index].line_number
            self.line_status.set(f"Ligne G-code : {line_number}")
            elapsed = self.completed_playback_time + self.segment_elapsed
            progress = (100 * elapsed / self.total_playback_time) if self.total_playback_time else 0
            position = f"Segment {min(self.playback_index + 1, total)}/{total} ({progress:.0f}%)"
        else:
            self.line_status.set("Ligne G-code : —")
            position = "0 segment"
        parts = [f"{state} •" if state else "", position]
        if self.file_name:
            parts.append(self.file_name)
        self.status.set(" ".join(part for part in parts if part))
        elapsed = self.completed_playback_time + self.segment_elapsed
        if self.segment_durations:
            self.time_status.set(
                f"Temps estimé : {self._format_duration(self.total_playback_time)}"
                f"  |  Simulé : {self._format_duration(elapsed)}"
            )
        elif self.current_segments:
            self.time_status.set(
                f"Temps estimé : indisponible  |  Simulé : {self._format_duration(elapsed)}"
            )
        else:
            self.time_status.set("Temps estimé : —  |  Simulé : 00:00:00")

    @staticmethod
    def _format_duration(seconds: float) -> str:
        total_seconds = max(0, int(round(seconds)))
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    def _calculate_estimated_time(self) -> bool:
        self.segment_durations = []
        self.total_playback_time = 0.0
        self.estimate_error = ""
        if not self.current_segments:
            return True
        try:
            rapid_speed = float(self.rapid_speed.get())
            cut_speed = float(self.cut_speed.get())
            if (not math.isfinite(rapid_speed) or rapid_speed <= 0
                    or not math.isfinite(cut_speed) or cut_speed <= 0):
                raise ValueError
        except ValueError:
            self.estimate_error = "Entrez des vitesses rapides G0 et de coupe G1 positives en mm/min."
            self._update_status()
            return False

        missing_feed = next(
            (
                segment
                for segment in self.current_segments
                if not segment.rapid
                and math.hypot(segment.end[0] - segment.start[0], segment.end[1] - segment.start[1]) <= 1e-9
                and (
                    segment.feed_rate_mm_min is None
                    or not math.isfinite(segment.feed_rate_mm_min)
                    or segment.feed_rate_mm_min <= 0
                )
            ),
            None,
        )
        if missing_feed is not None:
            self.estimate_error = (
                f"Aucune vitesse F valide n'est définie pour le déplacement de la ligne {missing_feed.line_number}. "
                "L'estimation nécessite une avance G1/G2/G3 valide."
            )
            self._update_status()
            return False

        self.segment_durations = []
        for segment in self.current_segments:
            distance = math.dist(segment.start, segment.end)
            xy_distance = math.hypot(segment.end[0] - segment.start[0], segment.end[1] - segment.start[1])
            if segment.rapid:
                feed_rate = rapid_speed
            elif xy_distance > 1e-9:
                feed_rate = cut_speed
            else:
                feed_rate = segment.feed_rate_mm_min
            self.segment_durations.append(distance * 60.0 / feed_rate)
        self.total_playback_time = sum(self.segment_durations)
        self._update_status()
        return True

    def _on_rapid_speed_changed(self, *_args) -> None:
        if self.current_segments:
            self._calculate_estimated_time()

    def _on_scroll(self, event) -> None:
        if event.inaxes is None or not self.figure.axes or event.button not in {"up", "down"}:
            return
        axis = self.figure.axes[0]
        factor = 0.8 if event.button == "up" else 1.25
        if isinstance(axis, WideAxes3D):
            cx, cy = getattr(axis, '_wide_center', (0.0, 0.0))
            x = event.xdata if event.xdata is not None else cx
            y = event.ydata if event.ydata is not None else cy
            zoom = getattr(axis, '_wide_zoom', 1.0)
            new_zoom = min(100.0, max(0.01, zoom*factor))
            factor = new_zoom/zoom
            axis._wide_center = (x+(cx-x)*factor, y+(cy-y)*factor)
            axis._wide_zoom = new_zoom
            self.canvas.draw_idle()
            return
        for getter, setter, pointer in (
            (axis.get_xlim, axis.set_xlim, event.xdata),
            (axis.get_ylim, axis.set_ylim, event.ydata),
        ):
            low, high = getter()
            anchor = pointer if pointer is not None else (low + high) / 2
            setter(anchor - (anchor - low) * factor, anchor + (high - anchor) * factor)
        if self.view_mode.get() == "3D":
            low, high = axis.get_zlim()
            anchor = self.work_surface_z if self.work_surface_z is not None else (low + high) / 2
            axis.set_zlim(anchor - (anchor - low) * factor, anchor + (high - anchor) * factor)
        self.canvas.draw_idle()

    def _view_press(self, event):
        if (self.figure.axes and isinstance(self.figure.axes[0], WideAxes3D) and
                event.inaxes is self.figure.axes[0] and event.button in (2, 3) and
                not self.toolbar.mode):
            self._drag_view = (event.x, event.y, getattr(self.figure.axes[0], '_wide_center', (0.0, 0.0)))

    def _view_motion(self, event):
        if not self._drag_view or not self.figure.axes or event.x is None or event.y is None:
            return
        axis = self.figure.axes[0]
        if not isinstance(axis, WideAxes3D):
            return
        x, y, center = self._drag_view
        box = axis.bbox
        axis._wide_center = (center[0]-(event.x-x)*axis.viewLim.width/max(box.width, 1),
                             center[1]-(event.y-y)*axis.viewLim.height/max(box.height, 1))
        self.canvas.draw_idle()

    def _view_release(self, event):
        self._drag_view = None

    def redraw(self, fit: bool = True) -> None:
        previous_axis = self.figure.axes[0] if self.figure.axes else None
        previous_view = None
        if not fit and previous_axis is not None:
            previous_view = {
                "xlim": previous_axis.get_xlim(),
                "ylim": previous_axis.get_ylim(),
                "zlim": previous_axis.get_zlim() if self.view_mode.get() == "3D" else None,
                "elev": getattr(previous_axis, "elev", None),
                "azim": getattr(previous_axis, "azim", None),
            }
            if isinstance(previous_axis, WideAxes3D):
                previous_view['wide'] = (getattr(previous_axis, '_wide_bounds', None),
                                         getattr(previous_axis, '_wide_center', None),
                                         getattr(previous_axis, '_wide_zoom', 1.0))
        self.figure.clear()
        if self.view_mode.get() == "3D":
            axis = self.figure.add_subplot(111, projection="volca_wide_3d")
            axis.mouse_init(rotate_btn=1, pan_btn=[], zoom_btn=[])
            axis.set_facecolor("#111827")
            axis.grid(False)
            axis.set_position([0.01, 0.01, 0.98, 0.96])
        else:
            axis = self.figure.add_subplot(111)
            axis.set_facecolor("#111827")
            axis.grid(False)
            axis.set_position([0.01, 0.01, 0.98, 0.96])

        self.work_surface_z = None
        if self.view_mode.get() == "3D" and self.current_segments:
            points = [
                point
                for segment in self.current_segments
                for point in (segment.start, segment.end)
            ]
            xs = [point[0] for point in points]
            ys = [point[1] for point in points]
            zs = [point[2] for point in points]
            x_padding = (max(xs) - min(xs)) * 0.05 or 0.5
            y_padding = (max(ys) - min(ys)) * 0.05 or 0.5
            table_z = min(zs)
            self.work_surface_z = table_z
            work_surface = Poly3DCollection(
                [[
                    (min(xs) - x_padding, min(ys) - y_padding, table_z),
                    (max(xs) + x_padding, min(ys) - y_padding, table_z),
                    (max(xs) + x_padding, max(ys) + y_padding, table_z),
                    (min(xs) - x_padding, max(ys) + y_padding, table_z),
                ]],
                facecolors="#334155",
                edgecolors="#94a3b8",
                linewidths=1.0,
                alpha=0.5,
            )
            axis.add_collection3d(work_surface)

        grouped = self._playback_plot_data()

        self.path_artists = {}
        if self.view_mode.get() == "3D":
            for key, color, label in (("rapid", "#f59e0b", "Rapide"), ("feed", "#38bdf8", "Usinage")):
                xs, ys, zs = grouped[key]
                self.path_artists[key], = axis.plot(xs, ys, zs, color=color, linewidth=1.2, label=label)
            axis.set_xlabel("X")
            axis.set_ylabel("Y")
            axis.set_zlabel("Z")
            axis.set_proj_type("ortho")
        else:
            for key, color, label in (("rapid", "#f59e0b", "Rapide"), ("feed", "#38bdf8", "Usinage")):
                xs, ys, _ = grouped[key]
                self.path_artists[key], = axis.plot(xs, ys, color=color, linewidth=1.2, label=label)
            axis.set_xlabel("X")
            axis.set_ylabel("Y")
            axis.set_aspect("equal", adjustable="datalim")

        if self.view_mode.get() == "3D":
            self.tool_artist, = axis.plot(
                [], [], [], marker="o", linestyle="None", color="#34d399", markersize=6, label="Outil"
            )
        else:
            self.tool_artist, = axis.plot(
                [], [], marker="o", linestyle="None", color="#34d399", markersize=6, label="Outil"
            )
        self._update_tool_artist()

        axis.tick_params(colors="#d1d5db")
        axis.set_xticks([])
        axis.set_yticks([])
        if self.view_mode.get() == "3D":
            axis.set_zticks([])
        for spine in axis.spines.values():
            spine.set_visible(False)
        if self.current_segments:
            axis.legend(facecolor="#1f2937", labelcolor="white")
        if previous_view is not None:
            axis.set_xlim(previous_view["xlim"])
            axis.set_ylim(previous_view["ylim"])
            if self.view_mode.get() == "3D":
                axis.set_zlim(previous_view["zlim"])
                axis.view_init(elev=previous_view["elev"], azim=previous_view["azim"])
                if 'wide' in previous_view and previous_view['wide'][0] is not None:
                    axis._wide_bounds, axis._wide_center, axis._wide_zoom = previous_view['wide']
        self.canvas.draw()
        if fit:
            self.fit_view()

    def fit_view(self) -> None:
        if not self.current_segments:
            self.canvas.draw_idle()
            return
        axis = self.figure.axes[0]
        points = []
        for segment in self.current_segments:
            points.extend([segment.start, segment.end])
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        if self.view_mode.get() == "3D":
            zs = [point[2] for point in points]
            ranges = [max(values) - min(values) for values in (xs, ys, zs)]
            largest_range = max(ranges)
            if largest_range == 0:
                largest_range = 1.0
            minimum_range = largest_range * 0.02
            padded_ranges = [max(value, minimum_range) for value in ranges]
            centers = [(min(values) + max(values)) / 2 for values in (xs, ys, zs)]
            for setter, center, span in zip(
                (axis.set_xlim, axis.set_ylim, axis.set_zlim),
                centers,
                padded_ranges,
            ):
                setter(center - span * 0.55, center + span * 0.55)
            axis.set_box_aspect(padded_ranges)
            axis.fit_projection(xs, ys, zs)
        else:
            for setter, values in ((axis.set_xlim, xs), (axis.set_ylim, ys)):
                low, high = min(values), max(values)
                padding = (high - low) * 0.05 or 0.5
                setter(low - padding, high + padding)
        self.canvas.draw_idle()

    def _playback_plot_data(self):
        grouped = {"rapid": ([], [], []), "feed": ([], [], [])}
        draw_segments = [
            (segment, segment.end)
            for segment in self.current_segments[:self.playback_index]
        ]
        if self.playback_index < len(self.current_segments):
            segment = self.current_segments[self.playback_index]
            if self.segment_elapsed > 0 and self.segment_durations:
                fraction = min(1.0, self.segment_elapsed / self.segment_durations[self.playback_index])
                partial_end = tuple(
                    start + (end - start) * fraction
                    for start, end in zip(segment.start, segment.end)
                )
                draw_segments.append((segment, partial_end))
        for segment, end in draw_segments:
            if segment.rapid and self.show_rapid.get():
                coordinates = grouped["rapid"]
            elif not segment.rapid:
                coordinates = grouped["feed"]
            else:
                continue
            for values, start, coordinate in zip(coordinates, segment.start, end):
                values.extend((start, coordinate, float("nan")))
        return grouped

    def _update_tool_artist(self) -> None:
        if self.tool_artist is None or not self.current_segments:
            return
        if self.playback_index >= len(self.current_segments):
            position = self.current_segments[-1].end
        elif self.segment_elapsed > 0 and self.segment_durations:
            segment = self.current_segments[self.playback_index]
            fraction = min(1.0, self.segment_elapsed / self.segment_durations[self.playback_index])
            position = tuple(start + (end - start) * fraction for start, end in zip(segment.start, segment.end))
        elif self.playback_index:
            position = self.current_segments[self.playback_index - 1].end
        else:
            position = self.current_segments[0].start
        if self.view_mode.get() == "3D":
            self.tool_artist.set_data_3d([position[0]], [position[1]], [position[2]])
        else:
            self.tool_artist.set_data([position[0]], [position[1]])

    def _update_playback_artists(self) -> None:
        if not self.path_artists or self.tool_artist is None:
            self.redraw(fit=False)
            return
        grouped = self._playback_plot_data()
        for key, artist in self.path_artists.items():
            xs, ys, zs = grouped[key]
            if self.view_mode.get() == "3D":
                artist.set_data_3d(xs, ys, zs)
            else:
                artist.set_data(xs, ys)
        self._update_tool_artist()
        self.canvas.draw_idle()


