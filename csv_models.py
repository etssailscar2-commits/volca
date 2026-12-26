"""Modèles de données CSV pour l'application de nesting CNC.

Formats acceptés (détection automatique) :
1. Format « chambre2 » de l'utilisateur (sans en-tête, séparateur ';', cp1252) :
       col1 = n° ligne/meuble, col2 = projet, col3 = nom du meuble,
       col4 = nom de la pièce, col5 = longueur, col6 = largeur,
       col7 = nombre de copies, col8 = type de panneau, col9 = épaisseur,
       col10 = sens des fibres (1 = la longueur doit suivre le sens de la
       longueur du panneau, donc pas de rotation 90° ; 0 = rotation libre)
2. CSV avec en-têtes FR/EN (largeur/width/L, hauteur/longueur/height/H,
   qté/quantity, référence/id, nom...), séparateur ';' ou ','.

Encodage : UTF-8 (avec BOM) essayé d'abord, puis Windows-1252, puis Latin-1.
"""

import csv
import json
import math
import os
import re
import unicodedata
from dataclasses import dataclass, asdict
from typing import List, Optional, Tuple


# --------------------------------------------------------------------------
# Classes de données
# --------------------------------------------------------------------------

@dataclass
class MaterialSettings:
    """Paramètres du matériau de base."""
    name: str
    thickness_mm: float
    width_mm: float
    length_mm: float
    kerf_mm: float = 3.0
    spacing_mm: float = 8.0
    margin_mm: float = 15.0


@dataclass
class Panel:
    """Représente un panneau (pièce) à usiner."""
    id: str
    name: str
    width_mm: float
    height_mm: float
    quantity: int = 1
    material: Optional[str] = None
    priority: int = 0
    # Champs issus du format utilisateur
    furniture: Optional[str] = None       # col.3 : nom du meuble
    thickness_mm: float = 0.0             # col.9 : épaisseur
    grain_locked: bool = False            # col.10 : 1 = pas de rotation 90°
    operation_code: str = ""              # col.11 (K) : LED / R / LED+R
    cable_pass_enabled: bool = False
    cable_pass_shape: str = "Rond"
    cable_pass_diameter_mm: float = 0.0
    cable_pass_width_mm: float = 0.0
    cable_pass_height_mm: float = 0.0
    cable_pass_left: bool = False
    cable_pass_right: bool = False
    cable_pass_front_mm: float = 0.0
    cable_pass_side_mm: float = 0.0
    cable_pass_center_front: bool = False
    cable_pass_center_left: bool = False
    dxf_contour: Optional[List[Tuple[float, float]]] = None


@dataclass
class NestingJob:
    """Représente un travail de nesting complet."""
    id: str
    name: str
    material: MaterialSettings
    panels: List[Panel]
    created: str


# --------------------------------------------------------------------------
# Utilitaires de lecture tolérante
# --------------------------------------------------------------------------

def _normalize_header(h: str) -> str:
    """' Largeur (mm) ' -> 'largeurmm' (minuscules, sans accents/espaces/symboles)."""
    h = unicodedata.normalize("NFKD", str(h))
    h = "".join(c for c in h if not unicodedata.combining(c))
    h = h.lower()
    h = re.sub(r"[^a-z0-9]", "", h)
    return h


def _decode_bytes(data: bytes) -> str:
    """Décode en essayant UTF-8, puis Windows-1252 (Excel FR), puis Latin-1."""
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("cp1252", errors="replace")


def _read_lines(filepath: str) -> List[str]:
    with open(filepath, "rb") as f:
        data = f.read()
    return _decode_bytes(data).splitlines()


def _detect_delimiter(lines: List[str]) -> str:
    for line in lines:
        if line.strip():
            return ";" if line.count(";") > line.count(",") else ","
    return ";"  # par défaut


def _open_csv(filepath: str):
    """Retourne (lignes_dict, noms_bruts_des_colonnes) pour un CSV avec en-têtes."""
    lines = _read_lines(filepath)
    delimiter = _detect_delimiter(lines)
    reader = csv.DictReader(lines, delimiter=delimiter)
    headers = [(h or "") for h in (reader.fieldnames or [])]
    return list(reader), headers


def _norm_row(row) -> dict:
    out = {}
    for k, v in row.items():
        if k is None:
            continue
        out[_normalize_header(k)] = (v.strip() if isinstance(v, str) else v)
    return out


