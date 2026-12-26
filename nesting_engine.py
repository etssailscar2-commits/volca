"""Moteur de nesting 2D optimisé pour CNC utilisant l'algorithme des Rectangles Libres (MaxRects).

Ce moteur remplace l'ancienne logique d'étagères par une gestion dynamique
des zones vides, permettant un remplissage beaucoup plus dense des feuilles.
"""

from typing import List, Dict, Any, Tuple


class SheetLayout:
    """Représente une feuille de matériau avec ses pièces placées."""
    def __init__(self, sheet_index: int, width: float, length: float, material: str = "", thickness_mm: float = 0.0):
        self.sheet_index = sheet_index
        self.width = width
        self.length = length
        self.material = material or ""
        self.thickness_mm = thickness_mm or 0.0
        self.placements: List[Dict[str, Any]] = []
        self.forcee = False
        # Liste des rectangles libres (x, y, w, h) à l'intérieur des marges
        self.free_rects: List[Tuple[float, float, float, float]] = []

    @property
    def used_area(self) -> float:
        return sum(p["w"] * p["h"] for p in self.placements)

    @property
    def total_area(self) -> float:
        return self.width * self.length

    @property
    def efficiency_pct(self) -> float:
        if self.total_area <= 0:
            return 0.0
        return (self.used_area / self.total_area) * 100.0

    def _get_label(self) -> str:
        parts = []
        if self.material:
            parts.append(self.material)
        if self.thickness_mm:
            parts.append(f"{self.thickness_mm:g} mm")
        # Utiliser la valeur personnalisée si définie (pour OptiCut)
        if getattr(self, "_label_value", None):
            return self._label_value
        return " — ".join(parts)

    @property
    def label(self) -> str:
        return self._get_label()

    @label.setter
    def label(self, value: str):
        # Permettre la modification de label (nécessaire pour OptiCut)
        # On stocke la valeur dans un attribut privé
        self._label_value = value


def _make_item(p) -> dict:
    return {
        "panel_id": getattr(p, "id", "P"),
        "name": getattr(p, "name", getattr(p, "id", "P")),
        "width": float(getattr(p, "width_mm", 0)),
        "height": float(getattr(p, "height_mm", 0)),
        "material": getattr(p, "material", None) or "",
        "thickness_mm": float(getattr(p, "thickness_mm", 0) or 0),
        "grain_locked": bool(getattr(p, "grain_locked", False)),
        "furniture": getattr(p, "furniture", None) or "",
        "operation_code": getattr(p, "operation_code", "") or "",
        "cable_pass_enabled": bool(getattr(p, "cable_pass_enabled", False)),
        "cable_pass_shape": getattr(p, "cable_pass_shape", "Rond") or "Rond",
        "cable_pass_diameter_mm": float(getattr(p, "cable_pass_diameter_mm", 0) or 0),
        "cable_pass_width_mm": float(getattr(p, "cable_pass_width_mm", 0) or 0),
        "cable_pass_height_mm": float(getattr(p, "cable_pass_height_mm", 0) or 0),
        "cable_pass_left": bool(getattr(p, "cable_pass_left", False)),
        "cable_pass_right": bool(getattr(p, "cable_pass_right", False)),
        "cable_pass_front_mm": float(getattr(p, "cable_pass_front_mm", 0) or 0),
        "cable_pass_side_mm": float(getattr(p, "cable_pass_side_mm", 0) or 0),
        "cable_pass_center_front": bool(getattr(p, "cable_pass_center_front", False)),
        "cable_pass_center_left": bool(getattr(p, "cable_pass_center_left", False)),
        "dxf_contour": (list(getattr(p, "dxf_contour", None))
                        if getattr(p, "dxf_contour", None) else None),
    }


def _ajouter_pieces_non_placees(destination, key, items):
    destination.extend(
        {
            "panel_id": item["panel_id"],
            "panel_name": item["name"],
            "w": item["width"],
            "h": item["height"],
            "material": key[0],
            "thickness_mm": key[1],
            "grain_locked": item["grain_locked"],
        }
        for item in items
    )


