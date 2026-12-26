"""Export PDF du nesting CNC (pur Python, aucune dépendance externe).

Contenu du document :
  1. Page de garde / résumé : titre, totaux, tableau de toutes les feuilles,
     puis tableau global des pièces (nom, largeur, hauteur, nombre).
  2. Une page par feuille :
     - plan à l'échelle adapté à la page, rectangles étiquetés avec
       nom de la pièce + dimensions (L x l) écrites DANS le rectangle,
     - tableau de la feuille : une ligne par pièce (nom, largeur, hauteur).
     - légende des rotations (90° / sens des fibres) et des couleurs.

Couleurs pastel stables par pièce (même logique que l'écran).
Tailles réelles en millimètres sur le plan (adaptées à la page A4/A3 paysage).
"""

import colorsys
import os
from collections import OrderedDict
from datetime import datetime

from dxf_eps_export import _slug

# --------------------------------------------------------------------------
# Palette Azure, alignée sur l'interface de l'application.
# --------------------------------------------------------------------------
FONDS_GRIS = (0.957, 0.969, 0.984)
TITRE_BG = (0.090, 0.412, 0.667)     # #1769AA
TITRE_TEXTE = (1.0, 1.0, 1.0)
ACCENT = (0.090, 0.412, 0.667)
ACCENT_CLAIR = (0.918, 0.941, 0.969)
GRIS_TEXTE = (0.090, 0.169, 0.302)
TEXTE_SECONDAIRE = (0.396, 0.459, 0.545)
GRIS_BORDURE = (0.847, 0.882, 0.925)
GRIS_ENTETE = (0.957, 0.969, 0.984)


def _couleur_piece(cle, cache):
    """Variantes de bleus pour chaque pièce dans le PDF."""
    if cle not in cache:
        n = len(cache)
        h = 0.58 + (n * 0.02 % 0.08)
        s = 0.25 + (n * 0.12 % 0.45)
        v = 0.95 - (n * 0.08 % 0.25)
        cache[cle] = colorsys.hsv_to_rgb(h, s, v)
    return cache[cle]


def _esc(texte):
    """Échappe une chaîne pour un littéral PDF (:, (, ) \\)."""
    t = str(texte)
    t = t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    # Caractères hors Latin-1 -> '?' (Helvetica standard)
    return t.encode("latin-1", "replace").decode("latin-1")


def _fmt(v):
    return f"{v:g}"