def _get(row: dict, aliases, default=None):
    for a in aliases:
        if a in row and row[a] not in (None, ""):
            return row[a]
    return default


# Alias de colonnes (formes normalisées) — FR et EN mélangés acceptés
PANEL_ALIASES = {
    "id":       ["id", "reference", "ref", "code", "numero", "num", "piece", "panneau", "nompiece"],
    "name":     ["name", "nom", "designation", "libelle", "description"],
    "width":    ["widthmm", "width", "largeurmm", "largeur", "l", "dimx", "x"],
    "height":   ["heightmm", "height", "hauteurmm", "hauteur", "longueurmm", "longueur", "h", "dimy", "y"],
    "quantity": ["quantity", "quantite", "qte", "qty", "nombre", "nb", "count"],
    "material": ["material", "materiau", "matiere"],
    "priority": ["priority", "priorite", "prio"],
}

MATERIAL_ALIASES = {
    "name":      ["name", "nom", "materiau", "matiere", "description"],
    "thickness": ["thicknessmm", "thickness", "epaisseurmm", "epaisseur", "thk", "e"],
    "width":     ["widthmm", "width", "largeurmm", "largeur", "l"],
    "length":    ["lengthmm", "length", "longueurmm", "longueur", "h", "long"],
    "kerf":      ["kerfmm", "kerf", "kerfdepassant"],
    "spacing":   ["spacingmm", "spacing", "espacementmm", "espacement", "espace"],
    "margin":    ["marginmm", "margin", "margemm", "marge"],
}


# --------------------------------------------------------------------------
# Format utilisateur « chambre2 » (positionnel, sans en-tête)
# --------------------------------------------------------------------------

def _looks_like_user_format(lines: List[str]) -> bool:
    """Heuristique : pas d'en-tête texte connu, >= 10 colonnes ';',
    colonnes 5 et 6 numériques sur la 1re ligne non vide."""
    delimiter = _detect_delimiter(lines)
    first = next((l for l in lines if l.strip()), "")
    cells = [c.strip() for c in first.split(delimiter)]
    if len(cells) < 9:
        return False
    # Si la 1re ligne ressemble à un en-tête (mots connus), ce n'est pas ce format
    norm_first = _normalize_header(first)
    header_words = ("largeur", "longueur", "width", "height", "quantite", "quantity", "reference")
    if any(w in norm_first for w in header_words) and not _is_number(cells[4]):
        return False
    # col.5 (index 4) et col.6 (index 5) doivent être des nombres
    return _is_number(cells[4]) and _is_number(cells[5])


def _is_number(s) -> bool:
    try:
        _f(s)
        return str(s).strip() != ""
    except (ValueError, TypeError):
        return False


def _f(value, default=0.0) -> float:
    """float tolérant : '3,0' -> 3.0, ' 1 830 ' -> 1830.0"""
    if value is None or value == "":
        return float(default)
    s = str(value).strip().replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    return float(s)


def _i(value, default=1) -> int:
    try:
        return int(float(str(value).strip().replace(",", ".")))
    except (ValueError, TypeError, AttributeError):
        return default


# Alias de colonnes (formes normalisées) — FR et EN mélangés acceptés
PANEL_ALIASES = {
    "id":       ["id", "reference", "ref", "code", "numero", "num", "piece", "panneau", "nompiece"],
    "name":     ["name", "nom", "designation", "libelle", "description"],
    "width":    ["widthmm", "width", "largeurmm", "largeur", "l", "dimx", "x"],
    "height":   ["heightmm", "height", "hauteurmm", "hauteur", "longueurmm", "longueur", "h", "dimy", "y"],
    "quantity": ["quantity", "quantite", "qte", "qty", "nombre", "nb", "count"],
    "material": ["material", "materiau", "matiere"],
    "priority": ["priority", "priorite", "prio"],
}

MATERIAL_ALIASES = {
    "name":      ["name", "nom", "materiau", "matiere", "description"],
    "thickness": ["thicknessmm", "thickness", "epaisseurmm", "epaisseur", "thk", "e"],
    "width":     ["widthmm", "width", "largeurmm", "largeur", "l"],
    "length":    ["lengthmm", "length", "longueurmm", "longueur", "h", "long"],
    "kerf":      ["kerfmm", "kerf", "kerfdepassant"],
    "spacing":   ["spacingmm", "spacing", "espacementmm", "espacement", "espace"],
    "margin":    ["marginmm", "margin", "margemm", "marge"],
}


