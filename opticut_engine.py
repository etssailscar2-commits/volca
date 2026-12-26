"""Moteur de coupe OptiCut-like (coupe guillotine traversante) pour Volca CNC.

Principe :
- Chaque type de pièce est isolé sur sa propre feuille.
- Placement par découpes guillotine récursives : chaque pièce partage une
  zone libre par une coupe complète, sans chevauchement.
- Les chutes à côté et au-dessus des pièces restent disponibles pour les
  pièces suivantes au lieu d'être perdues en fin de rangée.
- Multi-essais de tri et d'orientation pour choisir la meilleure disposition.
- Les modes rapides limitent les essais ; les modes avancés testent aussi
  l'orientation de coupe transposée.
- Par défaut : 2100 x 2800 mm pour melamine bois/tissue/porte,
  1220 x 2440 mm pour fond meuble blanc 3 mm.
"""

from csv_models import Panel  # noqa: F401  (compatibilité)
from nesting_engine import SheetLayout


MODE_FAST = "Fast"
MODE_STANDARD_1 = "Standard 1"
MODE_STANDARD_2 = "Standard 2"
MODE_ADVANCED_1 = "Advanced 1"
MODE_ADVANCED_2 = "Advanced 2"
MODE_CNC_OPTIMIZED = "CNC Optimized"

# Taille de chute minimale (mm) pour être conservée dans le stock
_MIN_SCRAP = 30.0

# Tailles par défaut d'après les feuilles du PDF réel
_DEFAULT_BY_KEY = {
    ("melamine 19 bois", 19.0):    {"width": 2100.0, "length": 2800.0, "kerf": 3.0, "spacing": 8.0, "margin": 15.0},
    ("melamine 19 tissue", 19.0):  {"width": 2100.0, "length": 2800.0, "kerf": 3.0, "spacing": 8.0, "margin": 15.0},
    ("melamine 19 porte", 19.0):   {"width": 2100.0, "length": 2800.0, "kerf": 3.0, "spacing": 8.0, "margin": 15.0},
    ("fond meuble blanc", 3.0):    {"width": 1220.0, "length": 2440.0, "kerf": 3.0, "spacing": 8.0, "margin": 15.0},
}
_DEFAULT_SHEET = {"width": 1830.0, "length": 3660.0, "kerf": 3.0,
                  "spacing": 8.0, "margin": 15.0}


def _operation_fields(item):
    """Garde les opérations configurées par pièce dans tous les placements."""
    return {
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
    }


def _orientations(pw, ph, grain_locked, allow_rotation):
    """Orientations candidates [(w, h, rotated), ...] dans l'ordre de préférence."""
    if grain_locked:
        return [(pw, ph, False)]
    cands = [(pw, ph, False)]
    if allow_rotation and pw != ph:
        cands.append((ph, pw, True))
    return cands


def _get_sheet_config(key, settings):
    """Retourne la config feuille pour une clé donnée."""
    if settings and key in settings:
        cfg = settings[key]
        return {
            "width": float(cfg.get("width", cfg.get("width_mm", _DEFAULT_SHEET["width"])) or _DEFAULT_SHEET["width"]),
            "length": float(cfg.get("length", cfg.get("length_mm", _DEFAULT_SHEET["length"])) or _DEFAULT_SHEET["length"]),
            "kerf": float(cfg.get("kerf", cfg.get("kerf_mm", 3.0)) or 0.0),
            "spacing": float(cfg.get("spacing", cfg.get("spacing_mm", 8.0)) or 0.0),
            "margin": float(cfg.get("margin", cfg.get("margin_mm", 15.0)) or 0.0),
        }
    if key in _DEFAULT_BY_KEY:
        return dict(_DEFAULT_BY_KEY[key])
    return dict(_DEFAULT_SHEET)