def _candidate_orientations(item, sheet_width, sheet_length, allow_rotation):
    pw, ph = item["width"], item["height"]
    if item["grain_locked"]:
        return [(pw, ph, False)]
    cands = [(pw, ph, False)]
    if allow_rotation:
        cands.append((ph, pw, True))
    return cands


def _split_free_rect(rect, used_x, used_y, used_w, used_h, gap):
    """Découpe UN rectangle libre autour de la pièce placée (avec gap).

    Produit jusqu'à 4 petits rectangles : à gauche, à droite, en bas,
    en haut de la pièce, tous contenus dans le rectangle d'origine.
    """
    rx, ry, rw, rh = rect
    x1, y1 = used_x, used_y
    x2, y2 = used_x + used_w + gap, used_y + used_h + gap
    rx2, ry2 = rx + rw, ry + rh
    out = []
    # Gauche
    if x1 > rx:
        out.append((rx, ry, x1 - rx, rh))
    # Droite
    if x2 < rx2:
        out.append((x2, ry, rx2 - x2, rh))
    # Bas
    if y1 > ry:
        out.append((rx, ry, rw, y1 - ry))
    # Haut
    if y2 < ry2:
        out.append((rx, y2, rw, ry2 - y2))
    return [(x, y, w, h) for (x, y, w, h) in out if w > 0.5 and h > 0.5]


