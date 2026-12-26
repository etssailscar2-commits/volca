"""Nesting CNC VOLCA CUT avec séparation et récupération des chutes.

Les axes de la feuille brute sont immuables : width reste la largeur et
length reste la longueur. La feuille ne pivote jamais. Seules les pièces
peuvent pivoter selon les règles du moteur de nesting.

Pour une feuille plus longue que la course CNC, chaque zone est nestée dans
la chute disponible. Le trait de séparation est placé à la fin de la dernière
pièce + la MARGE configurée. Le KERF n'intervient jamais dans cette cote.
"""
from copy import copy
from typing import Any, Dict, List, Tuple

from nesting_engine import nest_panels_multi_sheet, _make_item, _executer_placement_lot

_EPS = 1e-6


def _panel_key(panel):
    return (
        str(getattr(panel, "id", "")),
        str(getattr(panel, "name", "")),
        round(min(float(getattr(panel, "width_mm", 0) or 0),
                  float(getattr(panel, "height_mm", 0) or 0)), 4),
        round(max(float(getattr(panel, "width_mm", 0) or 0),
                  float(getattr(panel, "height_mm", 0) or 0)), 4),
        str(getattr(panel, "material", "") or ""),
        round(float(getattr(panel, "thickness_mm", 0) or 0), 4),
        bool(getattr(panel, "grain_locked", False)),
        str(getattr(panel, "furniture", "") or ""),
        str(getattr(panel, "operation_code", "") or ""),
        bool(getattr(panel, "cable_pass_enabled", False)),
        str(getattr(panel, "cable_pass_shape", "Rond") or "Rond"),
        round(float(getattr(panel, "cable_pass_diameter_mm", 0) or 0), 4),
        round(float(getattr(panel, "cable_pass_width_mm", 0) or 0), 4),
        round(float(getattr(panel, "cable_pass_height_mm", 0) or 0), 4),
        bool(getattr(panel, "cable_pass_left", False)),
        bool(getattr(panel, "cable_pass_right", False)),
        round(float(getattr(panel, "cable_pass_front_mm", 0) or 0), 4),
        round(float(getattr(panel, "cable_pass_side_mm", 0) or 0), 4),
        bool(getattr(panel, "cable_pass_center_front", False)),
        bool(getattr(panel, "cable_pass_center_left", False)),
    )


def _placement_key(placement):
    w, h = float(placement["w"]), float(placement["h"])
    return (
        str(placement.get("panel_id", "")),
        str(placement.get("panel_name", "")),
        round(min(w, h), 4), round(max(w, h), 4),
        str(placement.get("material", "") or ""),
        round(float(placement.get("thickness_mm", 0) or 0), 4),
        bool(placement.get("grain_locked", False)),
        str(placement.get("furniture", "") or ""),
        str(placement.get("operation_code", "") or ""),
        bool(placement.get("cable_pass_enabled", False)),
        str(placement.get("cable_pass_shape", "Rond") or "Rond"),
        round(float(placement.get("cable_pass_diameter_mm", 0) or 0), 4),
        round(float(placement.get("cable_pass_width_mm", 0) or 0), 4),
        round(float(placement.get("cable_pass_height_mm", 0) or 0), 4),
        bool(placement.get("cable_pass_left", False)),
        bool(placement.get("cable_pass_right", False)),
        round(float(placement.get("cable_pass_front_mm", 0) or 0), 4),
        round(float(placement.get("cable_pass_side_mm", 0) or 0), 4),
        bool(placement.get("cable_pass_center_front", False)),
        bool(placement.get("cable_pass_center_left", False)),
    )


def _expanded_panels(panels):
    expanded = []
    for panel in panels:
        qty = max(0, int(getattr(panel, "quantity", 1) or 1))
        for _ in range(qty):
            item = copy(panel)
            item.quantity = 1
            expanded.append(item)
    return expanded