def _nest_one_group(items, sheet_w, sheet_l, gap, margin, key, allow_rotation,
                    start_idx, consolidate_waste: bool = True,
                    fill_direction: str = "horizontal"):
    """
    Place les items sur des feuilles guillotine pour UN groupe (matériau).
    Retourne (sheets, next_idx) où sheets inclut les chutes réutilisées.
    """
    transpose = str(fill_direction).strip().lower().startswith("v")
    work_sheet_w, work_sheet_l = (sheet_l, sheet_w) if transpose else (sheet_w, sheet_l)
    if transpose:
        items = [
            {**it, "w": it["h"], "h": it["w"]}
            for it in items
        ]

    usable_w = work_sheet_w - 2 * margin
    usable_l = work_sheet_l - 2 * margin
    if usable_w <= 0 or usable_l <= 0:
        usable_w, usable_l = work_sheet_w, work_sheet_l
        margin = 0.0
    x_lim = margin + usable_w
    y_lim = margin + usable_l

    sheets = []
    sheet_idx = start_idx

    def new_sheet():
        nonlocal sheet_idx
        s = SheetLayout(sheet_idx, work_sheet_w, work_sheet_l,
                        material=key[0], thickness_mm=key[1])
        try:
            s.label = f"{key[0]} — {key[1]:g} mm [Cut]"
        except Exception:
            s._label_value = f"{key[0]} — {key[1]:g} mm [Cut]"
        sheet_idx += 1
        return s

    sheet = new_sheet()
    cur_x = margin
    cur_y = margin
    row_h = 0.0

    # Stock de chutes rattachées à des feuilles déjà créées (même groupe)
    scrap_pool = []

    def add_scrap(sh, x, y, w, h):
        if w >= _MIN_SCRAP and h >= _MIN_SCRAP:
            w = min(w, sh.width - x)
            h = min(h, sh.length - y)
            if w >= _MIN_SCRAP and h >= _MIN_SCRAP:
                scrap_pool.append({"sheet": sh, "x": x, "y": y, "w": w, "h": h})

    def close_row():
        nonlocal cur_x, cur_y, row_h
        if row_h > 0:
            add_scrap(sheet, cur_x, cur_y, x_lim - cur_x, row_h)
            cur_y += row_h + gap
        cur_x = margin
        row_h = 0.0

    def close_sheet():
        nonlocal sheet, cur_x, cur_y, row_h
        add_scrap(sheet, margin, cur_y, usable_w, y_lim - cur_y)
        sheets.append(sheet)
        sheet = new_sheet()
        cur_x = margin
        cur_y = margin
        row_h = 0.0

    def _eval_scrap_fragmentation(sc, w, h, gap) -> tuple:
        """Évalue la fragmentation d'une chute si on y place une pièce."""
        nouveaux = []
        # Chute à gauche de la pièce
        if sc["w"] - w - gap > 0:
            nouveaux.append((sc["x"] + w + gap, sc["y"], sc["w"] - w - gap, sc["h"]))
        # Chute au-dessus de la pièce
        if sc["h"] - h - gap > 0:
            nouveaux.append((sc["x"], sc["y"] + h + gap, sc["w"], sc["h"] - h - gap))

        if not nouveaux:
            return (0, 0.0, 0.0)  # Plus de chute = pas de fragmentation

        nb = len(nouveaux)
        max_free = max(r[2] * r[3] for r in nouveaux)
        total_free = sum(r[2] * r[3] for r in nouveaux)
        return (nb, -max_free, -total_free)

    def try_scrap(it, consolidate_waste: bool = True):
        """Essaie de placer dans la meilleure chute (plus petite surface suffisante)."""
        best = None
        best_frag = None
        best_choice = None
        for sc in scrap_pool:
            for (w, h, rot) in _orientations(it["w"], it["h"],
                                             it["grain_locked"], allow_rotation):
                if w <= sc["w"] and h <= sc["h"]:
                    area = sc["w"] * sc["h"]
                    if consolidate_waste:
                        frag = _eval_scrap_fragmentation(sc, w, h, gap)
                        score = (area, frag[0], frag[1], frag[2], rot)
                    else:
                        score = (area, rot)
                    if best is None or score < best:
                        best = score
                        best_choice = (area, sc, w, h, rot)
        if best_choice is None:
            return False
        _, sc, w, h, rot = best_choice
        scrap_pool.remove(sc)
        sc["sheet"].placements.append({
            "panel_id": it["panel_id"], "panel_name": it["panel_name"],
            "x": sc["x"], "y": sc["y"], "w": w, "h": h,
            "rotated": rot, "grain_locked": it["grain_locked"],
            **_operation_fields(it),
        })
        add_scrap(sc["sheet"], sc["x"], sc["y"] + h + gap, w,
                  sc["h"] - h - gap)
        add_scrap(sc["sheet"], sc["x"] + w + gap, sc["y"],
                  sc["w"] - w - gap, sc["h"])
        return True

    for it in items:
        if try_scrap(it):
            continue

        placed = False
        for _attempt in range(4):
            choix = []
            for (w, h, rot) in _orientations(it["w"], it["h"],
                                             it["grain_locked"], allow_rotation):
                if cur_x + w <= x_lim + 1e-9 and cur_y + h <= y_lim + 1e-9:
                    row_growth = max(row_h, h) - row_h
                    remaining_width = x_lim - (cur_x + w)
                    choix.append(((row_growth, remaining_width, rot), (w, h, rot)))
            if not choix:
                if cur_x > margin:
                    close_row()
                    continue
                if cur_y > margin:
                    close_sheet()
                    continue
                break
            _score, (w, h, rot) = min(choix, key=lambda candidate: candidate[0])
            if cur_y + h > y_lim + 1e-9 and cur_y > margin:
                close_sheet()
                continue
            sheet.placements.append({
                "panel_id": it["panel_id"], "panel_name": it["panel_name"],
                "x": cur_x, "y": cur_y, "w": w, "h": h,
                "rotated": rot, "grain_locked": it["grain_locked"],
                **_operation_fields(it),
            })
            cur_x += w + gap
            row_h = max(row_h, h)
            placed = True
            break

        if not placed:
            try_scrap(it)

    close_row()
    add_scrap(sheet, margin, cur_y, usable_w, y_lim - cur_y)
    if sheet.placements:
        sheets.append(sheet)
    for sh in sheets:
        sh._cut_reusable_scrap_area = sum(
            scrap["w"] * scrap["h"] for scrap in scrap_pool
            if scrap["sheet"] is sh)
        sh._cut_scrap_count = sum(
            1 for scrap in scrap_pool if scrap["sheet"] is sh)
    if transpose:
        for sh in sheets:
            sh.width, sh.length = sheet_w, sheet_l
            for placement in sh.placements:
                placement["x"], placement["y"] = placement["y"], placement["x"]
                placement["w"], placement["h"] = placement["h"], placement["w"]
                placement["rotated"] = (
                    not placement.get("rotated", False)
                    if not placement.get("grain_locked", False) else False
                )
    return sheets, sheet_idx


