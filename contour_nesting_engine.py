"""Nesting géométrique de contours DXF avec rotations en angle libre."""

from __future__ import annotations

import math

from shapely.affinity import rotate as rotate_geometry, translate
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

from nesting_engine import SheetLayout, _make_item


_ROTATION_STEP_DEG = 15.0
_MAX_POSITION_CANDIDATES = 96
_GEOMETRY_EPS = 1e-7


def _polygon_for_item(item):
    points = item.get("dxf_contour")
    if not points:
        width, height = float(item["width"]), float(item["height"])
        points = [(0.0, 0.0), (width, 0.0), (width, height),
                  (0.0, height), (0.0, 0.0)]
    points = [(float(x), float(y)) for x, y in points]
    if len(points) < 4:
        raise ValueError(f"Contour DXF invalide pour {item.get('name', 'pièce')}.")
    if math.dist(points[0], points[-1]) > _GEOMETRY_EPS:
        points.append(points[0])
    polygon = Polygon(points)
    # SPLINE DXF peuvent contenir des milliers de points provenant de
    # l’approximation du lecteur ; garder une tolérance petite en mm réduit
    # nettement le coût des rotations sans changer les dimensions utiles.
    if len(points) > 500:
        polygon = polygon.simplify(0.25, preserve_topology=True)
    if not polygon.is_valid or polygon.area <= _GEOMETRY_EPS:
        raise ValueError(f"Contour DXF invalide pour {item.get('name', 'pièce')}.")
    return polygon


def _orientation_candidates(item, polygon, allow_rotation):
    if not allow_rotation or item["grain_locked"]:
        angles = [0.0]
    elif item.get("dxf_contour"):
        angle_set = {float(angle) for angle in range(0, 360, int(_ROTATION_STEP_DEG))}
        bounds = polygon.bounds
        straight_minimum = max(5.0, min(bounds[2] - bounds[0], bounds[3] - bounds[1]) * 0.08)
        vertices = list(polygon.exterior.coords)
        for start, end in zip(vertices, vertices[1:]):
            dx, dy = end[0] - start[0], end[1] - start[1]
            if math.hypot(dx, dy) < straight_minimum:
                continue
            heading = math.degrees(math.atan2(dy, dx))
            angle_set.add((-heading) % 360.0)
            angle_set.add((90.0 - heading) % 360.0)
            angle_set.add((180.0 - heading) % 360.0)
            angle_set.add((270.0 - heading) % 360.0)
        angles = sorted(angle_set)
    else:
        angles = [0.0, 90.0]

    candidates = []
    seen = set()
    for angle in angles:
        rotated = rotate_geometry(polygon, angle, origin=(0.0, 0.0), use_radians=False)
        min_x, min_y, max_x, max_y = rotated.bounds
        normalized = translate(rotated, xoff=-min_x, yoff=-min_y)
        width, height = normalized.bounds[2], normalized.bounds[3]
        key = (round(width, 4), round(height, 4), round(angle % 360.0, 4))
        if key in seen:
            continue
        seen.add(key)
        contour = [(float(x), float(y)) for x, y in normalized.exterior.coords]
        candidates.append((angle % 360.0, normalized, contour, width, height))
    return candidates


def _candidate_positions(shape, placed, sheet_width, sheet_length, margin, gap):
    shape_width, shape_height = shape.bounds[2], shape.bounds[3]
    max_x = sheet_width - margin - shape_width
    max_y = sheet_length - margin - shape_height
    if max_x < margin - _GEOMETRY_EPS or max_y < margin - _GEOMETRY_EPS:
        return []
    if not placed:
        return [(margin, margin)]

    positions = {(round(margin, 5), round(margin, 5))}
    shape_vertices = list(shape.exterior.coords)[:-1]
    for existing in placed:
        bounds = existing.bounds
        for px in (bounds[0], bounds[2]):
            for py in (bounds[1], bounds[3]):
                positions.add((round(px + gap, 5), round(py, 5)))
                positions.add((round(px - gap - shape_width, 5), round(py, 5)))
                positions.add((round(px, 5), round(py + gap, 5)))
                positions.add((round(px, 5), round(py - gap - shape_height, 5)))
        existing_vertices = list(existing.exterior.coords)[:-1]
        for qx, qy in shape_vertices:
            for px, py in existing_vertices:
                positions.add((round(px + gap - qx, 5), round(py - qy, 5)))
                positions.add((round(px - gap - qx, 5), round(py - qy, 5)))
                positions.add((round(px - qx, 5), round(py + gap - qy, 5)))
                positions.add((round(px - qx, 5), round(py - gap - qy, 5)))

    ordered = sorted(
        ((x, y) for x, y in positions
         if x >= margin - _GEOMETRY_EPS and y >= margin - _GEOMETRY_EPS
         and x + shape_width <= sheet_width - margin + _GEOMETRY_EPS
         and y + shape_height <= sheet_length - margin + _GEOMETRY_EPS),
        key=lambda point: (point[1], point[0]),
    )
    if len(ordered) > _MAX_POSITION_CANDIDATES:
        # Keep bottom-left positions and spread the remaining samples across
        # the sheet. Evaluating every vertex pair for every rotation scales
        # poorly when the user multiplies a part by many exemplars.
        stride = max(1, math.ceil(len(ordered) / _MAX_POSITION_CANDIDATES))
        ordered = ordered[::stride][:_MAX_POSITION_CANDIDATES]
    return ordered