def _remove_placed(pending, placements):
    """Retire exactement les exemplaires placés, y compris les doublons."""
    counts = {}
    for placement in placements:
        key = _placement_key(placement)
        counts[key] = counts.get(key, 0) + 1
    remaining = []
    for panel in pending:
        key = _panel_key(panel)
        if counts.get(key, 0) > 0:
            counts[key] -= 1
        else:
            remaining.append(panel)
    return remaining


def _nest_one_zone(pending, width, length, *, kerf, spacing, margin,
                   allow_rotation, start_index, fill_direction):
    """Retourne la première feuille physique et conserve toutes les autres pièces."""
    if any(getattr(p, 'dxf_contour', None) for p in pending):
        from collections import Counter
        from contour_nesting_engine import nest_contour_panels_multi_sheet
        if width <= 2*margin or length <= 2*margin:
            return None, list(pending)
        sheets = nest_contour_panels_multi_sheet(
            width, length, pending, kerf=kerf, spacing=spacing, margin=margin,
            allow_rotation=allow_rotation, start_index=start_index,
            fill_direction=fill_direction, max_sheets=1,
        )
        if not sheets or not sheets[0].placements:
            return None, list(pending)
        counts = Counter(str(p['panel_id']) for p in sheets[0].placements)
        rest = []
        for panel in pending:
            key = str(getattr(panel, 'id', ''))
            if counts[key] > 0:
                counts[key] -= 1
            else:
                rest.append(panel)
        return sheets[0], rest
    expanded_count = sum(max(0, int(getattr(panel, "quantity", 1) or 1)) for panel in pending)
    if expanded_count <= 250:
        # Pour les petits lots, conserver les quatre stratégies de qualité
        # historiques afin de préserver les résultats de nesting déjà validés.
        candidates = nest_panels_multi_sheet(
            width, length, pending, kerf=kerf, spacing=spacing, margin=margin,
            allow_rotation=allow_rotation, start_index=start_index,
            fill_direction=fill_direction,
        )
    else:
        # IMPORTANT : ne calculer qu'une seule zone/feuille à la fois.
        # L'ancien appel calculait quatre stratégies sur toutes les feuilles restantes,
        # alors que le moteur CNC ne conservait que la première : avec 100 exemplaires,
        # cela multipliait inutilement le travail et pouvait figer l'interface.
        items = []
        for panel in pending:
            qty = max(0, int(getattr(panel, "quantity", 1) or 1))
            item = _make_item(panel)
            items.extend(dict(item) for _ in range(qty))

        # Tester plusieurs ordres de tri, mais toujours sur une seule zone.
        # Cela reprend l'idée utile du moteur de référence sans calculer
        # plusieurs feuilles complètes ni toucher aux opérations LED/RAINURE.
        strategies = (
            lambda x: x["width"] * x["height"],
            lambda x: max(x["width"], x["height"]),
            lambda x: min(x["width"], x["height"]),
            lambda x: 2 * (x["width"] + x["height"]),
        )
        best = None
        for strategy_index, strategy in enumerate(strategies):
            ordered = sorted(items, key=strategy, reverse=True)
            trial = _executer_placement_lot(
                width, length, ordered, kerf, spacing, margin, allow_rotation,
                start_index, fill_direction, consolidate_waste=False, max_sheets=1,
            )
            if not trial:
                continue
            candidate = trial[0]
            count = len(candidate.placements)
            area = candidate.used_area
            extent = max((float(p["y"]) + float(p["h"]) for p in candidate.placements), default=0.0)
            score = (count, area, -extent, -strategy_index)
            if best is None or score > best[0]:
                best = (score, trial)
        candidates = best[1] if best else []
    if not candidates:
        return None, list(pending)
    chosen = candidates[0]
    rest = _remove_placed(pending, chosen.placements)
    if len(rest) >= len(pending):
        # Sécurité : ne jamais boucler si le format de placement change.
        return None, list(pending)
    return chosen, rest