def _nest_one_group_guillotine(items, sheet_w, sheet_l, gap, margin, key,
                               allow_rotation, start_idx,
                               fill_direction="horizontal",
                               fast_large_batch=False):
    """Pack pieces into disjoint free rectangles made by recursive guillotine cuts."""
    transpose = str(fill_direction).strip().lower().startswith("v")
    work_w, work_l = (sheet_l, sheet_w) if transpose else (sheet_w, sheet_l)
    if transpose:
        items = [{**item, "w": item["h"], "h": item["w"]} for item in items]

    usable_w = work_w - 2 * margin
    usable_l = work_l - 2 * margin
    if usable_w <= 0 or usable_l <= 0:
        margin = 0.0
        usable_w, usable_l = work_w, work_l

    sheets = []
    free_by_sheet = []
    unplaced_items = []
    sheet_idx = start_idx

    def open_sheet():
        nonlocal sheet_idx
        sheet = SheetLayout(sheet_idx, work_w, work_l,
                            material=key[0], thickness_mm=key[1])
        sheet.label = f"{key[0]} — {key[1]:g} mm [Cut]"
        sheet_idx += 1
        sheets.append(sheet)
        free_by_sheet.append([{
            "x": margin, "y": margin, "w": usable_w, "h": usable_l,
        }])

    def placement_options(item):
        options = []
        # En grande série, limiter la recherche aux feuilles récentes évite
        # de rescanner toutes les chutes historiques pour chaque pièce.
        first_sheet = 0
        for sheet_number in range(first_sheet, len(free_by_sheet)):
            free_rects = free_by_sheet[sheet_number]
            for free_index, free in enumerate(free_rects):
                for w, h, rotated in _orientations(
                        item["w"], item["h"], item["grain_locked"], allow_rotation):
                    if w > free["w"] + 1e-9 or h > free["h"] + 1e-9:
                        continue
                    right_w = free["w"] - w - gap
                    top_h = free["h"] - h - gap
                    split_options = (
                        ((right_w, free["h"]), (w, top_h)),
                        ((right_w, h), (free["w"], top_h)),
                    )
                    for split_index, split in enumerate(split_options):
                        remaining = [(rw, rh) for rw, rh in split
                                     if rw > 1e-9 and rh > 1e-9]
                        unusable_area = sum(
                            rw * rh for rw, rh in remaining
                            if rw < _MIN_SCRAP or rh < _MIN_SCRAP)
                        largest_usable = max(
                            (rw * rh for rw, rh in remaining
                             if rw >= _MIN_SCRAP and rh >= _MIN_SCRAP),
                            default=0.0)
                        leftover_w = free["w"] - w
                        leftover_h = free["h"] - h
                        score = (
                            unusable_area,
                            free["w"] * free["h"] - w * h,
                            min(leftover_w, leftover_h),
                            -largest_usable,
                            sheet_number,
                            rotated,
                            split_index,
                        )
                        options.append((score, free_index, w, h, rotated))
        return options

    def place_item(item, options):
        score, free_index, w, h, rotated = min(options, key=lambda option: option[0])
        sheet_number = score[4]
        free = free_by_sheet[sheet_number].pop(free_index)
        sheets[sheet_number].placements.append({
            "panel_id": item["panel_id"],
            "panel_name": item["panel_name"],
            "x": free["x"],
            "y": free["y"],
            "w": w,
            "h": h,
            "rotated": rotated,
            "grain_locked": item["grain_locked"],
            **_operation_fields(item),
        })

        right_w = free["w"] - w - gap
        top_h = free["h"] - h - gap
        if score[6] == 0:
            fragments = (
                (free["x"] + w + gap, free["y"], right_w, free["h"]),
                (free["x"], free["y"] + h + gap, w, top_h),
            )
        else:
            fragments = (
                (free["x"] + w + gap, free["y"], right_w, h),
                (free["x"], free["y"] + h + gap, free["w"], top_h),
            )
        for x, y, fragment_w, fragment_h in fragments:
            if fragment_w > 1e-9 and fragment_h > 1e-9:
                free_by_sheet[sheet_number].append({
                    "x": x, "y": y, "w": fragment_w, "h": fragment_h,
                })

    pending = list(items)
    if fast_large_batch:
        # Parcours linéaire : les pièces sont déjà triées par stratégie.
        # L'ancien parcours cherchait, pour chaque placement, la première pièce
        # compatible parmi TOUTES les pièces restantes. Sur N pièces, cela
        # entraînait un nombre de vérifications proche de N².
        for item in pending:
            options = placement_options(item)
            if not options:
                open_sheet()
                options = placement_options(item)
            if options:
                place_item(item, options)
            else:
                # La pièce ne tient même pas sur une feuille neuve.
                if sheets and not sheets[-1].placements:
                    sheets.pop()
                    free_by_sheet.pop()
                unplaced_items.append(item)
    else:
        while pending:
            placed = False
            for item_index, item in enumerate(pending):
                options = placement_options(item)
                if options:
                    place_item(item, options)
                    pending.pop(item_index)
                    placed = True
                    break
            if placed:
                continue

            # Aucun morceau restant ne rentre dans les chutes : ouvrir une feuille
            # avec la plus grande pièce restante, puis réessayer les autres chutes.
            open_sheet()
            options = placement_options(pending[0])
            if options:
                place_item(pending.pop(0), options)
            else:
                sheets.pop()
                free_by_sheet.pop()
                unplaced_items.append(pending.pop(0))

    for sheet, free_rects in zip(sheets, free_by_sheet):
        sheet._cut_reusable_scrap_area = sum(
            rect["w"] * rect["h"] for rect in free_rects
            if rect["w"] >= _MIN_SCRAP and rect["h"] >= _MIN_SCRAP)
        sheet._cut_scrap_count = sum(
            1 for rect in free_rects
            if rect["w"] >= _MIN_SCRAP and rect["h"] >= _MIN_SCRAP)

    if transpose:
        for sheet in sheets:
            sheet.width, sheet.length = sheet_w, sheet_l
            for placement in sheet.placements:
                placement["x"], placement["y"] = placement["y"], placement["x"]
                placement["w"], placement["h"] = placement["h"], placement["w"]
                if not placement["grain_locked"]:
                    placement["rotated"] = not placement["rotated"]
                else:
                    placement["rotated"] = False
    return sheets, sheet_idx, unplaced_items


