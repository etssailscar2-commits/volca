"""Visualiseur Tkinter de simulation matière 2.5D (prévisualisation hors machine)."""
from __future__ import annotations
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from gcode_reader import parse_gcode
from stock_simulation import simulate_stock


def operations_from_gcode(segments, tool_diameters, thickness_mm):
    """Convertit les segments de coupe en empreintes de fraisage simplifiées.

    Seuls les mouvements non-rapides avec Z sous la surface sont retenus.
    Les arcs sont déjà discrétisés par parse_gcode. Le diamètre est associé au
    numéro d'outil T ; si absent, le diamètre par défaut (clé None) est utilisé.
    """
    operations = []
    for seg in segments:
        if seg.get('rapid'):
            continue
        start, end = seg['start'], seg['end']
        depth = min(thickness_mm, max(0.0, -min(float(start[2]), float(end[2]))))
        if depth <= 1e-8:
            continue
        tool = seg.get('tool')
        diameter = tool_diameters.get(tool, tool_diameters.get(None))
        if diameter is None or float(diameter) <= 0:
            raise ValueError(f"Diamètre manquant pour l'outil T{tool if tool is not None else '?'}.")
        operations.append({'points': [(start[0], start[1]), (end[0], end[1])],
                           'tool_diameter': float(diameter), 'depth': depth})
    if not operations:
        raise ValueError("Aucun mouvement de coupe avec une profondeur Z négative n'a été trouvé dans ce G-code.")
    return operations


