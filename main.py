"""Application principale de nesting CNC - Interface Tkinter.
Version propre - Pas de bug connu.
- Import auto-detecte : format utilisateur OU CSV avec en-tetes FR/EN.
- Encodage Windows-1252 accepte (fichiers Excel FR).
- Nesting par groupe de material + epaisseur (jamais melanges sur une feuille).
- Sens des fibres (col.10 = 1) : piece jamais tourne a 90 degres.
- Regroupement des pieces identiques avant calcul.
- Configuration des dimensions de feuille par type de material (apres import CSV).
- Pas de variable nonlocal en double.
- Pas de double-clic requis pour selectionner une taille.
- Persistence des tailles dans tailles_feuilles.json.
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import os
import sys
import csv
import json
import math
import traceback
import tempfile
import threading
import queue
import unicodedata

# ---------- Constantes globales (définies au module, pas en fonction) ----------
_DEFAUT_tailles = [("1220 x 2440", 1220.0, 2440.0),
                   ("1240 x 2800", 1240.0, 2800.0),
                   ("1210 x 2500", 1210.0, 2500.0),
                   ("1220 x 2800", 1220.0, 2800.0),
                   ("2030 x 1520", 2030.0, 1520.0),
                   ("2500 x 1250", 2500.0, 1250.0),
                   ("2070 x 2800", 2070.0, 2800.0),
                   ("1220 x 2050", 1220.0, 2050.0)]

_POLICE_APP = "Product Sans"
_APPLE_FOND = "#F4F7FB"
_APPLE_CARTE = "#FFFFFF"
_APPLE_ACCENT = "#1769AA"
_APPLE_ACCENT_SURVOL = "#0F5790"
_APPLE_TEXTE = "#172B4D"
_APPLE_TEXTE2 = "#65758B"
_APPLE_BORDURE = "#D8E1EC"
_APPLE_BOUTON = "#EAF0F7"
_APPLE_BOUTON_SURVOL = "#DCE7F3"
_APPLE_LIGNE_CLAIRE = "#F1F6FC"
_APPLE_LIGNE_FONCEE = "#FFFFFF"


def _style_apple(root):
    """Configure le thème Azure clair et les styles propres à l'application."""
    st = ttk.Style(root)
    app_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    azure_theme = os.path.join(app_dir, "azure-theme", "azure.tcl")
    if os.path.isfile(azure_theme):
        root.tk.call("source", azure_theme)
        root.tk.call("set_theme", "light")
        st.theme_use("azure-light")
    elif "clam" in st.theme_names():
        st.theme_use("clam")

    police = _POLICE_APP
    import tkinter.font as tkfont
    fonts = list(tkfont.families(root))
    if police not in fonts:
        police = "Google Sans" if "Google Sans" in fonts else ("Segoe UI" if os.name == "nt" else "Helvetica")

    st.configure(".", font=(police, 10), background=_APPLE_FOND, foreground=_APPLE_TEXTE)
    st.configure("TFrame", background=_APPLE_FOND)
    st.configure("Card.TFrame", background=_APPLE_CARTE)
    st.configure("TLabel", background=_APPLE_FOND, foreground=_APPLE_TEXTE)
    st.configure("Card.TLabel", background=_APPLE_CARTE, foreground=_APPLE_TEXTE)
    st.configure("Secondary.TLabel", background=_APPLE_FOND, foreground=_APPLE_TEXTE2)
    st.configure("Card.Secondary.TLabel", background=_APPLE_CARTE, foreground=_APPLE_TEXTE2)
    st.configure("Title.TLabel", background=_APPLE_FOND, foreground=_APPLE_TEXTE,
                 font=(police, 22, "bold"))
    st.configure("Subtitle.TLabel", background=_APPLE_FOND, foreground=_APPLE_TEXTE2,
                 font=(police, 10))
    st.configure("Section.TLabel", background=_APPLE_CARTE, foreground=_APPLE_TEXTE,
                 font=(police, 11, "bold"))
    st.configure("TLabelframe", background=_APPLE_CARTE, bordercolor=_APPLE_BORDURE,
                 relief="solid", borderwidth=1)
    st.configure("TLabelframe.Label", background=_APPLE_CARTE, foreground=_APPLE_TEXTE,
                 font=(police, 10, "bold"))
    st.configure("TNotebook", background=_APPLE_FOND, borderwidth=0, tabmargins=(0, 3, 0, 0))
    st.configure("TNotebook.Tab", background="#E7EDF5", foreground=_APPLE_TEXTE2,
                 padding=(16, 8), font=(police, 10, "bold"))
    st.map("TNotebook.Tab",
           background=[("selected", _APPLE_CARTE), ("active", _APPLE_BOUTON_SURVOL)],
           foreground=[("selected", _APPLE_ACCENT), ("active", _APPLE_TEXTE)])
    st.configure("TButton", background=_APPLE_BOUTON, foreground=_APPLE_TEXTE,
                 font=(police, 10), borderwidth=0, relief="flat", padding=(9, 5))
    st.map("TButton",
           background=[("active", _APPLE_BOUTON_SURVOL), ("pressed", _APPLE_BOUTON_SURVOL)],
           foreground=[("active", _APPLE_TEXTE)])
    st.configure("Accent.TButton", background=_APPLE_ACCENT, foreground="white",
                 font=(police, 10, "bold"), borderwidth=0, relief="flat", padding=(12, 6))
    st.map("Accent.TButton",
           background=[("active", _APPLE_ACCENT_SURVOL), ("pressed", "#0B4778")],
           foreground=[("active", "white"), ("pressed", "white")])
    st.configure("TEntry", fieldbackground="#FFFFFF", foreground=_APPLE_TEXTE,
                 bordercolor=_APPLE_BORDURE, lightcolor=_APPLE_BORDURE,
                 darkcolor=_APPLE_BORDURE, padding=(7, 5))
    st.map("TEntry", bordercolor=[("focus", _APPLE_ACCENT)])
    st.configure("TCombobox", fieldbackground="#FFFFFF", background="#FFFFFF",
                 foreground=_APPLE_TEXTE, bordercolor=_APPLE_BORDURE, padding=(6, 4))
    st.map("TCombobox",
           fieldbackground=[("readonly", "#FFFFFF"), ("focus", "#FFFFFF")],
           selectbackground=[("readonly", "#FFFFFF")],
           selectforeground=[("readonly", _APPLE_TEXTE)])
    st.configure("Treeview", background=_APPLE_CARTE, fieldbackground=_APPLE_CARTE,
                 foreground=_APPLE_TEXTE, rowheight=30,
                 bordercolor=_APPLE_BORDURE, borderwidth=0,
                 font=(police, 10))
    st.configure("Treeview.Heading", background="#EAF0F7", foreground=_APPLE_TEXTE,
                 relief="flat", font=(police, 10, "bold"), padding=(7, 6))
    st.map("Treeview.Heading", background=[("active", _APPLE_BOUTON_SURVOL)])
    st.map("Treeview",
           background=[("selected", "#D8E9FA")],
           foreground=[("selected", _APPLE_TEXTE)])
    st.configure("Vertical.TScrollbar", background=_APPLE_BOUTON,
                 troughcolor=_APPLE_FOND, bordercolor=_APPLE_FOND,
                 arrowcolor=_APPLE_TEXTE2)
    st.configure("Horizontal.TScrollbar", background=_APPLE_BOUTON,
                 troughcolor=_APPLE_FOND, bordercolor=_APPLE_FOND,
                 arrowcolor=_APPLE_TEXTE2)
    st.configure("TSeparator", background=_APPLE_BORDURE)
    return st


def _carte(parent, **kw):
    return ttk.LabelFrame(parent, **kw)


def _pilule(parent, texte, commande, accent=False, **kw):
    style = "Accent.TButton" if accent else "TButton"
    try:
        return ttk.Button(parent, text=texte, command=commande, style=style, **kw)
    except tk.TclError:
        return ttk.Button(parent, text=texte, command=commande, **kw)


def _color_for(panel_id, cache):
    """Retourne une couleur pour un identifiant de panneau."""
    if panel_id not in cache:
        n = len(cache)
        h = 0.58 + (n * 0.02 % 0.08)
        s = 0.3 + (n * 0.15 % 0.5)
        v = 0.85 - (n * 0.1 % 0.3)
        import colorsys
        r, g, b = colorsys.hsv_to_rgb(h, s, v)
        cache[panel_id] = "#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255))
    return cache[panel_id]


# ---------- Fonctions de persistance des tailles ----------

def _fichier_tailles():
    """Retourne un emplacement utilisateur inscriptible pour les préférences."""
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        base = os.path.join(base, "Volca CNC")
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Volca CNC")
    else:
        base = os.environ.get(
            "XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config"))
        base = os.path.join(base, "volca-cnc")
    return os.path.join(base, "tailles_feuilles.json")


def _charger_donnees_tailles():
    """Charge les préférences utilisateur, avec migration depuis l'ancien emplacement."""
    ancien = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tailles_feuilles.json")
    for path in (_fichier_tailles(), ancien):
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            continue
    return {}


def _charger_tailles():
    """Charge les tailles sauvegardees ou retourne les valeurs par défaut."""
    tailles_defaut = list(_DEFAUT_tailles)
    try:
        data = _charger_donnees_tailles()
        if data:
            tailles = [(str(t[0]), float(t[1]), float(t[2]))
                       for t in data.get("tailles", [])
                       if len(t) == 3 and float(t[1]) > 0 and float(t[2]) > 0]
            defaut_data = data.get("defaut")
            if defaut_data and len(defaut_data) == 2:
                defaut = (float(defaut_data[0]), float(defaut_data[1]))
            else:
                defaut = (1220.0, 2440.0)
            # Si pas de tailles en base, on retourne les par défaut
            if not tailles:
                return list(tailles_defaut), defaut
            # Si la feuille par défaut n'est pas dans la liste, on utilise la première
            if defaut not in [(l, lo) for _lib, l, lo in tailles]:
                defaut = (tailles[0][1], tailles[0][2])
            return tailles, defaut
    except (TypeError, ValueError, KeyError):
        pass
    return list(tailles_defaut), (1220.0, 2440.0)


def _charger_configuration_feuilles():
    """Charge les paramètres enregistrés pour chaque groupe matériau/épaisseur."""
    configuration = {}
    for entree in _charger_donnees_tailles().get("configuration_feuilles", []):
        try:
            key = (str(entree["material"] or "?"), float(entree["thickness"]))
            valeurs = {
                "width": float(entree["width"]),
                "length": float(entree["length"]),
                "kerf": float(entree["kerf"]),
                "spacing": float(entree["spacing"]),
                "margin": float(entree["margin"]),
            }
            if valeurs["width"] > 0 and valeurs["length"] > 0:
                configuration[key] = valeurs
        except (KeyError, TypeError, ValueError):
            continue
    return configuration


def _sauver_tailles(tailles, defaut, configuration_feuilles=None):
    """Sauvegarde les tailles, la feuille par défaut et les choix par matériau."""
    data = _charger_donnees_tailles()
    data.update({
        "tailles": [[lib, float(l), float(lo)] for lib, l, lo in tailles],
        "defaut": [float(defaut[0]), float(defaut[1])],
    })
    if configuration_feuilles is not None:
        data["configuration_feuilles"] = [
            {
                "material": material,
                "thickness": float(thickness),
                **{name: float(values[name]) for name in
                   ("width", "length", "kerf", "spacing", "margin")},
            }
            for (material, thickness), values in configuration_feuilles.items()
        ]
    path = _fichier_tailles()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=os.path.dirname(path),
                delete=False) as f:
            temporary_path = f.name
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(temporary_path, path)
    except Exception:
        if temporary_path and os.path.exists(temporary_path):
            os.remove(temporary_path)
        raise


# ---------- Utilitaires divers ----------

def _panels_avec_exemplaires(panels, exemplaires):
    """Multiplie les panels par le nombre d'exemplaires."""
    import copy as _copy
    copie = []
    for pp in panels:
        nouveau = _copy.copy(pp)
        nouveau.quantity = int(pp.quantity) * int(exemplaires)
        copie.append(nouveau)
    return copie


# ---------- Configuration de la machine CNC VOLCA CUT ----------

def _fichier_config_cnc():
    base = os.path.dirname(_fichier_tailles())
    return os.path.join(base, "machine_cnc.json")


def _charger_config_cnc():
    valeurs = {"width": 2000.0, "length": 3000.0}
    # Migration douce depuis une éventuelle configuration locale.
    candidats = [_fichier_config_cnc(),
                 os.path.join(os.path.dirname(os.path.abspath(__file__)), "machine_cnc.json")]
    if os.name == "nt" and os.environ.get("APPDATA"):
        candidats.append(os.path.join(os.environ["APPDATA"], "Volca CNC", "machine_cnc.json"))
    for chemin in candidats:
        try:
            with open(chemin, "r", encoding="utf-8") as fichier:
                data = json.load(fichier)
            largeur = float(data.get("width", valeurs["width"]))
            longueur = float(data.get("length", valeurs["length"]))
            if largeur > 0 and longueur > 0:
                return {"width": largeur, "length": longueur}
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
    return valeurs


def _sauver_config_cnc(width, length):
    width, length = float(width), float(length)
    if width <= 0 or length <= 0:
        raise ValueError("Les dimensions CNC doivent être supérieures à zéro.")
    chemin = _fichier_config_cnc()
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    temporaire = chemin + ".tmp"
    with open(temporaire, "w", encoding="utf-8") as fichier:
        json.dump({"width": width, "length": length}, fichier, ensure_ascii=False, indent=2)
    os.replace(temporaire, chemin)


# ---------- Classe principale de l'application ----------