# --------------------------------------------------------------------------
# Format utilisateur « chambre2 » (positionnel, sans en-tête)
# --------------------------------------------------------------------------

def parse_user_panels_csv(filepath: str) -> List[Panel]:
    """Parse le format utilisateur (sans en-tête) :

    1: n°, 2: projet, 3: meuble, 4: pièce, 5: longueur, 6: largeur,
    7: copies, 8: type de panneau, 9: épaisseur, 10: sens des fibres (1/0),
    11: opération (LED / R / LED+R)
    """
    lines = _read_lines(filepath)
    delimiter = _detect_delimiter(lines)
    panels = []
    for line in lines:
        if not line.strip():
            continue
        cells = [c.strip() for c in next(csv.reader([line], delimiter=delimiter))]
        if len(cells) < 9:
            continue
        try:
            length = _f(cells[4])
            width = _f(cells[5])
        except ValueError:
            continue  # ligne d'en-tête éventuelle ou ligne invalide
        if width <= 0 or length <= 0:
            continue

        furniture = cells[2] if len(cells) > 2 else ""
        piece_name = cells[3] if len(cells) > 3 else ""
        qty = _i(cells[6], 1) if len(cells) > 6 else 1
        ptype = cells[7] if len(cells) > 7 else ""
        thick = _f(cells[8], 0.0) if len(cells) > 8 else 0.0
        grain = _i(cells[9], 0) if len(cells) > 9 else 0
        operation_code = cells[10].strip() if len(cells) > 10 else ""

        panels.append(Panel(
            id=f"{furniture} / {piece_name}" if furniture else piece_name,
            name=piece_name,
            width_mm=width,
            height_mm=length,
            quantity=qty,
            material=ptype or None,
            priority=0,
            furniture=furniture or None,
            thickness_mm=thick,
            grain_locked=(grain == 1),
            operation_code=operation_code,
        ))

    if not panels:
        raise ValueError("Aucun panneau trouvé dans le fichier au format utilisateur.")
    return panels


# --------------------------------------------------------------------------
# Parsing panneaux (détection automatique du format)
# --------------------------------------------------------------------------

