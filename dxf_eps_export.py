"""Exportateurs DXF et EPS à partir des SheetLayout du moteur de nesting.

Chaque feuille produit un fichier distinct, préfixé par son groupe
(matériau + épaisseur) :
    melamine_19_tissue_19mm_feuille_01.dxf
    fond_meuble_blanc_3mm_feuille_15.dxf
    ...

Coordonnées réelles en millimètres (origine en bas à gauche).

DXF : format R12 (AC1009) COMPLET et compatible AutoCAD :
  HEADER ($ACADVER, $INSUNITS=4 mm), TABLES (LTYPE, LAYER, STYLE),
  BLOCKS (*Model_Space), ENTITIES avec POLYLINE fermées (code 70=1)
  par pièce + contour de la feuille brute (calque FEUILLE),
  fins de ligne CRLF (exigées par AutoCAD), groupes au format standard.
  Calques = nom de pièce nettoyé (max 31 car., ASCII).

EPS : échelle 1:1 en points PostScript = millimètres, 1 page par feuille.
"""

import os
import re
import unicodedata
from typing import List


def _slug(text: str) -> str:
    """'melamine 19 tissue' -> 'melamine_19_tissue' (minuscules, sans accents)."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_") or "materiau"


def sheet_filename(sheet, ext: str) -> str:
    """Nom de fichier d'export d'une feuille : <matériau>_<épaisseur>_feuille_NN.<ext>"""
    base = _slug(getattr(sheet, "material", ""))
    thick = getattr(sheet, "thickness_mm", 0) or 0
    prefix = base
    if thick:
        prefix += f"_{thick:g}mm"
    return f"{prefix}_feuille_{sheet.sheet_index:02d}.{ext}"


# --------------------------------------------------------------------------
# DXF R12 (AC1009) — structure complète compatible AutoCAD
# --------------------------------------------------------------------------

def _ligne_dxf(lines, code, valeur):
    """Ajoute UNE paire groupe/valeur au format DXF standard
    (code sur 3 caractères aligné à droite, valeur sur sa ligne)."""
    lines.append(f"{int(code):3d}")
    lines.append(str(valeur))


def _nom_calque(nom):
    """Nettoie un nom de calque DXF : ASCII, sans caractères interdits
    (< > / \\ \\" : ; ? * = ` et espace), tronqué à 31 caractères."""
    propre = unicodedata.normalize("NFKD", str(nom or ""))
    propre = "".join(c for c in propre if not unicodedata.combining(c))
    propre = propre.encode("ascii", "replace").decode("ascii").replace("?", "_")
    propre = re.sub(r'[<>\\/":;?*=`\s]', "_", propre)
    propre = re.sub(r"_+", "_", propre).strip("_")
    if not propre:
        propre = "0"
    return propre[:31]


def _table_calques(lines, noms_calques):
    """Table LAYER complète (obligatoire en R12, sinon AutoCAD refuse)."""
    _ligne_dxf(lines, 0, "TABLE")
    _ligne_dxf(lines, 2, "LAYER")
    _ligne_dxf(lines, 70, len(noms_calques))
    for nom in noms_calques:
        _ligne_dxf(lines, 0, "LAYER")
        _ligne_dxf(lines, 2, nom)
        _ligne_dxf(lines, 70, 0)              # flags
        # Couleurs ACI standard : 7 noir/blanc selon fond, 1 rouge, 2 jaune.
        couleur = {"DECOUPE": 7, "LED": 1, "RAINURE": 2, "PASSE_CABLE": 4,
                   "FEUILLE": 8, "CNC_COUPE": 7}.get(nom, 7)
        _ligne_dxf(lines, 62, couleur)
        _ligne_dxf(lines, 6, "CONTINUOUS")    # type de ligne
    _ligne_dxf(lines, 0, "ENDTAB")


def _rect_polyline_r12(lines, x, y, w, h, calque, contour_depart=False):
    """Rectangle fermé en POLYLINE R12. Le départ spécial est réservé à DECOUPE."""
    if contour_depart:
        if w >= h:  # horizontal ou carré : milieu du côté supérieur
            coins = [(x + w / 2.0, y + h), (x + w, y + h),
                     (x + w, y), (x, y), (x, y + h)]
        else:  # vertical : milieu du côté gauche
            coins = [(x, y + h / 2.0), (x, y), (x + w, y),
                     (x + w, y + h), (x, y + h)]
    else:
        coins = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    _ligne_dxf(lines, 0, "POLYLINE")
    _ligne_dxf(lines, 8, calque)
    _ligne_dxf(lines, 66, 1)                  # vertices suivent
    _ligne_dxf(lines, 70, 1)                  # 1 = fermée
    for px, py in coins:
        _ligne_dxf(lines, 0, "VERTEX")
        _ligne_dxf(lines, 8, calque)
        _ligne_dxf(lines, 10, f"{px:.3f}")
        _ligne_dxf(lines, 20, f"{py:.3f}")
        _ligne_dxf(lines, 30, "0.0")
    _ligne_dxf(lines, 0, "SEQEND")


def _cercle_r12(lines, cx, cy, diameter, calque):
    """Ajoute un passe-câble circulaire R12, à partir de son centre."""
    _ligne_dxf(lines, 0, "CIRCLE")
    _ligne_dxf(lines, 8, calque)
    _ligne_dxf(lines, 10, f"{cx:.3f}")
    _ligne_dxf(lines, 20, f"{cy:.3f}")
    _ligne_dxf(lines, 30, "0.0")
    _ligne_dxf(lines, 40, f"{diameter / 2.0:.3f}")


def generate_dxf_for_sheet(sheet) -> str:
    """DXF R12 : un fichier par feuille, un bloc sélectionnable par pièce.

    Chaque bloc PIECE_xxx contient le contour de découpe et, si présents,
    les tracés LED et RAINURE. Les calques gardent les couleurs d'opération.
    """
    placements = list(sheet.placements)
    # Prévol géométrique : ne jamais exporter un dessin dont les coordonnées
    # sortent de la feuille. L'origine DXF est le coin bas-gauche (0,0).
    sw, sh = float(sheet.width), float(sheet.length)
    if sw <= 0 or sh <= 0:
        raise ValueError("Dimensions de feuille DXF invalides.")
    for index, pl in enumerate(placements, 1):
        x, y, w, h = (float(pl[k]) for k in ("x", "y", "w", "h"))
        if not all(map(lambda v: v == v and abs(v) != float("inf"), (x, y, w, h))):
            raise ValueError(f"Coordonnées non finies pour la pièce {index}.")
        if x < -1e-6 or y < -1e-6 or w <= 0 or h <= 0:
            raise ValueError(f"La pièce {index} a une position ou dimension invalide : origine feuille attendue en (0,0).")
        if x + w > sw + 1e-5 or y + h > sh + 1e-5:
            raise ValueError(f"La pièce {index} dépasse les limites de la feuille DXF ({sw:g} x {sh:g} mm).")
    calques = ["FEUILLE", "DECOUPE"]
    if any("LED" in (pl.get("operation_code") or "").upper() for pl in placements):
        calques.append("LED")
    if any((pl.get("operation_code") or "").strip().upper().replace(" ", "")
           in ("R", "LED+R", "R+LED") for pl in placements):
        calques.append("RAINURE")
    if any(pl.get("cable_pass_enabled") for pl in placements):
        calques.append("PASSE_CABLE")
    if hasattr(sheet, "_cnc_cut_line_mm"):
        calques.append("CNC_COUPE")

    lines = []
    _ligne_dxf(lines, 0, "SECTION"); _ligne_dxf(lines, 2, "HEADER")
    _ligne_dxf(lines, 9, "$ACADVER"); _ligne_dxf(lines, 1, "AC1009")
    _ligne_dxf(lines, 9, "$INSUNITS"); _ligne_dxf(lines, 70, 4)
    # Origine d'insertion et origine UCS explicitement fixées au coin bas-gauche.
    # Cela évite que certains logiciels CAO interprètent le centre de la feuille
    # comme point d'insertion (ex. -900, -1500 pour une feuille 1800 x 3000).
    _ligne_dxf(lines, 9, "$INSBASE"); _ligne_dxf(lines, 10, "0.0"); _ligne_dxf(lines, 20, "0.0"); _ligne_dxf(lines, 30, "0.0")
    _ligne_dxf(lines, 9, "$UCSORG"); _ligne_dxf(lines, 10, "0.0"); _ligne_dxf(lines, 20, "0.0"); _ligne_dxf(lines, 30, "0.0")
    _ligne_dxf(lines, 9, "$EXTMIN"); _ligne_dxf(lines, 10, "0.0"); _ligne_dxf(lines, 20, "0.0"); _ligne_dxf(lines, 30, "0.0")
    _ligne_dxf(lines, 9, "$EXTMAX"); _ligne_dxf(lines, 10, f"{sheet.width:.3f}"); _ligne_dxf(lines, 20, f"{sheet.length:.3f}"); _ligne_dxf(lines, 30, "0.0")
    _ligne_dxf(lines, 0, "ENDSEC")

    _ligne_dxf(lines, 0, "SECTION"); _ligne_dxf(lines, 2, "TABLES")
    _ligne_dxf(lines, 0, "TABLE"); _ligne_dxf(lines, 2, "LTYPE"); _ligne_dxf(lines, 70, 1)
    _ligne_dxf(lines, 0, "LTYPE"); _ligne_dxf(lines, 2, "CONTINUOUS"); _ligne_dxf(lines, 70, 0)
    _ligne_dxf(lines, 3, "Solid line"); _ligne_dxf(lines, 72, 65); _ligne_dxf(lines, 73, 0); _ligne_dxf(lines, 40, "0.0"); _ligne_dxf(lines, 0, "ENDTAB")
    _table_calques(lines, calques)
    _ligne_dxf(lines, 0, "ENDSEC")

    # Chaque pièce devient un bloc indépendant, contenant ses opérations.
    _ligne_dxf(lines, 0, "SECTION"); _ligne_dxf(lines, 2, "BLOCKS")
    _ligne_dxf(lines, 0, "BLOCK"); _ligne_dxf(lines, 8, "0"); _ligne_dxf(lines, 2, "*Model_Space"); _ligne_dxf(lines, 70, 0)
    _ligne_dxf(lines, 10, "0.0"); _ligne_dxf(lines, 20, "0.0"); _ligne_dxf(lines, 30, "0.0")
    _ligne_dxf(lines, 0, "ENDBLK")

    kerf = float(getattr(sheet, "_cnc_kerf_mm", 3.0))
    led_w = float(getattr(sheet, "_led_width_mm", 10.0))
    led_d = float(getattr(sheet, "_led_distance_mm", 20.0))
    rain_d = float(getattr(sheet, "_rainure_distance_mm", 20.0))
    block_inserts = []
    for index, pl in enumerate(placements, 1):
        block_name = f"PIECE_{index:03d}_{_nom_calque(pl.get('panel_id', 'PANNEAU'))[:12]}"
        x, y, w, h = (float(pl[k]) for k in ("x", "y", "w", "h"))
        block_inserts.append((block_name, x, y))
        op = (pl.get("operation_code") or "").strip().upper().replace(" ", "")
        _ligne_dxf(lines, 0, "BLOCK"); _ligne_dxf(lines, 8, "0"); _ligne_dxf(lines, 2, block_name); _ligne_dxf(lines, 70, 0)
        _ligne_dxf(lines, 10, "0.0"); _ligne_dxf(lines, 20, "0.0"); _ligne_dxf(lines, 30, "0.0")
        # IMPORTANT : géométrie locale au bloc (origine 0,0), jamais en coordonnées
        # feuille. Le point INSERT porte seul la position réelle x,y de la pièce.
        # Cela évite les lecteurs DXF qui recentrent/interprètent mal les blocs
        # contenant déjà des coordonnées globales (ancien décalage -W/2,-L/2).
        _rect_polyline_r12(lines, 0.0, 0.0, w, h, "DECOUPE", contour_depart=True)
        if "LED" in op and led_w > 0:
            # Le rectangle LED dépasse de 1,5 mm à chaque extrémité
            # dans le sens de sa longueur. La largeur et le décalage restent inchangés.
            depassement_led = 1.5
            if pl.get("rotated"):
                _rect_polyline_r12(lines, -depassement_led, max(0.0, h-led_d-led_w),
                                   w + 2 * depassement_led, min(led_w, h), "LED")
            else:
                _rect_polyline_r12(lines, led_d, -depassement_led,
                                   min(led_w, w), h + 2 * depassement_led, "LED")
        if op in ("R", "LED+R", "R+LED"):
            offset = max(0.0, rain_d - kerf/2.0)
            _ligne_dxf(lines, 0, "LINE"); _ligne_dxf(lines, 8, "RAINURE")
            if pl.get("rotated"):
                gy = offset
                _ligne_dxf(lines, 10, "0.000"); _ligne_dxf(lines, 20, f"{gy:.3f}"); _ligne_dxf(lines, 30, "0.0")
                _ligne_dxf(lines, 11, f"{w:.3f}"); _ligne_dxf(lines, 21, f"{gy:.3f}"); _ligne_dxf(lines, 31, "0.0")
            else:
                gx = w - offset
                _ligne_dxf(lines, 10, f"{gx:.3f}"); _ligne_dxf(lines, 20, "0.000"); _ligne_dxf(lines, 30, "0.0")
                _ligne_dxf(lines, 11, f"{gx:.3f}"); _ligne_dxf(lines, 21, f"{h:.3f}"); _ligne_dxf(lines, 31, "0.0")
        if pl.get("cable_pass_enabled"):
            rotated = bool(pl.get("rotated"))
            source_width = h if rotated else w
            source_height = w if rotated else h
            shape = str(pl.get("cable_pass_shape", "Rond")).strip().lower()
            diameter = float(pl.get("cable_pass_diameter_mm", 0) or 0)
            pass_width = diameter if shape == "rond" else float(pl.get("cable_pass_width_mm", 0) or 0)
            pass_height = diameter if shape == "rond" else float(pl.get("cable_pass_height_mm", 0) or 0)
            side_distance = (source_height / 2.0 if pl.get("cable_pass_center_left") else
                             float(pl.get("cable_pass_side_mm", 0) or 0))
            front_distance = (source_width / 2.0 if pl.get("cable_pass_center_front") else
                              float(pl.get("cable_pass_front_mm", 0) or 0))
            positions = []
            if pl.get("cable_pass_left"):
                positions.append(side_distance)
            if pl.get("cable_pass_right"):
                positions.append(source_height - side_distance)
            positions = sorted(set(round(value, 8) for value in positions))
            if not positions:
                raise ValueError(f"Aucune position gauche/droite définie pour le passe-câble de la pièce {index}.")
            if min(pass_width, pass_height) <= 0:
                raise ValueError(f"Dimensions de passe-câble invalides pour la pièce {index}.")
            for source_y in positions:
                if rotated:
                    cx, cy = source_y, source_width - front_distance
                    draw_width, draw_height = pass_height, pass_width
                else:
                    cx, cy = front_distance, source_y
                    draw_width, draw_height = pass_width, pass_height
                if (cx - draw_width / 2 < -1e-6 or cy - draw_height / 2 < -1e-6
                        or cx + draw_width / 2 > w + 1e-6 or cy + draw_height / 2 > h + 1e-6):
                    raise ValueError(f"Passe-câble hors pièce {index} : vérifiez les dimensions et distances au centre.")
                if shape == "rond":
                    _cercle_r12(lines, cx, cy, diameter, "PASSE_CABLE")
                elif shape == "rectangle":
                    _rect_polyline_r12(lines, cx - draw_width / 2, cy - draw_height / 2,
                                       draw_width, draw_height, "PASSE_CABLE")
                else:
                    raise ValueError(f"Forme de passe-câble inconnue pour la pièce {index} : {shape}.")
        _ligne_dxf(lines, 0, "ENDBLK")
    _ligne_dxf(lines, 0, "ENDSEC")

    # ENTITIES : contour de feuille, insertions de blocs pièce, séparation CNC.
    _ligne_dxf(lines, 0, "SECTION"); _ligne_dxf(lines, 2, "ENTITIES")
    _rect_polyline_r12(lines, 0.0, 0.0, sheet.width, sheet.length, "FEUILLE")
    for block_name, insert_x, insert_y in block_inserts:
        _ligne_dxf(lines, 0, "INSERT"); _ligne_dxf(lines, 2, block_name); _ligne_dxf(lines, 8, "0")
        _ligne_dxf(lines, 10, f"{insert_x:.3f}"); _ligne_dxf(lines, 20, f"{insert_y:.3f}"); _ligne_dxf(lines, 30, "0.0")
        _ligne_dxf(lines, 41, "1.0"); _ligne_dxf(lines, 42, "1.0"); _ligne_dxf(lines, 43, "1.0"); _ligne_dxf(lines, 50, "0.0")
    if hasattr(sheet, "_cnc_cut_line_mm"):
        cut = float(sheet._cnc_cut_line_mm)
        _ligne_dxf(lines, 0, "LINE"); _ligne_dxf(lines, 8, "CNC_COUPE")
        if getattr(sheet, "_cnc_cut_axis", "Y") == "X":
            _ligne_dxf(lines, 10, f"{cut:.3f}"); _ligne_dxf(lines, 20, "0.0"); _ligne_dxf(lines, 30, "0.0")
            _ligne_dxf(lines, 11, f"{cut:.3f}"); _ligne_dxf(lines, 21, f"{sheet.length:.3f}"); _ligne_dxf(lines, 31, "0.0")
        else:
            _ligne_dxf(lines, 10, "0.0"); _ligne_dxf(lines, 20, f"{cut:.3f}"); _ligne_dxf(lines, 30, "0.0")
            _ligne_dxf(lines, 11, f"{sheet.width:.3f}"); _ligne_dxf(lines, 21, f"{cut:.3f}"); _ligne_dxf(lines, 31, "0.0")
    _ligne_dxf(lines, 0, "ENDSEC"); _ligne_dxf(lines, 0, "EOF")
    return "\r\n".join(lines) + "\r\n"


def generate_eps_for_sheet(sheet) -> str:
    """Contenu EPS 1:1 (mm) pour une feuille."""
    W = int(round(sheet.width))
    L = int(round(sheet.length))
    title = f"Feuille {sheet.sheet_index}"
    if getattr(sheet, "material", ""):
        title += f" - {sheet.material}"
        if sheet.thickness_mm:
            title += f" {sheet.thickness_mm:g} mm"
    # PostScript strings: ASCII only to be safe
    title_ps = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    lines = [
        "%!PS-Adobe-3.0 EPSF-3.0",
        "%%Creator: Application Nesting CNC",
        f"%%Title: {title_ps}",
        f"%%BoundingBox: 0 0 {W} {L}",
        "%%Pages: 1",
        "%%EndComments",
        "%%BeginSetup",
        f"{W} {L} @setpagesize",
        "%%EndSetup",
        "% contour feuille brute",
        "newpath 0 0 moveto",
        f"0 {L} lineto {W} {L} lineto {W} 0 lineto closepath",
        "1.5 setlinewidth 0 0 0 setrgbcolor stroke",
    ]
    if hasattr(sheet, "_cnc_cut_line_mm"):
        lines.extend([
            "% trait de separation CNC (calque logique CNC_COUPE)",
            "0.8 setlinewidth 1 0.35 0 setrgbcolor [8 4] 0 setdash",
            "newpath 0 " + f"{sheet._cnc_cut_line_mm:.3f}" + " moveto " +
                f"{W} {sheet._cnc_cut_line_mm:.3f}" + " lineto stroke",
            "[] 0 setdash",
        ])
    lines.extend([
        "% pièces",
        "0.3 setlinewidth 1 0 0 setrgbcolor",
    ])
    for pl in sheet.placements:
        x, y, w, h = pl["x"], pl["y"], pl["w"], pl["h"]
        lines.append("newpath")
        lines.append(f"{x:.3f} {y:.3f} moveto")
        lines.append(f"{x + w:.3f} {y:.3f} lineto")
        lines.append(f"{x + w:.3f} {y + h:.3f} lineto")
        lines.append(f"{x:.3f} {y + h:.3f} lineto closepath stroke")
    lines.append("showpage")
    lines.append("%%EOF")
    return "\n".join(lines)


def export_dxf_file(sheets: List, output_dir: str) -> List[str]:
    """Exporte un DXF R12 par feuille dans output_dir. Retourne les chemins.

    Écriture en BINAIRE avec CRLF (le contenu généré contient déjà des
    CRLF) et encodage ASCII strict : c'est ce qu'AutoCAD attend.
    """
    os.makedirs(output_dir, exist_ok=True)
    created = []
    for sheet in sheets:
        path = os.path.join(output_dir, sheet_filename(sheet, "dxf"))
        contenu = generate_dxf_for_sheet(sheet)
        with open(path, "wb") as f:
            f.write(contenu.encode("ascii", "replace"))
        created.append(path)
    return created


def export_eps_file(sheets: List, output_dir: str) -> List[str]:
    """Exporte un EPS par feuille dans output_dir. Retourne les chemins créés."""
    os.makedirs(output_dir, exist_ok=True)
    created = []
    for sheet in sheets:
        path = os.path.join(output_dir, sheet_filename(sheet, "eps"))
        with open(path, "w", encoding="utf-8") as f:
            f.write(generate_eps_for_sheet(sheet))
        created.append(path)
    return created