def nest_opticut(panels, material_sheet_settings, allow_rotation=False,
                 fill_direction="horizontal", mode="standard_2"):
    """
    Calcule les feuilles en mode Cut (guillotine traversante).

    `panels` : liste de panneaux (quantity déjà multipliée par les exemplaires)
               ou dict {clé: [panneaux]}.
    Garanties :
    - chaque quantité est développée et placée une par une ;
    - aucun chevauchement (les chutes proviennent de zones libérées
      définitivement par le curseur de rangées) ;
    - aucune pièce hors feuille ;
    - sens des fibres respecté (grain_locked => pas de rotation) ;
    - les modes avancés comparent aussi le remplissage vertical ;
    - le choix favorise d'abord le moins de feuilles, puis le rendement
      et les chutes réutilisables.
    """
    material_sheet_settings = material_sheet_settings or {}
    nest_opticut.dernieres_non_placees = []

    # --- Aplatir panels (liste ou dict) ---
    flat = []
    source = panels.values() if isinstance(panels, dict) else [panels]
    for chunk in source:
        if isinstance(chunk, (list, tuple)):
            flat.extend(chunk)
        elif chunk is not None:
            flat.append(chunk)

    # --- Regrouper par (matériau, épaisseur) ---
    grouped, order = {}, []
    for p in flat:
        if p is None:
            continue
        key = (getattr(p, "material", None) or "?",
               float(getattr(p, "thickness_mm", 0) or 0))
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(p)

    all_sheets = []
    sheet_idx = 1

    # Les stratégies changent l'ordre des pièces, ce qui change les hauteurs
    # de rangée et les chutes disponibles dans un algorithme guillotine.
    strategies = [
        ("surface", lambda it: -(it["w"] * it["h"])),
        ("grand_cote", lambda it: -max(it["w"], it["h"])),
        ("petit_cote", lambda it: -min(it["w"], it["h"])),
        ("hauteur", lambda it: -it["h"]),
        ("largeur", lambda it: -it["w"]),
        ("perimetre", lambda it: -2 * (it["w"] + it["h"])),
        ("rapport", lambda it: -max(it["w"] / it["h"], it["h"] / it["w"])),
    ]
    mode_key = str(mode).strip().lower().replace(" ", "_").replace("-", "_")
    mode_key = {
        "fast": "fast",
        "standard_1": "standard_1",
        "standard_2": "standard_2",
        "advanced_1": "advanced_1",
        "advanced_2": "advanced_2",
        "cnc_optimized": "cnc_optimized",
        "cnc_optimise": "cnc_optimized",
    }.get(mode_key, "standard_2")
    strategy_counts = {
        "fast": 2,
        "standard_1": 4,
        "standard_2": len(strategies),
        "advanced_1": len(strategies),
        "advanced_2": len(strategies),
        "cnc_optimized": len(strategies),
    }
    # Réduire le nombre de calculs complets pour les très grandes séries.
    # Le choix de plusieurs tris reste actif, mais le moteur évite 7 à 14
    # recalculs coûteux lorsque des milliers de pièces sont demandées.
    total_quantity = sum(max(0, int(getattr(p, "quantity", 1) or 1)) for p in flat)
    if total_quantity >= 10000:
        strategies = strategies[:2]
    elif total_quantity >= 3000:
        strategies = strategies[:3]
    elif total_quantity >= 1000:
        strategies = strategies[:4]
    directions = [fill_direction]
    if mode_key in ("advanced_1", "advanced_2", "cnc_optimized"):
        directions.append("vertical" if not str(fill_direction).lower().startswith("v") else "horizontal")

    for key in order:
        cfg = _get_sheet_config(key, material_sheet_settings)
        sheet_w, sheet_l = cfg["width"], cfg["length"]
        gap = cfg["kerf"] + cfg["spacing"]
        margin = cfg["margin"]

        # --- Développer les quantités ---
        base_items = []
        for p in grouped[key]:
            qty = max(0, int(getattr(p, "quantity", 1) or 1))
            pw = float(getattr(p, "width_mm", 0) or 0)
            ph = float(getattr(p, "height_mm", 0) or 0)
            if pw <= 0 or ph <= 0:
                continue
            for _ in range(qty):
                base_items.append({
                    "panel_id": getattr(p, "id", "P"),
                    "panel_name": getattr(p, "name", "P"),
                    "w": pw, "h": ph,
                    "grain_locked": bool(getattr(p, "grain_locked", False)),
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
                })

        if not base_items:
            continue

        # --- Multi-essais : on garde le meilleur résultat ---
        best_sheets = None
        best_nb = float("inf")
        best_rend = -1.0
        best_reusable_area = -1.0
        best_waste = float("inf")
        best_unplaced = []
        best_score = None

        for direction in directions:
            for _name, keyfn in strategies:
                items = sorted(base_items, key=keyfn)
                sheets_try, _, non_placees_try = _nest_one_group_guillotine(
                    items, sheet_w, sheet_l, gap, margin, key,
                    allow_rotation, sheet_idx,
                    fill_direction=direction,
                    fast_large_batch=(total_quantity >= 1000))
                nb = len(sheets_try)
                rend = (sum(s.efficiency_pct for s in sheets_try) / nb
                        if nb > 0 else 0.0)
                reusable_area = sum(getattr(s, "_cut_reusable_scrap_area", 0.0)
                                    for s in sheets_try)
                scrap_count = sum(getattr(s, "_cut_scrap_count", 0)
                                  for s in sheets_try)
                score = (len(non_placees_try), nb, -rend, -reusable_area, scrap_count)
                if best_score is None or score < best_score:
                    best_score = score
                    best_nb = nb
                    best_rend = rend
                    best_reusable_area = reusable_area
                    best_waste = scrap_count
                    best_sheets = sheets_try
                    best_unplaced = non_placees_try

        all_sheets.extend(best_sheets)
        nest_opticut.dernieres_non_placees.extend(
            {"material": key[0], "thickness_mm": key[1], **item}
            for item in best_unplaced)
        sheet_idx += best_nb

    # Ne garder que les feuilles contenant au moins une pièce
    all_sheets = [s for s in all_sheets if s.placements]
    for i, s in enumerate(all_sheets, start=1):
        s.sheet_index = i
    return all_sheets