def parse_panels_csv(filepath: str) -> List[Panel]:
    """Parse un fichier de panneaux.

    Détecte automatiquement :
    - le format utilisateur positionnel (sans en-tête, 'chambre2.csv') ;
    - sinon un CSV avec en-têtes FR/EN (';' ou ',').
    """
    lines = _read_lines(filepath)
    if _looks_like_user_format(lines):
        return parse_user_panels_csv(filepath)

    panels = []
    rows, raw_headers = _open_csv(filepath)
    seq = 0
    for raw_row in rows:
        if raw_row is None:
            continue
        row = _norm_row(raw_row)
        if not any(v not in (None, "") for v in row.values()):
            continue

        seq += 1
        w_raw = _get(row, PANEL_ALIASES["width"])
        h_raw = _get(row, PANEL_ALIASES["height"])
        if w_raw is None or h_raw is None:
            found = ", ".join(raw_headers) if raw_headers else "(aucune)"
            raise ValueError(
                "Colonnes largeur/hauteur introuvables dans le fichier.\n"
                f"Colonnes trouvées : {found}\n"
                "Colonnes attendues (exemples acceptés) : "
                "largeur/width/L et hauteur/longueur/height/H."
            )

        pid = _get(row, PANEL_ALIASES["id"], default=f"P{seq}")
        pname = _get(row, PANEL_ALIASES["name"], default=f"Panneau {pid}")
        grain_value = str(_get(row, ["grainlocked", "grain", "sensdufil", "fibre"], default="0")).strip().lower()
        cable_enabled_value = str(_get(row, ["cablepassenabled", "passecable", "passcable"], default="0")).strip().lower()
        cable_left_value = str(_get(row, ["cablepassleft", "passecablegauche"], default="0")).strip().lower()
        cable_right_value = str(_get(row, ["cablepassright", "passecableright", "passecabledroite"], default="0")).strip().lower()
        cable_center_front_value = str(_get(row, ["cablepasscenterfront", "centrerdepuisavant"], default="0")).strip().lower()
        cable_center_left_value = str(_get(row, ["cablepasscenterleft", "centrerdepuisgauche"], default="0")).strip().lower()
        contour_value = _get(row, ["dxfcontourjson", "dxfcontour", "contourdxf"])
        dxf_contour = None
        if contour_value:
            try:
                raw_contour = json.loads(contour_value)
                if not isinstance(raw_contour, list) or len(raw_contour) < 4:
                    raise ValueError
                dxf_contour = []
                for point in raw_contour:
                    if not isinstance(point, (list, tuple)) or len(point) != 2:
                        raise ValueError
                    x, y = float(point[0]), float(point[1])
                    if not math.isfinite(x) or not math.isfinite(y):
                        raise ValueError
                    dxf_contour.append((x, y))
                if math.dist(dxf_contour[0], dxf_contour[-1]) > 1e-6:
                    raise ValueError
            except (TypeError, ValueError, json.JSONDecodeError):
                raise ValueError(f"Contour DXF invalide pour la pièce {pid}.") from None
        truthy = ("1", "oui", "o", "yes", "y", "true")
        panels.append(Panel(
            id=str(pid),
            name=str(pname),
            width_mm=_f(w_raw),
            height_mm=_f(h_raw),
            quantity=_i(_get(row, PANEL_ALIASES["quantity"], default=1), 1),
            material=_get(row, PANEL_ALIASES["material"]),
            priority=_i(_get(row, PANEL_ALIASES["priority"], default=0), 0),
            furniture=_get(row, ["furniture", "meuble", "groupe", "group"]),
            thickness_mm=_f(_get(row, ["thicknessmm", "thickness", "epaisseurmm", "epaisseur"], default=0.0), 0.0),
            grain_locked=grain_value in ("1", "oui", "o", "yes", "y", "true"),
            operation_code=str(_get(row, ["k", "operationcode", "operation", "operations", "usinage", "ledrainure", "ledr", "rainureled"], default="") or "").strip(),
            cable_pass_enabled=cable_enabled_value in truthy,
            cable_pass_shape=str(_get(row, ["cablepassshape", "formepassecable"], default="Rond") or "Rond"),
            cable_pass_diameter_mm=_f(_get(row, ["cablepassdiametermm", "diametrepassecable"], default=0.0), 0.0),
            cable_pass_width_mm=_f(_get(row, ["cablepasswidthmm", "largeurpassecable"], default=0.0), 0.0),
            cable_pass_height_mm=_f(_get(row, ["cablepassheightmm", "hauteurpassecable"], default=0.0), 0.0),
            cable_pass_left=cable_left_value in truthy,
            cable_pass_right=cable_right_value in truthy,
            cable_pass_front_mm=_f(_get(row, ["cablepassfrontmm", "distanceavantpassecable"], default=0.0), 0.0),
            cable_pass_side_mm=_f(_get(row, ["cablepasssidemm", "cablepassleftmm", "distancecotepassecable", "distancegauchepassecable"], default=0.0), 0.0),
            cable_pass_center_front=cable_center_front_value in truthy,
            cable_pass_center_left=cable_center_left_value in truthy,
            dxf_contour=dxf_contour,
        ))

    if not panels:
        raise ValueError("Aucun panneau trouvé dans le fichier (fichier vide ou sans données).")
    return panels


# --------------------------------------------------------------------------
# Parsing matériau
# --------------------------------------------------------------------------

def parse_material_csv(filepath: str) -> MaterialSettings:
    """Parse un fichier CSV de paramètres de matériau (tolérant FR/EN)."""
    rows, raw_headers = _open_csv(filepath)
    row = None
    for raw in rows:
        r = _norm_row(raw)
        if any(v not in (None, "") for v in r.values()):
            row = r
            break
    if row is None:
        raise ValueError("Fichier matériau vide.")

    w_raw = _get(row, MATERIAL_ALIASES["width"])
    l_raw = _get(row, MATERIAL_ALIASES["length"])
    if w_raw is None or l_raw is None:
        found = ", ".join(raw_headers) if raw_headers else "(aucune)"
        raise ValueError(
            "Colonnes largeur/longueur de la feuille introuvables.\n"
            f"Colonnes trouvées : {found}\n"
            "Colonnes attendues (exemples acceptés) : largeur/width/L et longueur/length."
        )

    return MaterialSettings(
        name=str(_get(row, MATERIAL_ALIASES["name"], default="matériau")),
        thickness_mm=_f(_get(row, MATERIAL_ALIASES["thickness"], default=18.0), 18.0),
        width_mm=_f(w_raw),
        length_mm=_f(l_raw),
        kerf_mm=_f(_get(row, MATERIAL_ALIASES["kerf"], default=3.0), 3.0),
        spacing_mm=_f(_get(row, MATERIAL_ALIASES["spacing"], default=8.0), 8.0),
        margin_mm=_f(_get(row, MATERIAL_ALIASES["margin"], default=15.0), 15.0),
    )