def _record_unplaced(destination, panel, material, thickness):
    destination.append({
        "panel_id": getattr(panel, "id", "?"),
        "panel_name": getattr(panel, "name", "?"),
        "w": getattr(panel, "width_mm", 0),
        "h": getattr(panel, "height_mm", 0),
        "material": material,
        "thickness_mm": thickness,
        "grain_locked": getattr(panel, "grain_locked", False),
    })


def _nest_variable_length_zones(pending, stock_width, stock_length, cnc_width, cnc_length,
                                *, kerf, spacing, margin, allow_rotation,
                                fill_direction, start_index, key):
    """Sépare chaque bande après sa dernière pièce et la marge."""
    from collections import Counter
    from shapely.geometry import Polygon

    result = []
    stock_number = 1
    while pending:
        offset = 0.0
        zone_number = 0
        placed_on_stock = False
        while pending and stock_length - offset > 2 * margin + _EPS:
            available = stock_length - offset
            length = min(cnc_length, available)
            candidates = pending
            # Sur la chute, essayer d'abord les petits contours. Les grands
            # restent disponibles pour une zone offrant davantage de place.
            if offset > _EPS:
                areas = [
                    (p, Polygon(p.dxf_contour).area)
                    for p in pending if getattr(p, "dxf_contour", None)
                ]
                largest = max((a for _, a in areas), default=0)
                small = [p for p, a in areas if 0 < a < 0.665 * largest]
                if small:
                    candidates = small
            options = dict(kerf=kerf, spacing=spacing, margin=margin,
                           allow_rotation=allow_rotation,
                           start_index=start_index + len(result),
                           fill_direction=fill_direction)
            sheet, _ = _nest_one_zone(candidates, stock_width, length, **options)
            if sheet is None and candidates is not pending:
                sheet, _ = _nest_one_zone(pending, stock_width, length, **options)
            if sheet is None or not sheet.placements:
                break
            counts = Counter(str(p["panel_id"]) for p in sheet.placements)
            rest = []
            for panel in pending:
                panel_id = str(getattr(panel, "id", ""))
                if counts[panel_id] > 0:
                    counts[panel_id] -= 1
                else:
                    rest.append(panel)
            if len(rest) >= len(pending):
                break
            cut = max(float(p["y"]) + float(p["h"]) for p in sheet.placements) + margin
            if cut > length + _EPS:
                raise RuntimeError("La dernière pièce et sa marge dépassent la course CNC.")
            cut = min(cut, length)
            # Une chute déjà contenue dans la course CNC ne demande
            # aucune nouvelle coupe de séparation.
            needs_cut = available > cnc_length + _EPS
            zone_length = cut if needs_cut else available
            zone_number += 1
            sheet.length = zone_length
            sheet.sheet_index = start_index + len(result)
            sheet._cnc_source_sheet = stock_number
            sheet._cnc_zone_number = zone_number
            sheet._cnc_zone_offset_x_mm = 0.0
            sheet._cnc_zone_offset_mm = offset
            sheet._cnc_source_width_mm = stock_width
            sheet._cnc_source_length_mm = stock_length
            sheet._cnc_machine_width = cnc_width
            sheet._cnc_machine_length = cnc_length
            sheet._cnc_margin_mm = margin
            sheet._cnc_kerf_mm = kerf
            sheet._cnc_is_scrap = zone_number > 1
            sheet._cnc_stock_id = f"{key[0]}-{key[1]:g}-{stock_number}"
            sheet._cnc_cut_lines = [("Y", cut)] if needs_cut else []
            if sheet._cnc_cut_lines:
                sheet._cnc_cut_axis = "Y"
                sheet._cnc_cut_line_mm = cut
                sheet._cnc_cut_line_global_mm = offset + cut
            sheet.label = (f"Feuille {stock_number} — zone {zone_number}"
                           f" — origine X 0 / Y {offset:g} mm")
            result.append(sheet)
            pending = rest
            offset += zone_length
            placed_on_stock = True
        if not placed_on_stock:
            break
        stock_number += 1
    return result, pending