def build_surface_quads(heights, max_axis=48):
    """Construit une surface 3D échantillonnée sans modifier les données simulées.

    Retourne des quads (x0,y0,z00, x1,y0,z10, x1,y1,z11, x0,y1,z01)
    en indices de grille. L'échantillonnage borne le coût de dessin Tkinter.
    """
    rows = len(heights)
    cols = len(heights[0]) if rows else 0
    if not rows or not cols:
        return []
    sx = max(1, (cols - 1 + max_axis - 2) // (max_axis - 1))
    sy = max(1, (rows - 1 + max_axis - 2) // (max_axis - 1))
    xs = list(range(0, cols - 1, sx)) + [cols - 1]
    ys = list(range(0, rows - 1, sy)) + [rows - 1]
    quads = []
    for yi in range(len(ys) - 1):
        y0, y1 = ys[yi], ys[yi + 1]
        for xi in range(len(xs) - 1):
            x0, x1 = xs[xi], xs[xi + 1]
            quads.append((x0, y0, heights[y0][x0], x1, y0, heights[y0][x1],
                          x1, y1, heights[y1][x1], x0, y1, heights[y1][x0]))
    return quads


def project_isometric(x, y, z, scale, origin, z_scale):
    """Projection isométrique stable pour l'aperçu 3D Tkinter."""
    ox, oy = origin
    return (ox + (x - y) * scale * 0.72,
            oy + (x + y) * scale * 0.36 - z * z_scale)


class StockSimulationWindow:
    def __init__(self, parent, gcode_path, default_thickness=19.0, default_tool_diameter=6.0, tool_diameters=None):
        self.win = tk.Toplevel(parent)
        self.win.title('VOLCA CUT — Simulation matière 2.5D')
        self.win.geometry('980x700')
        self.path = gcode_path
        self.tool_diameters = dict(tool_diameters or {})
        self.tool_diameters.setdefault(None, float(default_tool_diameter))
        self.view_mode = '2D'
        self.vars = {k: tk.StringVar(value=str(v)) for k, v in {
            'width': 3000, 'length': 2000, 'thickness': default_thickness,
            'resolution': 4, 'tool': default_tool_diameter}.items()}
        bar = ttk.Frame(self.win, padding=8); bar.pack(fill=tk.X)
        ttk.Label(bar, text='Feuille X (mm)').grid(row=0,column=0,sticky='w')
        ttk.Label(bar, text='Feuille Y (mm)').grid(row=0,column=2,sticky='w')
        ttk.Label(bar, text='Épaisseur (mm)').grid(row=0,column=4,sticky='w')
        ttk.Label(bar, text='Résolution (mm)').grid(row=0,column=6,sticky='w')
        for col,key in [(1,'width'),(3,'length'),(5,'thickness'),(7,'resolution')]:
            ttk.Entry(bar,textvariable=self.vars[key],width=9).grid(row=0,column=col,padx=4)
        ttk.Label(bar,text='Diamètre outil par défaut (mm)').grid(row=1,column=0,sticky='w',pady=(8,0))
        ttk.Entry(bar,textvariable=self.vars['tool'],width=9).grid(row=1,column=1,sticky='w',pady=(8,0))
        ttk.Button(bar,text='Calculer la simulation',command=self.calculate).grid(row=1,column=6,pady=(8,0),sticky='e')
        self.view_button = ttk.Button(bar,text='Vue 3D',command=self.toggle_view)
        self.view_button.grid(row=1,column=7,pady=(8,0),sticky='e')
        self.canvas=tk.Canvas(self.win,bg='#18232d',highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH,expand=True,padx=8,pady=4)
        self.canvas.bind('<Configure>',lambda _e:self.draw())
        self.info=ttk.Label(self.win,text='Simulation visuelle indicative — ne valide pas les collisions machine.',padding=8)
        self.info.pack(fill=tk.X)
        self.result=None
        self.calculate()

    def calculate(self):
        try:
            width=float(self.vars['width'].get().replace(',','.'))
            length=float(self.vars['length'].get().replace(',','.'))
            thickness=float(self.vars['thickness'].get().replace(',','.'))
            resolution=float(self.vars['resolution'].get().replace(',','.'))
            diameter=float(self.vars['tool'].get().replace(',','.'))
            _lines, segments, _total = parse_gcode(self.path)
            diameters=dict(self.tool_diameters); diameters.setdefault(None, diameter)
            ops=operations_from_gcode(segments,diameters,thickness)
            self.result=simulate_stock(width,length,thickness,ops,resolution_mm=resolution)
            self.info.config(text=(f"{len(ops)} segments simulés • Matière retirée : {self.result.removed_volume_mm3/1000:.1f} cm³ • "
                f"Matière restante : {self.result.remaining_volume_mm3/1000:.1f} cm³ • "
                f"Épaisseur minimale : {self.result.minimum_remaining_thickness_mm:.2f} mm • "
                f"Résolution : {resolution:g} mm — aperçu indicatif, pas une validation machine."))
            self.draw()
        except Exception as exc:
            messagebox.showerror('Simulation 2.5D',str(exc),parent=self.win)

    def toggle_view(self):
        self.view_mode = '3D' if self.view_mode == '2D' else '2D'
        self.view_button.config(text='Vue 2D' if self.view_mode == '3D' else 'Vue 3D')
        self.draw()

    def draw(self):
        self.canvas.delete('all')
        if self.result is None:return
        if self.view_mode == '3D':
            self.draw_3d()
            return
        r=self.result; w=max(1,self.canvas.winfo_width()-30); h=max(1,self.canvas.winfo_height()-30)
        scale=min(w/r.columns,h/r.rows)
        ox=(self.canvas.winfo_width()-r.columns*scale)/2; oy=(self.canvas.winfo_height()-r.rows*scale)/2
        # Palette du panneau intact (clair) vers la zone usinée (bleu foncé).
        for iy,row in enumerate(r.heights_mm):
            for ix,remaining in enumerate(row):
                removed=max(0.0,min(1.0,(r.thickness_mm-remaining)/r.thickness_mm))
                red=int(205-150*removed); green=int(174-105*removed); blue=int(125+95*removed)
                color=f'#{red:02x}{green:02x}{blue:02x}'
                x0=ox+ix*scale; y0=oy+iy*scale
                self.canvas.create_rectangle(x0,y0,x0+max(1,scale+.2),y0+max(1,scale+.2),fill=color,outline='')
        self.canvas.create_rectangle(ox,oy,ox+r.columns*scale,oy+r.rows*scale,outline='#f4f6f8',width=2)
        self.canvas.create_text(ox,oy-8,anchor='sw',fill='white',text=f"{r.width_mm:g} × {r.length_mm:g} mm")


    def draw_3d(self):
        """Affiche une surface isométrique échantillonnée de la matière restante."""
        r = self.result
        canvas_w = max(200, self.canvas.winfo_width())
        canvas_h = max(180, self.canvas.winfo_height())
        quads = build_surface_quads(r.heights_mm, max_axis=48)
        if not quads:
            return
        max_x = max(q[3] for q in quads)
        max_y = max(q[7] for q in quads)
        scale = min((canvas_w - 100) / max(1, max_x + max_y) / 1.15,
                    (canvas_h - 110) / max(1, max_x + max_y) / 0.85)
        scale = max(0.5, scale)
        z_scale = max(1.0, scale * 1.8)
        origin = (canvas_w * 0.50, canvas_h * 0.25)
        # Dessin du fond de panneau, puis de la surface supérieure de l'échantillon.
        corners = [(0, 0, 0), (max_x, 0, 0), (max_x, max_y, 0), (0, max_y, 0)]
        base = [project_isometric(x, y, z, scale, origin, z_scale) for x, y, z in corners]
        self.canvas.create_polygon([v for pt in base for v in pt], fill='#526779', outline='#dce6ee', width=2)
        # Peindre de l'arrière vers l'avant pour conserver un ordre visuel cohérent.
        quads.sort(key=lambda q: (q[1] + q[7], q[0] + q[3]))
        for q in quads:
            points = [(q[0], q[1], q[2]), (q[3], q[4], q[5]),
                      (q[6], q[7], q[8]), (q[9], q[10], q[11])]
            projected = [project_isometric(x, y, z, scale, origin, z_scale) for x, y, z in points]
            avg_remaining = sum(pt[2] for pt in points) / 4.0
            removed = max(0.0, min(1.0, (r.thickness_mm - avg_remaining) / r.thickness_mm))
            red = int(190 - 105 * removed)
            green = int(157 - 65 * removed)
            blue = int(112 + 105 * removed)
            color = f'#{red:02x}{green:02x}{blue:02x}'
            self.canvas.create_polygon([v for pt in projected for v in pt],
                                       fill=color, outline='#243746', width=1)
        self.canvas.create_text(12, 12, anchor='nw', fill='white',
            text=f"Vue 3D indicative • Panneau {r.width_mm:g} × {r.length_mm:g} × {r.thickness_mm:g} mm")
        self.canvas.create_text(12, 34, anchor='nw', fill='#d7e2ea',
            text="Surface échantillonnée — simulation 2.5D, pas une simulation physique complète")