# --------------------------------------------------------------------------
# Petit générateur PDF minimal (pages, texte, rectangles, lignes)
# --------------------------------------------------------------------------
class _Pdf:
    PAGE = {  # nom -> (largeur_pt, hauteur_pt) paysage
        "A4": (841.89, 595.28),
        "A3": (1190.55, 841.89),
    }

    def __init__(self, format_page="A4"):
        self.w, self.h = self.PAGE.get(format_page, self.PAGE["A4"])
        self.pages = []          # liste de listes de lignes de contenu
        self._cur = None
        self._police_courante = None

    # -- pages ---------------------------------------------------------------
    def nouvelle_page(self):
        self._cur = []
        self.pages.append(self._cur)
        self._police_courante = None
        return self._cur

    # -- primitives ----------------------------------------------------------
    def _police(self, nom, taille):
        cle = (nom, round(taille, 1))
        if cle != self._police_courante:
            self._police_courante = cle
            self._cur.append(f"/F{nom} {taille:.1f} Tf")

    def texte(self, x, y, s, police="R", taille=10, couleur=(0, 0, 0)):
        self._police(police, taille)
        r, g, b = couleur
        self._cur.append(f"{r:.3f} {g:.3f} {b:.3f} rg")
        self._cur.append(f"BT {x:.2f} {y:.2f} Td ({_esc(s)}) Tj ET")

    def texte_centre(self, x_centre, y, s, police="R", taille=10, couleur=(0, 0, 0)):
        """Centrage approximatif : largeur ≈ 0.52 * taille * nb_caractères."""
        larg = 0.52 * taille * max(len(str(s)), 1)
        self.texte(x_centre - larg / 2, y, s, police, taille, couleur)

    def rect(self, x, y, w, h, remplissage=None, bordure=GRIS_BORDURE, epaisseur=0.7):
        ops = []
        if remplissage is None:
            ops.append(f"{1:.3f} {1:.3f} {1:.3f} rg")
        else:
            r, g, b = remplissage
            ops.append(f"{r:.3f} {g:.3f} {b:.3f} rg")
        if bordure is not None:
            br, bg, bb = bordure
            ops.append(f"{br:.3f} {bg:.3f} {bb:.3f} RG")
        ops.append(f"{epaisseur:.2f} w")
        ops.append(f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re B" if bordure else
                   f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re f")
        self._cur.extend(ops)

    def ligne(self, x1, y1, x2, y2, couleur=GRIS_BORDURE, epaisseur=0.6):
        r, g, b = couleur
        self._cur.append(f"{r:.3f} {g:.3f} {b:.3f} RG {epaisseur:.2f} w "
                         f"{x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S")

    # -- sérialisation -------------------------------------------------------
    def enregistrer(self, chemin):
        objets = []  # (numéro, contenu) — on reconstruit proprement ci-dessous

        def ajouter(contenu):
            objets.append(contenu if isinstance(contenu, bytes)
                          else contenu.encode("latin-1", "replace"))
            return len(objets)  # numéro d'objet (base 1)

        # Réservations : 1 = catalogue, 2 = pages, 3.. = polices + pages contenu
        objets.append(b"")  # 1 catalogue (rempli à la fin)
        objets.append(b"")  # 2 pages (idem)
        polices = {nom: ajouter(
            f"<< /Type /Font /Subtype /Type1 /BaseFont /{base} "
            f"/Encoding /WinAnsiEncoding >>")
            for nom, base in (("R", "Helvetica"), ("B", "Helvetica-Bold"),
                              ("I", "Helvetica-Oblique"))}

        refs_pages = []
        for page in self.pages:
            contenu = "\n".join(page).encode("latin-1", "replace")
            ref_contenu = ajouter(b"<< /Length %d >>\nstream\n%s\nendstream"
                                  % (len(contenu), contenu))
            ref_page = ajouter(
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {self.w:.2f} {self.h:.2f}] "
                f"/Resources << /Font << /FR {polices['R']} 0 R /FB {polices['B']} 0 R "
                f"/FI {polices['I']} 0 R >> >> /Contents {ref_contenu} 0 R >>")
            refs_pages.append(ref_page)

        objets[1] = ("<< /Type /Pages /Kids [%s] /Count %d >>"
                     % (" ".join(f"{r} 0 R" for r in refs_pages),
                        len(refs_pages))).encode("latin-1")
        objets[0] = b"<< /Type /Catalog /Pages 2 0 R >>"

        # Écriture avec table des offsets
        sortie = bytearray(b"%PDF-1.4\n% \xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, contenu in enumerate(objets, start=1):
            offsets.append(len(sortie))
            sortie += f"{i} 0 obj\n".encode("latin-1")
            sortie += contenu + b"\nendobj\n"
        debut_xref = len(sortie)
        n = len(objets)
        sortie += f"xref\n0 {n + 1}\n".encode("latin-1")
        sortie += b"0000000000 65535 f \n"
        for off in offsets:
            sortie += f"{off:010d} 00000 n \n".encode("latin-1")
        sortie += (f"trailer\n<< /Size {n + 1} /Root 1 0 R >>\n"
                   f"startxref\n{debut_xref}\n%%EOF\n").encode("latin-1")
        with open(chemin, "wb") as f:
            f.write(sortie)
        return chemin


# --------------------------------------------------------------------------
# Mise en page
# --------------------------------------------------------------------------
def _en_tete(pdf, titre, sous_titre=""):
    """Bandeau titre en haut de page + filet accent."""
    pdf.rect(0, pdf.h - 46, pdf.w, 46, remplissage=TITRE_BG, bordure=None)
    pdf.texte(28, pdf.h - 30, titre, police="B", taille=15, couleur=TITRE_TEXTE)
    if sous_titre:
        pdf.texte(28, pdf.h - 43, sous_titre, police="R", taille=9,
                  couleur=(0.918, 0.941, 0.969))
    pdf.rect(0, pdf.h - 49, pdf.w, 3, remplissage=ACCENT, bordure=None)
    return pdf.h - 62  # y de départ du contenu


def _pied(pdf, texte, numero_page):
    pdf.texte(28, 22, texte, police="R", taille=8, couleur=TEXTE_SECONDAIRE)
    pdf.texte_centre(pdf.w / 2, 22, f"Page {numero_page}", police="R", taille=8,
                     couleur=TEXTE_SECONDAIRE)


def _tronquer(texte, largeur_max_pt, taille):
    """Tronque un texte avec « … » pour qu'il tienne dans une cellule.
    Largeur estimée Helvetica ≈ 0.55 * taille par caractère."""
    t = str(texte)
    if largeur_max_pt <= 0:
        return ""
    max_car = int(largeur_max_pt / (0.55 * taille))
    if max_car <= 1:
        return "…" if max_car == 1 else ""
    if len(t) <= max_car:
        return t
    return t[:max_car - 1] + "…"

def _tableau(pdf, x, y_haut, colonnes, lignes, hauteurs=None, taille=9.5):
    """Dessine un tableau. colonnes = [(titre, largeur_pt, alignement 'l'/'c'/'r')].
    lignes = liste de listes de chaînes. Retourne le y du bas du tableau."""
    total_w = sum(c[1] for c in colonnes)
    hh = hauteurs or 16
    y = y_haut
    # En-tête
    pdf.rect(x, y - hh, total_w, hh, remplissage=ACCENT, bordure=None)
    cx = x
    for titre, larg, align in colonnes:
        tx = cx + 6 if align != "r" else cx + larg - 6 - 0.52 * taille * len(str(titre))
        if align == "c":
            tx = cx + larg / 2 - 0.52 * taille * len(str(titre)) / 2
        pdf.texte(tx, y - hh + 4.5, titre, police="B", taille=taille,
                  couleur=TITRE_TEXTE)
        cx += larg
    y -= hh
    for idx, ligne in enumerate(lignes):
        fond = GRIS_ENTETE if idx % 2 == 0 else (1.0, 1.0, 1.0)
        pdf.rect(x, y - hh, total_w, hh, remplissage=fond)
        cx = x
        for val, (_titre, larg, align) in zip(ligne, colonnes):
            # Tronquer pour que le texte ne déborde JAMAIS sur la colonne suivante
            s = _tronquer(str(val), larg - 12, taille)
            tx = cx + 6
            if align == "r":
                tx = cx + larg - 6 - 0.52 * taille * len(s)
            elif align == "c":
                tx = cx + larg / 2 - 0.26 * taille * len(s)
            pdf.texte(tx, y - hh + 4.5, s, police="R", taille=taille,
                      couleur=GRIS_TEXTE)
            cx += larg
        y -= hh
        if y < 70:  # plus de place : on coupe (suite gérée par l'appelant si besoin)
            break
    return y


def _cle_piece(pl):
    return (pl["panel_id"], round(pl["w"], 3), round(pl["h"], 3),
            bool(pl.get("rotated")), bool(pl.get("grain_locked")))


def _etiquette_piece(pl):
    """Texte complet d'une pièce pour le tableau / la légende."""
    extra = ""
    if pl.get("grain_locked"):
        extra = " (sens fibres)"
    elif pl.get("rotated"):
        extra = " (tournée 90°)"
    return f"{pl['panel_id']} — {_fmt(pl['w'])} x {_fmt(pl['h'])} mm{extra}"


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------
def _page_resume(pdf, sheets, stats, cache_couleurs):
    y = _en_tete(pdf, "Plan de découpe CNC — Récapitulatif",
                 f"Généré le {stats['date']}  ·  Marges et espacements inclus dans le calcul")
    marge = 28
    usable_w = pdf.w - 2 * marge

    # Cartouches totaux
    y -= 8
    boites = [
        ("Feuilles totales", str(len(sheets))),
        ("Pièces placées", f"{stats['placees']} / {stats['demandees']}"),
        ("Rendement moyen", f"{stats['rendement_moyen']:.1f} %"),
        ("Chutes (approx.)", f"{stats['chutes']:.2f} m²"),
    ]
    larg_boite = usable_w / len(boites)
    for i, (libelle, valeur) in enumerate(boites):
        bx = marge + i * larg_boite
        pdf.rect(bx + 4, y - 44, larg_boite - 8, 44, remplissage=ACCENT_CLAIR,
                 bordure=GRIS_BORDURE)
        pdf.texte(bx + 12, y - 18, libelle, police="B", taille=9, couleur=ACCENT)
        pdf.texte(bx + 12, y - 36, valeur, police="B", taille=15, couleur=TITRE_BG)
    y -= 58

    # --- Tableau des feuilles ---
    pdf.texte(marge, y, "Feuilles (une page détaillée par feuille dans ce document)",
              police="B", taille=12, couleur=TITRE_BG)
    y -= 8
    cols = [("N°", 34, "c"), ("Matériau", 190, "l"), ("Épaisseur", 80, "c"),
            ("Taille feuille (mm)", 150, "c"), ("Pièces", 70, "c"),
            ("Rendement", 95, "r"), ("Chute (m²)", 85, "r")]
    lignes = []
    for s in sheets:
        mat = s.material or "—"
        ep = f"{_fmt(s.thickness_mm)} mm" if s.thickness_mm else "—"
        lignes.append([str(s.sheet_index), mat, ep,
                       f"{_fmt(s.width)} x {_fmt(s.length)}",
                       str(len(s.placements)),
                       f"{s.efficiency_pct:.1f} %",
                       f"{(s.total_area - s.used_area) / 1e6:.3f}"])
    reste = _tableau(pdf, marge, y, cols, lignes)
    y = reste - 20

    return y


def _page_feuille(pdf, sheet, cache_couleurs, margin_mm, numero_page_globale, total_pages):
    titre = f"Feuille {sheet.sheet_index}"
    if sheet.material:
        titre += f" — {sheet.material}"
        if sheet.thickness_mm:
            titre += f" ({_fmt(sheet.thickness_mm)} mm)"
    sous = (f"Taille débitée : {_fmt(sheet.width)} x {_fmt(sheet.length)} mm  ·  "
            f"{len(sheet.placements)} pièce(s)  ·  rendement {sheet.efficiency_pct:.1f} %")
    if hasattr(sheet, "_cnc_cut_line_mm"):
        sous += f"  ·  Trait de coupe CNC : {_fmt(sheet._cnc_cut_line_mm)} mm"
    y_top = _en_tete(pdf, titre, sous)
    marge = 28

    # --- Plan (à gauche, ~55% de la largeur : le tableau a plus de place) ---
    plan_x0, plan_y0 = marge, 90          # coin bas-gauche du plan
    plan_w = (pdf.w - 2 * marge) * 0.55
    plan_h = y_top - plan_y0 - 16
    echelle = min(plan_w / sheet.width, plan_h / sheet.length)
    dw, dh = sheet.width * echelle, sheet.length * echelle
    ox = plan_x0 + (plan_w - dw) / 2
    oy = plan_y0 + (plan_h - dh) / 2

    # Fond feuille + marges
    pdf.rect(ox, oy, dw, dh, remplissage=FONDS_GRIS, bordure=TITRE_BG, epaisseur=1.2)
    if hasattr(sheet, "_cnc_cut_line_mm"):
        # Trait CNC dédié, rouge/orange et discontinu pour le distinguer du contour.
        y_cut = oy + sheet._cnc_cut_line_mm * echelle
        pdf._cur.extend([
            "1.000 0.350 0.000 RG", "1.4 w", "[5 3] 0 d",
            f"{ox:.2f} {y_cut:.2f} m {ox + dw:.2f} {y_cut:.2f} l S",
            "[] 0 d",
        ])
        pdf.texte(ox + dw - 2, y_cut + 3,
                  f"COUPE CNC {sheet._cnc_cut_line_mm:g} mm",
                  police="B", taille=7, couleur=(0.75, 0.20, 0.02))
    if margin_mm and margin_mm > 0:
        mx = ox + margin_mm * echelle
        my = oy + margin_mm * echelle
        pdf.rect(mx, my, dw - 2 * margin_mm * echelle, dh - 2 * margin_mm * echelle,
                 remplissage=None, bordure=ACCENT, epaisseur=0.5)

    # Pièces (regroupées pour l'ordre d'affichage)
    for pl in sheet.placements:
        px = ox + pl["x"] * echelle
        py = oy + pl["y"] * echelle
        pw = pl["w"] * echelle
        ph = pl["h"] * echelle
        cle = _cle_piece(pl)
        fond = cache_couleurs.get(cle) or FONDS_GRIS
        pdf.rect(px, py, pw, ph, remplissage=fond, bordure=GRIS_BORDURE,
                 epaisseur=0.7)
        # Texte DANS le rectangle
        if pw > 34 and ph > 26:
            taille_txt = 8.5 if pw > 70 else 7.5
            nom_court = str(pl["panel_name"] or pl["panel_id"])
            if len(nom_court) > 26:
                nom_court = nom_court[:25] + "…"
            dims = f"{_fmt(pl['w'])} x {_fmt(pl['h'])}"
            if pl.get("grain_locked"):
                dims += " · fibres"
            elif pl.get("rotated"):
                dims += " · 90°"
            cy = py + ph / 2
            pdf.texte_centre(px + pw / 2, cy + 3, nom_court, police="B",
                             taille=taille_txt, couleur=GRIS_TEXTE)
            pdf.texte_centre(px + pw / 2, cy - 9, dims, police="R",
                             taille=taille_txt - 0.5, couleur=GRIS_TEXTE)
        elif pw > 22 and ph > 14:
            pdf.texte_centre(px + pw / 2, py + ph / 2 - 3,
                             f"{_fmt(pl['w'])}x{_fmt(pl['h'])}", police="R",
                             taille=6.5, couleur=GRIS_TEXTE)

    # Cote largeur sous le plan
    pdf.texte_centre(ox + dw / 2, oy - 12, f"{_fmt(sheet.width)} mm",
                     police="R", taille=9, couleur=GRIS_TEXTE)
    # Cote longueur à gauche (verticale, texte horizontal tourné non dispo : on l'écrit en bas à gauche)
    pdf.texte(plan_x0, plan_y0 + plan_h - 2, f"{_fmt(sheet.length)} mm",
              police="R", taille=9, couleur=GRIS_TEXTE)

    # --- Tableau de la feuille (à droite) ---
    tx = marge + plan_w + 14
    tw = pdf.w - marge - tx
    y = y_top - 4
    pdf.texte(tx, y, "Pièces de cette feuille", police="B", taille=12, couleur=TITRE_BG)
    y -= 8
    cols = [("Nom de la pièce", tw - 168, "l"), ("Larg.", 58, "r"),
            ("Haut.", 58, "r"), ("Nbre", 52, "c")]
    # Regroupement par pièce identique sur cette feuille
    ordre = OrderedDict()
    for pl in sheet.placements:
        cle = _cle_piece(pl)
        if cle not in ordre:
            ordre[cle] = [pl, 0]
        ordre[cle][1] += 1
    lignes = []
    for (nom, w, h, rot, grain), (pl0, nb) in ordre.items():
        suffixe = " (fibres)" if grain else (" (90°)" if rot else "")
        lignes.append([f"{nom}{suffixe}", f"{w:g}", f"{h:g}", str(nb)])
    y = _tableau(pdf, tx, y, cols, lignes, taille=9)

    # Légende sous le tableau
    y -= 14
    pdf.texte(tx, y, "Légende", police="B", taille=10, couleur=TITRE_BG)
    y -= 14
    pdf.rect(tx, y - 3, 12, 12, remplissage=FONDS_GRIS,
             bordure=ACCENT)
    pdf.texte(tx + 18, y, "Contour = marges de la feuille", police="R", taille=8.5,
              couleur=GRIS_TEXTE)
    y -= 16
    pdf.texte(tx, y, "« fibres » = sens des fibres imposé (col. 10 = 1)", police="R",
              taille=8.5, couleur=GRIS_TEXTE)
    y -= 14
    pdf.texte(tx, y, "« 90° » = pièce tournée à 90°", police="R", taille=8.5,
              couleur=GRIS_TEXTE)
    y -= 22
    pdf.texte(tx, y, "Couleur par nom de pièce (voir plan).", police="I", taille=8.5,
              couleur=TEXTE_SECONDAIRE)

    return y


# --------------------------------------------------------------------------
# API publique
# --------------------------------------------------------------------------
def build_pdf_data(sheets, panels=None):
    """Prépare les statistiques et les couleurs (utilisé par l'export)."""
    sheets = list(sheets or [])
    demandees = sum(p.quantity for p in panels) if panels else sum(
        len(s.placements) for s in sheets)
    placees = sum(len(s.placements) for s in sheets)
    rendement = (sum(s.efficiency_pct for s in sheets) / len(sheets)) if sheets else 0.0
    chutes = sum(max(s.total_area - s.used_area, 0) for s in sheets) / 1e6
    stats = {
        "date": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "demandees": demandees,
        "placees": placees,
        "rendement_moyen": rendement,
        "chutes": chutes,
    }
    cache = {}
    for s in sheets:
        for pl in s.placements:
            cle = _cle_piece(pl)
            if cle not in cache:
                cache[cle] = _couleur_piece(cle, cache)
    return stats, cache


def export_pdf_file(filepath, sheets, material_settings_map=None, panels=None):
    """Génère le PDF complet dans `filepath`. Retourne le chemin créé.

    material_settings_map : {(matériau, épaisseur): {margin, ...}} pour la
    marge propre à chaque feuille (optionnel).
    """
    sheets = list(sheets or [])
    stats, cache = build_pdf_data(sheets, panels)

    pdf = _Pdf("A4")
    pdf.nouvelle_page()
    _page_resume(pdf, sheets, stats, cache)
    _pied(pdf, "Plan de découpe CNC — Application Nesting", 1)

    numero = 1
    for sheet in sheets:
        numero += 1
        cle = (sheet.material or "?", float(sheet.thickness_mm or 0))
        margin_mm = 15.0
        if material_settings_map:
            cfg = (material_settings_map.get(cle)
                   or material_settings_map.get(cle[0]) or {})
            margin_mm = float(cfg.get("margin", cfg.get("margin_mm", 15.0)))
        pdf.nouvelle_page()
        _page_feuille(pdf, sheet, cache, margin_mm, numero, 1 + len(sheets))
        _pied(pdf, f"Feuille {sheet.sheet_index}"
                   + (f" — {sheet.material}" if sheet.material else ""), numero)

    os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
    pdf.enregistrer(filepath)
    return filepath


def nom_fichier_pdf(sheets):
    """Nom par défaut du PDF : premier matériau + nombre de feuilles."""
    if sheets:
        base = _slug(sheets[0].material or "nesting")
        return f"{base}_plan_decoupe_{len(sheets)}_feuilles.pdf"
    return "plan_decoupe.pdf"