def _nest_machine_zones(pending, stock_width, stock_length, cnc_width, cnc_length,
                        *, kerf, spacing, margin, allow_rotation, fill_direction,
                        start_index, key):
    """Découpe le stock en zones rectangulaires accessibles sur les deux axes."""
    import math
    if min(cnc_width, cnc_length) <= 2*margin:
        raise ValueError('La course CNC ne laisse aucune zone utile après les marges.')
    if stock_width <= cnc_width + _EPS and stock_length > cnc_length + _EPS:
        return _nest_variable_length_zones(
            pending, stock_width, stock_length, cnc_width, cnc_length, kerf=kerf,
            spacing=spacing, margin=margin, allow_rotation=allow_rotation,
            fill_direction=fill_direction, start_index=start_index, key=key,
        )
    result, stock_number = [], 1
    nx = math.ceil(stock_width/cnc_width)
    ny = math.ceil(stock_length/cnc_length)
    while pending:
        placed_on_stock = False
        zone_number = 0
        for iy in range(ny):
            for ix in range(nx):
                if not pending:
                    break
                ox, oy = ix*cnc_width, iy*cnc_length
                width = min(cnc_width, stock_width-ox)
                length = min(cnc_length, stock_length-oy)
                if width <= 2*margin or length <= 2*margin:
                    continue
                sheet, rest = _nest_one_zone(
                    pending, width, length, kerf=kerf, spacing=spacing, margin=margin,
                    allow_rotation=allow_rotation, start_index=start_index+len(result),
                    fill_direction=fill_direction,
                )
                if sheet is None or not sheet.placements or len(rest) >= len(pending):
                    continue
                zone_number += 1
                sheet.sheet_index = start_index+len(result)
                sheet._cnc_source_sheet = stock_number
                sheet._cnc_zone_number = zone_number
                sheet._cnc_zone_offset_x_mm = ox
                sheet._cnc_zone_offset_mm = oy
                sheet._cnc_source_width_mm = stock_width
                sheet._cnc_source_length_mm = stock_length
                sheet._cnc_machine_width = cnc_width
                sheet._cnc_machine_length = cnc_length
                sheet._cnc_margin_mm = margin
                sheet._cnc_kerf_mm = kerf
                sheet._cnc_is_scrap = zone_number > 1
                sheet._cnc_stock_id = f'{key[0]}-{key[1]:g}-{stock_number}'
                cuts = []
                if ox+width < stock_width-_EPS:
                    cuts.append(('X', width))
                if oy+length < stock_length-_EPS:
                    cuts.append(('Y', length))
                sheet._cnc_cut_lines = cuts
                if cuts:
                    sheet._cnc_cut_axis, sheet._cnc_cut_line_mm = cuts[0]
                    sheet._cnc_cut_line_global_mm = (ox if cuts[0][0] == 'X' else oy)+cuts[0][1]
                sheet.label = (f'Feuille {stock_number} — zone {zone_number}'
                               f' — origine X {ox:g} / Y {oy:g} mm')
                result.append(sheet)
                pending = rest
                placed_on_stock = True
            if not pending:
                break
        if not placed_on_stock:
            break
        stock_number += 1
    return result, pending