# --------------------------------------------------------------------------
# Regroupement des pièces identiques (pour un nesting propre par matériau)
# --------------------------------------------------------------------------

def group_identical_panels(panels: List[Panel]) -> List[Panel]:
    """Fusionne les pièces de même dimensions/type/épaisseur/sens de fibres
    ET de même meuble en additionnant leurs quantités."""
    groups = {}
    order = []
    for p in panels:
        key = (
            p.width_mm, p.height_mm, p.material, p.thickness_mm, p.grain_locked,
            p.furniture, p.operation_code, p.cable_pass_enabled, p.cable_pass_shape,
            p.cable_pass_diameter_mm, p.cable_pass_width_mm, p.cable_pass_height_mm,
            p.cable_pass_left, p.cable_pass_right, p.cable_pass_front_mm, p.cable_pass_side_mm,
            p.cable_pass_center_front, p.cable_pass_center_left,
            tuple((round(float(x), 6), round(float(y), 6))
                  for x, y in (getattr(p, "dxf_contour", None) or [])),
        )
        if key not in groups:
            groups[key] = Panel(
                id=p.id, name=p.name, width_mm=p.width_mm, height_mm=p.height_mm,
                quantity=0, material=p.material, priority=p.priority,
                furniture=p.furniture, thickness_mm=p.thickness_mm,
                grain_locked=p.grain_locked,
                operation_code=p.operation_code,
                cable_pass_enabled=p.cable_pass_enabled,
                cable_pass_shape=p.cable_pass_shape,
                cable_pass_diameter_mm=p.cable_pass_diameter_mm,
                cable_pass_width_mm=p.cable_pass_width_mm,
                cable_pass_height_mm=p.cable_pass_height_mm,
                cable_pass_left=p.cable_pass_left,
                cable_pass_right=p.cable_pass_right,
                cable_pass_front_mm=p.cable_pass_front_mm,
                cable_pass_side_mm=p.cable_pass_side_mm,
                cable_pass_center_front=p.cable_pass_center_front,
                cable_pass_center_left=p.cable_pass_center_left,
                dxf_contour=(list(p.dxf_contour) if getattr(p, "dxf_contour", None) else None),
            )
            order.append(key)
        groups[key].quantity += p.quantity
    return [groups[k] for k in order]


# --------------------------------------------------------------------------
# Job complet / export
# --------------------------------------------------------------------------

def nesting_job_from_csvs(material_path: str, panels_path: str,
                          job_id: str = "job_1", job_name: str = "Nesting Job") -> NestingJob:
    """Crée un objet NestingJob à partir de deux fichiers CSV."""
    material = parse_material_csv(material_path)
    panels = parse_panels_csv(panels_path)
    return NestingJob(
        id=job_id,
        name=job_name,
        material=material,
        panels=panels,
        created=__import__("datetime").datetime.now().isoformat(),
    )


def job_to_csv(job: NestingJob, material_path: str, panels_path: str) -> None:
    """Exporte un job vers des fichiers CSV (en-têtes EN standards)."""
    d1 = os.path.dirname(material_path)
    d2 = os.path.dirname(panels_path)
    if d1:
        os.makedirs(d1, exist_ok=True)
    if d2:
        os.makedirs(d2, exist_ok=True)

    with open(material_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=[
            "name", "thickness_mm", "width_mm", "length_mm",
            "kerf_mm", "spacing_mm", "margin_mm",
        ])
        writer.writeheader()
        writer.writerow(asdict(job.material))

    with open(panels_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=[
            "id", "name", "width_mm", "height_mm", "quantity", "material", "priority",
            "furniture", "thickness_mm", "grain_locked", "operation_code",
            "cable_pass_enabled", "cable_pass_shape", "cable_pass_diameter_mm",
            "cable_pass_width_mm", "cable_pass_height_mm", "cable_pass_left",
            "cable_pass_right", "cable_pass_front_mm", "cable_pass_side_mm",
            "cable_pass_center_front", "cable_pass_center_left",
            "dxf_contour_json",
        ])
        writer.writeheader()
        for panel in job.panels:
            row = asdict(panel)
            contour = row.pop("dxf_contour", None)
            row["dxf_contour_json"] = json.dumps(contour, separators=(",", ":")) if contour else ""
            writer.writerow(row)