def _place_item(item, orientations, sheets, sheet_width, sheet_length, margin,
                gap, fill_direction, start_index, max_sheets=None):
    best = None
    for sheet in sheets:
        placed = [placement["_geometry"] for placement in sheet.placements]
        usable = box(margin, margin, sheet_width - margin, sheet_length - margin)
        for angle, shape, contour, shape_width, shape_height in orientations:
            for x, y in _candidate_positions(shape, placed, sheet_width,
                                             sheet_length, margin, gap):
                candidate = translate(shape, xoff=x, yoff=y)
                if not usable.buffer(_GEOMETRY_EPS).covers(candidate):
                    continue
                overlaps = False
                contacts = 0
                for existing in placed:
                    distance = candidate.distance(existing)
                    if (gap > _GEOMETRY_EPS and distance < gap - _GEOMETRY_EPS) or (
                            gap <= _GEOMETRY_EPS and candidate.intersection(existing).area > _GEOMETRY_EPS):
                        overlaps = True
                        break
                    if distance <= gap + max(2.0, gap * 0.15):
                        contacts += 1
                if overlaps:
                    continue
                all_geometries = placed + [candidate]
                all_bounds = [geometry.bounds for geometry in all_geometries]
                extent_x = max(bound[2] for bound in all_bounds) - margin
                extent_y = max(bound[3] for bound in all_bounds) - margin
                primary, secondary = ((extent_x, extent_y) if fill_direction == "horizontal"
                                      else (extent_y, extent_x))
                # Favor compact clusters of actual shapes, not just a small
                # bounding rectangle. This keeps new triangles close to the
                # current group and exposes cavities for later placements.
                hull_area = unary_union(all_geometries).convex_hull.area
                score = (-contacts, hull_area, extent_x * extent_y,
                         primary, secondary, y, x, angle, sheet.sheet_index)
                if best is None or score < best[0]:
                    best = (score, sheet, candidate, contour, angle,
                            x, y, shape_width, shape_height)

    if best is None:
        if max_sheets is not None and len(sheets) >= max_sheets:
            return None
        fitting = [candidate for candidate in orientations
                   if candidate[3] <= sheet_width - 2 * margin + _GEOMETRY_EPS
                   and candidate[4] <= sheet_length - 2 * margin + _GEOMETRY_EPS]
        if not fitting:
            return None
        angle, shape, contour, shape_width, shape_height = min(
            fitting,
            key=lambda candidate: (candidate[3] * candidate[4], candidate[4], candidate[3], candidate[0]),
        )
        usable = box(margin, margin, sheet_width - margin, sheet_length - margin)
        candidate = translate(shape, xoff=margin, yoff=margin)
        if not usable.buffer(_GEOMETRY_EPS).covers(candidate):
            return None
        sheet = SheetLayout(start_index + len(sheets), sheet_width, sheet_length,
                            material=item["material"], thickness_mm=item["thickness_mm"])
        sheets.append(sheet)
        best = ((0.0, 0.0, 0.0, margin, margin, angle, sheet.sheet_index),
                sheet, candidate, contour, angle, margin, margin,
                shape_width, shape_height)

    _score, sheet, geometry, contour, angle, x, y, width, height = best
    placement = {
        "panel_id": item["panel_id"], "panel_name": item["name"],
        "x": x, "y": y, "w": width, "h": height,
        "rotated": abs(angle % 360.0) > _GEOMETRY_EPS,
        "rotation_deg": angle,
        "material": item["material"], "thickness_mm": item["thickness_mm"],
        "grain_locked": item["grain_locked"], "furniture": item["furniture"],
        "operation_code": item["operation_code"],
        "cable_pass_enabled": item["cable_pass_enabled"],
        "cable_pass_shape": item["cable_pass_shape"],
        "cable_pass_diameter_mm": item["cable_pass_diameter_mm"],
        "cable_pass_width_mm": item["cable_pass_width_mm"],
        "cable_pass_height_mm": item["cable_pass_height_mm"],
        "cable_pass_left": item["cable_pass_left"],
        "cable_pass_right": item["cable_pass_right"],
        "cable_pass_front_mm": item["cable_pass_front_mm"],
        "cable_pass_side_mm": item["cable_pass_side_mm"],
        "cable_pass_center_front": item["cable_pass_center_front"],
        "cable_pass_center_left": item["cable_pass_center_left"],
        "dxf_contour": contour,
        "_geometry": geometry,
    }
    sheet.placements.append(placement)
    return sheet