def nest_by_material_group_cnc(
    panels: List[Any],
    material_settings_map: Dict[Any, Dict[str, float]],
    cnc_width: float = 2000.0,
    cnc_length: float = 3000.0,
    allow_rotation: bool = True,
    fill_direction: str = "horizontal",
) -> List[Any]:
    """Nesting CNC avec axes de feuille fixes et réutilisation des chutes.

    ``width`` est toujours la largeur physique de la feuille et ``length`` sa
    longueur. Aucune inversion width/length n'est effectuée pour faire entrer
    une feuille dans la machine.
    """
    nest_by_material_group_cnc.dernieres_non_placees = []
    nest_by_material_group_cnc.dernieres_forcees = []
    cnc_width, cnc_length = float(cnc_width), float(cnc_length)
    if cnc_width <= 0 or cnc_length <= 0:
        raise ValueError("Les dimensions CNC doivent être supérieures à zéro.")

    groups: Dict[Tuple[str, float], List[Any]] = {}
    order = []
    for panel in panels:
        key = (getattr(panel, "material", None) or "?",
               float(getattr(panel, "thickness_mm", 0) or 0))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(panel)

    all_sheets = []
    next_index = 1
    for key in order:
        settings = (material_settings_map.get(key)
                    or material_settings_map.get("__TOUT__")
                    or material_settings_map.get(key[0]) or {})
        stock_width = float(settings.get("width", settings.get("width_mm", 1220.0)))
        stock_length = float(settings.get("length", settings.get("length_mm", 2440.0)))
        kerf = float(settings.get("kerf", settings.get("kerf_mm", 3.0)))
        spacing = float(settings.get("spacing", settings.get("spacing_mm", 8.0)))
        margin = float(settings.get("margin", settings.get("margin_mm", 15.0)))
        has_dxf_contours = any(getattr(panel, "dxf_contour", None) for panel in groups[key])
        if stock_width <= 0 or stock_length <= 0:
            raise ValueError(f"Dimensions de feuille invalides pour {key[0]}.")
        if margin < 0 or kerf < 0 or spacing < 0:
            raise ValueError(f"Marge, kerf et espacement doivent être positifs pour {key[0]}.")
        # Les axes de la feuille restent fixes. Si sa largeur dépasse la
        # course X, on crée des zones successives comme pour la longueur :
        # chaque zone est nestée dans la course machine, puis séparée après
        # la dernière pièce + MARGE. Aucun pivotement de la feuille.
        pending = _expanded_panels(groups[key])
        if not pending:
            continue

        oversized_x = stock_width > cnc_width+_EPS
        oversized_y = stock_length > cnc_length+_EPS
        if (has_dxf_contours and (oversized_x or oversized_y)) or (oversized_x and oversized_y):
            zones, pending = _nest_machine_zones(
                pending, stock_width, stock_length, cnc_width, cnc_length,
                kerf=kerf, spacing=spacing, margin=margin, allow_rotation=allow_rotation,
                fill_direction=fill_direction, start_index=next_index, key=key,
            )
            all_sheets.extend(zones)
            next_index += len(zones)
            for panel in pending:
                _record_unplaced(nest_by_material_group_cnc.dernieres_non_placees,
                                 panel, key[0], key[1])
            continue

        # Dépassement en largeur : découpe en bandes X successives.
        # Le fichier de chaque bande utilise des coordonnées locales (0,0) ;
        # le décalage global indique le repositionnement physique nécessaire.
        if stock_width > cnc_width + _EPS:
            if stock_length > cnc_length + _EPS:
                raise ValueError(
                    f"La feuille ({stock_width:g} x {stock_length:g} mm) dépasse "
                    f"les courses CNC sur les deux axes ({cnc_width:g} x {cnc_length:g} mm). "
                    "Le découpage simultané en zones X et Y nécessite une stratégie "
                    "de repositionnement croisé qui doit être validée avant export G-code."
                )
            max_stocks = len(pending)
            for stock_number in range(1, max_stocks + 1):
                if not pending:
                    break
                remaining_width = stock_width
                zone_offset_x = 0.0
                zone_number = 0
                placed_this_stock = False
                while pending and remaining_width > _EPS:
                    zone_number += 1
                    zone_width = min(cnc_width, remaining_width)
                    sheet, rest = _nest_one_zone(
                        pending, zone_width, stock_length, kerf=kerf,
                        spacing=spacing, margin=margin,
                        allow_rotation=allow_rotation, start_index=next_index,
                        fill_direction=fill_direction,
                    )
                    if sheet is None or not sheet.placements:
                        break
                    max_end = max(float(p["x"]) + float(p["w"]) for p in sheet.placements)
                    cut_line = max_end + margin
                    if cut_line > zone_width + _EPS:
                        raise RuntimeError("Le moteur a placé une pièce au-delà de la zone CNC autorisée en largeur.")
                    cut_line = min(zone_width, cut_line)
                    if cut_line <= _EPS:
                        break
                    sheet.width = cut_line
                    sheet.sheet_index = next_index
                    sheet._cnc_cut_axis = "X"
                    sheet._cnc_cut_line_mm = cut_line
                    sheet._cnc_cut_line_global_mm = zone_offset_x + cut_line
                    sheet._cnc_scrap_width_mm = max(0.0, remaining_width - cut_line)
                    sheet._cnc_source_sheet = stock_number
                    sheet._cnc_zone_number = zone_number
                    sheet._cnc_zone_offset_x_mm = zone_offset_x
                    sheet._cnc_source_width_mm = stock_width
                    sheet._cnc_source_length_mm = stock_length
                    sheet._cnc_is_scrap = zone_number > 1
                    sheet._cnc_machine_width = cnc_width
                    sheet._cnc_machine_length = cnc_length
                    sheet._cnc_margin_mm = margin
                    sheet._cnc_kerf_mm = kerf
                    sheet._cnc_stock_id = f"{key[0]}-{key[1]:g}-{stock_number}"
                    sheet.label = (
                        f"{'Chute – feuille neuve ' + str(stock_number) if zone_number > 1 else 'Feuille neuve ' + str(stock_number)}"
                        f" — zone largeur {zone_number} — coupe à {cut_line:g} mm"
                    )
                    all_sheets.append(sheet)
                    next_index += 1
                    placed_this_stock = True
                    pending = rest
                    remaining_width -= cut_line
                    zone_offset_x += cut_line
                    if remaining_width <= _EPS or not pending:
                        break
                if not pending or not placed_this_stock:
                    break
            for panel in pending:
                _record_unplaced(nest_by_material_group_cnc.dernieres_non_placees,
                                 panel, key[0], key[1])
            continue

        # Feuilles entièrement dans la course : moteur standard, sans trait de
        # séparation supplémentaire.
        if stock_length <= cnc_length + _EPS:
            if has_dxf_contours:
                from contour_nesting_engine import nest_contour_panels_multi_sheet
                sheets = nest_contour_panels_multi_sheet(
                    stock_width, stock_length, pending, kerf=kerf, spacing=spacing,
                    margin=margin, allow_rotation=allow_rotation,
                    start_index=next_index, fill_direction=fill_direction,
                )
                unplaced_panels = getattr(
                    nest_contour_panels_multi_sheet, "dernieres_non_placees", [])
            else:
                sheets = nest_panels_multi_sheet(
                    stock_width, stock_length, pending, kerf=kerf, spacing=spacing,
                    margin=margin, allow_rotation=allow_rotation,
                    start_index=next_index, fill_direction=fill_direction,
                )
                unplaced_panels = getattr(nest_panels_multi_sheet, "dernieres_non_placees", [])
            for stock_local, sheet in enumerate(sheets, start=1):
                sheet._cnc_source_sheet = stock_local
                sheet._cnc_zone_number = 1
                sheet._cnc_zone_offset_mm = 0.0
                sheet._cnc_source_width_mm = stock_width
                sheet._cnc_source_length_mm = stock_length
                sheet._cnc_is_scrap = False
                sheet._cnc_stock_id = f"{key[0]}-{key[1]:g}-{stock_local}"
                sheet.label = f"Feuille neuve {stock_local}"
            all_sheets.extend(sheets)
            next_index += len(sheets)
            for panel in unplaced_panels:
                nest_by_material_group_cnc.dernieres_non_placees.append({
                    "panel_id": panel.get("panel_id", "?"),
                    "panel_name": panel.get("name", panel.get("panel_name", "?")),
                    "w": panel.get("width", panel.get("w", 0)),
                    "h": panel.get("height", panel.get("h", 0)),
                    "material": key[0], "thickness_mm": key[1],
                    "grain_locked": panel.get("grain_locked", False),
                })
            continue

        # Chaque stock brut peut produire plusieurs morceaux successifs.
        # Au pire, chaque exemplaire de pièce consomme un stock : borne sûre.
        max_stocks = len(pending)
        for stock_number in range(1, max_stocks + 1):
            if not pending:
                break
            remaining_stock = stock_length
            zone_offset = 0.0
            zone_number = 0
            placed_this_stock = False

            while pending and remaining_stock > _EPS:
                zone_number += 1
                zone_length = min(cnc_length, remaining_stock)
                sheet, rest = _nest_one_zone(
                    pending, stock_width, zone_length, kerf=kerf,
                    spacing=spacing, margin=margin, allow_rotation=allow_rotation,
                    start_index=next_index, fill_direction=fill_direction,
                )
                if sheet is None or not sheet.placements:
                    break

                max_end = max(float(p["y"]) + float(p["h"]) for p in sheet.placements)
                cut_line = max_end + margin
                # Ne jamais couper avant la marge de sécurité après la dernière pièce.
                if cut_line > zone_length + _EPS:
                    raise RuntimeError(
                        "Le moteur a placé une pièce au-delà de la zone CNC autorisée."
                    )
                cut_line = min(zone_length, cut_line)
                if cut_line <= _EPS:
                    break

                sheet.length = cut_line
                sheet.sheet_index = next_index
                sheet._cnc_cut_line_mm = cut_line  # cote locale depuis le début de cette zone
                sheet._cnc_cut_line_global_mm = zone_offset + cut_line
                sheet._cnc_scrap_length_mm = max(0.0, remaining_stock - cut_line)
                sheet._cnc_source_sheet = stock_number
                sheet._cnc_zone_number = zone_number
                sheet._cnc_zone_offset_mm = zone_offset
                sheet._cnc_source_width_mm = stock_width
                sheet._cnc_source_length_mm = stock_length
                sheet._cnc_is_scrap = zone_number > 1
                sheet._cnc_machine_width = cnc_width
                sheet._cnc_machine_length = cnc_length
                sheet._cnc_margin_mm = margin
                sheet._cnc_kerf_mm = kerf
                sheet._cnc_stock_id = f"{key[0]}-{key[1]:g}-{stock_number}"
                sheet.label = (
                    f"{'Chute – feuille neuve ' + str(stock_number) if zone_number > 1 else 'Feuille neuve ' + str(stock_number)}"
                    f" — zone {zone_number} — coupe à {cut_line:g} mm"
                )
                all_sheets.append(sheet)
                next_index += 1
                placed_this_stock = True
                pending = rest
                remaining_stock -= cut_line
                zone_offset += cut_line

                # Une chute trop courte pour les marges minimales ne peut pas
                # accueillir de pièce. La tentative suivante le confirmera.
                if remaining_stock <= _EPS or not pending:
                    break

            if not pending:
                break
            # Si aucune pièce n'a été placée dans ce stock, ne pas recommencer
            # indéfiniment : les pièces restantes ne sont pas usinables ici.
            if not placed_this_stock:
                break

        for panel in pending:
            _record_unplaced(nest_by_material_group_cnc.dernieres_non_placees,
                             panel, key[0], key[1])

    return all_sheets