def _rect_intersecte(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (ax + aw <= bx or bx + bw <= ax or ay + ah <= by or by + bh <= ay)


def _respecte_ecartement(sheet, x, y, width, height, gap):
    """Vérifie l'écartement minimum entre une pièce et toutes celles posées."""
    for placed in sheet.placements:
        separated = (
            x + width + gap <= placed["x"] + 1e-9
            or placed["x"] + placed["w"] + gap <= x + 1e-9
            or y + height + gap <= placed["y"] + 1e-9
            or placed["y"] + placed["h"] + gap <= y + 1e-9
        )
        if not separated:
            return False
    return True


def _place_and_prune(sheet, item, rx, ry, w, h, rot, gap):
    """Place la pièce sur la feuille et met à jour les zones libres
    (vrai MaxRects) : tout rectangle libre qui intersecte la pièce
    placée (gap inclus) est découpé autour d'elle ; les rectangles
    complètement contenus dans un autre sont supprimés."""
    sheet.placements.append({
        "panel_id": item["panel_id"], "panel_name": item["name"],
        "x": rx, "y": ry, "w": w, "h": h, "rotated": rot,
        "material": item["material"], "thickness_mm": item["thickness_mm"],
        "grain_locked": item["grain_locked"], "furniture": item["furniture"],
        "operation_code": item.get("operation_code", ""),
        "cable_pass_enabled": item.get("cable_pass_enabled", False),
        "cable_pass_shape": item.get("cable_pass_shape", "Rond"),
        "cable_pass_diameter_mm": item.get("cable_pass_diameter_mm", 0),
        "cable_pass_width_mm": item.get("cable_pass_width_mm", 0),
        "cable_pass_height_mm": item.get("cable_pass_height_mm", 0),
        "cable_pass_left": item.get("cable_pass_left", False),
        "cable_pass_right": item.get("cable_pass_right", False),
        "cable_pass_front_mm": item.get("cable_pass_front_mm", 0),
        "cable_pass_side_mm": item.get("cable_pass_side_mm", 0),
        "cable_pass_center_front": item.get("cable_pass_center_front", False),
        "cable_pass_center_left": item.get("cable_pass_center_left", False),
        "dxf_contour": (list(item.get("dxf_contour"))
                        if item.get("dxf_contour") else None),
    })
    nouveaux = []
    for rect in sheet.free_rects:
        if _rect_intersecte(rect, (rx, ry, w + gap, h + gap)):
            nouveaux.extend(_split_free_rect(rect, rx, ry, w, h, gap))
        else:
            nouveaux.append(rect)
    # Nettoyage : supprimer les doublons et les rectangles contenus dans un autre
    propres = []
    for a in nouveaux:
        contenu = False
        for b in nouveaux:
            if a is b:
                continue
            if (b[0] <= a[0] and b[1] <= a[1]
                    and a[0] + a[2] <= b[0] + b[2] + 0.001
                    and a[1] + a[3] <= b[1] + b[3] + 0.001):
                contenu = True
                break
        if not contenu and a not in propres:
            propres.append(a)
    sheet.free_rects = propres


# ──────────────────────────────────────────────────────────────────────────────
# Utilitaire : évaluation de la fragmentation des chutes
# ──────────────────────────────────────────────────────────────────────────────

def _eval_fragmentation(sheet: SheetLayout, rx: float, ry: float, w: float, h: float, gap: float) -> tuple:
    """
    Évalue la qualité d'un placement pour la consolidation des chutes.

    Retourne un score (plus bas = meilleur) basé sur :
    - nb_rects_restants : nombre de rectangles libres restants (moins = mieux)
    - max_free_area : surface du plus grand rectangle libre restant (plus = mieux)
    - total_free_area : surface totale libre restante (plus = mieux pour consolidation)
    """
    # Simuler le placement pour évaluer les rectangles libres résultants
    # On calcule les nouveaux rectangles libres sans les appliquer vraiment
    nouveaux = []
    for rect in sheet.free_rects:
        if _rect_intersecte(rect, (rx, ry, w + gap, h + gap)):
            nouveaux.extend(_split_free_rect(rect, rx, ry, w, h, gap))
        else:
            nouveaux.append(rect)
    # Nettoyage : supprimer les rectangles contenus dans d'autres
    propres = []
    for a in nouveaux:
        contenu = False
        for b in nouveaux:
            if a is b:
                continue
            if (b[0] <= a[0] and b[1] <= a[1]
                    and a[0] + a[2] <= b[0] + b[2] + 0.001
                    and a[1] + a[3] <= b[1] + b[3] + 0.001):
                contenu = True
                break
        if not contenu and a not in propres:
            propres.append(a)

    nb_rects = len(propres)
    max_free = max((r[2] * r[3] for r in propres), default=0.0)
    total_free = sum(r[2] * r[3] for r in propres)

    # Score : moins de rectangles, plus grand rectangle libre, plus de surface libre
    # On pénalise la fragmentation (beaucoup de petits rectangles)
    return (nb_rects, -max_free, -total_free)


def _executer_placement_lot(
    sheet_width: float,
    sheet_length: float,
    items_to_place: List[dict],
    kerf: float,
    spacing: float,
    margin: float,
    allow_rotation: bool,
    start_index: int,
    fill_direction: str,
    consolidate_waste: bool = True,
    max_sheets: int | None = None,
) -> List[SheetLayout]:
    """Exécute un placement MaxRects pur pour une liste d'items déjà triée."""
    gap = kerf + spacing
    sheets: List[SheetLayout] = []
    non_placees = []

    for item_index, item in enumerate(items_to_place):
        if item["width"] <= 0 or item["height"] <= 0:
            non_placees.append(item)
            continue
        orientations = _candidate_orientations(item, sheet_width, sheet_length, allow_rotation)
        best_choice = None
        for sheet in sheets:
            for i, rect in enumerate(sheet.free_rects):
                rx, ry, rw, rh = rect
                for (w, h, rot) in orientations:
                    if (w > rw or h > rh
                            or not _respecte_ecartement(sheet, rx, ry, w, h, gap)):
                        continue
                    leftover_w = rw - w
                    leftover_h = rh - h
                    frag_score = (
                        _eval_fragmentation(sheet, rx, ry, w, h, gap)
                        if consolidate_waste else (0, 0.0, 0.0)
                    )
                    position_score = (rx, ry) if fill_direction == "vertical" else (ry, rx)
                    score = (
                        min(leftover_w, leftover_h),
                        max(leftover_w, leftover_h),
                        rw * rh - w * h,
                        frag_score[0],
                        frag_score[1],
                        *position_score,
                        sheet.sheet_index,
                        rot,
                    )
                    if best_choice is None or score < best_choice[0]:
                        best_choice = (score, sheet, i, rx, ry, w, h, rot)

        if best_choice is not None:
            _score, sheet, _free_index, rx, ry, w, h, rot = best_choice
            _place_and_prune(sheet, item, rx, ry, w, h, rot, gap)
            continue

        if max_sheets is not None and len(sheets) >= max_sheets:
            non_placees.extend(items_to_place[item_index:])
            break

        valid_orient = next(
            ((w, h, rot) for w, h, rot in orientations
             if w <= sheet_width - 2 * margin and h <= sheet_length - 2 * margin),
            None)
        if valid_orient is None:
            non_placees.append(item)
            continue
        w, h, rot = valid_orient
        new_sheet = SheetLayout(start_index + len(sheets), sheet_width, sheet_length,
                                material=item["material"], thickness_mm=item["thickness_mm"])
        useful_w = sheet_width - 2 * margin
        useful_h = sheet_length - 2 * margin
        new_sheet.free_rects.append((margin, margin, useful_w, useful_h))
        _place_and_prune(new_sheet, item, margin, margin, w, h, rot, gap)
        sheets.append(new_sheet)

    _executer_placement_lot.dernieres_non_placees = non_placees
    return sheets


def nest_panels_multi_sheet(
    sheet_width: float,
    sheet_length: float,
    panels: List[Any],
    kerf: float = 3.0,
    spacing: float = 8.0,
    margin: float = 15.0,
    allow_rotation: bool = True,
    start_index: int = 1,
    fill_direction: str = "horizontal",
) -> List[SheetLayout]:
    """Algorithme MaxRects avec essais de tri et score Best Short Side Fit.

    Teste 4 stratégies de tri des pièces en arrière-plan (surface, grand côté,
    petit côté, périmètre) et conserve automatiquement celle qui produit
    le moins de feuilles (et le meilleur rendement en cas d'égalité).
    """
    items_to_place = []
    for p in panels:
        qty = int(getattr(p, "quantity", 1) or 1)
        item = _make_item(p)
        for _ in range(qty):
            items_to_place.append(dict(item))

    # 4 stratégies de tri industrielles
    strategies = [
        lambda x: x["width"] * x["height"],                     # 1. Surface
        lambda x: max(x["width"], x["height"]),                 # 2. Grand côté
        lambda x: min(x["width"], x["height"]),                 # 3. Petit côté
        lambda x: 2 * (x["width"] + x["height"]),               # 4. Périmètre
    ]

    meilleures_feuilles = []
    meilleures_non_placees = []
    meilleur_score = None

    for strat in strategies:
        # Trier selon la stratégie courante (décroissant)
        lot_trie = sorted(items_to_place, key=strat, reverse=True)
        candidates = _executer_placement_lot(
            sheet_width, sheet_length, lot_trie,
            kerf, spacing, margin, allow_rotation, start_index, fill_direction
        )
        non_placees = list(_executer_placement_lot.dernieres_non_placees)
        nb_f = len(candidates)
        rend = sum(s.efficiency_pct for s in candidates) / nb_f if nb_f > 0 else 0.0

        score = (len(non_placees), nb_f, -rend)
        if meilleur_score is None or score < meilleur_score:
            meilleur_score = score
            meilleures_feuilles = candidates
            meilleures_non_placees = non_placees

    # Post-traitement : fusionner les chutes adjacentes sur toutes les feuilles
    if meilleures_feuilles:
        for sheet in meilleures_feuilles:
            _merge_adjacent_free_rects(sheet)

    nest_panels_multi_sheet.dernieres_non_placees = meilleures_non_placees
    return meilleures_feuilles


def _merge_adjacent_free_rects(sheet: SheetLayout, tol: float = 1.0) -> int:
    """
    Fusionne les rectangles libres adjacents (touchants) pour consolider les chutes.

    Retourne le nombre de fusions effectuées.
    """
    merged = True
    total_merged = 0
    while merged:
        merged = False
        new_rects = []
        used = set()

        for i, a in enumerate(sheet.free_rects):
            if i in used:
                continue
            ax, ay, aw, ah = a
            # Chercher un rectangle adjacent (touchant)
            found = False
            for j, b in enumerate(sheet.free_rects):
                if i == j or j in used:
                    continue
                bx, by, bw, bh = b

                # Adjacents horizontalement (même Y, même hauteur, touchants en X)
                if abs(ay - by) < tol and abs(ah - bh) < tol:
                    if abs(ax + aw - bx) < tol:  # a à gauche de b
                        new_rects.append((ax, ay, aw + bw, ah))
                        used.add(i)
                        used.add(j)
                        merged = True
                        total_merged += 1
                        found = True
                        break
                    if abs(bx + bw - ax) < tol:  # b à gauche de a
                        new_rects.append((bx, by, bw + aw, bh))
                        used.add(i)
                        used.add(j)
                        merged = True
                        total_merged += 1
                        found = True
                        break

                # Adjacents verticalement (même X, même largeur, touchants en Y)
                if abs(ax - bx) < tol and abs(aw - bw) < tol:
                    if abs(ay + ah - by) < tol:  # a au-dessus de b
                        new_rects.append((ax, ay, aw, ah + bh))
                        used.add(i)
                        used.add(j)
                        merged = True
                        total_merged += 1
                        found = True
                        break
                    if abs(by + bh - ay) < tol:  # b au-dessus de a
                        new_rects.append((bx, by, bw, bh + ah))
                        used.add(i)
                        used.add(j)
                        merged = True
                        total_merged += 1
                        found = True
                        break

            if not found:
                new_rects.append(a)

        sheet.free_rects = new_rects

    return total_merged


TAILLES_DE_SECOURS = [
    (1220, 2440), (1240, 2800), (1210, 2500), (1220, 2800),
    (2070, 2800), (2030, 1520), (2500, 1250), (1220, 2050),
    (2800, 1240), (2800, 2070), (2440, 1220),
]

def piece_tient_sur_feuille(pw, ph, grain_locked, sheet_w, sheet_l, margin):
    dispo_w = sheet_w - 2 * margin
    dispo_l = sheet_l - 2 * margin
    if grain_locked:
        return pw <= dispo_w and ph <= dispo_l
    return (pw <= dispo_w and ph <= dispo_l) or (ph <= dispo_w and pw <= dispo_l)

def trouver_feuille_adaptee(pw, ph, grain_locked, margin, candidates_sizes):
    toutes = []
    vues = set()
    for t_raw in list(candidates_sizes or []) + TAILLES_DE_SECOURS:
        t = (float(t_raw[0]), float(t_raw[1]))
        if t not in vues:
            vues.add(t); toutes.append(t)
    admissibles = [t for t in toutes if piece_tient_sur_feuille(pw, ph, grain_locked, t[0], t[1], margin)]
    if admissibles:
        admissibles.sort(key=lambda t: t[0] * t[1])
        w, l = admissibles[0]
        is_new = (w, l) not in [(float(c[0]), float(c[1])) for c in (candidates_sizes or [])]
        return w, l, is_new
    return pw + 2 * margin, ph + 2 * margin, True


def nest_by_material_group_with_sizes(
    panels: List[Any],
    material_settings_map: Dict[Any, Dict[str, float]],
    kerf: float = 3.0,
    spacing: float = 8.0,
    margin: float = 15.0,
    allow_rotation: bool = True,
    fill_direction: str = "horizontal",
) -> List[SheetLayout]:
    nest_by_material_group_with_sizes.dernieres_non_placees = []
    groups: Dict[Any, List[Any]] = {}
    order = []
    for pp in panels:
        mat = getattr(pp, "material", None) or "?"
        thick = float(getattr(pp, "thickness_mm", 0) or 0)
        key = (mat, thick)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(pp)

    tailles_configurees = []
    for _k, _v in (material_settings_map or {}).items():
        if isinstance(_v, dict):
            _w = _v.get("width", _v.get("width_mm"))
            _l = _v.get("length", _v.get("length_mm"))
            if _w and _l:
                tailles_configurees.append((float(_w), float(_l)))

    all_sheets: List[SheetLayout] = []
    feuilles_forcees = []

    for key in order:
        ms = (material_settings_map.get(key) or material_settings_map.get("__TOUT__") or material_settings_map.get(key[0]) or {})
        def _v(*noms, defaut):
            for n in noms:
                if n in ms and ms[n] is not None:
                    return float(ms[n])
            return float(defaut)
        sheet_w = _v("width", "width_mm", defaut=1220.0)
        sheet_l = _v("length", "length_mm", defaut=2440.0)
        sheet_kerf = _v("kerf", "kerf_mm", defaut=kerf)
        sheet_spacing = _v("spacing", "spacing_mm", defaut=spacing)
        sheet_margin = _v("margin", "margin_mm", defaut=margin)

        lot_principal = []
        lot_force = []
        for pp in groups[key]:
            pw = float(getattr(pp, "width_mm", 0) or 0)
            ph = float(getattr(pp, "height_mm", 0) or 0)
            grain = bool(getattr(pp, "grain_locked", False))
            if piece_tient_sur_feuille(pw, ph, grain, sheet_w, sheet_l, sheet_margin):
                lot_principal.append(pp)
            else:
                res = trouver_feuille_adaptee(pw, ph, grain, sheet_margin, tailles_configurees)
                if res:
                    fw, fl, creee = res
                    lot_force.append((pp, fw, fl, creee))
                    feuilles_forcees.append((key, getattr(pp, "id", "?"), fw, fl, creee))
                else:
                    lot_principal.append(pp)

        sheets = nest_panels_multi_sheet(
            sheet_w, sheet_l, lot_principal,
            kerf=sheet_kerf, spacing=sheet_spacing, margin=sheet_margin,
            allow_rotation=allow_rotation, start_index=len(all_sheets) + 1,
            fill_direction=fill_direction,
        )
        _ajouter_pieces_non_placees(
            nest_by_material_group_with_sizes.dernieres_non_placees,
            key, nest_panels_multi_sheet.dernieres_non_placees)
        all_sheets.extend(sheets)

        par_taille = {}
        for (pp, fw, fl, creee) in lot_force:
            par_taille.setdefault((fw, fl), []).append(pp)
        for (fw, fl), lot in par_taille.items():
            sheets_f = nest_panels_multi_sheet(
                fw, fl, lot,
                kerf=sheet_kerf, spacing=sheet_spacing, margin=sheet_margin,
                allow_rotation=allow_rotation, start_index=len(all_sheets) + 1,
                fill_direction=fill_direction,
            )
            _ajouter_pieces_non_placees(
                nest_by_material_group_with_sizes.dernieres_non_placees,
                key, nest_panels_multi_sheet.dernieres_non_placees)
            for sf in sheets_f:
                sf.forcee = True
            all_sheets.extend(sheets_f)

    for sf in all_sheets:
        if not hasattr(sf, "forcee"):
            sf.forcee = False

    nest_by_material_group_with_sizes.dernieres_forcees = feuilles_forcees
    return all_sheets


def nest_by_material_group(
    sheet_width: float,
    sheet_length: float,
    panels: List[Any],
    kerf: float = 3.0,
    spacing: float = 8.0,
    margin: float = 15.0,
    allow_rotation: bool = True,
    fill_direction: str = "horizontal",
) -> List[SheetLayout]:
    groups: Dict[Any, List[Any]] = {}
    order = []
    for p in panels:
        mat = getattr(p, "material", None) or ""
        thick = float(getattr(p, "thickness_mm", 0) or 0)
        key = (mat, thick)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(p)

    all_sheets: List[SheetLayout] = []
    for key in order:
        sheets = nest_panels_multi_sheet(
            sheet_width, sheet_length, groups[key],
            kerf=kerf, spacing=spacing, margin=margin,
            allow_rotation=allow_rotation,
            start_index=len(all_sheets) + 1,
            fill_direction=fill_direction,
        )
        all_sheets.extend(sheets)
    return all_sheets