def nest_contour_panels_multi_sheet(sheet_width, sheet_length, panels, *,
                                    kerf=3.0, spacing=8.0, margin=15.0,
                                    allow_rotation=True, start_index=1,
                                    fill_direction="horizontal", max_sheets=None):
    """Place les formes sur leurs polygones réels, avec des angles libres.

    Une recherche par pas de 15° est complétée par les angles exacts qui
    alignent les longs segments sur la feuille. Les espaces entre les formes
    sont validés sur leur géométrie réelle, y compris dans les zones concaves.
    """
    sheet_width, sheet_length = float(sheet_width), float(sheet_length)
    kerf, spacing, margin = float(kerf), float(spacing), float(margin)
    if sheet_width <= 0 or sheet_length <= 0 or margin < 0 or kerf < 0 or spacing < 0:
        raise ValueError("Dimensions de feuille, marge, kerf ou espacement invalides.")
    if sheet_width <= 2 * margin or sheet_length <= 2 * margin:
        raise ValueError("La marge laisse une zone utile nulle sur la feuille.")

    # Essayer les paires et rosaces lorsque les contours s'y prêtent.
    # Le moteur général reste disponible si une feuille complète ne convient pas.
    from triangle_nesting import try_triangle_nesting
    triangle_sheets = try_triangle_nesting(
        sheet_width, sheet_length, panels, gap=kerf+spacing, margin=margin,
        allow_rotation=allow_rotation, start_index=start_index,
        polygon_for_item=_polygon_for_item,
    )
    if triangle_sheets is not None:
        if max_sheets is not None:
            triangle_sheets = triangle_sheets[:max_sheets]
        nest_contour_panels_multi_sheet.dernieres_non_placees = []
        return triangle_sheets

    expanded = []
    for panel in panels:
        item = _make_item(panel)
        for _ in range(max(0, int(getattr(panel, "quantity", 1) or 1))):
            expanded.append(dict(item))
    expanded.sort(key=lambda item: float(item["width"]) * float(item["height"]), reverse=True)
    # Alternate large and small contours so complementary triangles can fill
    # cavities before a large shape blocks access to them.
    if len(expanded) > 2:
        large_first = list(expanded)
        interleaved = []
        left, right = 0, len(large_first) - 1
        while left <= right:
            interleaved.append(large_first[left])
            left += 1
            if left <= right:
                interleaved.append(large_first[right])
                right -= 1
        expanded = interleaved

    sheets = []
    unplaced = []
    gap = kerf + spacing
    for item in expanded:
        polygon = _polygon_for_item(item)
        orientations = _orientation_candidates(item, polygon, allow_rotation)
        chosen = _place_item(item, orientations, sheets, sheet_width, sheet_length,
                             margin, gap, fill_direction, start_index, max_sheets)
        if chosen is None:
            unplaced.append({
                "panel_id": item["panel_id"], "panel_name": item["name"],
                "width": item["width"], "height": item["height"],
                "material": item["material"], "thickness_mm": item["thickness_mm"],
                "grain_locked": item["grain_locked"],
            })
    for sheet in sheets:
        for placement in sheet.placements:
            placement.pop("_geometry", None)
    nest_contour_panels_multi_sheet.dernieres_non_placees = unplaced
    return sheets