def build_cnc_nesting_report(sheets, *, min_scrap_width_mm=300.0,
                             min_scrap_length_mm=300.0, unplaced=None):
    """Construit un bilan matière et inventorie les chutes finales réutilisables.

    Les chutes intermédiaires d'un même stock sont consommées par les zones
    suivantes : seule la dernière zone de chaque stock contribue à l'inventaire
    final, afin d'éviter de compter plusieurs fois la même matière.
    """
    min_w = float(min_scrap_width_mm)
    min_l = float(min_scrap_length_mm)
    if min_w < 0 or min_l < 0:
        raise ValueError("Les dimensions minimales de chute ne peuvent pas être négatives.")

    stock_by_id = {}
    last_by_stock = {}
    grid_area_by_stock = {}
    piece_area = 0.0
    cut_area = 0.0
    for index, sheet in enumerate(sheets or []):
        stock_id = str(getattr(sheet, "_cnc_stock_id", "") or f"__sheet_{index}")
        sw = float(getattr(sheet, "_cnc_source_width_mm", getattr(sheet, "width", 0)) or 0)
        sl = float(getattr(sheet, "_cnc_source_length_mm", getattr(sheet, "length", 0)) or 0)
        if sw < 0 or sl < 0:
            raise ValueError("Dimensions de stock négatives dans le résultat CNC.")
        stock_by_id[stock_id] = (sw, sl)
        last_by_stock[stock_id] = (index, sheet)
        for placement in getattr(sheet, "placements", []) or []:
            w, h = float(placement.get("w", 0)), float(placement.get("h", 0))
            if w < 0 or h < 0:
                raise ValueError("Dimensions de pièce négatives dans le résultat CNC.")
            contour = placement.get('dxf_contour')
            if contour:
                piece_area += abs(sum(contour[i][0]*contour[(i+1)%len(contour)][1] -
                                      contour[(i+1)%len(contour)][0]*contour[i][1]
                                      for i in range(len(contour))))/2
            else:
                piece_area += w*h
        zone_area = max(0.0, float(getattr(sheet, "width", 0) or 0)) * max(
            0.0, float(getattr(sheet, "length", 0) or 0))
        cut_area += zone_area
        if hasattr(sheet, '_cnc_cut_lines'):
            grid_area_by_stock[stock_id] = grid_area_by_stock.get(stock_id, 0.0)+zone_area

    stock_area = sum(w * h for w, h in stock_by_id.values())
    reusable = []
    final_scrap_area = 0.0
    for stock_id, (_, sheet) in last_by_stock.items():
        if stock_id in grid_area_by_stock:
            sw, sl = stock_by_id[stock_id]
            final_scrap_area += max(0.0, sw*sl-grid_area_by_stock[stock_id])
            # Les chutes en L demandent une identification séparée avant réemploi.
            continue
        axis = getattr(sheet, "_cnc_cut_axis", "Y")
        if axis == "X":
            scrap_w = max(0.0, float(getattr(sheet, "_cnc_scrap_width_mm", 0) or 0))
            scrap_l = float(getattr(sheet, "_cnc_source_length_mm", 0) or 0)
        else:
            scrap_w = float(getattr(sheet, "_cnc_source_width_mm", 0) or 0)
            scrap_l = max(0.0, float(getattr(sheet, "_cnc_scrap_length_mm", 0) or 0))
        area = scrap_w * scrap_l
        final_scrap_area += area
        if scrap_w + _EPS >= min_w and scrap_l + _EPS >= min_l and area > _EPS:
            reusable.append({
                "stock_id": stock_id, "material": stock_id.rsplit("-", 2)[0],
                "width_mm": round(scrap_w, 3), "length_mm": round(scrap_l, 3),
                "area_mm2": round(area, 3),
                "source_sheet": getattr(sheet, "_cnc_source_sheet", None),
            })

    unplaced_items = list(unplaced if unplaced is not None else
                          getattr(nest_by_material_group_cnc, "dernieres_non_placees", []))
    return {
        "stock_count": len(stock_by_id),
        "sheet_zone_count": len(sheets or []),
        "stock_area_mm2": round(stock_area, 3),
        "piece_area_mm2": round(piece_area, 3),
        "cut_area_mm2": round(cut_area, 3),
        "final_scrap_area_mm2": round(final_scrap_area, 3),
        "utilization_percent": round((piece_area / stock_area * 100.0), 2) if stock_area > _EPS else 0.0,
        "reusable_scraps": sorted(reusable, key=lambda x: x["area_mm2"], reverse=True),
        "unplaced_count": len(unplaced_items),
        "unplaced": unplaced_items,
        "minimum_scrap_size_mm": {"width": min_w, "length": min_l},
    }