class NestingApp:
    """Application principale de VOLCA CUT."""

    def __init__(self, root):
        self.root = root
        self.root.title("VOLCA CUT")
        # Icône de fenêtre : symbole V de VOLCA (remplace l'icône générique en forme de plume).
        try:
            _icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "volca_icon.png")
            self._volca_icon = tk.PhotoImage(file=_icon_path)
            self.root.iconphoto(True, self._volca_icon)
        except (tk.TclError, OSError):
            self._volca_icon = None
        self.root.geometry("1280x820")
        self.root.minsize(760, 480)
        self.root.configure(bg=_APPLE_FOND)
        self.root.grid_rowconfigure(1, weight=1)
        self.root.grid_rowconfigure(2, weight=0, minsize=90)
        self.root.grid_rowconfigure(3, weight=0, minsize=28)
        self.root.grid_columnconfigure(0, weight=1)

        # Application of style early (before any widget creation that may need it)
        try:
            _style_apple(self.root)
        except tk.TclError:
            pass

        # État de l'application
        self.material_settings = None
        self.material_sheet_settings = _charger_configuration_feuilles()
        self.panels = []
        self.loaded_files = []
        self.sheets = []
        self.current_sheet = 0
        self.engine = "cnc"
        self.opticut_mode = "cnc_optimized"

        # Création des composants
        self._create_menu()
        self._create_main_layout()
        self._create_status_bar()
        self._draw_current_sheet()
        # Chargement des tailles au démarrage
        try:
            _charger_tailles()
        except Exception:
            pass

    def _create_menu(self):
        menubar = tk.Menu(self.root)
        self.root.config(menu=menubar)
        file_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Fichier", menu=file_menu)
        file_menu.add_command(label="Charger parametres material (CSV)", command=self._load_material)
        file_menu.add_command(label="Charger panneaux (1 ou plusieurs CSV)…", command=self._load_panels)
        file_menu.add_command(label="Importer contours DXF comme pièces…", command=self._load_panels_from_dxf)
        file_menu.add_command(label="Enregistrer les pièces en CSV…", command=self._save_panels)
        file_menu.add_command(label="Tout effacer (panneaux et fichiers)", command=self._clear_all_panels)
        file_menu.add_separator()
        file_menu.add_command(label="Exporter DXF (opérations groupées par pièce)", command=self._export_dxf)
        file_menu.add_command(label="Générer G-code CNC (ISO générique)", command=self._export_gcode)
        file_menu.add_command(label="Exporter EPS (1 fichier par fichier)", command=self._export_eps)
        file_menu.add_command(label="Exporter PDF (plan + tableaux)", command=self._export_pdf)
        file_menu.add_separator()
        file_menu.add_command(label="Quitter", command=self.root.quit)
        options_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Options", menu=options_menu)
        options_menu.add_command(label="Parametres de coupe", command=self._show_cut_settings)
        options_menu.add_command(label="Feuilles par material (dimensions)",
                                 command=self._reconfigure_material_sheets)

    def _create_main_layout(self):
        # En-tête
        entete = ttk.Frame(self.root, padding=(22, 14, 22, 4))
        entete.grid(row=0, column=0, sticky="ew")
        # Logo VOLCA fourni par l'utilisateur (PNG pour compatibilité Tkinter/Windows).
        logo_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "volca_logo.png")
        self._volca_logo = None
        if os.path.isfile(logo_path):
            try:
                self._volca_logo = tk.PhotoImage(file=logo_path)
                ttk.Label(entete, image=self._volca_logo).pack(anchor=tk.W)
            except tk.TclError:
                ttk.Label(entete, text="VOLCA CUT", style="Title.TLabel").pack(anchor=tk.W)
        else:
            ttk.Label(entete, text="VOLCA CUT", style="Title.TLabel").pack(anchor=tk.W)
        ttk.Label(entete,
                  text="Optimisez vos decoupees de panneaux — importez un CSV, "
                       "choisissez vos feuilles, calculez, exportez.",
                  style="Subtitle.TLabel").pack(anchor=tk.W, pady=(2, 0))

        corps = ttk.Frame(self.root, padding=(16, 6, 16, 6))
        corps.grid(row=1, column=0, sticky="nsew")
        corps.grid_rowconfigure(0, weight=1)
        corps.grid_columnconfigure(0, weight=1)

        self.onglets = ttk.Notebook(corps)
        self.onglets.pack(fill=tk.BOTH, expand=True)
        accueil = ttk.Frame(self.onglets, padding=8)
        pieces_page = ttk.Frame(self.onglets, padding=8)
        gcode_page = ttk.Frame(self.onglets, padding=6)
        self.onglets.add(accueil, text="Accueil")
        self.onglets.add(pieces_page, text="Pièces")
        self.gcode_page = gcode_page
        self.onglets.add(gcode_page, text="G-CODE")
        reader_page = ttk.Frame(self.onglets, padding=8)
        self.onglets.add(reader_page, text="Lecteur de trajectoire")
        from gcode_reader import GCodeReader
        self.gcode_reader = GCodeReader(reader_page)
        # Le nouveau visualiseur appartient exclusivement à l'onglet Lecteur de trajectoire.
        # L'ancien canevas 2D du lecteur est masqué, mais le lecteur conserve l'éditeur,
        # la liste des programmes et le contrôle de sécurité CNC.
        self.gcode_reader.canvas.pack_forget()
        for _legacy_name in ("view_controls", "controls", "progress", "info"):
            _legacy_widget = getattr(self.gcode_reader, _legacy_name, None)
            if _legacy_widget is not None:
                _legacy_widget.pack_forget()
        from gcode_visualizer import GCodeVisualizer
        self.gcode_visualizer = GCodeVisualizer(self.gcode_reader.frame)
        self.gcode_visualizer.pack(fill=tk.BOTH, expand=True, before=self.gcode_reader.editor_bar)
        self.gcode_reader.on_loaded = self.gcode_visualizer.load_file

        # Poste G-CODE : uniquement les commandes de préparation et les réglages CNC.
        gcode_toolbar = ttk.Frame(gcode_page, padding=(4, 4))
        gcode_toolbar.pack(fill=tk.X)
        ttk.Button(gcode_toolbar, text="1 - Importer DXF", command=self._import_dxf_view).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(gcode_toolbar, text="2 - G\u00e9n\u00e9rer G-code", command=self._export_gcode).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(gcode_toolbar, text="Simulation mati\u00e8re 2.5D", command=self._open_stock_simulation).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(gcode_toolbar, text="Ouvrir le lecteur de trajectoire", command=lambda: self.onglets.select(reader_page)).pack(side=tk.LEFT, padx=(0, 6))
        gcode_split = ttk.Panedwindow(gcode_page, orient=tk.HORIZONTAL)
        gcode_split.pack(fill=tk.BOTH, expand=True)
        settings_host = ttk.Frame(gcode_split, padding=(8, 4))
        gcode_split.add(settings_host, weight=3)
        dxf_preview_host = ttk.Frame(gcode_split, padding=(8, 6))
        gcode_split.add(dxf_preview_host, weight=2)
        ttk.Label(dxf_preview_host, text="Aperçu DXF / nesting", style="Section.TLabel").pack(anchor=tk.W)
        self.dxf_preview_name = tk.StringVar(value="Importez un DXF ou calculez le nesting")
        self.dxf_preview_picker = ttk.Combobox(dxf_preview_host, state="readonly", textvariable=self.dxf_preview_name)
        self.dxf_preview_picker.pack(fill=tk.X, pady=(5, 6))
        self.dxf_preview_picker.bind("<<ComboboxSelected>>", self._select_dxf_preview)
        drill_controls = ttk.Frame(dxf_preview_host)
        drill_controls.pack(fill=tk.X, pady=(0, 5))
        self.dxf_drill_place_mode = tk.BooleanVar(value=False)
        ttk.Checkbutton(drill_controls, text="Placer un perçage", variable=self.dxf_drill_place_mode, command=self._toggle_dxf_drill_mode).pack(side=tk.LEFT)
        ttk.Button(drill_controls, text="Annuler", command=self._undo_dxf_drill).pack(side=tk.LEFT, padx=(8, 3))
        ttk.Button(drill_controls, text="Effacer", command=self._clear_dxf_drills).pack(side=tk.LEFT, padx=3)
        self.dxf_preview_canvas = tk.Canvas(dxf_preview_host, background="#FFFFFF", highlightthickness=1, highlightbackground="#D8E1EC", height=420)
        self.dxf_preview_canvas.pack(fill=tk.BOTH, expand=True)
        self.dxf_preview_canvas.bind("<Configure>", lambda _event: self._draw_dxf_preview())
        self.dxf_preview_canvas.bind("<Button-1>", self._on_dxf_preview_click)
        self.dxf_preview_canvas.bind("<MouseWheel>", self._zoom_dxf_preview)
        self.dxf_preview_canvas.bind("<Button-4>", self._zoom_dxf_preview)
        self.dxf_preview_canvas.bind("<Button-5>", self._zoom_dxf_preview)
        for button in (2, 3):
            self.dxf_preview_canvas.bind(f"<ButtonPress-{button}>", self._start_dxf_preview_pan)
            self.dxf_preview_canvas.bind(f"<B{button}-Motion>", self._drag_dxf_preview_pan)
            self.dxf_preview_canvas.bind(f"<ButtonRelease-{button}>", self._stop_dxf_preview_pan)
        self.dxf_preview_info = tk.StringVar(value="Le dessin apparaitra ici apres import.")
        ttk.Label(dxf_preview_host, textvariable=self.dxf_preview_info, style="Secondary.TLabel", wraplength=320).pack(anchor=tk.W, pady=(5, 0))
        ttk.Label(dxf_preview_host, text="Molette : zoom  •  bouton droit ou central : déplacer", style="Secondary.TLabel").pack(anchor=tk.W, pady=(2, 0))
        self.onglets.bind("<<NotebookTabChanged>>", self._on_main_tab_changed, add="+")
        self._gcode_dxf_paths = []
        self._dxf_preview_paths = []
        self._manual_drill_points = {}
        self._dxf_preview_transform = None
        self._dxf_preview_canvas_size = None
        self._dxf_preview_zoom_factor = 1.0
        self._dxf_preview_fit_scale = 1.0
        self._dxf_preview_pan_x = 0.0
        self._dxf_preview_pan_y = 0.0
        self._dxf_preview_pan_drag = None
        self.gcode_settings_pages = {}
        self.gcode_setting_vars = {}
        ttk.Label(settings_host, text="Pr\u00e9parez les param\u00e8tres, puis g\u00e9n\u00e9rez le programme.", style="Section.TLabel").pack(anchor=tk.W, pady=(0, 5))
        settings_tabs = ttk.Notebook(settings_host)
        self.gcode_settings_tabs = settings_tabs
        settings_tabs.pack(fill=tk.BOTH, expand=True)
        settings_scroll_canvases = []
        self.gcode_operation_pages = {}
        self.gcode_operation_labels = {}
        self.gcode_operation_order = []
        self._gcode_operation_order_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "gcode_operation_order.json",
        )
        def gcode_scrolled_page(label):
            page = ttk.Frame(settings_tabs)
            settings_tabs.add(page, text=label)
            self.gcode_settings_pages[str(label).casefold()] = page
            body = ttk.Frame(page)
            body.pack(fill=tk.BOTH, expand=True)
            canvas = tk.Canvas(body, highlightthickness=0)
            scrollbar = ttk.Scrollbar(body, orient=tk.VERTICAL, command=canvas.yview)
            canvas.configure(yscrollcommand=scrollbar.set)
            scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
            canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            inner = ttk.Frame(canvas, padding=6)
            window = canvas.create_window((0, 0), window=inner, anchor="nw")
            inner.bind("<Configure>", lambda _event, c=canvas: c.configure(scrollregion=c.bbox("all")))
            canvas.bind("<Configure>", lambda event, c=canvas, w=window: c.itemconfigure(w, width=event.width))
            settings_scroll_canvases.append(canvas)
            return inner
        def gcode_field(parent, key, label, default, choices=None):
            line = ttk.Frame(parent); line.pack(fill=tk.X, pady=2)
            ttk.Label(line, text=label, width=23).pack(side=tk.LEFT)
            var = tk.StringVar(value=str(default)); self.gcode_setting_vars[key] = var
            if choices:
                widget = ttk.Combobox(line, textvariable=var, values=choices, state="readonly", width=17)
            else:
                widget = ttk.Entry(line, textvariable=var, width=19)
            widget.pack(side=tk.RIGHT, fill=tk.X, expand=True)
            var._volca_row = line
            return var
        general_inner = gcode_scrolled_page("G\u00e9n\u00e9ral")
        general = _carte(general_inner, text="Mati\u00e8re et s\u00e9curit\u00e9")
        general.pack(fill=tk.X, pady=(0, 7))
        gcode_field(general, "material_thickness", "Épaisseur matière (mm)", "19")
        gcode_field(general, "safe_z", "Hauteur sécurité Z (mm)", "10")
        gcode_field(general, "cut_feed", "Avance de coupe (mm/min)", "1000")
        gcode_field(general, "plunge_feed", "Avance de plongée (mm/min)", "300")
        gcode_field(general, "stepdown", "Profondeur par passe (mm)", "3")
        gcode_field(general, "spindle_rpm", "Broche (tr/min, 0 = off)", "0")
        gcode_field(general, "postprocessor", "Post-processeur", "ISO G-code (mm) — .tap", [
            "ISO G-code (mm) — .tap", "ISO G-code (mm) — .nc",
            "NC Studio (ISO générique, à valider) — .nc"
        ])
        ttk.Label(general, text="NC Studio : profil ISO générique non certifié. Vérifier la version du contrôleur, les M-codes et le changement d’outil avant usinage.", wraplength=320, foreground="#A33A2B").pack(fill=tk.X, pady=(3, 5))
        operation_defaults = [
            ("PERÇAGE", "drill", "Perçage", "10", "5"),
            ("RAINURE", "groove", "Rainure", "3", "6"),
            ("LED", "led", "LED", "3", "8"),
            ("PASSE CABLE", "cable_pass", "Passe-câble", "19", "5"),
            ("DÉTOURAGE", "profile", "Détourage", "18", "5"),
            ("TRAITS DE COUPE", "cut", "Traits de coupe", "19", "5"),
        ]
        self._pocket_setting_rows = {}
        for title, prefix, label, depth, diameter in operation_defaults:
            operation_inner = gcode_scrolled_page(label)
            self.gcode_operation_pages[prefix] = self.gcode_settings_pages[str(label).casefold()]
            self.gcode_operation_labels[prefix] = label
            self.gcode_operation_order.append(prefix)
            card = _carte(operation_inner, text=f"Param\u00e8tres : {label.lower()}")
            card.pack(fill=tk.X, pady=(0, 7))
            if prefix == "drill":
                path_choices, default_path = ["Perçage axial", "Débourrage"], "Perçage axial"
            elif prefix == "cable_pass":
                path_choices, default_path = ["Contour intérieur", "Sur le trait"], "Contour intérieur"
            else:
                path_choices, default_path = ["Sur le trait", "Contour intérieur", "Contour extérieur", "Ébauche", "Parallèle", "Perçage axial"], "Sur le trait"
            path_var = gcode_field(card, prefix + "_path", "Type de parcours", default_path, path_choices)
            gcode_field(card, prefix + "_tool_mm", "Diamètre outil (mm)", diameter)
            gcode_field(card, prefix + "_tool_number", "N° outil machine (0 = manuel)", "0")
            gcode_field(card, prefix + "_depth", "Profondeur finale (mm)", depth)
            gcode_field(card, prefix + "_stepdown", "Profondeur par passe (mm)", "3")
            gcode_field(card, prefix + "_ramp_enabled", "Entrée en rampe", "Non", ["Non", "Oui"])
            gcode_field(card, prefix + "_ramp_length_mm", "Longueur de rampe (mm)", "20")
            if prefix == "profile":
                gcode_field(card, "profile_tabs_enabled", "Attaches de maintien", "Non", ["Non", "Oui"])
                gcode_field(card, "profile_tabs_count", "Nombre maximal par pièce", "4")
                gcode_field(card, "profile_tabs_width_mm", "Largeur attache (mm)", "8")
                gcode_field(card, "profile_tabs_height_mm", "Hauteur attache (mm)", "2")
                gcode_field(card, "profile_tabs_gap_mm", "Écart voisin maximal (mm)", "30")
                ttk.Label(card, text="Les attaches sont alignées sur les côtés voisins. Les attaches restantes relient la pièce à la matière autour. Le nombre peut être réduit si l’espace manque.", wraplength=320).pack(fill=tk.X, pady=(2, 5))
                ttk.Label(card, text="Pour une coupe traversante, réglez la profondeur finale au moins à l’épaisseur matière.", wraplength=320).pack(fill=tk.X, pady=(2, 5))
            if prefix in ("led", "groove"):
                pocket_var = gcode_field(card, prefix + "_pocket_stepover", "Pas latéral (mm)", "2.4")
                step_row = pocket_var._volca_row
                strategy_var = gcode_field(card, prefix + "_pocket_strategy", "Stratégie d’ébauche", "Auto", ["Auto", "Balayage horizontal", "Balayage vertical", "Décalage"])
                strategy_row = strategy_var._volca_row
                finish_var = gcode_field(card, prefix + "_pocket_finish", "Passe de finition", "Non", ["Non", "Oui"])
                finish_row = finish_var._volca_row
                allowance_var = gcode_field(card, prefix + "_pocket_allowance_mm", "Surépaisseur finition (mm)", "0.5")
                allowance_row = allowance_var._volca_row
                self._pocket_setting_rows[prefix] = (step_row, strategy_row, finish_row, allowance_row)
                def toggle_pocket(*_args, v=path_var, rows=(step_row, strategy_row, finish_row, allowance_row)):
                    if v.get() in ("Ébauche", "Poche"):
                        for row in rows:
                            if not row.winfo_manager(): row.pack(fill=tk.X, pady=2)
                    else:
                        for row in rows:
                            if row.winfo_manager(): row.pack_forget()
                path_var.trace_add("write", toggle_pocket)
                toggle_pocket()
        self.gcode_operation_order = self._load_gcode_operation_order(self.gcode_operation_order)
        for operation_page in self.gcode_operation_pages.values():
            settings_tabs.hide(operation_page)
        self._detected_gcode_operations = set()
        self._shown_gcode_operations = set()
        self._gcode_operation_enabled = {
            prefix: True for prefix in self.gcode_operation_pages
        }
        settings_tabs.bind("<Button-1>", self._toggle_gcode_operation_tab_check, add="+")
        settings_tabs.bind("<ButtonPress-1>", self._start_gcode_operation_tab_drag, add="+")
        settings_tabs.bind("<B1-Motion>", self._drag_gcode_operation_tab, add="+")
        settings_tabs.bind("<ButtonRelease-1>", self._finish_gcode_operation_tab_drag, add="+")
        settings_tabs.select(self.gcode_settings_pages["g\u00e9n\u00e9ral"])
        ttk.Label(general_inner, text="Pour LED et rainure, les options de poche apparaissent quand le parcours Ebauche est choisi. Diametres et profondeurs restent propres a chaque operation.", wraplength=520, foreground="#1769AA").pack(fill=tk.X, pady=6)
        ttk.Label(general_inner, text="Cliquez sur la case dans le titre d’un onglet pour inclure ou exclure cette opération du G-code.", wraplength=520, foreground="#1769AA").pack(fill=tk.X, pady=3)
        ttk.Label(general_inner, text="Glissez un onglet pour changer l’ordre des opérations dans le G-code. Cet ordre est mémorisé.", wraplength=520, foreground="#1769AA").pack(fill=tk.X, pady=3)

        # La barre d onglets reste fixe pendant le defilement de chaque operation.
        _gcode_scroll_tag = "VolcaGCodeSettingsScroll"
        def _scroll_gcode_settings(event):
            widget = event.widget
            canvas = None
            while widget is not None:
                if widget in settings_scroll_canvases:
                    canvas = widget
                    break
                widget = getattr(widget, "master", None)
            if canvas is None:
                return
            if getattr(event, "num", None) == 4:
                canvas.yview_scroll(-3, "units")
            elif getattr(event, "num", None) == 5:
                canvas.yview_scroll(3, "units")
            else:
                delta = getattr(event, "delta", 0)
                if delta:
                    units = max(1, int(abs(delta) / 120) * 3)
                    canvas.yview_scroll(-units if delta > 0 else units, "units")
            return "break"
        self.root.bind_class(_gcode_scroll_tag, "<MouseWheel>", _scroll_gcode_settings)
        self.root.bind_class(_gcode_scroll_tag, "<Button-4>", _scroll_gcode_settings)
        self.root.bind_class(_gcode_scroll_tag, "<Button-5>", _scroll_gcode_settings)
        def _install_gcode_scroll_tag(widget):
            tags = list(widget.bindtags())
            if _gcode_scroll_tag not in tags:
                tags.insert(1, _gcode_scroll_tag)
                widget.bindtags(tuple(tags))
            for child in widget.winfo_children():
                _install_gcode_scroll_tag(child)
        for _scroll_canvas in settings_scroll_canvases:
            _install_gcode_scroll_tag(_scroll_canvas)

        gauche = ttk.Frame(accueil, width=330)
        gauche.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 12))
        gauche.pack_propagate(False)

        # Réglages du moteur, conservés sur l'onglet Accueil
        moteur = _carte(gauche, text="Moteur et réglages")
        moteur.pack(fill=tk.X, pady=(0, 8))
        choix_moteur = ttk.Frame(moteur)
        choix_moteur.pack(fill=tk.X, padx=8, pady=(6, 2))
        _pilule(choix_moteur, "⚙  CNC", lambda: self._set_engine("cnc"),
                accent=True).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))
        _pilule(choix_moteur, "◉  SCIE", lambda: self._set_engine("cut"),
                accent=True).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0))

        # Dimensions de la machine : largeur travers (Y) et longueur/course (X).
        config_cnc = _charger_config_cnc()
        self.cnc_width_var = tk.StringVar(value=str(config_cnc["width"]))
        self.cnc_length_var = tk.StringVar(value=str(config_cnc["length"]))
        self.cnc_panel = ttk.Frame(moteur)
        self.cnc_panel.pack(fill=tk.X)
        cnc_box = ttk.LabelFrame(self.cnc_panel, text="Dimensions de la CNC (mm)")
        cnc_box.pack(fill=tk.X, padx=8, pady=(4, 6))
        cnc_box.columnconfigure(0, weight=1)
        cnc_box.columnconfigure(1, weight=1)
        ttk.Label(cnc_box, text="Largeur", style="Card.Secondary.TLabel").grid(
            row=0, column=0, sticky=tk.W, padx=5, pady=(4, 0))
        ttk.Label(cnc_box, text="Longueur / course", style="Card.Secondary.TLabel").grid(
            row=0, column=1, sticky=tk.W, padx=5, pady=(4, 0))
        self.cnc_width_entry = ttk.Entry(cnc_box, textvariable=self.cnc_width_var, width=10)
        self.cnc_width_entry.grid(row=1, column=0, sticky=tk.EW, padx=5, pady=(1, 5))
        self.cnc_length_entry = ttk.Entry(cnc_box, textvariable=self.cnc_length_var, width=10)
        self.cnc_length_entry.grid(row=1, column=1, sticky=tk.EW, padx=5, pady=(1, 5))
        self.cnc_width_entry.bind("<FocusOut>", lambda _e: self._save_cnc_config(silent=True))
        self.cnc_length_entry.bind("<FocusOut>", lambda _e: self._save_cnc_config(silent=True))

        reglage = ttk.Frame(moteur)
        reglage.pack(fill=tk.X, padx=8, pady=(2, 4))
        self.kerf_var = tk.StringVar(value="3")
        self.spacing_var = tk.StringVar(value="8")
        self.margin_var = tk.StringVar(value="15")
        for col, (label, variable) in enumerate((
                ("Kerf (mm)", self.kerf_var),
                ("Espacement (mm)", self.spacing_var),
                ("Bordure (mm)", self.margin_var))):
            reglage.columnconfigure(col, weight=1)
            ttk.Label(reglage, text=label, style="Card.Secondary.TLabel").grid(
                row=0, column=col, sticky=tk.W, padx=2)
            ttk.Entry(reglage, textvariable=variable, width=7).grid(
                row=1, column=col, sticky=tk.EW, padx=2)

        self.consider_led_rainure_var = tk.BooleanVar(value=True)
        self.led_rainure_check = ttk.Checkbutton(
            self.cnc_panel, text="Prendre en compte la colonne K (LED / RAINURE)",
            variable=self.consider_led_rainure_var,
            command=self._update_led_rainure_status,
        )
        self.led_rainure_check.pack(anchor=tk.W, padx=10, pady=(2, 2))
        self.led_rainure_status = ttk.Label(
            self.cnc_panel, text="LED : 0  ·  RAINURE : 0",
            style="Card.Secondary.TLabel")
        self.led_rainure_status.pack(anchor=tk.W, padx=10, pady=(0, 3))
        op_dims = ttk.Frame(self.cnc_panel)
        op_dims.pack(fill=tk.X, padx=8, pady=(0, 6))
        self.led_width_var = tk.StringVar(value="10")
        self.led_distance_var = tk.StringVar(value="20")
        self.rainure_distance_var = tk.StringVar(value="20")
        for col, (label, var) in enumerate((
            ("LED largeur (mm)", self.led_width_var),
            ("LED distance gauche (mm)", self.led_distance_var),
            ("Rainure distance droite (mm)", self.rainure_distance_var),
        )):
            op_dims.columnconfigure(col, weight=1)
            ttk.Label(op_dims, text=label, style="Card.Secondary.TLabel").grid(row=0, column=col, sticky=tk.W, padx=2)
            ttk.Entry(op_dims, textvariable=var, width=7).grid(row=1, column=col, sticky=tk.EW, padx=2)
        ttk.Label(self.cnc_panel, text="Largeur rainure = KERF machine (non modifiable).", style="Card.Secondary.TLabel").pack(anchor=tk.W, padx=10, pady=(0, 4))
        directions = ("Horizontal", "Vertical")
        self.nest_fill_direction_var = tk.StringVar(value="Horizontal")
        self.cut_fill_direction_var = tk.StringVar(value="Horizontal")
        cnc_direction = ttk.Frame(self.cnc_panel)
        cnc_direction.pack(fill=tk.X, padx=8, pady=(0, 6))
        ttk.Label(cnc_direction, text="Orientation de remplissage CNC :", style="Card.Secondary.TLabel").pack(side=tk.LEFT)
        ttk.Combobox(cnc_direction, textvariable=self.nest_fill_direction_var,
                     values=directions, state="readonly", width=12).pack(side=tk.RIGHT)

        self.scie_panel = ttk.Frame(moteur)
        ttk.Label(self.scie_panel, text="Paramètres du moteur SCIE", style="Section.TLabel").pack(anchor=tk.W, padx=10, pady=(8, 4))
        ttk.Label(self.scie_panel, text="Mode de coupe optimisé automatique", style="Card.Secondary.TLabel").pack(anchor=tk.W, padx=10, pady=4)
        scie_direction = ttk.Frame(self.scie_panel)
        scie_direction.pack(fill=tk.X, padx=8, pady=(2, 8))
        ttk.Label(scie_direction, text="Orientation de remplissage SCIE :", style="Card.Secondary.TLabel").pack(side=tk.LEFT)
        ttk.Combobox(scie_direction, textvariable=self.cut_fill_direction_var,
                     values=directions, state="readonly", width=12).pack(side=tk.RIGHT)
        self._engine_controls = moteur
        self._refresh_engine_settings()
        self._set_engine("cnc")

        # Gestion des pièces : formulaire à gauche, tableau à droite.
        pan = _carte(pieces_page, text="Pièces — paramètres et liste des pièces")
        pan.pack(fill=tk.BOTH, expand=True)
        zone_pieces = ttk.Frame(pan)
        zone_pieces.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        zone_pieces.columnconfigure(0, weight=0, minsize=285)
        zone_pieces.columnconfigure(1, weight=1)
        zone_pieces.rowconfigure(0, weight=1)

        formulaire = _carte(zone_pieces, text="Créer / modifier une pièce")
        formulaire.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        formulaire_scroll = ttk.Frame(formulaire)
        formulaire_scroll.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        formulaire_canvas = tk.Canvas(
            formulaire_scroll, highlightthickness=0, borderwidth=0,
            background="#FFFFFF", yscrollincrement=20,
        )
        formulaire_barre = ttk.Scrollbar(
            formulaire_scroll, orient=tk.VERTICAL, command=formulaire_canvas.yview,
        )
        formulaire_canvas.configure(yscrollcommand=formulaire_barre.set)
        self.panel_form_canvas = formulaire_canvas
        self.panel_form_scrollbar = formulaire_barre
        formulaire_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        formulaire_barre.pack(side=tk.RIGHT, fill=tk.Y)
        formulaire_interieur = ttk.Frame(formulaire_canvas)
        formulaire_fenetre = formulaire_canvas.create_window(
            (0, 0), window=formulaire_interieur, anchor="nw",
        )

        def _ajuster_zone_formulaire(_event=None):
            formulaire_canvas.configure(scrollregion=formulaire_canvas.bbox("all"))

        def _ajuster_largeur_formulaire(event):
            formulaire_canvas.itemconfigure(formulaire_fenetre, width=event.width)

        def _defiler_formulaire(event):
            delta = getattr(event, "delta", 0)
            first, last = formulaire_canvas.yview()
            if delta and (first > 0.0 or last < 1.0):
                formulaire_canvas.yview_scroll(-1 if delta > 0 else 1, "units")
                return "break"

        formulaire_interieur.bind("<Configure>", _ajuster_zone_formulaire)
        formulaire_canvas.bind("<Configure>", _ajuster_largeur_formulaire)
        tag_defilement_formulaire = "VolcaPieceFormScroll"
        formulaire_canvas.bind_class(
            tag_defilement_formulaire, "<MouseWheel>", _defiler_formulaire,
        )
        grille_pan = ttk.Frame(formulaire_interieur)
        grille_pan.pack(fill=tk.X, padx=8, pady=(8, 4))
        grille_pan.columnconfigure(1, weight=1)

        def champ_liste(parent, label, row, attr, width=25):
            ttk.Label(parent, text=label, style="Card.Secondary.TLabel").grid(row=row, column=0, sticky=tk.W, pady=5, padx=(0,8))
            widget = ttk.Combobox(parent, width=width, state="normal")
            widget.grid(row=row, column=1, sticky=tk.EW, pady=5)
            setattr(self, attr, widget)
            return widget

        self.panel_id = champ_liste(grille_pan, "ID", 0, "panel_id")
        self.panel_name = champ_liste(grille_pan, "Nom", 1, "panel_name")
        ttk.Label(grille_pan, text="Largeur (mm)", style="Card.Secondary.TLabel").grid(row=2, column=0, sticky=tk.W, pady=5, padx=(0,8))
        self.panel_width = ttk.Entry(grille_pan)
        self.panel_width.grid(row=2, column=1, sticky=tk.EW, pady=5)
        ttk.Label(grille_pan, text="Hauteur (mm)", style="Card.Secondary.TLabel").grid(row=3, column=0, sticky=tk.W, pady=5, padx=(0,8))
        self.panel_height = ttk.Entry(grille_pan)
        self.panel_height.grid(row=3, column=1, sticky=tk.EW, pady=5)
        ttk.Label(grille_pan, text="Quantité", style="Card.Secondary.TLabel").grid(row=4, column=0, sticky=tk.W, pady=5, padx=(0,8))
        self.panel_qty = ttk.Entry(grille_pan)
        self.panel_qty.grid(row=4, column=1, sticky=tk.EW, pady=5)
        self.panel_material = champ_liste(grille_pan, "Type de panneau", 5, "panel_material")
        ttk.Label(grille_pan, text="Sens du fil", style="Card.Secondary.TLabel").grid(row=6, column=0, sticky=tk.W, pady=5, padx=(0,8))
        self.panel_grain = ttk.Combobox(grille_pan, values=("Non", "Oui"), state="readonly")
        self.panel_grain.set("Non")
        self.panel_grain.grid(row=6, column=1, sticky=tk.EW, pady=5)

        operations_row = ttk.Frame(grille_pan)
        operations_row.grid(row=7, column=0, columnspan=2, sticky=tk.W, pady=(4, 2))
        self.panel_led_var = tk.BooleanVar(value=False)
        self.panel_rainure_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(operations_row, text="LED", variable=self.panel_led_var).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Checkbutton(operations_row, text="Rainure", variable=self.panel_rainure_var).pack(side=tk.LEFT)
        self.panel_cable_pass_enabled_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            grille_pan, text="Passe-câble", variable=self.panel_cable_pass_enabled_var,
            command=self._refresh_manual_operation_fields,
        ).grid(row=8, column=0, columnspan=2, sticky=tk.W, pady=(2, 3))
        self.panel_cable_pass_frame = _carte(
            grille_pan, text="Passe-câble — avant = grand bord gauche",
        )
        self.panel_cable_pass_frame.grid(row=9, column=0, columnspan=2, sticky=tk.EW, pady=(2, 5))
        self.panel_cable_pass_shape = ttk.Combobox(
            self.panel_cable_pass_frame, values=("Rond", "Rectangle"), state="readonly", width=12)
        self.panel_cable_pass_shape.set("Rond")
        ttk.Label(self.panel_cable_pass_frame, text="Forme").grid(row=0, column=0, sticky=tk.W, padx=4, pady=2)
        self.panel_cable_pass_shape.grid(row=0, column=1, columnspan=2, sticky=tk.EW, padx=4, pady=2)
        self.panel_cable_pass_shape.bind("<<ComboboxSelected>>", lambda _event: self._refresh_manual_operation_fields())
        self.panel_cable_pass_frame.columnconfigure(1, weight=1)
        self.panel_cable_pass_diameter = ttk.Entry(self.panel_cable_pass_frame, width=9)
        self.panel_cable_pass_width = ttk.Entry(self.panel_cable_pass_frame, width=9)
        self.panel_cable_pass_height = ttk.Entry(self.panel_cable_pass_frame, width=9)
        self.panel_cable_pass_diameter_label = ttk.Label(self.panel_cable_pass_frame, text="Diamètre Ø (mm)")
        self.panel_cable_pass_diameter_label.grid(row=1, column=0, sticky=tk.W, padx=4, pady=2)
        self.panel_cable_pass_diameter.grid(row=1, column=1, sticky=tk.EW, padx=4, pady=2)
        self.panel_cable_pass_width_label = ttk.Label(self.panel_cable_pass_frame, text="Largeur L (mm)")
        self.panel_cable_pass_width_label.grid(row=2, column=0, sticky=tk.W, padx=4, pady=2)
        self.panel_cable_pass_width.grid(row=2, column=1, sticky=tk.EW, padx=4, pady=2)
        self.panel_cable_pass_height_label = ttk.Label(self.panel_cable_pass_frame, text="Hauteur H (mm)")
        self.panel_cable_pass_height_label.grid(row=3, column=0, sticky=tk.W, padx=4, pady=2)
        self.panel_cable_pass_height.grid(row=3, column=1, sticky=tk.EW, padx=4, pady=2)
        self.panel_cable_pass_left_var = tk.BooleanVar(value=True)
        self.panel_cable_pass_right_var = tk.BooleanVar(value=False)
        self.panel_cable_pass_center_front_var = tk.BooleanVar(value=False)
        self.panel_cable_pass_center_left_var = tk.BooleanVar(value=False)
        ttk.Label(self.panel_cable_pass_frame, text="Position(s) le long de l’avant").grid(row=4, column=0, sticky=tk.W, padx=4, pady=2)
        cable_positions = ttk.Frame(self.panel_cable_pass_frame)
        cable_positions.grid(row=4, column=1, columnspan=2, sticky=tk.W, padx=4, pady=2)
        ttk.Checkbutton(cable_positions, text="Gauche", variable=self.panel_cable_pass_left_var).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Checkbutton(cable_positions, text="Droite", variable=self.panel_cable_pass_right_var).pack(side=tk.LEFT)
        ttk.Label(self.panel_cable_pass_frame, text="Distance avant (mm)").grid(row=5, column=0, sticky=tk.W, padx=4, pady=2)
        self.panel_cable_pass_front = ttk.Entry(self.panel_cable_pass_frame, width=9)
        self.panel_cable_pass_front.grid(row=5, column=1, sticky=tk.EW, padx=4, pady=2)
        ttk.Checkbutton(
            self.panel_cable_pass_frame, text="Centrer",
            variable=self.panel_cable_pass_center_front_var,
            command=self._refresh_manual_operation_fields,
        ).grid(row=5, column=2, sticky=tk.W, padx=4, pady=2)
        ttk.Label(self.panel_cable_pass_frame, text="Distance gauche (mm)").grid(row=6, column=0, sticky=tk.W, padx=4, pady=2)
        self.panel_cable_pass_side = ttk.Entry(self.panel_cable_pass_frame, width=9)
        self.panel_cable_pass_side.grid(row=6, column=1, sticky=tk.EW, padx=4, pady=2)
        ttk.Checkbutton(
            self.panel_cable_pass_frame, text="Centrer",
            variable=self.panel_cable_pass_center_left_var,
            command=self._refresh_manual_operation_fields,
        ).grid(row=6, column=2, sticky=tk.W, padx=4, pady=2)
        ttk.Label(
            self.panel_cable_pass_frame,
            text="Les cotes vont jusqu’au centre du trou. Cocher Centrer place le trou à mi-distance sur l’axe choisi.",
            style="Card.Secondary.TLabel", wraplength=250, justify=tk.LEFT,
        ).grid(row=7, column=0, columnspan=3, sticky=tk.W, padx=4, pady=(3, 5))
        self._refresh_manual_operation_fields()

        actions_pan = ttk.Frame(formulaire_interieur)
        actions_pan.pack(fill=tk.X, padx=8, pady=(2, 10))
        _pilule(actions_pan, "Ajouter la pièce", self._add_panel).pack(fill=tk.X, pady=3)
        _pilule(actions_pan, "Supprimer la sélection", self._remove_selected_panel).pack(fill=tk.X, pady=3)

        def _taguer_defilement_formulaire(widget):
            widget.bindtags((tag_defilement_formulaire,) + widget.bindtags())
            for enfant in widget.winfo_children():
                _taguer_defilement_formulaire(enfant)

        _taguer_defilement_formulaire(formulaire_interieur)

        liste = _carte(zone_pieces, text="Tableau des pièces — double-cliquez pour modifier")
        liste.grid(row=0, column=1, sticky="nsew")
        _pilule(liste, "Enregistrer les pièces en CSV…", self._save_panels).pack(fill=tk.X, padx=10, pady=(10, 5))
        _pilule(liste, "Importer plusieurs fichiers CSV…", self._load_panels).pack(fill=tk.X, padx=10, pady=(10,5))
        _pilule(liste, "Importer des contours DXF…", self._load_panels_from_dxf).pack(fill=tk.X, padx=10, pady=(0,5))
        self.files_label = ttk.Label(liste, text="Aucun fichier CSV chargé", style="Card.Secondary.TLabel", wraplength=500, justify=tk.LEFT)
        self.files_label.pack(anchor=tk.W, padx=10, pady=(0,6))

        style_tree = ttk.Style()
        style_tree.configure("Treeview", rowheight=42, font=("Segoe UI", 10))
        style_tree.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"), padding=(9, 9))
        cadre_liste = ttk.Frame(liste)
        cadre_liste.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0,10))
        cols = ("id", "nom", "larg", "haut", "qte", "fil", "material", "epaisseur", "meuble", "operations")
        self.panels_tree = ttk.Treeview(cadre_liste, columns=cols, show="headings", height=14)
        titres = {"id":"ID / Meuble", "nom":"Pièce", "larg":"Largeur (mm)", "haut":"Hauteur (mm)", "qte":"Quantité", "fil":"Sens du fil", "material":"Type de panneau", "epaisseur":"Épaisseur (mm)", "meuble":"Groupe / meuble", "operations":"Opérations"}
        largeurs = {"id":125, "nom":175, "larg":115, "haut":115, "qte":90, "fil":110, "material":165, "epaisseur":115, "meuble":150, "operations":190}
        for col in cols:
            self.panels_tree.heading(col, text=titres[col])
            self.panels_tree.column(col, width=largeurs[col], minwidth=90, anchor=tk.W if col in ("id","nom","material","meuble") else tk.CENTER, stretch=True)
        barre_liste = ttk.Scrollbar(cadre_liste, orient="vertical", command=self.panels_tree.yview)
        barre_h = ttk.Scrollbar(cadre_liste, orient="horizontal", command=self.panels_tree.xview)
        self.panels_tree.configure(yscrollcommand=barre_liste.set, xscrollcommand=barre_h.set)
        self.panels_tree.grid(row=0, column=0, sticky="nsew")
        barre_liste.grid(row=0, column=1, sticky="ns")
        barre_h.grid(row=1, column=0, sticky="ew")
        cadre_liste.rowconfigure(0, weight=1)
        cadre_liste.columnconfigure(0, weight=1)
        self.panels_tree.bind("<Double-1>", self._edit_panel_cell)
        self._refresh_panel_suggestions()

        # Côté droit - Visualisation et résultats
        droite = ttk.Frame(accueil)
        droite.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        viz = _carte(droite, text="Visualisation")
        viz.pack(fill=tk.BOTH, expand=True)
        nav = ttk.Frame(viz)
        nav.pack(fill=tk.X, padx=14, pady=(8, 4))
        nav.grid_columnconfigure(1, weight=1)
        self.prev_sheet_button = _pilule(nav, "◀ Précédente", lambda: self._goto_sheet(-1))
        self.prev_sheet_button.grid(row=0, column=0, sticky=tk.W, padx=(0, 6))
        self.sheet_label = ttk.Label(
            nav, text="Aucun nesting calculé", style="Card.TLabel",
            font=(_POLICE_APP, 11, "bold"), justify=tk.CENTER, anchor=tk.CENTER,
            wraplength=420)
        self.sheet_label.grid(row=0, column=1, sticky=tk.EW, padx=4)
        self.next_sheet_button = _pilule(nav, "Suivante ▶", lambda: self._goto_sheet(1))
        self.next_sheet_button.grid(row=0, column=2, sticky=tk.E, padx=(6, 0))
        nav.bind("<Configure>", self._resize_sheet_header)

        cadre_canvas = ttk.Frame(viz)
        cadre_canvas.pack(fill=tk.BOTH, expand=True, padx=14, pady=(0, 10))
        # Barre de zoom de la visualisation
        self._view_zoom = 1.0
        self._view_fit_scale = 1.0
        zoom_bar = ttk.Frame(cadre_canvas)
        zoom_bar.pack(side=tk.TOP, fill=tk.X, pady=(0, 5))
        ttk.Button(zoom_bar, text="−", width=3,
                   command=lambda: self._change_view_zoom(0.8)).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(zoom_bar, text="＋", width=3,
                   command=lambda: self._change_view_zoom(1.25)).pack(side=tk.LEFT, padx=4)
        ttk.Button(zoom_bar, text="Ajuster", width=8,
                   command=self._reset_view_zoom).pack(side=tk.LEFT, padx=4)
        self.zoom_label = ttk.Label(zoom_bar, text="100 %", style="Card.Secondary.TLabel")
        self.zoom_label.pack(side=tk.LEFT, padx=8)
        ttk.Label(zoom_bar, text="Astuce : molette pour zoomer · glisser les barres pour déplacer",
                  style="Card.Secondary.TLabel").pack(side=tk.RIGHT, padx=4)
        self.canvas = tk.Canvas(cadre_canvas, bg="#FBFCFE", relief="flat",
                                highlightthickness=1, highlightbackground=_APPLE_BORDURE)
        v_scrollbar = ttk.Scrollbar(cadre_canvas, orient=tk.VERTICAL, command=self.canvas.yview)
        h_scrollbar = ttk.Scrollbar(cadre_canvas, orient=tk.HORIZONTAL, command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=v_scrollbar.set, xscrollcommand=h_scrollbar.set)
        v_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        h_scrollbar.pack(side=tk.BOTTOM, fill=tk.X)
        self.canvas.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.canvas.bind("<Configure>", lambda e: self._draw_current_sheet())
        self.canvas.bind("<MouseWheel>", self._on_canvas_wheel)
        self.canvas.bind("<Button-4>", lambda e: self._change_view_zoom(1.15))
        self.canvas.bind("<Button-5>", lambda e: self._change_view_zoom(1/1.15))

        res = _carte(droite, text="Resultats du nesting")
        res.pack(fill=tk.BOTH, expand=True, pady=(12, 0))
        cadre_res = ttk.Frame(res)
        cadre_res.pack(fill=tk.BOTH, expand=True, padx=14, pady=(8, 12))
        barre_res = ttk.Scrollbar(cadre_res, orient="vertical")
        self.results_text = tk.Text(
            cadre_res, height=6, wrap=tk.WORD, bg=_APPLE_CARTE, fg=_APPLE_TEXTE,
            relief="flat", highlightthickness=1, highlightbackground=_APPLE_BORDURE,
            font=(_POLICE_APP, 10),
            yscrollcommand=barre_res.set, borderwidth=0, padx=10, pady=10)
        self.results_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        barre_res.config(command=self.results_text.yview)
        barre_res.pack(side=tk.RIGHT, fill=tk.Y)

        # Barre inférieure
        barre = ttk.Frame(self.root, padding=(10, 3, 10, 3), height=90)
        barre.grid(row=2, column=0, sticky="ew")
        barre.grid_propagate(False)
        barre.grid_columnconfigure(0, weight=1)
        separateur = ttk.Separator(barre, orient="horizontal")
        separateur.pack(side=tk.TOP, fill=tk.X, pady=(0, 2))

        actions = ttk.Frame(barre)
        actions.pack(fill=tk.X)

        actions.columnconfigure(0, weight=1)
        actions.columnconfigure(1, weight=0)
        actions.columnconfigure(2, weight=0)

        # Frame d'export
        exports_frame = ttk.Frame(actions)
        exports_frame.grid(row=0, column=0, columnspan=3, sticky=tk.W, pady=(0, 1))
        _pilule(exports_frame, "Exporter DXF", self._export_dxf).pack(side=tk.LEFT, padx=(0, 4))
        _pilule(exports_frame, "Générer G-code", self._export_gcode).pack(side=tk.LEFT, padx=(0, 4))
        _pilule(exports_frame, "Exporter EPS", self._export_eps).pack(side=tk.LEFT, padx=(0, 4))
        _pilule(exports_frame, "Exporter PDF", self._export_pdf).pack(side=tk.LEFT)

        # Frame nombre d'exemplaires
        bloc_exemplaires = ttk.Frame(actions)
        bloc_exemplaires.grid(row=1, column=0, sticky=tk.W, pady=1)
        ttk.Label(bloc_exemplaires, text="Exemplaires :",
                  style="Secondary.TLabel").pack(side=tk.LEFT, padx=(0, 5))
        self.exemplaires_var = tk.StringVar(value="1")
        ent_ex = ttk.Entry(bloc_exemplaires, textvariable=self.exemplaires_var, width=7)
        ent_ex.pack(side=tk.LEFT, padx=(0, 6))
        ent_ex.bind("<KeyRelease>", lambda e: self._update_exemplaires_info())
        self.exemplaires_info = ttk.Label(bloc_exemplaires, text="", style="Secondary.TLabel")
        self.exemplaires_info.pack(side=tk.LEFT, padx=(0, 6))

        _pilule(actions, "Calculer le nesting", self._calculate_nesting,
                accent=True).grid(row=1, column=2, sticky=tk.E, padx=(6, 0), pady=1)

    def _save_cnc_config(self, silent=False):
        try:
            largeur = float(self.cnc_width_var.get().strip().replace(",", "."))
            longueur = float(self.cnc_length_var.get().strip().replace(",", "."))
            _sauver_config_cnc(largeur, longueur)
            return True
        except (ValueError, OSError) as erreur:
            if not silent:
                messagebox.showerror("Dimensions CNC invalides", str(erreur))
            return False

    def _launch(self, engine):
        """Lance le moteur de calcul choisi."""
        self._set_engine(engine)
        self._calculate_nesting()

    def _set_engine(self, engine):
        """Sélectionne le moteur et affiche ses réglages."""
        if engine not in ("cnc", "cut"):
            raise ValueError("Moteur inconnu : " + str(engine))
        self.engine = engine
        if hasattr(self, "cnc_panel"):
            if engine == "cnc":
                self.scie_panel.pack_forget()
                self.cnc_panel.pack(fill=tk.X)
            else:
                self.cnc_panel.pack_forget()
                self.scie_panel.pack(fill=tk.X)
        if hasattr(self, "kerf_var"):
            self._refresh_engine_settings()
        # Le panneau moteur est initialisé avant la barre d'état dans __init__.
        # Ne mettre à jour le statut qu'une fois celle-ci créée.
        if hasattr(self, "status_bar"):
            self._update_status("Mode sélectionné : " + ("SCIE" if engine == "cut" else "CNC"))

    def _refresh_engine_settings(self):
        """Charge les réglages du premier groupe matériau dans les champs visibles."""
        groups = self._current_groups() if self.panels else []
        if groups:
            settings = self.material_sheet_settings.get(groups[0], {})
        else:
            settings = {}
        self.kerf_var.set(str(settings.get("kerf", 3.0)))
        self.spacing_var.set(str(settings.get("spacing", 8.0)))
        self.margin_var.set(str(settings.get("margin", 15.0)))

    def _apply_engine_settings(self):
        """Valide et applique les réglages visibles à tous les groupes chargés."""
        try:
            kerf = float(self.kerf_var.get().strip().replace(",", "."))
            spacing = float(self.spacing_var.get().strip().replace(",", "."))
            margin = float(self.margin_var.get().strip().replace(",", "."))
        except ValueError:
            raise ValueError("Kerf, espacement et bordure doivent être des nombres valides.") from None
        if kerf < 0 or spacing < 0 or margin < 0:
            raise ValueError("Kerf, espacement et bordure doivent être positifs ou nuls.")
        for group in self._current_groups():
            settings = self.material_sheet_settings.setdefault(
                group, self._default_sheet_values(group))
            settings.update({"kerf": kerf, "spacing": spacing, "margin": margin})

    def _set_opticut_mode(self, mode):
        """Maintient le mode Cut optimisé fixe, sans choix manuel."""
        self.opticut_mode = "cnc_optimized"


    def _create_status_bar(self):
        self.status_bar = ttk.Label(self.root, text="Prêt", style="Secondary.TLabel",
                                    relief="flat", anchor=tk.W, padding=(16, 4))
        self.status_bar.grid(row=3, column=0, sticky="ew")

    def _update_status(self, message):
        self.status_bar.config(text=message)
        try:
            self.root.update_idletasks()
        except tk.TclError:
            pass

    def _lire_fill_direction(self):
        """Retourne la direction choisie pour le moteur actif."""
        variable = (
            self.cut_fill_direction_var if self.engine == "cut"
            else self.nest_fill_direction_var
        )
        valeur = variable.get()
        return "vertical" if str(valeur).strip().lower().startswith("v") else "horizontal"

    def _lire_exemplaires(self):
        """Lit le nombre d'exemplaires à nester."""
        try:
            n = int(str(self.exemplaires_var.get()).strip().replace(",", "."))
        except (ValueError, AttributeError):
            raise ValueError(
                "Indiquez un « Nombre d'exemplaires a nester » entier, "
                "par exemple 1, 2 ou 5.")
        if n <= 0:
            raise ValueError("Le nombre d'exemplaires doit être au moins 1.")
        return n

    def _update_exemplaires_info(self):
        """Met à jour l'information sur le nombre d'exemplaires."""
        try:
            n = self._lire_exemplaires()
            base = sum(pp.quantity for pp in self.panels)
            info_text = f"({base} pieces × {n} = {base * n} au total)" if base else ""
        except (ValueError, AttributeError):
            info_text = ""
        self.exemplaires_info.config(text=info_text)

    # ---------- Gestion des matériaux ----------

    def _load_material(self):
        """Charge un fichier de paramètres de matériau."""
        try:
            filepath = filedialog.askopenfilename(
                title="Charger fichier material (CSV)",
                filetypes=[("Fichiers CSV", "*.csv"), ("Tous fichiers", "*.*")]
            )
            if not filepath:
                return
            from csv_models import parse_material_csv
            self.material_settings = parse_material_csv(filepath)
            self._update_status("Material charge : " + self.material_settings.name)
        except Exception as e:
            messagebox.showerror("Erreur", "Impossible de charger le material : " + str(e))
            traceback.print_exc()

    def _load_panels(self):
        """Charge un ou plusieurs fichiers CSV de panneaux."""
        try:
            filepaths = filedialog.askopenfilenames(
                title="Charger un ou plusieurs fichiers CSV de panneaux",
                filetypes=[("Fichiers CSV", "*.csv"), ("Tous fichiers", "*.*")]
            )
            if not filepaths:
                return

            from csv_models import parse_panels_csv, group_identical_panels
            nouveaux_types = []
            erreurs = []
            nb_ajoutes = 0
            for filepath in filepaths:
                try:
                    importes = parse_panels_csv(filepath)
                except Exception as e:
                    erreurs.append(os.path.basename(filepath) + " : " + str(e))
                    continue
                for pp in importes:
                    cle = (pp.material or "?", float(pp.thickness_mm or 0))
                    if cle not in nouveaux_types:
                        nouveaux_types.append(cle)
                self.panels.extend(importes)
                nom_fichier = os.path.basename(filepath)
                if nom_fichier not in self.loaded_files:
                    self.loaded_files.append(nom_fichier)
                nb_ajoutes += len(importes)

            if erreurs:
                messagebox.showwarning(
                    "Certains fichiers n'ont pas pu être chargees",
                    "\n".join(erreurs[:10]))

            if not nb_ajoutes:
                if not erreurs:
                    messagebox.showinfo("Info", "Aucun panneau charge depuis les fichiers selectionnes.")
                return

            self._update_panels_list()
            self._update_files_label()
            self._update_exemplaires_info()
            self._invalidate_nesting()
            self._gcode_dxf_paths = []
            total = sum(pp.quantity for pp in self.panels)
            grain = sum(pp.quantity for pp in self.panels if pp.grain_locked)
            groupes = self._current_groups()
            gtxt = ", ".join(m + " " + str(t) + "mm" for m, t in groupes)
            self._update_status(
                "+" + str(nb_ajoutes) + " ligne(s) importee(s) — total : " + str(len(self.panels)) + " ligne(s), "
                + str(total) + " piece(s) (" + str(grain) + " avec sens des fibres) — groupes : " + gtxt)
            a_configurer = [g for g in groupes if g in nouveaux_types]
            if a_configurer:
                self._show_material_sheet_config(a_configurer)
            elif groupes_configures_absents := [g for g in groupes
                                                if g not in self.material_sheet_settings]:
                self._show_material_sheet_config(groupes_configures_absents)
            self._refresh_engine_settings()
        except Exception as e:
            messagebox.showerror("Erreur", "Erreur lors du chargement : " + str(e))
            traceback.print_exc()

    def _load_panels_from_dxf(self):
        """Importe chaque contour fermé DXF comme une pièce à nester."""
        filepaths = filedialog.askopenfilenames(
            parent=self.root,
            title="Importer les contours DXF comme pièces à nester",
            filetypes=[("Fichiers DXF", "*.dxf"), ("Tous les fichiers", "*.*")],
        )
        if not filepaths:
            return

        from csv_models import Panel
        from dxf_viewer import read_entities
        from gcode_export import _dxf_entity_points

        material = self.panel_material.get().strip()
        if not material:
            material = getattr(self.material_settings, "name", "") or "DXF"
        thickness = float(getattr(self.material_settings, "thickness_mm", 0.0) or 0.0)
        grain_locked = self.panel_grain.get().strip().lower() == "oui"
        imported = []
        errors = []
        sequence = len(self.panels) + 1
        for filepath in filepaths:
            try:
                entities = read_entities(filepath)
                contours = []
                for entity in entities:
                    if len(entity) < 3 or entity[1] != "DÉTOURAGE":
                        continue
                    points, closed = _dxf_entity_points(entity)
                    if not closed or len(points) < 3:
                        continue
                    points = [(float(x), float(y)) for x, y in points]
                    if not all(math.isfinite(x) and math.isfinite(y) for x, y in points):
                        continue
                    if math.dist(points[0], points[-1]) > 1e-8:
                        points.append(points[0])
                    if len(points) < 4:
                        continue
                    min_x = min(x for x, _ in points)
                    max_x = max(x for x, _ in points)
                    min_y = min(y for _, y in points)
                    max_y = max(y for _, y in points)
                    width, height = max_x - min_x, max_y - min_y
                    signed_area = sum(
                        points[i][0] * points[i + 1][1] - points[i + 1][0] * points[i][1]
                        for i in range(len(points) - 1)
                    ) / 2.0
                    if width <= 1e-6 or height <= 1e-6 or abs(signed_area) <= 1e-4:
                        continue
                    contour = [(x - min_x, y - min_y) for x, y in points]
                    contours.append((abs(signed_area), width, height, contour))
                # Importer tous les contours fermés valides, sans limite de quantité.
                stem = os.path.splitext(os.path.basename(filepath))[0]
                for contour_index, (_area, width, height, contour) in enumerate(contours, 1):
                    imported.append(Panel(
                        id=f"DXF{sequence:03d}",
                        name=f"{stem} - contour {contour_index}",
                        width_mm=width, height_mm=height, quantity=1,
                        material=material, thickness_mm=thickness,
                        grain_locked=grain_locked, dxf_contour=contour,
                    ))
                    sequence += 1
                if not contours:
                    errors.append(os.path.basename(filepath) + " : aucun contour principal exploitable.")
            except Exception as error:
                errors.append(os.path.basename(filepath) + " : " + str(error))

        if not imported:
            messagebox.showerror(
                "Import DXF",
                "Aucune pièce n’a été importée. Le DXF doit contenir des contours fermés sur un calque de détourage ou un calque générique.",
                parent=self.root,
            )
            if errors:
                self._update_status("Import DXF échoué : " + " · ".join(errors[:3]))
            return

        if self.engine != "cnc":
            self._set_engine("cnc")
        self.panels.extend(imported)
        for filepath in filepaths:
            name = os.path.basename(filepath)
            if name not in self.loaded_files:
                self.loaded_files.append(name)
        # Après un import DXF pour le nesting, l’export G-code doit utiliser
        # les pièces placées sur la feuille, pas les coordonnées du fichier source.
        self._gcode_dxf_paths = []
        self._dxf_preview_paths = []
        self.dxf_preview_picker.configure(values=())
        self.dxf_preview_name.set("Aperçu du nesting après calcul")
        self._reset_dxf_preview_view()
        self._detected_gcode_operations = {"profile"}
        self._set_gcode_operation_tabs({"profile"})
        self._update_panels_list()
        self._update_files_label()
        self._update_exemplaires_info()
        self._invalidate_nesting()
        self._refresh_engine_settings()
        self._update_status(
            f"{len(imported)} contour(s) DXF ajouté(s) comme pièces — calculez le nesting avant le G-code."
        )
        messagebox.showinfo(
            "Import DXF terminé",
            f"{len(imported)} contour(s) fermé(s) importé(s) comme pièces.\n"
            "Les formes seront conservées pour le détourage G-code après le calcul du nesting.",
            parent=self.root,
        )
        if errors:
            messagebox.showwarning("DXF ignorés", "\n".join(errors[:10]), parent=self.root)

    def _save_panels(self):
        """Enregistre toutes les pièces affichées dans un CSV réimportable."""
        if not self.panels:
            messagebox.showinfo(
                "Enregistrer les pièces",
                "Ajoutez ou importez des pièces avant de les enregistrer.",
                parent=self.root,
            )
            return
        filepath = filedialog.asksaveasfilename(
            parent=self.root,
            title="Enregistrer la liste des pièces",
            defaultextension=".csv",
            initialfile="pieces_volca.csv",
            filetypes=[("Fichier CSV", "*.csv"), ("Tous les fichiers", "*.*")],
        )
        if not filepath:
            return
        try:
            with open(filepath, "w", encoding="utf-8-sig", newline="") as output:
                writer = csv.writer(output, delimiter=";", lineterminator="\n")
                writer.writerow((
                    "id", "name", "width_mm", "height_mm", "quantity", "material",
                    "priority", "thickness_mm", "grain_locked", "operation_code", "furniture",
                    "cable_pass_enabled", "cable_pass_shape", "cable_pass_diameter_mm",
                    "cable_pass_width_mm", "cable_pass_height_mm", "cable_pass_left",
                    "cable_pass_right", "cable_pass_front_mm", "cable_pass_side_mm",
                    "cable_pass_center_front", "cable_pass_center_left",
                    "dxf_contour_json",
                ))
                for panel in self.panels:
                    writer.writerow((
                        getattr(panel, "id", ""), getattr(panel, "name", ""),
                        getattr(panel, "width_mm", 0), getattr(panel, "height_mm", 0),
                        getattr(panel, "quantity", 1), getattr(panel, "material", "") or "",
                        getattr(panel, "priority", 0), getattr(panel, "thickness_mm", 0),
                        "1" if getattr(panel, "grain_locked", False) else "0",
                        getattr(panel, "operation_code", "") or "",
                        getattr(panel, "furniture", "") or "",
                        "1" if getattr(panel, "cable_pass_enabled", False) else "0",
                        getattr(panel, "cable_pass_shape", "Rond") or "Rond",
                        getattr(panel, "cable_pass_diameter_mm", 0),
                        getattr(panel, "cable_pass_width_mm", 0),
                        getattr(panel, "cable_pass_height_mm", 0),
                        "1" if getattr(panel, "cable_pass_left", False) else "0",
                        "1" if getattr(panel, "cable_pass_right", False) else "0",
                        getattr(panel, "cable_pass_front_mm", 0),
                        getattr(panel, "cable_pass_side_mm", 0),
                        "1" if getattr(panel, "cable_pass_center_front", False) else "0",
                        "1" if getattr(panel, "cable_pass_center_left", False) else "0",
                        json.dumps(getattr(panel, "dxf_contour", None), separators=(",", ":"))
                        if getattr(panel, "dxf_contour", None) else "",
                    ))
            self._update_status(f"{len(self.panels)} pièce(s) enregistrée(s) : {filepath}")
            messagebox.showinfo(
                "Enregistrement terminé",
                f"{len(self.panels)} pièce(s) enregistrée(s) dans le fichier CSV.",
                parent=self.root,
            )
        except Exception as exc:
            messagebox.showerror(
                "Erreur de sauvegarde",
                f"Impossible d’enregistrer les pièces : {exc}",
                parent=self.root,
            )
            traceback.print_exc()

    def _update_files_label(self):
        """Met à jour l'étiquette des fichiers chargés."""
        if not hasattr(self, "files_label"):
            return
        if not self.loaded_files:
            self.files_label.config(text="Aucun fichier CSV charge")
        elif len(self.loaded_files) == 1:
            self.files_label.config(text="Fichier charge : " + self.loaded_files[0])
        else:
            liste = "• " + "\n• ".join(self.loaded_files)
            self.files_label.config(
                text=str(len(self.loaded_files)) + " fichiersches :\n" + liste)

    def _clear_all_panels(self):
        """Efface tous les panels et les resultats."""
        if not self.panels and not self.loaded_files:
            messagebox.showinfo("Info", "Rien a effacer : aucun panneau charge.")
            return
        if not messagebox.askyesno("Tout effacer",
                                   "Supprimer tous les panels charge, "
                                   "la liste des fichiers et les resultats ?"):
            return
        self.panels = []
        self.loaded_files = []
        self._gcode_dxf_paths = []
        self.sheets = []
        self.current_sheet = 0
        self._update_panels_list()
        self._update_files_label()
        self._update_exemplaires_info()
        self.results_text.delete(1.0, tk.END)
        self._draw_current_sheet()
        self._update_status("Tout a ete efface. Pret pour un nouvel import.")

    @staticmethod
    def _operation_flags(code):
        """Interprète strictement la colonne K : LED, R ou LED+R."""
        value = str(code or "").strip().upper().replace(" ", "")
        if value == "LED":
            return True, False
        if value == "R":
            return False, True
        if value in ("LED+R", "R+LED"):
            return True, True
        return False, False

    def _update_led_rainure_status(self):
        if not hasattr(self, "led_rainure_status"):
            return
        led = rainure = 0
        if self.consider_led_rainure_var.get():
            for panel in self.panels:
                has_led, has_r = self._operation_flags(getattr(panel, "operation_code", ""))
                if has_led:
                    led += panel.quantity
                if has_r:
                    rainure += panel.quantity
        self.led_rainure_status.config(text=f"LED : {led}  ·  RAINURE : {rainure}")

    def _refresh_panel_suggestions(self):
        """Propose les valeurs déjà utilisées pour limiter les fautes de frappe.

        Les listes restent éditables : une nouvelle valeur peut toujours être saisie.
        """
        if not hasattr(self, "panel_id"):
            return
        sources = {
            self.panel_id: [getattr(p, "id", "") for p in self.panels],
            self.panel_name: [getattr(p, "name", "") for p in self.panels],
            self.panel_material: [getattr(p, "material", "") or "" for p in self.panels],
        }
        for widget, values in sources.items():
            current = widget.get()
            unique = sorted({str(v).strip() for v in values if str(v).strip()}, key=str.casefold)
            widget.configure(values=unique)
            if current:
                widget.set(current)

    def _update_panels_list(self):
        """Met à jour la liste des panels dans l'arbre."""
        self._update_led_rainure_status()
        if hasattr(self, "exemplaires_info"):
            self._update_exemplaires_info()
        for i in self.panels_tree.get_children():
            self.panels_tree.delete(i)
        self.panels_tree.tag_configure("ligne_claire", background=_APPLE_LIGNE_CLAIRE)
        self.panels_tree.tag_configure("ligne_blanc", background=_APPLE_LIGNE_FONCEE)
        for index, panel in enumerate(self.panels):
            tag = "ligne_claire" if index % 2 == 0 else "ligne_blanc"
            operation_labels = []
            has_led, has_rainure = self._operation_flags(getattr(panel, "operation_code", ""))
            if has_led:
                operation_labels.append("LED")
            if has_rainure:
                operation_labels.append("Rainure")
            if getattr(panel, "cable_pass_enabled", False):
                shape = str(getattr(panel, "cable_pass_shape", "Rond")).lower()
                if shape == "rond":
                    shape_text = f"Ø{getattr(panel, 'cable_pass_diameter_mm', 0):g}"
                else:
                    shape_text = (f"{getattr(panel, 'cable_pass_width_mm', 0):g}×"
                                  f"{getattr(panel, 'cable_pass_height_mm', 0):g}")
                sides = ("G" if getattr(panel, "cable_pass_left", False) else "") + (
                    "/D" if getattr(panel, "cable_pass_right", False) else "")
                centered = (" avant" if getattr(panel, "cable_pass_center_front", False) else "") + (
                    " gauche" if getattr(panel, "cable_pass_center_left", False) else "")
                operation_labels.append(f"Passe-câble {shape_text} {sides}{centered}".strip())
            if getattr(panel, "dxf_contour", None):
                operation_labels.append("Contour DXF")
            self.panels_tree.insert("", "end", values=(
                panel.id, panel.name, str(panel.width_mm), str(panel.height_mm),
                panel.quantity,
                "Oui" if getattr(panel, "grain_locked", False) else "Non",
                getattr(panel, "material", "") or "",
                str(getattr(panel, "thickness_mm", 0) or 0),
                getattr(panel, "furniture", "") or "",
                " · ".join(operation_labels),
            ), tags=(tag,))
        self._refresh_panel_suggestions()

    def _edit_panel_cell(self, event):
        """Ouvre un éditeur dans la cellule sélectionnée, comme dans un tableur."""
        row_id = self.panels_tree.identify_row(event.y)
        column_id = self.panels_tree.identify_column(event.x)
        if not row_id or not column_id:
            return
        try:
            column_index = int(column_id[1:]) - 1
            column = self.panels_tree["columns"][column_index]
            if column == "operations":
                return
            row_index = self.panels_tree.index(row_id)
            panel = self.panels[row_index]
            x, y, width, height = self.panels_tree.bbox(row_id, column_id)
        except (ValueError, IndexError, tk.TclError):
            return
        if not width or not height:
            return

        values = self.panels_tree.item(row_id, "values")
        if column == "fil":
            editor = ttk.Combobox(self.panels_tree, values=("Non", "Oui"), state="readonly")
            editor.set(values[column_index])
        else:
            editor = ttk.Entry(self.panels_tree)
            editor.insert(0, values[column_index])
            editor.select_range(0, tk.END)
        editor.place(x=x, y=y, width=width, height=height)
        editor.focus_set()
        finished = False

        fields = {
            "id": ("id", "text"),
            "nom": ("name", "text"),
            "larg": ("width_mm", "positive"),
            "haut": ("height_mm", "positive"),
            "qte": ("quantity", "quantity"),
            "material": ("material", "text"),
            "epaisseur": ("thickness_mm", "nonnegative"),
            "meuble": ("furniture", "text"),
            "fil": ("grain_locked", "grain"),
        }

        def terminer(save):
            nonlocal finished
            if finished:
                return
            if not save:
                finished = True
                editor.destroy()
                return
            field, kind = fields[column]
            raw = editor.get().strip()
            try:
                if kind == "text":
                    if field in ("id", "name") and not raw:
                        raise ValueError("Cette valeur ne peut pas être vide.")
                    value = raw
                elif kind in ("positive", "nonnegative"):
                    value = float(raw.replace(",", "."))
                    if not math.isfinite(value):
                        raise ValueError("Saisissez une valeur numérique finie.")
                    if (kind == "positive" and value <= 0) or (
                            kind == "nonnegative" and value < 0):
                        raise ValueError(
                            "La valeur doit être positive." if kind == "positive"
                            else "La valeur ne peut pas être négative.")
                elif kind == "quantity":
                    value = int(raw)
                    if value < 1:
                        raise ValueError("La quantité doit être au moins 1.")
                elif kind == "grain":
                    normalized = raw.lower()
                    if normalized in ("oui", "o", "yes", "y", "1", "true"):
                        value = True
                    elif normalized in ("non", "n", "no", "0", "false"):
                        value = False
                    else:
                        raise ValueError("Choisissez Oui ou Non pour le sens du fil.")
            except ValueError as error:
                messagebox.showerror("Valeur invalide", str(error), parent=self.root)
                editor.focus_set()
                return

            if getattr(panel, "dxf_contour", None) and field in ("width_mm", "height_mm"):
                old_size = float(getattr(panel, field) or 0)
                if old_size > 0:
                    factor = value / old_size
                    if field == "width_mm":
                        panel.dxf_contour = [(x * factor, y) for x, y in panel.dxf_contour]
                    else:
                        panel.dxf_contour = [(x, y * factor) for x, y in panel.dxf_contour]
            setattr(panel, field, value)
            finished = True
            editor.destroy()
            self._update_panels_list()
            self._update_exemplaires_info()
            self._refresh_engine_settings()
            self._invalidate_nesting()

        editor.bind("<Return>", lambda e: terminer(True))
        editor.bind("<Escape>", lambda e: terminer(False))
        editor.bind("<FocusOut>", lambda e: terminer(True))
        if column == "fil":
            editor.bind("<<ComboboxSelected>>", lambda e: terminer(True))

    def _current_groups(self):
        """Retourne les groupes actuels (material, epaisseur)."""
        return sorted({(p.material or "?", float(p.thickness_mm or 0))
                       for p in self.panels}, key=lambda g: (g[0].lower(), g[1]))

    def _invalidate_nesting(self):
        """Efface les résultats devenus obsolètes après une modification des pièces."""
        self.sheets = []
        self.current_sheet = 0
        if hasattr(self, "results_text"):
            self.results_text.delete(1.0, tk.END)
        if hasattr(self, "canvas"):
            self._draw_current_sheet()

    # ---------- Configuration des feuilles par type de panel ----------

    def _default_sheet_values(self, key):
        """Retourne les valeurs par défaut pour une feuille de material."""
        try:
            _tailles, (dw, dl) = _charger_tailles()
        except Exception:
            _tailles, (dw, dl) = list(_DEFAUT_tailles), (1220.0, 2440.0)
        try:
            m = self._read_material_from_ui()
        except Exception:
            m = None
        if m:
            return {"width": dw, "length": dl,
                    "kerf": m.kerf_mm, "spacing": m.spacing_mm,
                    "margin": m.margin_mm}
        return {"width": dw, "length": dl, "kerf": 3.0,
                "spacing": 8.0, "margin": 15.0}

    def _read_material_from_ui(self):
        """Lit les paramètres de material depuis l'interface."""
        try:
            w = float(self.material_width.get().strip())
            l = float(self.material_length.get().strip())
            kerf = float(self.kerf_var.get().strip())
            spacing = float(self.spacing_var.get().strip())
            margin = float(self.margin_var.get().strip())
        except AttributeError:
            if self.material_settings is not None:
                return self.material_settings
            raise ValueError(
                "Chargez un fichier de paramètres matériau (CSV) avant de "
                "consulter ou d'utiliser les paramètres de coupe."
            )
        except ValueError:
            raise ValueError("Les paramètres de coupe doivent être des nombres valides.") from None
        if w <= 0 or l <= 0:
            raise ValueError("Les dimensions de la feuille brute doivent être positives.")
        return type('MaterialSettings', (), {
            'width_mm': w, 'length_mm': l,
            'kerf_mm': kerf, 'spacing_mm': spacing, 'margin_mm': margin
        })()

    def _reconfigure_material_sheets(self):
        """Reconfigure les dimensions des feuilles par type de panel."""
        if not self.panels:
            messagebox.showinfo("Info",
                                "Chargez d'abord un fichier CSV de panneaux :"
                                "la configuration des feuilles se fait par type de panel du fichier.")
            return
        self._show_material_sheet_config(self._current_groups())

    def _show_material_sheet_config(self, groups):
        """Affiche le dialog de configuration des tailles de feuilles."""
        try:
            tailles, taille_defaut = _charger_tailles()
        except Exception:
            tailles = list(_DEFAUT_tailles)
            taille_defaut = (1220.0, 2440.0)

        dialog = tk.Toplevel(self.root)
        dialog.title("Taille des feuilles par type de panel")
        dialog.transient(self.root)
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        small_screen = screen_width < 760
        dialog.minsize(min(560, screen_width - 40), min(400, screen_height - 60))

        couleurs = {}
        types_txt = []
        for material, thickness in groups:
            key = (material or "?", float(thickness or 0))
            nb = sum(pp.quantity for pp in self.panels
                     if (pp.material or "?", float(pp.thickness_mm or 0)) == key)
            types_txt.append((key, key[0] + " — " + str(key[1]) + " mm (" + str(nb) + " pieces)"))
            couleurs[key] = _color_for(key, couleurs)

        zone = ttk.Frame(dialog)
        zone.pack(fill=tk.BOTH, padx=12, pady=4)

        # Colonne gauche - Types de panel
        colonne_gauche = ttk.LabelFrame(dialog, text="1 · Type de panel")
        colonne_gauche.pack(
            side=tk.TOP if small_screen else tk.LEFT,
            fill=tk.BOTH, expand=True, padx=6, pady=4)

        cadre_liste = ttk.Frame(colonne_gauche)
        cadre_liste.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        barre_v = ttk.Scrollbar(cadre_liste, orient="vertical")
        liste_types = tk.Listbox(cadre_liste, height=5 if small_screen else 8,
                                 width=20 if small_screen else (28 if screen_width < 900 else 38),
                                 yscrollcommand=barre_v.set, exportselection=False,
                                 activestyle="none", selectmode=tk.BROWSE)
        liste_types.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        barre_v.config(command=liste_types.yview)
        barre_v.pack(side=tk.RIGHT, fill=tk.Y)
        for i, (key, texte) in enumerate(types_txt):
            liste_types.insert(tk.END, texte)
            bg = _APPLE_LIGNE_CLAIRE if i % 2 == 0 else _APPLE_LIGNE_FONCEE
            liste_types.itemconfig(liste_types.size() - 1,
                                   bg=bg, fg="#1a1a1a")
        liste_types.selection_set(0)

        ttk.Label(colonne_gauche, text="— ou taille personnalisee pour le type selece —").pack(anchor=tk.W, padx=6)
        # Ligne de taille personnalisée
        ligne_perso = ttk.Frame(colonne_gauche)
        ligne_perso.pack(fill=tk.X, padx=6, pady=(2, 6))
        ttk.Label(ligne_perso, text="Largeur (mm) :").pack(side=tk.LEFT)
        ent_large = ttk.Entry(ligne_perso, width=9)
        ent_large.pack(side=tk.LEFT, padx=4)
        ttk.Label(ligne_perso, text="Longueur (mm) :").pack(side=tk.LEFT)
        ent_long = ttk.Entry(ligne_perso, width=9)
        ent_long.pack(side=tk.LEFT, padx=4)
        ent_large.insert(0, "1220")
        ent_long.insert(0, "2440")

        # Colonne droite - Tailles de feuilles
        colonne_droite = ttk.LabelFrame(dialog, text="2 · Tailles de feuilles")
        colonne_droite.pack(
            side=tk.TOP if small_screen else tk.LEFT,
            fill=tk.BOTH, expand=True, padx=6, pady=4)
        cadre_tailles = ttk.Frame(colonne_droite)
        cadre_tailles.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        barre_v2 = ttk.Scrollbar(cadre_tailles, orient="vertical")
        liste_tailles = tk.Listbox(cadre_tailles, height=5 if small_screen else 8,
                                   width=18 if small_screen else (24 if screen_width < 900 else 34),
                                   yscrollcommand=barre_v2.set, exportselection=False,
                                   activestyle="none", selectmode=tk.BROWSE)
        liste_tailles.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        barre_v2.config(command=liste_tailles.yview)
        barre_v2.pack(side=tk.RIGHT, fill=tk.Y)

        barre_tailles = ttk.Frame(colonne_droite)
        barre_tailles.pack(fill=tk.X, padx=6, pady=(0, 6))

        # État des tailles par type
        etat = {}
        for key, _txt in types_txt:
            v = self.material_sheet_settings.get(key)
            if v is None:
                v = self._default_sheet_values(key)
            etat[key] = (v["width"], v["length"])

        def rafraichir_types():
            """Rafraichit l'affichage des types avec leurs tailles."""
            selection = liste_types.curselection()
            selected_index = selection[0] if selection else 0
            liste_types.delete(0, tk.END)
            for i, (key, texte) in enumerate(types_txt):
                largeur, longueur = etat[key]
                liste_types.insert(
                    tk.END, texte + "  ->  " + str(largeur) + " x " + str(longueur))
                bg = _APPLE_LIGNE_CLAIRE if i % 2 == 0 else _APPLE_LIGNE_FONCEE
                liste_types.itemconfig(i, bg=bg, fg="#1a1a1a")
            if types_txt:
                selected_index = min(selected_index, len(types_txt) - 1)
                liste_types.selection_set(selected_index)

        def rafraichir_tailles():
            """Rafraichit l'affichage des tailles sauvegardées."""
            liste_tailles.delete(0, tk.END)
            idx = liste_types.curselection()
            if not idx:
                return
            key_sel = types_txt[idx[0]][0]
            actuel = etat.get(key_sel)
            if actuel is None:
                return
            for j, (libelle, l, lo) in enumerate(tailles):
                marque = "  selec" + "e" if actuel == (float(l), float(lo)) else ""
                liste_tailles.insert(tk.END, libelle + " mm" + marque)
                bg = _APPLE_LIGNE_CLAIRE if j % 2 == 0 else _APPLE_LIGNE_FONCEE
                liste_tailles.itemconfig(j, bg=bg, fg="#1a1a1a")
            liste_tailles.selection_set(0)

        def type_selectionne():
            """Retourne la clé du type sélectionné."""
            try:
                idx = liste_types.curselection()
                return types_txt[idx[0]][0] if idx else None
            except Exception:
                return None

        # --- Fonctions de gestion ---

        def sur_clic_type(event=None):
            """Called when a type is clicked in the list."""
            try:
                key_sel = type_selectionne()
                if key_sel is not None:
                    l, lo = etat[key_sel]
                    ent_large.delete(0, tk.END)
                    ent_large.insert(0, str(l))
                    ent_long.delete(0, tk.END)
                    ent_long.insert(0, str(lo))
                    rafraichir_tailles()
            except Exception as e:
                print(f"Erreur sur_clic_type: {e}")

        def appliquer_taille_predefinie():
            """Applique une taille prédéfinie de la liste."""
            try:
                sel = liste_tailles.curselection()
                key_sel = type_selectionne()
                if not sel or key_sel is None:
                    return
                _lib, l, lo = tailles[sel[0]]
                etat[key_sel] = (float(l), float(lo))
                rafraichir_types(); rafraichir_tailles(); sur_clic_type()
            except Exception as e:
                print(f"Erreur appliquer_taille_predefinie: {e}")

        def appliquer_perso():
            """Applique une taille personnalisée saisie par l'utilisateur."""
            try:
                key_sel = type_selectionne()
                if key_sel is None:
                    return
                l_str = ent_large.get().strip().replace(",", ".")
                lo_str = ent_long.get().strip().replace(",", ".")
                l = float(l_str)
                lo = float(lo_str)
            except ValueError:
                messagebox.showerror("Valeur invalide",
                                     "Largeur et longueur doivent être des nombres (ex. 1220 et 2440).")
                return
            if l <= 0 or lo <= 0:
                messagebox.showerror("Valeur invalide",
                                     "Les dimensions doivent être supérieures à 0.")
                return
            libelle = str(l) + " x " + str(lo)
            # Ajouter la taille si elle n'existe pas déjà
            if not any(t[1] == l and t[2] == lo for t in tailles):
                nouvelles_tailles = tailles + [(libelle, l, lo)]
                try:
                    _sauver_tailles(nouvelles_tailles, taille_defaut)
                except OSError as e:
                    messagebox.showerror("Erreur de sauvegarde",
                                         "Impossible d'enregistrer cette taille : " + str(e))
                    return
                tailles.append((libelle, l, lo))
            etat[key_sel] = (l, lo)
            rafraichir_types(); rafraichir_tailles()
            # Try to trigger type selection
            try:
                sur_clic_type()
            except Exception:
                pass

        def supprimer_taille():
            """Supprime une taille de la liste."""
            nonlocal taille_defaut
            try:
                sel = liste_tailles.curselection()
                if not sel:
                    return
                _lib, l, lo = tailles[sel[0]]
                if len(tailles) <= 1:
                    messagebox.showwarning("Impossible", "Il faut garder au moins une taille.")
                    return
                if messagebox.askyesno("Supprimer", f"Supprimer la taille {l} x {lo} mm de la liste ?"):
                    nouvelles_tailles = tailles[:]
                    nouvelles_tailles.pop(sel[0])
                    nouveau_defaut = taille_defaut
                    if nouveau_defaut == (float(l), float(lo)):
                        nouveau_defaut = (nouvelles_tailles[0][1], nouvelles_tailles[0][2])
                    try:
                        _sauver_tailles(nouvelles_tailles, nouveau_defaut)
                    except OSError as e:
                        messagebox.showerror("Erreur de sauvegarde",
                                             "Impossible de supprimer cette taille : " + str(e))
                        return
                    tailles[:] = nouvelles_tailles
                    taille_defaut = nouveau_defaut
                    rafraichir_tailles()
                    self._update_status("Taille supprimee : " + str(l) + " x " + str(lo) + " mm")
            except Exception as e:
                messagebox.showerror("Erreur", "Impossible de supprimer cette taille : " + str(e))

        def enregistrer_taille():
            """Enregistre une nouvelle taille."""
            try:
                l = float(ent_large.get().strip().replace(",", "."))
                lo = float(ent_long.get().strip().replace(",", "."))
            except ValueError:
                messagebox.showerror("Valeur invalide",
                                     "Largeur et longueur doivent être des nombres (ex. 1220 et 2440).")
                return
            if l <= 0 or lo <= 0:
                messagebox.showerror("Valeur invalide",
                                     "Les dimensions doivent être supérieures à 0.")
                return
            # Vérifier si la taille existe déjà
            if any(t[1] == l and t[2] == lo for t in tailles):
                self._update_status("Taille deja enregistree : " + str(l) + " x " + str(lo) + " mm")
                return
            libelle = str(l) + " x " + str(lo)
            nouvelles_tailles = tailles + [(libelle, l, lo)]
            try:
                _sauver_tailles(nouvelles_tailles, taille_defaut)
            except OSError as e:
                messagebox.showerror("Erreur de sauvegarde",
                                     "Impossible d'enregistrer cette taille : " + str(e))
                return
            tailles.append((libelle, l, lo))
            rafraichir_tailles()
            self._update_status("Taille enregistree : " + str(l) + " x " + str(lo) + " mm")

        def valider_configuration():
            """Enregistre les tailles choisies pour chaque groupe."""
            nouvelle_configuration = dict(self.material_sheet_settings)
            for key, (largeur, longueur) in etat.items():
                settings = nouvelle_configuration.get(key)
                if settings is None:
                    settings = self._default_sheet_values(key)
                nouvelle_configuration[key] = {
                    **settings,
                    "width": float(largeur),
                    "length": float(longueur),
                }
            try:
                _sauver_tailles(tailles, taille_defaut, nouvelle_configuration)
            except OSError as e:
                messagebox.showerror("Erreur de sauvegarde",
                                     "Impossible d'enregistrer la configuration : " + str(e))
                return
            self.material_sheet_settings = nouvelle_configuration
            dialog.destroy()

        def set_default_selected():
            """Définit la taille sélectionnée comme feuille par défaut."""
            nonlocal taille_defaut
            try:
                sel = liste_tailles.curselection()
                if not sel:
                    return
                _lib, l, lo = tailles[sel[0]]
                nouveau_defaut = (float(l), float(lo))
                _sauver_tailles(tailles, nouveau_defaut)
                taille_defaut = nouveau_defaut
                # Mise à jour de tous les états de type
                for key in list(etat.keys()):
                    etat[key] = taille_defaut
                rafraichir_types(); rafraichir_tailles(); sur_clic_type()
                self._update_status("Feuille par défaut : " + str(l) + " x " + str(lo) + " mm")
            except Exception as e:
                print(f"Erreur set_default_selected: {e}")
                traceback.print_exc()

        # --- Barres d'outils ---

        barre_tailles = ttk.Frame(colonne_droite)
        barre_tailles.pack(fill=tk.X, padx=6, pady=2)
        barre_tailles.columnconfigure(0, weight=1)
        barre_tailles.columnconfigure(1, weight=1)
        _pilule(barre_tailles, "Utiliser la taille sélectionnée",
                appliquer_taille_predefinie).grid(row=0, column=0, sticky=tk.EW, padx=2, pady=2)
        _pilule(barre_tailles, "Appliquer la taille personnalisée",
                appliquer_perso).grid(row=0, column=1, sticky=tk.EW, padx=2, pady=2)
        _pilule(barre_tailles, "Enregistrer taille", enregistrer_taille).grid(
            row=1, column=0, sticky=tk.EW, padx=2, pady=2)
        _pilule(barre_tailles, "Supprimer la taille", supprimer_taille).grid(
            row=1, column=1, sticky=tk.EW, padx=2, pady=2)

        barre_boutons = ttk.Frame(colonne_droite)
        barre_boutons.pack(fill=tk.X, padx=6, pady=2)
        barre_boutons.columnconfigure(0, weight=1)
        barre_boutons.columnconfigure(1, weight=0)
        barre_boutons.columnconfigure(2, weight=0)
        _pilule(barre_boutons, "Tout mettre par défaut", set_default_selected).grid(
            row=0, column=0, sticky=tk.W, padx=2, pady=2)
        _pilule(barre_boutons, "Annuler", lambda: dialog.destroy()).grid(
            row=0, column=1, padx=2, pady=2)
        _pilule(barre_boutons, "Valider", valider_configuration, accent=True).grid(
            row=0, column=2, padx=2, pady=2)

        # Initialisation
        try:
            rafraichir_types()
            sur_clic_type()
        except Exception as e:
            print(f"Erreur initialisation: {e}")
            # Fallback simple
            try:
                liste_types.selection_set(0)
                rafraichir_tailles()
            except Exception:
                pass

        dialog.update_idletasks()
        try:
            width = min(700, screen_width - 40)
            height = min(560, screen_height - 60)
            x = max(0, min(self.root.winfo_rootx() + 40, screen_width - width))
            y = max(0, min(self.root.winfo_rooty() + 40, screen_height - height))
            dialog.geometry(f"{width}x{height}+{x}+{y}")
        except Exception:
            pass
        dialog.grab_set()
        dialog.focus_set()

    # ---------- Ajout/suppression de panels ----------

    def _refresh_manual_operation_fields(self):
        """Affiche les champs compatibles avec les options cochées."""
        if not hasattr(self, "panel_cable_pass_frame"):
            return
        if self.panel_cable_pass_enabled_var.get():
            self.panel_cable_pass_frame.grid()
        else:
            self.panel_cable_pass_frame.grid_remove()
        is_round = self.panel_cable_pass_shape.get() == "Rond"
        for widget in (self.panel_cable_pass_diameter_label, self.panel_cable_pass_diameter):
            if is_round:
                widget.grid()
            else:
                widget.grid_remove()
        for widget in (self.panel_cable_pass_width_label, self.panel_cable_pass_width,
                       self.panel_cable_pass_height_label, self.panel_cable_pass_height):
            if is_round:
                widget.grid_remove()
            else:
                widget.grid()
        self.panel_cable_pass_front.configure(
            state=tk.DISABLED if self.panel_cable_pass_center_front_var.get() else tk.NORMAL,
        )
        self.panel_cable_pass_side.configure(
            state=tk.DISABLED if self.panel_cable_pass_center_left_var.get() else tk.NORMAL,
        )

    def _add_panel(self):
        """Ajoute un nouveau panel."""
        try:
            w = float(self.panel_width.get().strip())
            h = float(self.panel_height.get().strip())
            qty = int(self.panel_qty.get().strip() or 1)
        except ValueError:
            messagebox.showerror("Erreur de validation",
                                 "Largeur, hauteur et quantite doivent être des nombres valides.")
            return
        if w <= 0 or h <= 0 or qty < 1:
            messagebox.showerror("Erreur de validation", "Largeur, hauteur et quantité doivent être positives.", parent=self.root)
            return
        cable_pass = {
            "cable_pass_enabled": False,
            "cable_pass_shape": self.panel_cable_pass_shape.get() or "Rond",
            "cable_pass_diameter_mm": 0.0,
            "cable_pass_width_mm": 0.0,
            "cable_pass_height_mm": 0.0,
            "cable_pass_left": False,
            "cable_pass_right": False,
            "cable_pass_front_mm": 0.0,
            "cable_pass_side_mm": 0.0,
            "cable_pass_center_front": False,
            "cable_pass_center_left": False,
        }
        if self.panel_cable_pass_enabled_var.get():
            try:
                shape = self.panel_cable_pass_shape.get()
                if shape == "Rond":
                    diameter = float(self.panel_cable_pass_diameter.get().strip().replace(",", "."))
                    if not math.isfinite(diameter) or diameter <= 0:
                        raise ValueError("Le diamètre du passe-câble doit être supérieur à zéro.")
                    pass_width = pass_height = diameter
                elif shape == "Rectangle":
                    diameter = 0.0
                    pass_width = float(self.panel_cable_pass_width.get().strip().replace(",", "."))
                    pass_height = float(self.panel_cable_pass_height.get().strip().replace(",", "."))
                    if (not math.isfinite(pass_width) or not math.isfinite(pass_height)
                            or pass_width <= 0 or pass_height <= 0):
                        raise ValueError("La largeur et la hauteur du passe-câble doivent être supérieures à zéro.")
                else:
                    raise ValueError("Choisissez Rond ou Rectangle pour le passe-câble.")
                center_front = bool(self.panel_cable_pass_center_front_var.get())
                center_left = bool(self.panel_cable_pass_center_left_var.get())
                front = (0.0 if center_front else
                         float(self.panel_cable_pass_front.get().strip().replace(",", ".")))
                side = (0.0 if center_left else
                        float(self.panel_cable_pass_side.get().strip().replace(",", ".")))
                if not math.isfinite(front) or not math.isfinite(side) or front < 0 or side < 0:
                    raise ValueError("Les distances depuis l'avant et le côté doivent être positives ou nulles.")
                left = bool(self.panel_cable_pass_left_var.get())
                right = bool(self.panel_cable_pass_right_var.get())
                if not left and not right:
                    raise ValueError("Cochez au moins une position : gauche ou droite.")
                half_w, half_h = pass_width / 2.0, pass_height / 2.0
                effective_front = w / 2.0 if center_front else front
                effective_side = h / 2.0 if center_left else side
                if effective_front < half_w or effective_front + half_w > w:
                    raise ValueError("Le centre du passe-câble doit laisser sa moitié de largeur après le bord avant gauche.")
                side_positions = []
                if left:
                    side_positions.append(effective_side)
                if right:
                    side_positions.append(h - effective_side)
                side_positions = sorted(set(round(value, 8) for value in side_positions))
                if any(position < half_h or position + half_h > h for position in side_positions):
                    raise ValueError("Le centre du passe-câble doit laisser sa moitié de hauteur dans la pièce.")
                if any(b - a < pass_height for a, b in zip(side_positions, side_positions[1:])):
                    raise ValueError("Les passe-câbles gauche et droite se chevaucheraient.")
                cable_pass = {
                    "cable_pass_enabled": True,
                    "cable_pass_shape": shape,
                    "cable_pass_diameter_mm": diameter,
                    "cable_pass_width_mm": pass_width if shape == "Rectangle" else 0.0,
                    "cable_pass_height_mm": pass_height if shape == "Rectangle" else 0.0,
                    "cable_pass_left": left,
                    "cable_pass_right": right,
                    "cable_pass_front_mm": front,
                    "cable_pass_side_mm": side,
                    "cable_pass_center_front": center_front,
                    "cable_pass_center_left": center_left,
                }
            except ValueError as exc:
                messagebox.showerror("Réglage passe-câble invalide", str(exc), parent=self.root)
                return
        # Import Panel class
        from csv_models import Panel
        operation_code = ("LED" if self.panel_led_var.get() else "")
        if self.panel_rainure_var.get():
            operation_code = "LED+R" if operation_code else "R"
        panel = Panel(
            id=self.panel_id.get().strip() or "P" + str(len(self.panels) + 1),
            name=self.panel_name.get().strip() or "Panneau " + str(len(self.panels) + 1),
            width_mm=w, height_mm=h, quantity=qty,
            grain_locked=(self.panel_grain.get().strip().lower() == "oui"),
            material=self.panel_material.get().strip() or None,
            operation_code=operation_code,
            **cable_pass,
        )
        self.panels.append(panel)
        self._gcode_dxf_paths = []
        self._update_panels_list()
        self._refresh_panel_suggestions()
        self._invalidate_nesting()
        self._clear_panel_fields()
        self._update_status(f"Panneau ajoute : {panel.id} ({w} x {h} mm, quantite {qty})")

    def _remove_selected_panel(self):
        """Supprime le panel sélectionné."""
        sel = self.panels_tree.selection()
        if not sel:
            messagebox.showinfo("Info", "Sélectionnez d'abord une ligne dans la liste des panels.")
            return
        try:
            removed_idx = self.panels_tree.index(sel[0])
            removed = self.panels.pop(removed_idx)
            self._update_panels_list()
            self._invalidate_nesting()
            self._update_status(f"Panneau suppr: {removed.id}")
        except Exception as e:
            messagebox.showerror("Erreur", "Erreur lors de la suppression : " + str(e))
            traceback.print_exc()

    def _clear_panel_fields(self):
        """Efface les champs d'entrée de panel."""
        for w in (self.panel_id, self.panel_name, self.panel_width, self.panel_height, self.panel_qty, self.panel_material):
            try:
                w.delete(0, tk.END)
            except tk.TclError:
                pass
        if hasattr(self, "panel_grain"):
            self.panel_grain.set("Non")
        if hasattr(self, "panel_led_var"):
            self.panel_led_var.set(False)
            self.panel_rainure_var.set(False)
            self.panel_cable_pass_enabled_var.set(False)
            self.panel_cable_pass_shape.set("Rond")
            self.panel_cable_pass_left_var.set(True)
            self.panel_cable_pass_right_var.set(False)
            self.panel_cable_pass_center_front_var.set(False)
            self.panel_cable_pass_center_left_var.set(False)
            for entry in (self.panel_cable_pass_diameter, self.panel_cable_pass_width,
                          self.panel_cable_pass_height, self.panel_cable_pass_front,
                          self.panel_cable_pass_side):
                entry.delete(0, tk.END)
            self._refresh_manual_operation_fields()

    # ---------- Calcul du nesting ----------

    def _calculate_nesting(self):
        """Calcule l'agencement des panels sur les feuilles."""
        if any(getattr(panel, "dxf_contour", None) for panel in self.panels) and self.engine != "cnc":
            self._set_engine("cnc")
        if not self.panels:
            messagebox.showwarning("Aucun panneau",
                                   "Ajoutez au moins un panneau (section Panneaux > Ajouter panneau) "
                                   "ou chargez un fichier CSV de panneaux.")
            return

        # S'assurer que toutes les groupes ont des settings de feuille
        manquant = [g for g in self._current_groups()
                    if g not in self.material_sheet_settings]
        for g in manquant:
            try:
                self.material_sheet_settings[g] = self._default_sheet_values(g)
            except Exception:
                self.material_sheet_settings[g] = {"width": 1220.0, "length": 2440.0, "kerf": 3.0,
                                                   "spacing": 8.0, "margin": 15.0}

        try:
            self._apply_engine_settings()
            _sauver_tailles(
                *_charger_tailles(),
                configuration_feuilles=self.material_sheet_settings)
        except (ValueError, OSError) as e:
            messagebox.showerror("Réglages invalides", str(e))
            return

        cnc_width, cnc_length = 2000.0, 3000.0
        try:
            cnc_width = float(self.cnc_width_var.get().strip().replace(",", "."))
            cnc_length = float(self.cnc_length_var.get().strip().replace(",", "."))
            if cnc_width <= 0 or cnc_length <= 0:
                raise ValueError("Les dimensions CNC doivent être supérieures à zéro.")
            _sauver_config_cnc(cnc_width, cnc_length)
        except (ValueError, OSError) as e:
            if self.engine != "cut":
                messagebox.showerror("Dimensions CNC invalides", str(e))
                return

        # Récupération des avertissements de pièces trop grandes
        avertissements = []
        for g in self._current_groups():
            v = self.material_sheet_settings.get(g, {})
            v.setdefault("width", 1220.0)
            v.setdefault("length", 2440.0)
            v.setdefault("kerf", 3.0)
            v.setdefault("spacing", 8.0)
            v.setdefault("margin", 15.0)
            from csv_models import MaterialSettings
            bidon = MaterialSettings(name=g[0], thickness_mm=g[1],
                                     width_mm=v["width"], length_mm=v["length"],
                                     kerf_mm=v["kerf"], spacing_mm=v["spacing"],
                                     margin_mm=v["margin"])
            sauvegarde = self.panels
            self.panels = [pp for pp in sauvegarde
                           if (pp.material or "?", float(pp.thickness_mm or 0)) == g]
            try:
                trop = self._warn_oversized(bidon)
                self.panels = sauvegarde
            except Exception:
                self.panels = sauvegarde
                trop = []
            if trop:
                avertissements.extend(trop)

        try:
            exemplaires = self._lire_exemplaires()
        except ValueError as e:
            messagebox.showerror("Valeur invalide", str(e))
            return
        panels_a_nester = _panels_avec_exemplaires(self.panels, exemplaires)
        # S'assurer que tous les panels ont bien des attributs
        for pp in panels_a_nester:
            if not hasattr(pp, 'quantity'):
                pp.quantity = 1
        fill_dir = self._lire_fill_direction()

        # Nettoyage des panels existants pour le calcul
        sauvegarde = self.panels
        grouped = self._group_identical_panels(panels_a_nester)

        forcees = []
        non_placees = []
        if self.engine in ("cut", "cnc"):
            # Les deux moteurs (SCIE et CNC) utilisent le même lancement asynchrone.
            try:
                m = self._read_material_from_ui()
                ui_cfg = {
                    "width": m.width_mm, "length": m.length_mm,
                    "kerf": m.kerf_mm, "spacing": m.spacing_mm,
                    "margin": m.margin_mm,
                }
            except Exception:
                ui_cfg = None

            if not self.material_sheet_settings:
                self.material_sheet_settings = {}
                for g in self._current_groups():
                    if ui_cfg:
                        self.material_sheet_settings[g] = dict(ui_cfg)
                    else:
                        self.material_sheet_settings[g] = {
                            "width": 1830.0, "length": 3660.0, "kerf": 3.0,
                            "spacing": 8.0, "margin": 15.0,
                        }
                self._update_status(
                    "Mode Cut : feuille " + str(self.material_sheet_settings[list(self.material_sheet_settings.keys())[0]]["width"]) + "x"
                    + str(self.material_sheet_settings[list(self.material_sheet_settings.keys())[0]]["length"]) + " mm "
                    + "(kerf " + (ui_cfg["kerf"] if ui_cfg else 3.0) + ", "
                    + "marge " + (ui_cfg["margin"] if ui_cfg else 15.0) + ")"
                )

            # Le calcul lourd tourne en arrière-plan pour laisser Tkinter animer
            # le message demandé sans figer l'interface.
            if getattr(self, "_nesting_busy", False):
                return
            self._nesting_busy = True
            result_queue = queue.Queue()

            popup = tk.Toplevel(self.root)
            popup.title("")
            popup.transient(self.root)
            popup.resizable(False, False)
            popup.configure(bg="#FFFFFF")
            popup.attributes("-topmost", True)
            popup.protocol("WM_DELETE_WINDOW", lambda: None)
            box = tk.Frame(popup, bg="#FFFFFF", padx=30, pady=22)
            box.pack(fill=tk.BOTH, expand=True)
            blink_label = tk.Label(
                box, text="أستغفر الله", font=("Arial", 24, "bold"),
                fg="#1769AA", bg="#FFFFFF")
            blink_label.pack()
            hint = tk.Label(
                box, text="Calcul du nesting en cours…",
                font=("Segoe UI", 10), fg="#65758B", bg="#FFFFFF")
            hint.pack(pady=(8, 0))
            popup.update_idletasks()
            px = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - popup.winfo_reqwidth()) // 2)
            py = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - popup.winfo_reqheight()) // 2)
            popup.geometry(f"+{px}+{py}")
            popup.grab_set()

            blink_state = {"visible": True}
            def _blink_nesting_message():
                if not popup.winfo_exists():
                    return
                blink_state["visible"] = not blink_state["visible"]
                blink_label.configure(fg="#1769AA" if blink_state["visible"] else "#FFFFFF")
                popup.after(450, _blink_nesting_message)
            popup.after(450, _blink_nesting_message)

            engine_name = self.engine
            engine_mode = self.opticut_mode
            engine_settings = dict(self.material_sheet_settings)
            engine_grouped = grouped
            engine_fill_dir = fill_dir
            engine_cnc_width, engine_cnc_length = cnc_width, cnc_length

            def _nesting_worker():
                try:
                    if engine_name == "cut":
                        import opticut_engine
                        calculated = opticut_engine.nest_opticut(
                            engine_grouped, engine_settings, allow_rotation=True,
                            fill_direction=engine_fill_dir, mode=engine_mode)
                        forced = getattr(opticut_engine, "dernieres_forcees", [])
                        unplaced = getattr(opticut_engine.nest_opticut, "dernieres_non_placees", [])
                    else:
                        from cnc_nesting_engine import nest_by_material_group_cnc
                        calculated = nest_by_material_group_cnc(
                            engine_grouped, engine_settings,
                            cnc_width=engine_cnc_width, cnc_length=engine_cnc_length,
                            allow_rotation=True, fill_direction=engine_fill_dir)
                        forced = getattr(nest_by_material_group_cnc, "dernieres_forcees", [])
                        unplaced = getattr(nest_by_material_group_cnc, "dernieres_non_placees", [])
                    result_queue.put(("ok", calculated, forced, unplaced))
                except Exception as exc:
                    result_queue.put(("error", exc, traceback.format_exc()))

            def _poll_nesting_worker():
                try:
                    result = result_queue.get_nowait()
                except queue.Empty:
                    if popup.winfo_exists():
                        popup.after(100, _poll_nesting_worker)
                    return

                try:
                    popup.grab_release()
                    popup.destroy()
                except tk.TclError:
                    pass
                self._nesting_busy = False

                if result[0] == "error":
                    messagebox.showerror(
                        "Erreur moteur " + ("Cut" if engine_name == "cut" else "CNC"),
                        str(result[1]))
                    print(result[2])
                    self.sheets = []
                    self.panels = sauvegarde
                    return

                self.sheets, forcees, non_placees = result[1], result[2], result[3]
                _finish_nesting_display()

            def _finish_nesting_display():
                # Le G-code doit utiliser les coordonnées de la feuille calculée.
                self._gcode_dxf_paths = []
                self._dxf_preview_paths = []
                self.dxf_drill_place_mode.set(False)
                # Paramètres géométriques LED / rainure transmis aux aperçus et exports CNC.
                try:
                    op_cfg = {
                        "led_width": float(self.led_width_var.get().replace(",", ".")),
                        "led_distance": float(self.led_distance_var.get().replace(",", ".")),
                        "rainure_distance": float(self.rainure_distance_var.get().replace(",", ".")),
                    }
                    if min(op_cfg.values()) < 0:
                        raise ValueError
                except (ValueError, AttributeError):
                    messagebox.showerror("Réglages LED / rainure", "Les largeurs et distances doivent être des nombres positifs ou nuls.")
                    return
                for _sheet in self.sheets:
                    _cfg = self.material_sheet_settings.get((_sheet.material or "?", float(_sheet.thickness_mm or 0)), {})
                    _sheet._cnc_kerf_mm = float(_cfg.get("kerf", 3.0))
                    _sheet._led_width_mm = op_cfg["led_width"]
                    _sheet._led_distance_mm = op_cfg["led_distance"]
                    _sheet._rainure_distance_mm = op_cfg["rainure_distance"]

                self._set_gcode_operation_tabs(self._gcode_operations_for_sheets(self.sheets))

                self.current_sheet = 0

                # Affichage des resultats
                total_requested = sum(pp.quantity for pp in panels_a_nester)
                total_placed = sum(len(s.placements) for s in self.sheets)
                total_not_placed = total_requested - total_placed
                if self.engine == "cnc":
                    stocks_neufs = {
                        (s.material or "?", float(s.thickness_mm or 0), getattr(s, "_cnc_source_sheet", None))
                        for s in self.sheets if hasattr(s, "_cnc_source_sheet")
                    }
                    feuilles_achetees = len(stocks_neufs)
                    chutes_utilisees = sum(1 for s in self.sheets if getattr(s, "_cnc_is_scrap", False))
                else:
                    feuilles_achetees = len(self.sheets)
                    chutes_utilisees = 0
                self.results_text.delete(1.0, tk.END)
                moteur_txt = "Moteur : " + self.engine.upper() + (" (" + self.opticut_mode.replace("_", " ").title() + ")" if self.engine == "cut" else "")
                exemplar_str = str(exemplaires) + " exemplaire" + ("s a nester" if exemplaires != 1 else " a nester")
                base_pieces = sum(pp.quantity for pp in self.panels)
                self.results_text.insert(tk.END,
                    moteur_txt + "  ·  Remplissage : " + fill_dir + "  ·  "
                    + exemplar_str + " : " + str(base_pieces) + " pieces de base → " + str(total_requested) + "\n"
                    + "Pièces demandées : " + str(total_requested) + " — placées : " + str(total_placed)
                    + (" — non placées : " + str(total_not_placed) if total_not_placed else "")
                    + "\n"
                    + (f"STOCK À ACHETER : {feuilles_achetees} feuille(s) neuve(s)"
                       + (f" · chutes réutilisées : {chutes_utilisees}" if self.engine == "cnc" else "")
                       + f" · feuilles de production : {len(self.sheets)}\n")
                    + "─" * 50 + "\n")
                if total_not_placed:
                    self.results_text.insert(tk.END, "PIÈCES NON PLACÉES :\n")
                    details = {}
                    for item in non_placees:
                        cle_item = (
                            item["panel_name"], float(item["w"]), float(item["h"]),
                            item["material"], float(item["thickness_mm"]),
                            bool(item["grain_locked"]),
                        )
                        details[cle_item] = details.get(cle_item, 0) + 1
                    for (name, width, height, material, thickness, grain_locked), qty in sorted(details.items()):
                        self.results_text.insert(
                            tk.END,
                            "  • " + str(name) + " — " + str(width) + " x " + str(height)
                            + " mm — quantité : " + str(qty)
                            + " — " + str(material) + " " + str(thickness) + " mm"
                            + (" — sens du fil bloqué" if grain_locked else "") + "\n")
                    if not details:
                        self.results_text.insert(
                            tk.END, "  Détails non fournis par le moteur de nesting.\n")
                    self.results_text.insert(tk.END, "─" * 50 + "\n")
                groupes_affiches = set()
                for s2 in self.sheets:
                    cle = (s2.material or "?", float(s2.thickness_mm or 0))
                    if cle not in groupes_affiches:
                        groupes_affiches.add(cle)
                        v = self.material_sheet_settings.get(cle)
                        if v:
                            self.results_text.insert(tk.END,
                                "=== " + cle[0] + " " + str(cle[1]) + " mm ===\n"
                                + "  Feuille brute : " + str(v["width"]) + " x " + str(v["length"]) + " mm "
                                + "(kerf " + str(v["kerf"]) + ", espacement " + str(v["spacing"]) + ", marge " + str(v["margin"]) + ")\n")
                        else:
                            self.results_text.insert(tk.END, "=== " + cle[0] + " " + str(cle[1]) + " mm ===\n")
                        if hasattr(s2, "_cnc_source_sheet"):
                            origine = (f"Chute – Feuille neuve {s2._cnc_source_sheet}"
                                       if getattr(s2, "_cnc_is_scrap", False)
                                       else f"Feuille neuve {s2._cnc_source_sheet}")
                        else:
                            origine = f"Feuille achetée {s2.sheet_index}"
                        ligne = (origine + " : " + str(s2.width) + " x "
                                 + str(s2.length) + " mm — " + str(len(s2.placements))
                                 + " pièce(s), rendement " + str(round(s2.efficiency_pct, 1)) + " %")
                        if hasattr(s2, "_cnc_cut_lines"):
                            ligne += (f" — origine feuille X {getattr(s2, '_cnc_zone_offset_x_mm', 0):.1f}"
                                      f" / Y {getattr(s2, '_cnc_zone_offset_mm', 0):.1f} mm")
                        elif hasattr(s2, "_cnc_cut_line_mm"):
                            axe = getattr(s2, "_cnc_cut_axis", "Y")
                            offset = getattr(s2, "_cnc_zone_offset_x_mm", 0.0) if axe == "X" else getattr(s2, "_cnc_zone_offset_mm", 0.0)
                            chute = getattr(s2, "_cnc_scrap_width_mm", None) if axe == "X" else getattr(s2, "_cnc_scrap_length_mm", None)
                            ligne += (f" — séparation axe {axe} à {s2._cnc_cut_line_mm:.1f} mm"
                                      + f" — décalage feuille {offset:.1f} mm"
                                      + (f" — chute restante : {chute:.1f} mm" if chute is not None else ""))
                        self.results_text.insert(tk.END, ligne + "\n")
                # Forcees
                if forcees:
                    self.results_text.insert(tk.END, "─" * 50 + "\n")
                    self.results_text.insert(tk.END,
                        "FEUILLES FORCEES — pieces trop grandes pour leur feuille configuree, "
                        "places sur une feuille adaptee :\n")
                    deja_vues = set()
                    for (cle_f, pid_f, fw, fl, creee) in forcees:
                        cle_ligne = (cle_f, pid_f, fw, fl)
                        if cle_ligne in deja_vues:
                            continue
                        deja_vues.add(cle_ligne)
                        origine = "taille creee sur mesure" if creee else "taille existante reutilisee"
                        self.results_text.insert(tk.END,
                            "  • " + pid_f + " [" + cle_f[0] + " " + str(cle_f[1]) + " mm] → feuille "
                            + str(fw) + " x " + str(fl) + " mm (" + origine + ")\n")
                    self.results_text.insert(tk.END,
                        "  Astuce : pour éviter le forçage, choisissez une feuille plus grande "
                        "dans « Feuilles par material… ».\n")

                self._draw_current_sheet()
                self._draw_dxf_preview()
                self._update_status(
                    "Nesting calcule (" + str(exemplaires) + " exemplaire(s)) : "
                    + str(len(self.sheets)) + " feuille(s), " + str(total_placed) + " piece(s) placee(s)"
                    + (" — " + str(len({(f[1], f[2], f[3]) for f in forcees}) + " feuille(s) forcee(s)" if forcees else ""))
                )

                # S'assurer que self.panels est remis à sa valeur originale
                self.panels = sauvegarde

            # Démarrer le moteur après la définition des callbacks, puis
            # interroger sa file depuis le thread principal Tkinter.
            threading.Thread(target=_nesting_worker, daemon=True).start()
            self.root.after(100, _poll_nesting_worker)

    def _group_identical_panels(self, panels):
        """Groupe les panels identiques."""
        from csv_models import group_identical_panels
        return group_identical_panels(panels)

    def _warn_oversized(self, material):
        """Vérifie si des pièces sont trop grandes pour la feuille."""
        names = []
        for p in self.panels:
            fits_normal = p.width_mm <= material.width_mm and p.height_mm <= material.length_mm
            fits_rotated = p.height_mm <= material.width_mm and p.width_mm <= material.length_mm
            if p.grain_locked:
                if material.length_mm >= material.width_mm:
                    ok = (p.width_mm <= material.width_mm and p.height_mm <= material.length_mm) \
                        if p.height_mm >= p.width_mm else \
                        (p.height_mm <= material.width_mm and p.width_mm <= material.length_mm)
                else:
                    ok = fits_normal or fits_rotated
            else:
                ok = fits_normal or fits_rotated
            if not ok:
                names.append(f"{p.id} : L{p.height_mm} x l{p.width_mm} mm — trop grande")
        return names

    # ---------- Navigation et dessin ----------

    def _resize_sheet_header(self, event=None):
        """Adapte le retour à la ligne du titre sans masquer la navigation."""
        try:
            largeur = max(120, self.sheet_label.master.winfo_width() - 190)
            self.sheet_label.configure(wraplength=largeur)
        except (tk.TclError, AttributeError):
            pass

    def _goto_sheet(self, delta):
        """Change de feuille de nesting."""
        if not self.sheets:
            return
        self.current_sheet = max(0, min(len(self.sheets) - 1, self.current_sheet + delta))
        self._draw_current_sheet()

    def _change_view_zoom(self, factor):
        """Zoom avant/arrière de la visualisation, sans modifier le nesting."""
        current = getattr(self, "_view_zoom", 1.0)
        self._view_zoom = min(8.0, max(0.25, current * factor))
        if hasattr(self, "zoom_label"):
            self.zoom_label.config(text=f"{round(self._view_zoom * 100)} %")
        self._draw_current_sheet()

    def _reset_view_zoom(self):
        """Revient à l'affichage ajusté à la fenêtre."""
        self._view_zoom = 1.0
        if hasattr(self, "zoom_label"):
            self.zoom_label.config(text="100 %")
        self._draw_current_sheet()

    def _on_canvas_wheel(self, event):
        """La molette zoome autour de la vue ; Ctrl n'est pas nécessaire."""
        if getattr(event, "delta", 0) > 0:
            self._change_view_zoom(1.15)
        elif getattr(event, "delta", 0) < 0:
            self._change_view_zoom(1 / 1.15)
        return "break"

    def _draw_current_sheet(self):
        """Dessine la feuille courante sur le canevas."""
        self.canvas.delete("all")
        if not self.sheets:
            self.sheet_label.config(text="Aucun calcul — cliquez sur « Calculer le nesting »")
            self.canvas.create_text(
                20, 20, anchor=tk.NW,
                text="Aucune feuille placee pour le moment.",
                fill=_APPLE_TEXTE2,
            )
            return

        sheet = self.sheets[self.current_sheet]
        nature = ""
        if hasattr(sheet, "_cnc_cut_lines"):
            nature = (f"Feuille {sheet._cnc_source_sheet} · origine X "
                      f"{sheet._cnc_zone_offset_x_mm:g} / Y {sheet._cnc_zone_offset_mm:g} mm")
        elif getattr(sheet, "_cnc_is_scrap", False):
            nature = f"Chute de la feuille neuve {getattr(sheet, '_cnc_source_sheet', '?')}"
        elif hasattr(sheet, "_cnc_source_sheet"):
            nature = f"Feuille neuve {sheet._cnc_source_sheet}"
        elif getattr(sheet, "mode_cut", False):
            nature = "SCIE"
        details = f"{len(sheet.placements)} pièce(s) · rendement {sheet.efficiency_pct:.1f} %"
        self.sheet_label.config(
            text=f"Feuille {self.current_sheet + 1}/{len(self.sheets)}"
                 + (f" · {nature}" if nature else "") + "\n" + details
        )

        cw = max(self.canvas.winfo_width(), 100)
        ch = max(self.canvas.winfo_height(), 100)
        pad = 46
        fit_scale = min((cw - 2 * pad) / sheet.width, (ch - 2 * pad) / sheet.length)
        if fit_scale <= 0:
            return
        self._view_fit_scale = fit_scale
        scale = fit_scale * getattr(self, "_view_zoom", 1.0)
        ox, oy = pad, pad
        content_w = max(cw, ox * 2 + sheet.width * scale)
        content_h = max(ch, oy * 2 + sheet.length * scale)
        self.canvas.configure(scrollregion=(0, 0, content_w, content_h))

        def X(mm):
            return ox + mm * scale

        def Y(mm):
            return oy + (sheet.length - mm) * scale

        # Contour de la feuille
        self.canvas.create_rectangle(X(0), Y(sheet.length), X(sheet.width), Y(0),
                                     outline="black", width=2, fill="#f7f7f7")
        if hasattr(sheet, "_cnc_cut_lines"):
            for axis, coordinate in sheet._cnc_cut_lines:
                if axis == 'X':
                    self.canvas.create_line(X(coordinate), Y(0), X(coordinate), Y(sheet.length), fill="#D97706", width=4)
                else:
                    self.canvas.create_line(X(0), Y(coordinate), X(sheet.width), Y(coordinate), fill="#D97706", width=4)
        elif hasattr(sheet, "_cnc_cut_line_mm"):
            # Le bord supérieur de la zone affichée est le trait de séparation.
            self.canvas.create_line(
                X(0), Y(sheet.length), X(sheet.width), Y(sheet.length),
                fill="#D97706", width=4)
            self.canvas.create_text(
                X(sheet.width) - 4, Y(sheet.length) - 7,
                text=f"COUPE {sheet._cnc_cut_line_mm:g} mm",
                fill="#B45309", anchor=tk.SE, font=("Segoe UI", 8, "bold"))

        # Marge
        _cfg = getattr(self, "material_sheet_settings", {}).get((sheet.material or "?", float(sheet.thickness_mm or 0)))
        m = _cfg["margin"] if _cfg else (self.material_settings.margin_mm if self.material_settings else 0)
        self.canvas.create_rectangle(X(m), Y(sheet.length - m), X(sheet.width - m), Y(m),
                                     outline="#bbbbbb", dash=(4, 3))

        # Couleurs pour chaque placement
        colors = {}
        for pl in sheet.placements:
            x0, y0 = X(pl["x"]), Y(pl["y"] + pl["h"])
            x1, y1 = X(pl["x"] + pl["w"]), Y(pl["y"])
            col = _color_for(pl.get("panel_id", "P"), colors)
            outline = self._placement_outline_points(pl)
            coords = [value for point in outline for value in (X(point[0]), Y(point[1]))]
            self.canvas.create_polygon(coords, fill=col, outline="black", width=1)
            op = (pl.get("operation_code") or "").strip().upper().replace(" ", "")
            if self.consider_led_rainure_var.get():
                flags = self._operation_flags(op)
                sx = (x1-x0) / max(float(pl["w"]), 1e-9)
                sy = (y1-y0) / max(float(pl["h"]), 1e-9)
                try:
                    led_w = max(0.0, float(self.led_width_var.get().replace(",", ".")))
                    led_d = max(0.0, float(self.led_distance_var.get().replace(",", ".")))
                    rain_d = max(0.0, float(self.rainure_distance_var.get().replace(",", ".")))
                    kerf = float((_cfg or {}).get("kerf", 3.0))
                except (ValueError, AttributeError):
                    led_w, led_d, rain_d, kerf = 0.0, 0.0, 0.0, 3.0
                if flags[0] and led_w > 0:
                    depassement_led = 1.5
                    if pl.get("rotated"):
                        a, b = x0-depassement_led*sx, y1-(led_d+led_w)*sy
                        c, d = x1+depassement_led*sx, y1-led_d*sy
                    else:
                        a, b = x0+led_d*sx, y0-depassement_led*sy
                        c, d = x0+(led_d+led_w)*sx, y1+depassement_led*sy
                    self.canvas.create_rectangle(a,b,c,d,outline="#7C3AED",fill="",width=2)
                if flags[1]:
                    offset = max(0.0, rain_d - kerf / 2.0)
                    if pl.get("rotated"):
                        # Après rotation 90°, le côté droit d'origine devient le bord bas.
                        gy = y1 - offset * sy
                        self.canvas.create_line(x0, gy, x1, gy, fill="#DC2626", width=2)
                    else:
                        gx = x1 - offset * sx
                        self.canvas.create_line(gx, y0, gx, y1, fill="#DC2626", width=2)
            if pl.get("cable_pass_enabled"):
                cable_sx = (x1-x0) / max(float(pl["w"]), 1e-9)
                cable_sy = (y1-y0) / max(float(pl["h"]), 1e-9)
                rotated = bool(pl.get("rotated"))
                source_width = float(pl["h"] if rotated else pl["w"])
                source_height = float(pl["w"] if rotated else pl["h"])
                shape = str(pl.get("cable_pass_shape", "Rond")).strip().lower()
                diameter = float(pl.get("cable_pass_diameter_mm", 0) or 0)
                pass_width = diameter if shape == "rond" else float(pl.get("cable_pass_width_mm", 0) or 0)
                pass_height = diameter if shape == "rond" else float(pl.get("cable_pass_height_mm", 0) or 0)
                front_distance = (source_width / 2.0 if pl.get("cable_pass_center_front") else
                                  float(pl.get("cable_pass_front_mm", 0) or 0))
                side_distance = (source_height / 2.0 if pl.get("cable_pass_center_left") else
                                 float(pl.get("cable_pass_side_mm", 0) or 0))
                source_positions = ([side_distance] if pl.get("cable_pass_left") else []) + (
                    [source_height - side_distance] if pl.get("cable_pass_right") else [])
                for source_y in sorted(set(round(value, 8) for value in source_positions)):
                    if rotated:
                        center_x, center_y = pl["x"] + source_y, pl["y"] + source_width - front_distance
                        draw_width, draw_height = pass_height, pass_width
                    else:
                        center_x, center_y = pl["x"] + front_distance, pl["y"] + source_y
                        draw_width, draw_height = pass_width, pass_height
                    if shape == "rond":
                        radius = diameter * min(cable_sx, cable_sy) / 2.0
                        px, py = X(center_x), Y(center_y)
                        self.canvas.create_oval(px-radius, py-radius, px+radius, py+radius,
                                                outline="#009A9A", width=2)
                    else:
                        px0, px1 = X(center_x-draw_width/2), X(center_x+draw_width/2)
                        py0, py1 = Y(center_y+draw_height/2), Y(center_y-draw_height/2)
                        self.canvas.create_rectangle(px0, py0, px1, py1, outline="#009A9A", width=2)
            # Étiquette sur la pièce
            if (x1 - x0) > 55 and (y1 - y0) > 18:
                txt = pl.get("panel_name", "P") + "\n" + str(pl.get("w", "")) + "x" + str(pl.get("h", ""))
                if pl.get("grain_locked"):
                    txt += "\n(sens fibres)"
                elif pl.get("rotation_deg") is not None and abs(float(pl.get("rotation_deg", 0))) > 1e-8:
                    txt += f"\n({float(pl['rotation_deg']):g} degres)"
                elif pl.get("rotated"):
                    txt += "\n(90 degres)"
                self.canvas.create_text(
                    (x0 + x1) / 2, (y0 + y1) / 2,
                    text=txt,
                    font=("TkDefaultFont", 10), justify=tk.CENTER,
                )

        # Titre de la feuille
        self.canvas.create_text(
            ox, 14, anchor=tk.NW,
            text=f"{sheet.width:g} × {sheet.length:g} mm  ·  pointillés : marge",
            fill="#333333", font=("Segoe UI", 9, "bold"),
        )

    # ---------- Exportations ----------

    def _export_dxf(self):
        """Exporte les sheets en format DXF."""
        if not self.sheets:
            messagebox.showwarning("Avertissement", "Veuillez d'abord calculer le nesting.")
            return
        try:
            folder = filedialog.askdirectory(title="Dossier de destination DXF (un fichier par feuille)")
            if not folder:
                return
            from dxf_eps_export import export_dxf_file
            files = export_dxf_file(self.sheets, folder)
            self._update_status(str(len(files)) + " fichier(s) DXF exporté(s) dans " + folder)
            messagebox.showinfo("Succès", str(len(files)) + " fichier(s) DXF exporté(s) :\n" + "\n".join([os.path.basename(f) for f in files]))
        except Exception as e:
            messagebox.showerror("Erreur", "Erreur lors de l'export DXF : " + str(e))
            traceback.print_exc()

    def _manage_tool_library(self, parent=None):
        """Bibliothèque persistante d'outils CNC réutilisables."""
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outils_cnc.json")
        try:
            with open(path, "r", encoding="utf-8") as f:
                tools = json.load(f)
        except (OSError, ValueError):
            tools = []

        win = tk.Toplevel(parent or self.root)
        win.title("Bibliothèque des outils CNC")
        win.transient(parent or self.root)
        win.geometry("650x440")
        win.minsize(580, 390)
        win.grab_set()
        outer = ttk.Frame(win, padding=12)
        outer.pack(fill=tk.BOTH, expand=True)
        ttk.Label(outer, text="Outils enregistrés — affectation aux opérations dans les paramètres G-code",
                  style="Section.TLabel").pack(anchor=tk.W, pady=(0, 8))
        body = ttk.Frame(outer)
        body.pack(fill=tk.BOTH, expand=True)
        cols = ("name", "diameter", "feed", "plunge", "rpm")
        tree = ttk.Treeview(body, columns=cols, show="headings", height=10)
        for col, label, width in [
            ("name","Nom de l'outil",180),("diameter","Ø mm",75),
            ("feed","Avance mm/min",115),("plunge","Plongée mm/min",120),("rpm","Broche tr/min",110)]:
            tree.heading(col, text=label); tree.column(col, width=width, anchor=tk.CENTER)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb = ttk.Scrollbar(body, orient=tk.VERTICAL, command=tree.yview)
        sb.pack(side=tk.RIGHT, fill=tk.Y); tree.configure(yscrollcommand=sb.set)
        form = ttk.LabelFrame(outer, text="Créer / modifier un outil", padding=8)
        form.pack(fill=tk.X, pady=8)
        fields = {}
        specs = [("Nom","name","Fraise 8 mm"),
                 ("Diamètre (mm)","diameter","8"),("Avance (mm/min)","feed","5000"),
                 ("Plongée (mm/min)","plunge","300"),("Broche (tr/min)","rpm","18000")]
        for i,(label,key,default) in enumerate(specs):
            r,c=divmod(i,3)
            ttk.Label(form,text=label).grid(row=r*2,column=c,sticky=tk.W,padx=4)
            e=ttk.Entry(form,width=18); e.insert(0,default)
            e.grid(row=r*2+1,column=c,sticky=tk.EW,padx=4,pady=(0,5))
            fields[key]=e
        for c in range(3): form.columnconfigure(c,weight=1)

        def refresh():
            tree.delete(*tree.get_children())
            for i,t in enumerate(tools):
                tree.insert("",tk.END,iid=str(i),values=(t.get("name",""),
                    t.get("diameter",""),t.get("feed",""),t.get("plunge",""),t.get("rpm","")))
        def load_selected(_=None):
            sel=tree.selection()
            if not sel: return
            t=tools[int(sel[0])]
            for k,e in fields.items():
                e.delete(0,tk.END); e.insert(0,str(t.get(k,"")))
        def save_tool():
            try:
                item={k:e.get().strip() for k,e in fields.items()}
                if not item["name"]:
                    raise ValueError("Le nom de l'outil est obligatoire.")
                item.pop("kind", None)  # Compatibilité avec les anciennes fiches : le type est choisi dans l'opération.
                for k in ("diameter","feed","plunge"):
                    if float(item[k].replace(",",".")) <= 0: raise ValueError("Diamètre et avances doivent être positifs.")
                if float(item["rpm"].replace(",",".")) < 0: raise ValueError("La vitesse de broche ne peut pas être négative.")
                sel=tree.selection()
                if sel: tools[int(sel[0])]=item
                else: tools.append(item)
                with open(path,"w",encoding="utf-8") as f: json.dump(tools,f,ensure_ascii=False,indent=2)
                refresh()
            except Exception as exc: messagebox.showerror("Outil invalide",str(exc),parent=win)
        def delete_tool():
            sel=tree.selection()
            if not sel: return
            del tools[int(sel[0])]
            with open(path,"w",encoding="utf-8") as f: json.dump(tools,f,ensure_ascii=False,indent=2)
            refresh()
        actions=ttk.Frame(outer); actions.pack(fill=tk.X)
        ttk.Button(actions,text="Nouveau",command=lambda:[tree.selection_remove(tree.selection()),[e.delete(0,tk.END) for e in fields.values()]]).pack(side=tk.LEFT)
        ttk.Button(actions,text="Enregistrer l'outil",command=save_tool).pack(side=tk.LEFT,padx=5)
        ttk.Button(actions,text="Supprimer",command=delete_tool).pack(side=tk.LEFT)
        ttk.Button(actions,text="Fermer",command=win.destroy).pack(side=tk.RIGHT)
        tree.bind("<<TreeviewSelect>>",load_selected)
        refresh()


    def _import_gcode_view(self):
        """Charge un programme dans le nouveau visualiseur 2D/3D."""
        path = filedialog.askopenfilename(
            parent=self.root, title="Ouvrir un G-code à visualiser",
            filetypes=[("Fichiers G-code", "*.nc *.tap *.txt *.gcode *.cnc *.ngc"), ("Tous les fichiers", "*.*")])
        if not path:
            return
        try:
            if self.gcode_reader.load_file(path):
                self.onglets.select(self.gcode_reader.parent)
        except Exception as exc:
            messagebox.showerror("Import G-code", str(exc), parent=self.root)

    def _import_dxf_view(self):
        """Importe des DXF et affiche le dessin selectionne dans l apercu."""
        paths = filedialog.askopenfilenames(
            parent=self.root, title="Importer une ou plusieurs sources DXF",
            filetypes=[("Fichiers DXF", "*.dxf"), ("Tous les fichiers", "*.*")])
        if not paths:
            return
        self._gcode_dxf_paths = list(paths)
        self._dxf_preview_paths = list(paths)
        self._reset_dxf_preview_view()
        detected, errors = self._detect_dxf_operations(paths)
        self._detected_gcode_operations = detected
        visible_operations = set(detected)
        if self.dxf_drill_place_mode.get() or any(self._manual_drill_points.get(os.path.abspath(path)) for path in paths):
            visible_operations.add("drill")
        self._set_gcode_operation_tabs(visible_operations)
        self.dxf_preview_picker.configure(values=[os.path.basename(path) for path in paths])
        self.dxf_preview_picker.current(0)
        self._draw_dxf_preview()
        operation_names = [self.gcode_operation_labels[prefix] for prefix in self.gcode_operation_order if prefix in detected]
        status = f"{len(paths)} DXF prêt(s) pour la génération G-code"
        if operation_names:
            status += " — opérations détectées : " + ", ".join(operation_names)
        if errors:
            status += f" — {len(errors)} fichier(s) non lu(s) pour la détection"
        self._update_status(status)
        self.onglets.select(self.gcode_page)

    def _detect_dxf_operations(self, paths):
        """Retourne les opérations reconnues dans les calques des DXF importés."""
        from dxf_viewer import read_entities

        category_to_prefix = {
            "LED": "led",
            "RAINURE": "groove",
            "RAINURAGE": "groove",
            "TRAITS DE COUPE": "cut",
            "PASSE CABLE": "cable_pass",
            "DETOURAGE": "profile",
            "PERCAGE": "drill",
        }
        detected = set()
        errors = []
        for path in paths:
            try:
                for entity in read_entities(path):
                    if len(entity) < 2:
                        continue
                    category = unicodedata.normalize("NFKD", str(entity[1]))
                    category = "".join(char for char in category if not unicodedata.combining(char)).upper().strip()
                    prefix = category_to_prefix.get(category)
                    if prefix:
                        detected.add(prefix)
            except Exception as exc:
                errors.append((path, str(exc)))
        return detected, errors

    def _gcode_operations_for_sheets(self, sheets=None):
        """Retourne les réglages G-code nécessaires aux feuilles nestées."""
        operations = set()
        for sheet in (self.sheets if sheets is None else sheets):
            placements = list(getattr(sheet, "placements", []) or [])
            if placements:
                operations.add("profile")
            if hasattr(sheet, "_cnc_cut_line_mm"):
                operations.add("cut")
            for placement in placements:
                has_led, has_rainure = self._operation_flags(placement.get("operation_code", ""))
                if has_led:
                    operations.add("led")
                if has_rainure:
                    operations.add("groove")
                if placement.get("cable_pass_enabled"):
                    operations.add("cable_pass")
        return operations

    def _set_gcode_operation_tabs(self, operations):
        """N'affiche que les onglets correspondant aux opérations présentes."""
        tabs = self.gcode_settings_tabs
        wanted = set(operations) & set(self.gcode_operation_pages)
        for prefix in self._shown_gcode_operations:
            tabs.hide(self.gcode_operation_pages[prefix])
        shown = set()
        for prefix in self.gcode_operation_order:
            if prefix not in wanted:
                continue
            tabs.add(
                self.gcode_operation_pages[prefix],
                text=self._gcode_operation_tab_title(prefix),
            )
            shown.add(prefix)
        self._shown_gcode_operations = shown
        self._apply_gcode_operation_tab_order()
        tabs.select(self.gcode_settings_pages["général"])

    def _load_gcode_operation_order(self, default_order):
        available = list(dict.fromkeys(default_order))
        try:
            with open(self._gcode_operation_order_path, "r", encoding="utf-8") as source:
                saved = json.load(source)
        except (OSError, ValueError, TypeError):
            saved = []
        order = [prefix for prefix in saved if prefix in available] if isinstance(saved, list) else []
        return order + [prefix for prefix in available if prefix not in order]

    def _save_gcode_operation_order(self):
        try:
            with open(self._gcode_operation_order_path, "w", encoding="utf-8") as target:
                json.dump(self.gcode_operation_order, target, ensure_ascii=False, indent=2)
        except OSError:
            self._update_status("Ordre des opérations conservé pour cette session, mais non enregistré sur le disque.")

    def _apply_gcode_operation_tab_order(self):
        tabs = self.gcode_settings_tabs
        visible = [prefix for prefix in self.gcode_operation_order
                   if prefix in self._shown_gcode_operations]
        for index, prefix in enumerate(visible, start=1):
            tabs.insert(index, self.gcode_operation_pages[prefix])

    def _gcode_operation_tab_title(self, prefix):
        mark = "☑" if self._gcode_operation_enabled.get(prefix, True) else "☐"
        return f"{mark} {self.gcode_operation_labels[prefix]}"

    def _toggle_gcode_operation_tab_check(self, event):
        """Bascule l'inclusion G-code quand on clique la case dans un onglet."""
        context = self._gcode_operation_tab_at(event)
        if context is None:
            return
        prefix, label_left, _tab_left, _tab_right, _index = context
        if event.x - label_left > 20:
            return
        self._gcode_operation_enabled[prefix] = not self._gcode_operation_enabled.get(prefix, True)
        self.gcode_settings_tabs.tab(
            self.gcode_operation_pages[prefix], text=self._gcode_operation_tab_title(prefix),
        )

    def _gcode_operation_tab_at(self, event):
        tabs = self.gcode_settings_tabs
        try:
            index = tabs.index(f"@{event.x},{event.y}")
            page_id = tabs.tabs()[index]
        except (tk.TclError, TypeError, ValueError):
            return None
        prefix = next((key for key, page in self.gcode_operation_pages.items()
                       if str(page) == page_id), None)
        if prefix is None:
            return None
        tab_left = event.x
        while tab_left > 0:
            try:
                if tabs.index(f"@{tab_left - 1},{event.y}") != index:
                    break
            except tk.TclError:
                break
            tab_left -= 1
        label_left = tab_left
        tab_right = event.x
        while tab_right + 1 < tabs.winfo_width():
            try:
                if tabs.index(f"@{tab_right + 1},{event.y}") != index:
                    break
            except tk.TclError:
                break
            tab_right += 1
        for x_pos in range(tab_left, tab_right + 1):
            try:
                if "label" in tabs.identify(x_pos, event.y).lower():
                    label_left = x_pos
                    break
            except tk.TclError:
                break
        return prefix, label_left, tab_left, tab_right, index

    def _start_gcode_operation_tab_drag(self, event):
        context = self._gcode_operation_tab_at(event)
        if context is None:
            self._gcode_tab_drag_prefix = None
            return
        prefix, label_left, _tab_left, _tab_right, _index = context
        self._gcode_tab_drag_prefix = prefix if event.x - label_left > 20 else None

    def _drag_gcode_operation_tab(self, event):
        source = getattr(self, "_gcode_tab_drag_prefix", None)
        if source is None or source not in self._shown_gcode_operations:
            return
        tabs = self.gcode_settings_tabs
        context = self._gcode_operation_tab_at(event)
        if context is None:
            return
        target, _label_left, tab_left, tab_right, _index = context
        if target == source or target not in self._shown_gcode_operations:
            return
        new_order = [prefix for prefix in self.gcode_operation_order if prefix != source]
        try:
            target_index = new_order.index(target)
        except ValueError:
            return
        if event.x > (tab_left + tab_right) / 2.0:
            target_index += 1
        new_order.insert(target_index, source)
        if new_order == self.gcode_operation_order:
            return
        self.gcode_operation_order = new_order
        self._apply_gcode_operation_tab_order()
        self._gcode_tab_drag_changed = True

    def _finish_gcode_operation_tab_drag(self, event=None):
        if event is not None:
            self._drag_gcode_operation_tab(event)
        if getattr(self, "_gcode_tab_drag_changed", False):
            self._save_gcode_operation_order()
        self._gcode_tab_drag_changed = False
        self._gcode_tab_drag_prefix = None

    def _select_dxf_preview(self, _event=None):
        if not self._dxf_preview_paths and self.sheets:
            index = self.dxf_preview_picker.current()
            if 0 <= index < len(self.sheets):
                self.current_sheet = index
                self._draw_current_sheet()
            self._draw_dxf_preview()
            return
        self._reset_dxf_preview_view()
        self._draw_dxf_preview()

    def _on_main_tab_changed(self, _event=None):
        try:
            if self.onglets.select() == str(self.gcode_page):
                self._draw_dxf_preview()
        except tk.TclError:
            pass

    @staticmethod
    def _placement_outline_points(placement):
        """Retourne le contour d’une pièce en coordonnées de feuille."""
        x, y = float(placement["x"]), float(placement["y"])
        w, h = float(placement["w"]), float(placement["h"])
        contour = placement.get("dxf_contour")
        if contour:
            if placement.get("rotation_deg") is not None:
                return [(x + float(px), y + float(py)) for px, py in contour]
            if placement.get("rotated"):
                return [(x + w - float(py), y + float(px)) for px, py in contour]
            return [(x + float(px), y + float(py)) for px, py in contour]
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]

    def _reset_dxf_preview_view(self):
        self._dxf_preview_zoom_factor = 1.0
        self._dxf_preview_pan_x = 0.0
        self._dxf_preview_pan_y = 0.0
        self._dxf_preview_pan_drag = None

    def _zoom_dxf_preview(self, event):
        canvas_size = (max(self.dxf_preview_canvas.winfo_width(), 300),
                       max(self.dxf_preview_canvas.winfo_height(), 250))
        if self._dxf_preview_canvas_size != canvas_size:
            self._draw_dxf_preview()
        transform = self._dxf_preview_transform
        if transform is None:
            return "break"
        button = getattr(event, "num", None)
        delta = getattr(event, "delta", 0)
        factor = 1.18 if button == 4 or delta > 0 else (1.0 / 1.18)
        new_zoom = max(0.25, min(20.0, self._dxf_preview_zoom_factor * factor))
        if abs(new_zoom - self._dxf_preview_zoom_factor) < 1e-9:
            return "break"
        min_x, max_x, min_y, max_y, scale, offset_x, offset_y, height = transform
        width = canvas_size[0]
        anchor_x, anchor_y = float(event.x), float(event.y)
        world_x = min_x + (anchor_x - offset_x) / scale
        world_y = min_y + (height - anchor_y - offset_y) / scale
        new_scale = self._dxf_preview_fit_scale * new_zoom
        new_offset_x = anchor_x - (world_x - min_x) * new_scale
        new_offset_y = height - anchor_y - (world_y - min_y) * new_scale
        self._dxf_preview_zoom_factor = new_zoom
        self._dxf_preview_pan_x = new_offset_x - (width - (max_x - min_x) * new_scale) / 2
        self._dxf_preview_pan_y = new_offset_y - (height - (max_y - min_y) * new_scale) / 2
        self._draw_dxf_preview()
        return "break"

    def _start_dxf_preview_pan(self, event):
        self._dxf_preview_pan_drag = (
            float(event.x), float(event.y), self._dxf_preview_pan_x, self._dxf_preview_pan_y)
        self.dxf_preview_canvas.configure(cursor="fleur")
        return "break"

    def _drag_dxf_preview_pan(self, event):
        if self._dxf_preview_pan_drag is None:
            return "break"
        start_x, start_y, pan_x, pan_y = self._dxf_preview_pan_drag
        self._dxf_preview_pan_x = pan_x + float(event.x) - start_x
        self._dxf_preview_pan_y = pan_y + float(event.y) - start_y
        self._draw_dxf_preview()
        return "break"

    def _stop_dxf_preview_pan(self, _event=None):
        self._dxf_preview_pan_drag = None
        cursor = "crosshair" if self.dxf_drill_place_mode.get() else ""
        self.dxf_preview_canvas.configure(cursor=cursor)
        return "break"

    def _draw_nested_sheet_preview(self, canvas):
        """Affiche la feuille nestée dans le panneau de l’onglet G-code."""
        if not self.sheets:
            return
        index = max(0, min(int(self.current_sheet), len(self.sheets) - 1))
        sheet = self.sheets[index]
        width, height = max(canvas.winfo_width(), 300), max(canvas.winfo_height(), 250)
        self._dxf_preview_canvas_size = (width, height)
        margin = 24
        span_x, span_y = max(float(sheet.width), 1e-6), max(float(sheet.length), 1e-6)
        self._dxf_preview_fit_scale = min((width - 2 * margin) / span_x,
                                          (height - 2 * margin) / span_y)
        scale = self._dxf_preview_fit_scale * self._dxf_preview_zoom_factor
        offset_x = (width - span_x * scale) / 2 + self._dxf_preview_pan_x
        offset_y = (height - span_y * scale) / 2 + self._dxf_preview_pan_y
        self._dxf_preview_transform = (0.0, span_x, 0.0, span_y,
                                       scale, offset_x, offset_y, height)

        def xy(point):
            return offset_x + float(point[0]) * scale, height - (offset_y + float(point[1]) * scale)

        top_left = xy((0, sheet.length))
        bottom_right = xy((sheet.width, 0))
        canvas.create_rectangle(*top_left, *bottom_right,
                                fill="#FFFFFF", outline="#243B53", width=2)
        colors = {}
        for placement in sheet.placements:
            contour = self._placement_outline_points(placement)
            coords = [value for point in contour for value in xy(point)]
            color = _color_for(placement.get("panel_id", "P"), colors)
            canvas.create_polygon(coords, fill=color, outline="#1F2937", width=2)
            center_x = sum(point[0] for point in contour[:-1] or contour) / max(1, len(contour[:-1] or contour))
            center_y = sum(point[1] for point in contour[:-1] or contour) / max(1, len(contour[:-1] or contour))
            label_x, label_y = xy((center_x, center_y))
            if (float(placement.get("w", 0)) * scale > 48
                    and float(placement.get("h", 0)) * scale > 20):
                canvas.create_text(label_x, label_y,
                                   text=str(placement.get("panel_name", "Pièce")),
                                   fill="#172B4D", font=("Segoe UI", 8, "bold"))
        for point in getattr(sheet, "_manual_drill_points", []):
            px, py = xy(point)
            canvas.create_oval(px-5, py-5, px+5, py+5, fill="#E11D48", outline="#FFFFFF", width=2)
        choices = [f"Feuille nestée {n + 1}" for n in range(len(self.sheets))]
        self.dxf_preview_picker.configure(values=choices)
        self.dxf_preview_picker.current(index)
        self.dxf_preview_name.set(choices[index])
        self.dxf_preview_info.set(
            f"Nesting feuille {index + 1}/{len(self.sheets)} — {len(sheet.placements)} pièce(s)"
        )

    def _draw_dxf_preview(self):
        """Dessine le DXF choisi dans le panneau droit de l onglet G-code."""
        canvas = getattr(self, "dxf_preview_canvas", None)
        if canvas is None:
            return
        canvas.delete("all")
        self._dxf_preview_transform = None
        if not self._dxf_preview_paths:
            if self.sheets:
                self._draw_nested_sheet_preview(canvas)
                return
            canvas.create_text(20, 24, anchor=tk.NW, text="Aucun DXF importe", fill="#65758B")
            return
        index = self.dxf_preview_picker.current()
        if index < 0 or index >= len(self._dxf_preview_paths):
            index = 0
        path = self._dxf_preview_paths[index]
        try:
            from dxf_viewer import COLORS, read_entities
            entities = read_entities(path)
        except Exception as exc:
            self.dxf_preview_info.set(f"Impossible de lire le DXF : {exc}")
            canvas.create_text(20, 24, anchor=tk.NW, text="Apercu indisponible", fill="#A33A2B")
            return
        if not entities:
            self.dxf_preview_info.set("Aucune geometrie reconnue dans ce fichier.")
            canvas.create_text(20, 24, anchor=tk.NW, text="Aucune geometrie DXF", fill="#65758B")
            return
        xs, ys = [], []
        for entity in entities:
            kind = entity[2]
            if kind == "line":
                points = [entity[3], entity[4]]
            elif kind == "poly":
                points = entity[3]
            elif kind in ("circle", "arc"):
                cx, cy = entity[3]; radius = entity[4]
                points = [(cx-radius, cy-radius), (cx+radius, cy+radius)]
            else:
                continue
            xs.extend(point[0] for point in points)
            ys.extend(point[1] for point in points)
        if not xs or not ys:
            self.dxf_preview_info.set("Aucune geometrie reconnue dans ce fichier.")
            return
        width, height = max(canvas.winfo_width(), 300), max(canvas.winfo_height(), 250)
        self._dxf_preview_canvas_size = (width, height)
        margin = 28
        min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
        span_x, span_y = max(max_x-min_x, 1e-6), max(max_y-min_y, 1e-6)
        self._dxf_preview_fit_scale = min((width-2*margin)/span_x, (height-2*margin)/span_y)
        scale = self._dxf_preview_fit_scale * self._dxf_preview_zoom_factor
        offset_x = (width-span_x*scale)/2 + self._dxf_preview_pan_x
        offset_y = (height-span_y*scale)/2 + self._dxf_preview_pan_y
        self._dxf_preview_transform = (min_x, max_x, min_y, max_y, scale, offset_x, offset_y, height)
        def xy(point):
            return offset_x+(point[0]-min_x)*scale, height-(offset_y+(point[1]-min_y)*scale)
        for entity in entities:
            category, kind = entity[1], entity[2]
            color = COLORS.get(category, "#526579")
            if kind == "line":
                canvas.create_line(*xy(entity[3]), *xy(entity[4]), fill=color, width=2)
            elif kind == "poly":
                pts, closed = entity[3], entity[4]
                coords = [v for point in pts for v in xy(point)]
                if closed and len(pts) > 2:
                    coords.extend(xy(pts[0]))
                if len(coords) >= 4:
                    canvas.create_line(*coords, fill=color, width=2)
            elif kind == "circle":
                cx, cy = xy(entity[3]); radius = entity[4]*scale
                canvas.create_oval(cx-radius, cy-radius, cx+radius, cy+radius, outline=color, width=2)
            elif kind == "arc":
                center, radius, start, end = entity[3], entity[4], entity[5], entity[6]
                sweep = (end-start) % 360 or 360
                steps = max(16, int(sweep/6))
                points = [(center[0]+radius*math.cos(math.radians(start+sweep*step/steps)), center[1]+radius*math.sin(math.radians(start+sweep*step/steps))) for step in range(steps+1)]
                coords = [v for point in points for v in xy(point)]
                canvas.create_line(*coords, fill=color, width=2)
        manual_points = self._manual_drill_points.get(os.path.abspath(path), [])
        for point in manual_points:
            px, py = xy(point)
            canvas.create_oval(px-5, py-5, px+5, py+5, fill="#E11D48", outline="#FFFFFF", width=2)
            canvas.create_line(px-8, py, px+8, py, fill="#E11D48", width=1)
            canvas.create_line(px, py-8, px, py+8, fill="#E11D48", width=1)
        self.dxf_preview_info.set(f"{os.path.basename(path)} - {len(entities)} entites - {len(manual_points)} percage(s) manuel(s)")

    def _toggle_dxf_drill_mode(self):
        if not self.dxf_drill_place_mode.get():
            self.dxf_preview_canvas.configure(cursor="")
            self._draw_dxf_preview()
            return
        if not self._dxf_preview_paths and not self.sheets:
            self.dxf_drill_place_mode.set(False)
            messagebox.showinfo("Perçage", "Calculez le nesting ou importez un DXF avant de placer les perçages.", parent=self.root)
            return
        drill_page = self.gcode_settings_pages.get("perçage")
        if drill_page is not None:
            self._set_gcode_operation_tabs(self._detected_gcode_operations | {"drill"})
            self.onglets.select(self.gcode_page)
            self.gcode_settings_tabs.select(drill_page)
        self.dxf_preview_canvas.configure(cursor="crosshair")
        self.dxf_preview_info.set("Cliquez dans le dessin pour ajouter un perçage. Coordonnées en mm.")

    def _on_dxf_preview_click(self, event):
        if not self.dxf_drill_place_mode.get():
            return
        path_index = self.dxf_preview_picker.current()
        nested = not self._dxf_preview_paths and bool(self.sheets)
        if not nested and (path_index < 0 or path_index >= len(self._dxf_preview_paths)):
            return
        transform = self._dxf_preview_transform
        if transform is None:
            return
        min_x, max_x, min_y, max_y, scale, offset_x, offset_y, height = transform
        x = min_x + (event.x - offset_x) / scale
        y = min_y + (height - event.y - offset_y) / scale
        tolerance = 1e-6
        if x < min_x-tolerance or x > max_x+tolerance or y < min_y-tolerance or y > max_y+tolerance:
            self.dxf_preview_info.set("Cliquez dans les limites du dessin DXF.")
            return
        if nested:
            sheet = self.sheets[max(0, min(self.current_sheet, len(self.sheets)-1))]
            if not hasattr(sheet, "_manual_drill_points"):
                sheet._manual_drill_points = []
            points = sheet._manual_drill_points
        else:
            path = os.path.abspath(self._dxf_preview_paths[path_index])
            points = self._manual_drill_points.setdefault(path, [])
        if any(math.dist(point, (x, y)) < 1.0 for point in points):
            self.dxf_preview_info.set("Un perçage existe déjà à moins de 1 mm.")
            return
        points.append((x, y))
        self._draw_dxf_preview()
        self.dxf_preview_info.set(f"Perçage ajouté : X {x:.2f} / Y {y:.2f} mm - {len(points)} au total")

    def _undo_dxf_drill(self):
        if not self._dxf_preview_paths and self.sheets:
            sheet = self.sheets[max(0, min(self.current_sheet, len(self.sheets)-1))]
            points = getattr(sheet, "_manual_drill_points", [])
            if points:
                points.pop()
            self._draw_dxf_preview()
            return
        index = self.dxf_preview_picker.current()
        if index < 0 or index >= len(self._dxf_preview_paths):
            return
        path = os.path.abspath(self._dxf_preview_paths[index])
        points = self._manual_drill_points.get(path, [])
        if points:
            points.pop()
        self._draw_dxf_preview()

    def _clear_dxf_drills(self):
        if not self._dxf_preview_paths and self.sheets:
            sheet = self.sheets[max(0, min(self.current_sheet, len(self.sheets)-1))]
            sheet._manual_drill_points = []
            self._draw_dxf_preview()
            return
        index = self.dxf_preview_picker.current()
        if index < 0 or index >= len(self._dxf_preview_paths):
            return
        path = os.path.abspath(self._dxf_preview_paths[index])
        self._manual_drill_points[path] = []
        self._draw_dxf_preview()

    def _open_stock_simulation(self):
        """Ouvre la simulation matière 2.5D sur un programme G-code choisi."""
        from tkinter import filedialog, messagebox
        path = filedialog.askopenfilename(parent=self.root, title="Choisir un programme G-code à simuler",
            filetypes=[("Programmes G-code", "*.nc *.tap *.txt *.gcode *.cnc"), ("Tous les fichiers", "*.*")])
        if not path:
            return
        try:
            from stock_simulation_viewer import StockSimulationWindow
            thickness = float(self.gcode_setting_vars.get("material_thickness", tk.StringVar(value="19")).get().replace(",", "."))
            diameter = float(self.gcode_setting_vars.get("profile_tool_mm", tk.StringVar(value="6")).get().replace(",", "."))
            tool_diameters = {}
            for prefix in ("led", "groove", "cut", "profile", "drill", "cable_pass"):
                number = int(float(self.gcode_setting_vars.get(prefix + "_tool_number", tk.StringVar(value="0")).get().replace(",", ".")))
                size = float(self.gcode_setting_vars.get(prefix + "_tool_mm", tk.StringVar(value="6")).get().replace(",", "."))
                if number > 0:
                    tool_diameters[number] = size
            StockSimulationWindow(self.root, path, thickness, diameter, tool_diameters)
        except Exception as exc:
            messagebox.showerror("Simulation matière 2.5D", str(exc), parent=self.root)

    def _export_gcode(self):
        """Génère directement avec les réglages du panneau G-CODE, sans dialogue intermédiaire."""
        dxf_paths = list(getattr(self, '_gcode_dxf_paths', []))
        use_nesting = bool(self.sheets) and not dxf_paths
        if not use_nesting and not dxf_paths:
            messagebox.showwarning("G-code", "Importez un DXF ou calculez d'abord le nesting.", parent=self.root)
            return
        try:
            from gcode_settings import parse_gcode_settings
            settings = parse_gcode_settings({key: var.get() for key, var in self.gcode_setting_vars.items()})
            settings["operation_enabled"] = dict(self._gcode_operation_enabled)
            settings["operation_order"] = list(self.gcode_operation_order)
            # Alias historiques utilisés par le moteur existant.
            settings.setdefault("safe_z", 10.0)
            settings.setdefault("stepdown", 3.0)
            settings.setdefault("cut_feed", settings.get("cut_feed", 1000.0))
            settings.setdefault("plunge_feed", settings.get("cut_plunge", 300.0))
            settings.setdefault("cut_depth", settings.get("profile_depth", settings.get("material_thickness", 19.0)))
            settings.setdefault("spindle_rpm", 0.0)
            for prefix in ("led", "groove", "cut", "profile", "drill", "cable_pass"):
                settings.setdefault(prefix + "_depth", settings.get("cut_depth", 3.0))
                settings.setdefault(prefix + "_stepdown", settings.get("stepdown", 3.0))
                settings.setdefault(prefix + "_feed", settings.get("cut_feed", 1000.0))
                settings.setdefault(prefix + "_plunge", settings.get("plunge_feed", 300.0))
            if settings.get("safe_z", 0) <= 0:
                raise ValueError("La hauteur de sécurité Z doit être supérieure à zéro.")
            # Dossier fixe et prévisible : aucune fenêtre de sélection à chaque génération.
            output_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "GCODE_SORTIE")
            from gcode_export import export_gcode_files, export_dxf_gcode_files
            if use_nesting:
                files = export_gcode_files(self.sheets, output_dir, settings)
            else:
                from dxf_viewer import read_entities
                def read_entities_with_manual_drills(path):
                    entities = list(read_entities(path))
                    points = self._manual_drill_points.get(os.path.abspath(path), [])
                    for x, y in points:
                        entities.append(("MANUAL", "PER\u00c7AGE", "point", (x, y), False, "MANUAL"))
                    return entities
                files = export_dxf_gcode_files(dxf_paths, output_dir, settings, reader=read_entities_with_manual_drills)
            if not files:
                raise ValueError("Aucun fichier G-code n'a été généré.")
            # Charger les programmes et leur visualisation dans l'onglet Lecteur de trajectoire.
            if hasattr(self, "gcode_reader"):
                self.gcode_reader.load_files(files)
            if files:
                self.onglets.select(self.gcode_reader.parent)
            self._update_status(f"{len(files)} programme(s) généré(s) dans {output_dir}")
            messagebox.showinfo("G-code généré", f"{len(files)} fichier(s) généré(s).\nDossier : {output_dir}\n\nLe premier programme est chargé dans l’onglet Lecteur de trajectoire. Les autres programmes restent accessibles dans la liste et le dossier de sortie.", parent=self.root)
        except Exception as exc:
            messagebox.showerror("Erreur G-code", str(exc), parent=self.root)

    def _export_eps(self):
        """Exporte les sheets en format EPS."""
        if not self.sheets:
            messagebox.showwarning("Avertissement", "Veuillez d'abord calculer le nesting.")
            return
        try:
            folder = filedialog.askdirectory(title="Dossier de destination EPS (1 fichier par fichier)")
            if not folder:
                return
            from dxf_eps_export import export_eps_file
            files = export_eps_file(self.sheets, folder)
            self._update_status(str(len(files)) + " fichier(s) EPS exporté(s) dans " + folder)
            messagebox.showinfo("Succès", str(len(files)) + " fichier(s) EPS exporté(s) :\n" + "\n".join([os.path.basename(f) for f in files]))
        except Exception as e:
            messagebox.showerror("Erreur", "Erreur lors de l'export EPS : " + str(e))
            traceback.print_exc()

    def _export_pdf(self):
        """Exporte les sheets en format PDF."""
        if not self.sheets:
            messagebox.showwarning("Avertissement", "Veuillez d'abord calculer le nesting.")
            return
        try:
            filepath = filedialog.asksaveasfilename(
                title="Enregistrer le plan de decoupe PDF",
                defaultextension=".pdf",
                initialfile="plan_decoupe.pdf",
                filetypes=[("Fichier PDF", ".pdf")]
            )
            if not filepath:
                return
            from pdf_export import export_pdf_file, nom_fichier_pdf
            export_pdf_file(filepath, self.sheets,
                            material_settings_map=getattr(self, "material_sheet_settings", None),
                            panels=None)
            self._update_status("PDF exporté : " + filepath + " (" + str(1 + len(self.sheets)) + " pages)")
            messagebox.showinfo("Succès",
                "Plan de decoupe PDF exporté (" + str(1 + len(self.sheets)) + " pages) :\n" + filepath)
        except Exception as e:
            messagebox.showerror("Erreur", "Erreur lors de l'export PDF : " + str(e))
            traceback.print_exc()

    def _show_cut_settings(self):
        """Affiche les paramètres de coupe."""
        try:
            m = self._read_material_from_ui()
        except ValueError:
            m = getattr(self, 'material_settings', None)
        if not m:
            messagebox.showinfo("Parametres de coupe", "Remplissez d'abord la section Materiau.")
            return
        dialog = tk.Toplevel(self.root)
        dialog.geometry("320x180")
        ttk.Label(dialog, text="Feuille brute : " + str(m.width_mm) + " x " + str(m.length_mm) + " mm").pack(pady=5)
        ttk.Label(dialog, text="Kerf : " + str(m.kerf_mm) + " mm").pack(pady=5)
        ttk.Label(dialog, text="Espacement : " + str(m.spacing_mm) + " mm").pack(pady=5)
        ttk.Label(dialog, text="Marge : " + str(m.margin_mm) + " mm").pack(pady=5)
        ttk.Button(dialog, text="OK", command=dialog.destroy).pack(pady=10)


# ---------- Point d'entrée ----------

def main():
    root = tk.Tk()
    app = NestingApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
