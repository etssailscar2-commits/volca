"""Export G-code par feuille et par outil, à partir du nesting VOLCA CUT.

Post-processeur ISO générique à valider sur le contrôleur réel avant usinage.
Les trajectoires restent dans les coordonnées locales de chaque feuille.
"""
from __future__ import annotations
import math, os, re, unicodedata
from ncstudio_post import get_profile, validate_profile_settings

try:
    from shapely.geometry import Polygon, LineString, MultiPolygon, GeometryCollection
    from shapely.affinity import rotate as _rotate_polygon
    from shapely.validation import explain_validity
except ImportError:  # l'installation Windows doit installer shapely via requirements.txt
    Polygon = LineString = MultiPolygon = GeometryCollection = None
    _rotate_polygon = None
    explain_validity = None


def _ascii_gcode_comment(value):
    """Normalise les commentaires pour les contrôleurs n'acceptant que l'ASCII."""
    value = unicodedata.normalize("NFKD", str(value))
    return "".join(ch for ch in value if not unicodedata.combining(ch)).replace("—", "-").replace("’", "'")


def _slug(value):
    value = unicodedata.normalize('NFKD', str(value or 'feuille'))
    value = ''.join(c for c in value if not unicodedata.combining(c))
    return re.sub(r'[^A-Za-z0-9_-]+', '_', value).strip('_') or 'feuille'

def _fmt(v): return f"{float(v):.3f}".rstrip('0').rstrip('.') or '0'
def _line(x,y,z,feed=None):
    s=f"G1 X{_fmt(x)} Y{_fmt(y)} Z{_fmt(z)}"
    return s+(f" F{_fmt(feed)}" if feed is not None else '')

def _rect_contour(x,y,w,h):
    # Départ impérativement au milieu du côté le plus long, jamais dans un coin.
    if w >= h:
        p=[(x+w/2,y+h),(x+w,y+h),(x+w,y),(x,y),(x,y+h),(x+w/2,y+h)]
    else:
        p=[(x,y+h/2),(x,y),(x+w,y),(x+w,y+h),(x,y+h),(x,y+h/2)]
    return p


def _start_closed_path_on_longest_straight(points, tolerance_deg=1.5):
    """Start a closed contour at the midpoint of its longest straight run."""
    path = [(float(x), float(y)) for x, y in points]
    if len(path) < 4:
        return path
    if math.dist(path[0], path[-1]) > 1e-8:
        path.append(path[0])
    ring = path[:-1]
    count = len(ring)
    if count < 3:
        return path
    lengths = []
    angles = []
    for index in range(count):
        x0, y0 = ring[index]
        x1, y1 = ring[(index + 1) % count]
        dx, dy = x1 - x0, y1 - y0
        lengths.append(math.hypot(dx, dy))
        angles.append(math.atan2(dy, dx))
    tolerance = math.radians(float(tolerance_deg))

    def turn_difference(a, b):
        return abs((a - b + math.pi) % (2.0 * math.pi) - math.pi)

    starts = [index for index in range(count)
              if turn_difference(angles[index], angles[(index - 1) % count]) > tolerance]
    if not starts:
        starts = [0]
    best = None
    ordered_starts = sorted(starts)
    for position, start in enumerate(ordered_starts):
        next_start = ordered_starts[(position + 1) % len(ordered_starts)]
        if position == len(ordered_starts) - 1:
            next_start += count
        edge_indices = [index % count for index in range(start, next_start)]
        run_length = sum(lengths[index] for index in edge_indices)
        if best is None or run_length > best[0]:
            best = (run_length, edge_indices)
    if best is None or best[0] <= 1e-8:
        return path

    halfway = best[0] / 2.0
    traversed = 0.0
    edge_index = best[1][-1]
    fraction = 0.5
    for index in best[1]:
        length = lengths[index]
        if traversed + length >= halfway:
            edge_index = index
            fraction = (halfway - traversed) / max(length, 1e-12)
            break
        traversed += length
    a = ring[edge_index]
    b = ring[(edge_index + 1) % count]
    midpoint = (a[0] + (b[0] - a[0]) * fraction,
                a[1] + (b[1] - a[1]) * fraction)
    result = [midpoint]
    vertex = (edge_index + 1) % count
    while True:
        result.append(ring[vertex])
        if vertex == edge_index:
            break
        vertex = (vertex + 1) % count
    result.append(midpoint)
    return result

def _reverse_open(points):
    return list(reversed(points))


def _rotate_closed(points, start_index):
    """Change le point d'entrée d'un contour fermé sans inverser son sens."""
    ring = list(points[:-1])
    if not ring:
        return list(points)
    ring = ring[start_index:] + ring[:start_index]
    return ring + [ring[0]]


def _operation_has_fixed_start(op):
    name = unicodedata.normalize("NFKD", str(op)).upper()
    name = "".join(char for char in name if not unicodedata.combining(char))
    return name.startswith("CONTOUR PIECE") or "DETOURAGE" in name


def _operation_entry_candidates(op, points):
    """Points d'entrée autorisés pour la recherche du trajet le plus court."""
    if _operation_has_fixed_start(op):
        return [points[0]]
    if len(points) > 2 and math.dist(points[0], points[-1]) <= 1e-8:
        return list(points[:-1])
    return [points[0], points[-1]]


def _orient_operation(op, points, depth, current):
    """Fixe le départ du détourage et optimise l'entrée des autres parcours."""
    points = list(points)
    if _operation_has_fixed_start(op):
        return (op, points, depth)
    closed = len(points) > 2 and math.dist(points[0], points[-1]) <= 1e-8
    candidates = ([_rotate_closed(points, index) for index in range(len(points) - 1)]
                  if closed else [points, _reverse_open(points)])
    chosen = min(candidates, key=lambda candidate:
                 (candidate[0][0] - current[0]) ** 2 + (candidate[0][1] - current[1]) ** 2)
    return (op, chosen, depth)


def _route_distance(operations, start=(0.0, 0.0)):
    """Distance XY des déplacements rapides entre opérations (mm)."""
    current = (float(start[0]), float(start[1]))
    total = 0.0
    for op, points, depth in operations:
        if len(points) < 2:
            continue
        total += math.hypot(points[0][0] - current[0], points[0][1] - current[1])
        current = points[-1]
    return total


def _operation_phase(operation, operation_order=None):
    """Rang d'opération selon l'ordre des onglets, avec un ordre par défaut sûr."""
    name = unicodedata.normalize("NFKD", str(operation)).upper()
    name = "".join(char for char in name if not unicodedata.combining(char))
    if "PERCAGE" in name:
        prefix = "drill"
    elif "RAINURE" in name or "RAINUR" in name:
        prefix = "groove"
    elif "LED" in name:
        prefix = "led"
    elif "PASSE CABLE" in name or "PASSE-CABLE" in name:
        prefix = "cable_pass"
    elif "DETOURAGE" in name or "CONTOUR PIECE" in name:
        prefix = "profile"
    elif "COUPE" in name or "SEPARATION" in name:
        prefix = "cut"
    else:
        return len(operation_order or ()) + 6
    default_order = ("drill", "groove", "led", "cable_pass", "profile", "cut")
    order = list(operation_order) if isinstance(operation_order, (list, tuple)) else []
    order = [item for item in order if item in default_order]
    order.extend(item for item in default_order if item not in order)
    return order.index(prefix)


def _operation_enabled(settings, prefix):
    """True unless the user unchecked the operation in its G-code tab."""
    enabled = settings.get("operation_enabled", {})
    if not isinstance(enabled, dict):
        return True
    return bool(enabled.get(prefix, True))

def _tool_group_order(item, settings=None):
    (diameter, tool_number), operations = item
    operation_order = (settings or {}).get("operation_order")
    phase = min((_operation_phase(operation[0], operation_order) for operation in operations), default=4)
    return phase, float(diameter), tool_number or 0

def _optimise_operations(operations, start=(0.0, 0.0), operation_order=None):
    """Optimise les déplacements XY par plus proche voisin + amélioration 2-opt.

    Le détourage garde son point d'entrée fixe. Les autres parcours peuvent tourner
    autour de leur contour fermé ou être inversés s'ils réduisent le déplacement.
    Les profondeurs et identifiants restent attachés à leur géométrie.
    Pour préserver la réactivité de l'interface, le 2-opt est plafonné à 250 opérations.
    """
    phases = sorted({_operation_phase(op, operation_order) for op, points, _depth in operations if len(points) >= 2})
    if len(phases) > 1:
        ordered_all = []
        current = (float(start[0]), float(start[1]))
        for phase in phases:
            phase_operations = [operation for operation in operations if len(operation[1]) >= 2 and _operation_phase(operation[0], operation_order) == phase]
            phase_ordered = _optimise_operations(phase_operations, start=current, operation_order=operation_order)
            ordered_all.extend(phase_ordered)
            if phase_ordered:
                current = phase_ordered[-1][1][-1]
        return ordered_all
    pending = [(op, list(points), depth) for op, points, depth in operations if len(points) >= 2]
    if len(pending) < 2:
        current = (float(start[0]), float(start[1]))
        return [_orient_operation(op, pts, depth, current) for op, pts, depth in pending]

    current = (float(start[0]), float(start[1]))
    ordered = []
    while pending:
        best_i = min(range(len(pending)), key=lambda i:
            min((point[0] - current[0]) ** 2 + (point[1] - current[1]) ** 2
                for point in _operation_entry_candidates(pending[i][0], pending[i][1])))
        op, pts, depth = pending.pop(best_i)
        item = _orient_operation(op, pts, depth, current)
        ordered.append(item)
        current = item[1][-1]

    if len(ordered) <= 250:
        # 2-opt sur l'ordre des opérations. L'orientation est recalculée à
        # chaque évaluation afin de comparer les vrais points d'entrée/sortie.
        def orient_sequence(sequence):
            pos = (float(start[0]), float(start[1]))
            result = []
            for op, pts, depth in sequence:
                item = _orient_operation(op, pts, depth, pos)
                result.append(item)
                pos = item[1][-1]
            return result

        best = orient_sequence(ordered)
        best_cost = _route_distance(best, start)
        for _ in range(8):
            improved = False
            for i in range(len(best) - 1):
                for j in range(i + 1, len(best)):
                    candidate = orient_sequence(best[:i] + list(reversed(best[i:j+1])) + best[j+1:])
                    cost = _route_distance(candidate, start)
                    if cost < best_cost - 1e-7:
                        best, best_cost, improved = candidate, cost, True
            if not improved:
                break
        ordered = best
    return ordered

def _nearest_order(paths, start=(0.0, 0.0)):
    """Compatibilité : renvoie les chemins dans l'ordre optimisé."""
    return [points for _, points, _ in _optimise_operations(
        [(str(i), p, 0.0) for i, p in enumerate(paths)], start=start)]

def _emit_tabbed_pass(lines, points, z, tab_z, count, width, plunge_feed, cut_feed, positions=None):
    """Suit le contour en remontant localement pour conserver les attaches."""
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    perimeter = sum(lengths)
    if perimeter <= 0 or count < 1 or width <= 0 or width*count >= perimeter:
        raise ValueError('Nombre ou largeur des attaches incompatible avec le contour.')
    centers = positions if positions is not None else [(i+0.5)*perimeter/count for i in range(count)]
    intervals = [(center-width/2, center+width/2) for center in centers]
    boundaries = sorted({v for interval in intervals for v in interval})
    lines.append(_line(*points[0], z, plunge_feed))
    travelled = 0.0
    active = False
    for a, b, length in zip(points, points[1:], lengths):
        if length <= 1e-9:
            continue
        end = travelled+length
        cuts = [v for v in boundaries if travelled+1e-9 < v < end-1e-9] + [end]
        for cut in cuts:
            t = (cut-travelled)/length
            x, y = a[0]+t*(b[0]-a[0]), a[1]+t*(b[1]-a[1])
            lines.append(f'G1 X{_fmt(x)} Y{_fmt(y)} F{_fmt(cut_feed)}')
            # État juste après cette position, y compris aux sommets.
            next_active = any(lo-1e-8 <= cut < hi-1e-8 for lo, hi in intervals)
            if next_active != active:
                lines.append(_line(x, y, tab_z if next_active else z, plunge_feed))
                active = next_active
        travelled = end


def _emit_path(lines, points, depth, stepdown, safe_z, plunge_feed, cut_feed, ramp_length=0.0, tabs=None):
    """Émet les passes en gardant le point d'entrée et l'outil bas entre passes."""
    if len(points)<2: return
    passes=max(1,int(math.ceil(depth/stepdown)))
    closed = len(points) > 2 and math.dist(points[0], points[-1]) <= 1e-8
    ramp_length = float(ramp_length or 0.0)
    if not math.isfinite(ramp_length) or ramp_length < 0:
        raise ValueError('Longueur de rampe invalide : elle doit être positive ou nulle.')
    sx, sy = points[0]
    lines += [f"G0 Z{_fmt(safe_z)}", f"G0 X{_fmt(sx)} Y{_fmt(sy)}"]
    for n in range(1,passes+1):
        z=-min(depth,n*stepdown)
        # Les lignes ouvertes alternent leur sens pour revenir au départ sans
        # remonter en Z. Les contours fermés reviennent déjà à leur départ.
        pass_points = points if closed or n % 2 == 1 else list(reversed(points))
        sx, sy = pass_points[0]
        if tabs and closed and z < tabs['z']-1e-9:
            _emit_tabbed_pass(lines, pass_points, z, tabs['z'], tabs['count'],
                              tabs['width'], plunge_feed, cut_feed, tabs.get('positions'))
            continue
        ramp_end = None
        if ramp_length > 0:
            dx,dy = pass_points[1][0]-sx, pass_points[1][1]-sy
            first_length = math.hypot(dx,dy)
            if first_length > 1e-9:
                actual = min(ramp_length, first_length)
                ratio = actual / first_length
                ramp_end = (sx + dx*ratio, sy + dy*ratio)
                lines.append(_line(ramp_end[0], ramp_end[1], z, plunge_feed))
            else:
                lines.append(_line(sx, sy, z, plunge_feed))
        else:
            lines.append(_line(sx,sy,z,plunge_feed))
        for x,y in pass_points[1:]:
            if ramp_end is not None and abs(x-ramp_end[0]) < 1e-8 and abs(y-ramp_end[1]) < 1e-8:
                continue
            lines.append(f"G1 X{_fmt(x)} Y{_fmt(y)} F{_fmt(cut_feed)}")
    lines.append(f"G0 Z{_fmt(safe_z)}")

def _op_depth(settings, op):
    if str(op).startswith('CONTOUR PIECE') or op == 'DETOURAGE':
        key = 'profile_depth'
    else:
        key = {'LED':'led_depth', 'RAINURE':'groove_depth', 'COUPE':'cut_depth',
               'SEPARATION CNC DE LA ZONE':'cut_depth', 'PASSE CABLE':'cable_pass_depth',
               'PERCAGE':'drill_depth'}.get(op, 'cut_depth')
    return float(settings.get(key, settings['cut_depth']))

def build_sheet_toolpaths(sheet, settings):
    """Retourne {diametre: [(operation, points, profondeur), ...]} pour une feuille."""
    paths={}; kerf=float(getattr(sheet,'_cnc_kerf_mm',3.0)); led_w=float(getattr(sheet,'_led_width_mm',10.0))
    led_d=float(getattr(sheet,'_led_distance_mm',20.0)); rain_d=float(getattr(sheet,'_rainure_distance_mm',20.0))
    tools={'LED':float(settings.get('led_tool_mm',8)), 'RAINURE':float(settings.get('groove_tool_mm',6)),
           'COUPE':float(settings.get('cut_tool_mm',5)), 'DETOURAGE':float(settings.get('profile_tool_mm',5)),
           'PASSE CABLE':float(settings.get('cable_pass_tool_mm', settings.get('profile_tool_mm', 5))),
           'PERCAGE':float(settings.get('drill_tool_mm',5))}
    def add(op, pts):
        # Contrôle commun de toutes les opérations : LED, rainures, détourage
        # et séparation doivent rester dans les limites physiques de la feuille.
        # Le contrôle en amont de la pièce ne suffit pas : un décalage métier
        # (distance LED/rainure ou prolongation) peut déplacer le parcours dehors.
        eps = 1e-6
        for px, py in pts:
            if (not math.isfinite(float(px)) or not math.isfinite(float(py)) or
                    float(px) < -eps or float(py) < -eps or
                    float(px) > float(sheet.width) + eps or
                    float(py) > float(sheet.length) + eps):
                raise ValueError(
                    f'Parcours {op} hors feuille : X={float(px):g}, Y={float(py):g} mm. '
                    'Vérifiez les distances et les dimensions de la pièce.'
                )
        dia=tools['DETOURAGE' if op.startswith('CONTOUR PIECE') else ('COUPE' if op.startswith('SEPARATION CNC') else op)]
        if dia<=0: raise ValueError(f'Diamètre outil invalide pour {op}.')
        paths.setdefault(dia,[]).append((op,pts,_op_depth(settings,op)))
    for idx,pl in enumerate(sheet.placements,1):
        x,y,w,h=(float(pl[k]) for k in ('x','y','w','h'))
        if min(x,y,w,h)<0 or w<=0 or h<=0 or x+w>float(sheet.width)+1e-5 or y+h>float(sheet.length)+1e-5:
            raise ValueError(f'Géométrie invalide ou hors feuille pour la pièce {idx}.')
        op=(pl.get('operation_code') or '').strip().upper().replace(' ',''); rotated=bool(pl.get('rotated'))
        if 'LED' in op and led_w>0 and _operation_enabled(settings, 'led'):
            if rotated:
                cy=y+max(0,h-led_d-led_w/2); pts=[(x-1.5,cy),(x+w+1.5,cy)]
            else:
                cx=x+led_d+led_w/2; pts=[(cx,y-1.5),(cx,y+h+1.5)]
            if any(px<0 or py<0 or px>float(sheet.width) or py>float(sheet.length) for px,py in pts):
                raise ValueError(f'Prolongation LED hors feuille pour la pièce {idx}.')
            add('LED',pts)
        if op in ('R','LED+R','R+LED') and _operation_enabled(settings, 'groove'):
            off=max(0,rain_d-kerf/2)
            pts=[(x,y+off),(x+w,y+off)] if rotated else [(x+w-off,y),(x+w-off,y+h)]
            add('RAINURE',pts)
        if pl.get('cable_pass_enabled') and _operation_enabled(settings, 'cable_pass'):
            rotated = bool(pl.get('rotated'))
            source_width = h if rotated else w
            source_height = w if rotated else h
            shape = str(pl.get('cable_pass_shape', 'Rond')).strip().lower()
            diameter = float(pl.get('cable_pass_diameter_mm', 0) or 0)
            pass_width = diameter if shape == 'rond' else float(pl.get('cable_pass_width_mm', 0) or 0)
            pass_height = diameter if shape == 'rond' else float(pl.get('cable_pass_height_mm', 0) or 0)
            side_distance = (source_height / 2.0 if pl.get('cable_pass_center_left') else
                             float(pl.get('cable_pass_side_mm', 0) or 0))
            front_distance = (source_width / 2.0 if pl.get('cable_pass_center_front') else
                              float(pl.get('cable_pass_front_mm', 0) or 0))
            centers = []
            if pl.get('cable_pass_left'):
                centers.append(side_distance)
            if pl.get('cable_pass_right'):
                centers.append(source_height - side_distance)
            centers = sorted(set(round(value, 8) for value in centers))
            if not centers:
                raise ValueError(f'Aucune position gauche/droite pour le passe-câble de la pièce {idx}.')
            if min(pass_width, pass_height) <= 0:
                raise ValueError(f'Dimensions invalides du passe-câble de la pièce {idx}.')
            for center_y in centers:
                if rotated:
                    cx, cy = x + center_y, y + source_width - front_distance
                    draw_width, draw_height = pass_height, pass_width
                else:
                    cx, cy = x + front_distance, y + center_y
                    draw_width, draw_height = pass_width, pass_height
                if shape == 'rond':
                    radius = diameter / 2.0
                    pts = [(cx + radius * math.cos(2 * math.pi * n / 64),
                            cy + radius * math.sin(2 * math.pi * n / 64)) for n in range(65)]
                elif shape == 'rectangle':
                    pts = [(cx-draw_width/2, cy-draw_height/2),
                           (cx+draw_width/2, cy-draw_height/2),
                           (cx+draw_width/2, cy+draw_height/2),
                           (cx-draw_width/2, cy+draw_height/2),
                           (cx-draw_width/2, cy-draw_height/2)]
                else:
                    raise ValueError(f'Forme de passe-câble inconnue pour la pièce {idx} : {shape}.')
                path_mode = str(settings.get('cable_pass_path', 'Contour intérieur'))
                if path_mode == 'Contour intérieur':
                    for compensated in _offset_closed_paths(pts, -tools['PASSE CABLE'] / 2.0):
                        add('PASSE CABLE', compensated)
                elif path_mode == 'Sur le trait':
                    add('PASSE CABLE', pts)
                else:
                    raise ValueError(f"Le parcours '{path_mode}' n'est pas adapté au passe-câble.")
        # Le détourage est distinct et conserve le départ milieu du côté long.
        if _operation_enabled(settings, 'profile'):
            dxf_contour = pl.get('dxf_contour')
            if dxf_contour:
                if pl.get('rotation_deg') is not None:
                    pts = [(x + float(px), y + float(py)) for px, py in dxf_contour]
                elif rotated:
                    source_height = w
                    pts = [(x + source_height - float(py), y + float(px))
                           for px, py in dxf_contour]
                else:
                    pts = [(x + float(px), y + float(py)) for px, py in dxf_contour]
                if len(pts) > 2 and math.dist(pts[0], pts[-1]) > 1e-8:
                    pts.append(pts[0])
                pts = _start_closed_path_on_longest_straight(pts)
                add(f'CONTOUR PIECE {idx:03d}', pts)
            else:
                add(f'CONTOUR PIECE {idx:03d}',_rect_contour(x,y,w,h))
    if _operation_enabled(settings, 'drill'):
        for point in getattr(sheet, '_manual_drill_points', []):
            add('PERCAGE', [point, point])
    # Éventuelle ligne de séparation de zone, classée comme coupe.
    if _operation_enabled(settings, 'cut'):
        cuts = getattr(sheet, '_cnc_cut_lines', None)
        if cuts is None:
            cuts = [(getattr(sheet, '_cnc_cut_axis', 'Y'), sheet._cnc_cut_line_mm)] if hasattr(sheet, '_cnc_cut_line_mm') else []
        for axis, coordinate in cuts:
            c = float(coordinate)
            pts = [(c, 0), (c, float(sheet.length))] if axis == 'X' else [(0, c), (float(sheet.width), c)]
            add('SEPARATION CNC DE LA ZONE', pts)
    return paths

def _operation_tool_number(op, settings):
    """Numéro physique d'outil affecté à une opération (T1, T2...)."""
    key = ('led' if op == 'LED' else 'groove' if op == 'RAINURE' else
           'cable_pass' if op == 'PASSE CABLE' else
           'drill' if op == 'PERCAGE' else 'profile' if op.startswith('CONTOUR PIECE') or op == 'DETOURAGE' else 'cut')
    raw = settings.get(key + '_tool_number', settings.get(key + '_tool_id'))
    if raw in (None, '', 0, 0.0, '0', '0.0'):
        return None
    try:
        number = int(raw)
    except (TypeError, ValueError):
        raise ValueError(f'Numéro d’outil invalide pour {op} : {raw!r}.')
    if number < 1 or number > 99:
        raise ValueError(f'Le numéro d’outil pour {op} doit être compris entre 1 et 99.')
    return number

def _split_tool_groups(groups, settings):
    """Sépare les outils physiques même lorsque leurs diamètres sont identiques."""
    result = {}
    for diameter, operations in groups.items():
        for operation in operations:
            number = _operation_tool_number(operation[0], settings)
            key = (float(diameter), number)
            result.setdefault(key, []).append(operation)
    return result

def generate_gcode_for_tool(sheet, tool_diameter, operations, settings, tool_number=None):
    safe=float(settings['safe_z']); step=float(settings['stepdown']); cut=float(settings['cut_feed']); plunge=float(settings['plunge_feed'])
    if min(safe,step,cut,plunge)<=0: raise ValueError('Hauteur, passe et avances doivent être positives.')
    rpm=int(float(settings.get('spindle_rpm',0) or 0)); lines=[
        f"(VOLCA CUT - FEUILLE {getattr(sheet,'sheet_index',1)} - OUTIL {tool_diameter:g} MM)",
        f"(Operations: {', '.join(sorted(set(o for o,_,_ in operations)))})",
        f"(Zone locale: {_fmt(sheet.width)} x {_fmt(sheet.length)} mm)",
        f"(decalage X global a appliquer: {_fmt(getattr(sheet, '_cnc_zone_offset_x_mm', 0.0))} mm)",
        f"(decalage Y global a appliquer: {_fmt(getattr(sheet, '_cnc_zone_offset_mm', 0.0))} mm)",
        f"(Postprocesseur : {_ascii_gcode_comment(get_profile(settings.get('postprocessor')).label)})",
        '(Compensation rayon outil non appliquee - trajectoires nominales)',
        'G21','G90','G17','G94','G40','G49','G80','G54',f'G0 Z{_fmt(safe)}']
    for warning in validate_profile_settings(settings):
        lines.append(f'(ATTENTION : {_ascii_gcode_comment(warning)})')
    if tool_number is not None:
        number = int(tool_number)
        if not 1 <= number <= 99:
            raise ValueError('Le numéro d’outil doit être compris entre 1 et 99.')
        lines.extend([f'(Outil physique T{number} - Ø {tool_diameter:g} mm)', f'T{number} M6'])
    if rpm>0: lines.append(f'S{rpm} M3')
    else: lines.append('(Broche non commandee)')
    # L'optimiseur transporte l'opération et sa profondeur avec la géométrie :
    # aucune réassociation approximative par proximité (ambiguë pour doublons).
    ordered = _optimise_operations(
        operations, start=(0.0, 0.0), operation_order=settings.get('operation_order'),
    )
    paired_tabs = None
    for op, pts, depth in ordered:
        op_base = op.replace(' FINITION', '')
        is_finishing = op.endswith(' FINITION')
        op_key = ('led' if op_base == 'LED' else 'groove' if op_base == 'RAINURE' else
                  'cable_pass' if op_base == 'PASSE CABLE' else
                  'drill' if op == 'PERCAGE' else 'profile' if op.startswith('CONTOUR PIECE') or op == 'DETOURAGE' else 'cut')
        op_step = float(settings.get(op_key + '_stepdown', step))
        op_feed_key = op_key + '_feed'
        op_plunge_key = op_key + '_plunge'
        op_feed = float(settings.get(op_key + '_finish_feed', settings.get(op_feed_key, cut)) if is_finishing else settings.get(op_feed_key, cut))
        op_plunge = float(settings.get(op_plunge_key, plunge))
        ramp_raw = settings.get(op_key + '_ramp_length_mm', settings.get('ramp_length_mm', 0))
        ramp_length = float(ramp_raw or 0) if str(settings.get(op_key + '_ramp_enabled', settings.get('ramp_enabled', 'Non'))).strip().lower() in ('oui', 'yes', '1', 'true', 'on') else 0.0
        if min(op_step, op_feed, op_plunge) <= 0:
            raise ValueError(f'Paramètres de passe/avance invalides pour {op}.')
        lines.append(f"({op})")
        tabs = None
        if (op.startswith('CONTOUR PIECE') or op == 'DETOURAGE') and str(settings.get('profile_tabs_enabled', 'Non')).strip().lower() in ('oui', 'yes', '1', 'true', 'on'):
            thickness = float(settings.get('material_thickness', getattr(sheet, 'thickness_mm', 0)) or 0)
            height = float(settings.get('profile_tabs_height_mm', 2))
            width = float(settings.get('profile_tabs_width_mm', 8))
            raw_count = float(settings.get('profile_tabs_count', 4))
            max_gap = float(settings.get('profile_tabs_gap_mm', 30))
            if (not all(math.isfinite(v) for v in (thickness, height, width, raw_count, max_gap)) or max_gap < 0 or
                    thickness <= 0 or not 0 < height < thickness or width <= 0 or
                    raw_count < 1 or not raw_count.is_integer() or raw_count > 100):
                raise ValueError('Réglages des attaches invalides. Vérifiez leur nombre, largeur et hauteur.')
            if depth < thickness-1e-6:
                raise ValueError('Avec les attaches, la profondeur du détourage doit atteindre au moins l’épaisseur matière.')
            if len(pts) < 3 or math.dist(pts[0], pts[-1]) > 1e-6:
                raise ValueError('Les attaches exigent un contour de détourage fermé.')
            # La longueur de remontée inclut le diamètre pour conserver la
            # largeur de matière demandée après passage de la fraise.
            travel_width = width+float(tool_diameter)
            if paired_tabs is None:
                from holding_tabs import paired_positions
                paired_tabs = paired_positions(ordered, int(raw_count), travel_width,
                                               float(tool_diameter), max_gap)
            centers = paired_tabs.get(op)
            tabs = {'z': -(thickness-height), 'count': len(centers) if centers is not None else int(raw_count),
                    'width': travel_width, 'positions': centers}
            if centers is not None and len(centers) < int(raw_count):
                lines.append(f'(Attaches alignees : {len(centers)} sur {int(raw_count)} demandees)')
        _emit_path(lines,pts,depth,op_step,safe,op_plunge,op_feed,ramp_length=ramp_length,tabs=tabs)
        cur=pts[-1]
    lines += ['M5',f'G0 Z{_fmt(safe)}','G0 X0 Y0','M30','']
    for n,line in enumerate(lines,1):
        if line.startswith('('): continue
        def check_coordinate(match):
            axis, raw = match.groups()
            value = float(raw)
            limit = float(sheet.width if axis == 'X' else sheet.length)
            # Le G-code est écrit au millième. Si l'arrondi seul dépasse
            # la limite, rabattre la coordonnée vers l'intérieur de la feuille.
            if limit < value <= limit + 0.0005001:
                return axis + _fmt(math.floor(limit * 1000) / 1000)
            if -0.0005001 <= value < 0:
                return axis + '0'
            if not 0 <= value <= limit:
                raise ValueError(f'Trajectoire hors feuille {axis}={raw} mm, limite {limit:g} mm, ligne {n}.')
            return match.group(0)
        lines[n-1] = re.sub(r'\b([XY])(-?\d+(?:\.\d+)?)', check_coordinate, line)
    return '\n'.join(lines)

def export_gcode_files(sheets, folder, settings):
    os.makedirs(folder,exist_ok=True); files=[]
    for sheet in sheets:
        groups=build_sheet_toolpaths(sheet,settings)
        base=f"{_slug(getattr(sheet,'material','materiau'))}_{_slug(getattr(sheet,'thickness_mm',''))}_feuille_{int(sheet.sheet_index):02d}"
        for (dia, tool_number),ops in sorted(
                _split_tool_groups(groups, settings).items(),
                key=lambda item: _tool_group_order(item, settings)):
            content=generate_gcode_for_tool(sheet,dia,ops,settings,tool_number=tool_number)
            ext = get_profile(settings.get('postprocessor')).extension
            tool_suffix = f'_T{tool_number}' if tool_number is not None else ''
            name=f'{base}_outil_{_fmt(dia).replace(".","p")}mm{tool_suffix}{ext}'; path=os.path.join(folder,name)
            with open(path,'w',encoding='ascii',newline='\n') as f:f.write(content)
            files.append(path)
    return files

# Compatibilité avec les anciens tests et appels : fusionne les outils en un
# programme générique, mais le nouvel export principal reste par outil.
def generate_gcode_for_sheet(sheet,settings):
    groups=build_sheet_toolpaths(sheet,settings); chunks=[]
    for (dia, tool_number),ops in sorted(
            _split_tool_groups(groups, settings).items(),
            key=lambda item: _tool_group_order(item, settings)):
        chunks.append(generate_gcode_for_tool(sheet,dia,ops,settings,tool_number=tool_number))
    return '\n'.join(chunks)


def _dxf_entity_points(entity, arc_steps=48):
    """Convertit une primitive DXF en points XY, sans modifier le dessin source."""
    layer, category, kind = entity[:3]
    if kind == 'line':
        return [tuple(entity[3]), tuple(entity[4])], False
    if kind == 'poly':
        return [tuple(p) for p in entity[3]], bool(entity[4])
    if kind == 'circle':
        cx, cy = entity[3]; r = float(entity[4])
        return ([(cx+r*math.cos(2*math.pi*i/arc_steps), cy+r*math.sin(2*math.pi*i/arc_steps))
                 for i in range(arc_steps+1)]), True
    if kind == 'point':
        point = tuple(entity[3])
        return [point, point], False
    if kind == 'arc':
        cx, cy = entity[3]; r = float(entity[4])
        start, end = math.radians(float(entity[5])), math.radians(float(entity[6]))
        sweep = (end-start) % (2*math.pi)
        steps = max(8, int(arc_steps*sweep/(2*math.pi)))
        return ([(cx+r*math.cos(start+sweep*i/steps), cy+r*math.sin(start+sweep*i/steps))
                 for i in range(steps+1)]), False
    return [], False



def _signed_area(points):
    pts = points[:-1] if len(points) > 2 and points[0] == points[-1] else points
    return 0.5 * sum(pts[i][0] * pts[(i+1) % len(pts)][1] - pts[(i+1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))

def _offset_closed_polyline(points, distance):
    """Décalage 2D d'un contour fermé par intersections de droites (coins en onglet).
    distance positive = côté extérieur, négative = côté intérieur, indépendamment du sens DXF.
    """
    pts = [(float(x), float(y)) for x, y in points]
    if len(pts) > 1 and math.dist(pts[0], pts[-1]) < 1e-8: pts.pop()
    if len(pts) < 3: raise ValueError('Un contour décalé doit contenir au moins trois sommets.')
    if abs(_signed_area(pts)) < 1e-8: raise ValueError('Contour fermé invalide : aire nulle.')
    ccw = _signed_area(pts) > 0
    shifted=[]
    n=len(pts)
    for i in range(n):
        a=pts[i]; b=pts[(i+1)%n]
        dx=b[0]-a[0]; dy=b[1]-a[1]; length=math.hypot(dx,dy)
        if length < 1e-8: raise ValueError('Contour invalide : segment de longueur nulle.')
        # Normale extérieure du contour.
        nx,ny=(dy/length,-dx/length) if ccw else (-dy/length,dx/length)
        shifted.append(((a[0]+distance*nx,a[1]+distance*ny),(dx,dy)))
    result=[]
    for i in range(n):
        (p1,d1)=shifted[(i-1)%n]; (p2,d2)=shifted[i]
        cross=d1[0]*d2[1]-d1[1]*d2[0]
        if abs(cross)<1e-10:
            q=p2
        else:
            delta=(p2[0]-p1[0],p2[1]-p1[1])
            t=(delta[0]*d2[1]-delta[1]*d2[0])/cross
            q=(p1[0]+t*d1[0],p1[1]+t*d1[1])
        if not all(math.isfinite(v) for v in q): raise ValueError('Échec du calcul du décalage de contour.')
        result.append(q)
    result.append(result[0])
    if abs(_signed_area(result)) < 1e-8: raise ValueError('Le décalage produit un contour dégénéré.')
    return result


def _require_polygon_engine():
    if Polygon is None:
        raise RuntimeError("Le moteur géométrique Shapely est requis : installez les dépendances de requirements.txt.")


def _polygon_from_ring(points):
    """Construit une région polygonale et refuse les géométries invalides."""
    _require_polygon_engine()
    if len(points) < 4 or math.dist(points[0], points[-1]) > 1e-7:
        raise ValueError("L’ébauche exige un contour DXF fermé.")
    polygon = Polygon(points)
    if polygon.is_empty:
        raise ValueError("Contour fermé vide.")
    if not polygon.is_valid:
        reason = explain_validity(polygon) if explain_validity else "géométrie invalide"
        raise ValueError(f"Contour DXF invalide ({reason}). Corrigez le contour avant l’usinage.")
    if polygon.area <= 1e-8:
        raise ValueError("Contour fermé de surface nulle.")
    return polygon


def _pocket_region_from_rings(rings):
    """Construit une ou plusieurs zones de poche avec trous et îlots imbriqués.

    Les contours fermés sont classés par profondeur d'imbrication : niveau pair
    = matière à enlever, niveau impair = îlot à préserver. Les zones disjointes
    et les îlots dans les trous sont conservés.
    """
    _require_polygon_engine()
    clean = []
    for ring in rings:
        pts = [(float(x), float(y)) for x, y in ring]
        if len(pts) >= 3 and math.dist(pts[0], pts[-1]) > 1e-7:
            pts.append(pts[0])
        poly = _polygon_from_ring(pts)
        clean.append((pts, poly))
    if not clean:
        raise ValueError("Aucun contour fermé fourni pour la poche.")
    parents = []
    for i, (_, poly) in enumerate(clean):
        containers = [(other.area, j) for j, (_, other) in enumerate(clean)
                      if i != j and other.area > poly.area and other.contains(poly.representative_point())
                      and other.contains(poly)]
        parents.append(min(containers)[1] if containers else None)
    depths = []
    for i in range(len(clean)):
        depth, parent, seen = 0, parents[i], {i}
        while parent is not None:
            if parent in seen:
                raise ValueError("Imbrication de contours cyclique/invalide.")
            seen.add(parent); depth += 1; parent = parents[parent]
        depths.append(depth)
    polygons = []
    for i, (shell, poly) in enumerate(clean):
        if depths[i] % 2:
            continue
        holes = [clean[j][0] for j in range(len(clean))
                 if parents[j] == i and depths[j] == depths[i] + 1]
        region = Polygon(shell, holes)
        if not region.is_valid or region.is_empty or region.area <= 1e-8:
            reason = explain_validity(region) if explain_validity else "géométrie invalide"
            raise ValueError(f"Région de poche multi-contours invalide ({reason}).")
        polygons.append(region)
    if not polygons:
        raise ValueError("Aucune région usinable trouvée dans les contours.")
    return polygons[0] if len(polygons) == 1 else MultiPolygon(polygons)


def _line_parts(geometry):
    """Extrait uniquement les segments linéaires d'une intersection Shapely."""
    if geometry.is_empty:
        return []
    if geometry.geom_type == 'LineString':
        coords = list(geometry.coords)
        return [coords] if len(coords) >= 2 and geometry.length > 1e-6 else []
    if hasattr(geometry, 'geoms'):
        out = []
        for part in geometry.geoms:
            out.extend(_line_parts(part))
        return out
    return []


def _ring_paths(geometry):
    """Retourne les contours extérieurs et intérieurs d'une région polygonale."""
    if geometry.is_empty:
        return []
    polygons = list(geometry.geoms) if geometry.geom_type == 'MultiPolygon' else [geometry]
    paths = []
    for polygon in polygons:
        if polygon.geom_type != 'Polygon':
            continue
        rings = [polygon.exterior, *polygon.interiors]
        for ring in rings:
            coords = [(float(x), float(y)) for x, y in ring.coords]
            if len(coords) >= 4 and abs(_signed_area(coords)) > 1e-6:
                paths.append(coords)
    return paths



def _offset_closed_paths(points, distance):
    """Décalage de contour robuste pouvant retourner plusieurs composantes."""
    polygon = _polygon_from_ring(points)
    offset = polygon.buffer(float(distance), join_style='mitre', mitre_limit=5.0)
    if offset.is_empty:
        raise ValueError("Le décalage demandé supprime entièrement le contour : vérifiez le diamètre outil.")
    paths = _ring_paths(offset)
    if not paths:
        raise ValueError("Impossible de calculer le contour compensé.")
    # Pour un contour source simple, ne conserver que les frontières extérieures
    # des composantes : les trous internes doivent être fournis comme contours DXF
    # distincts afin de conserver leur association et leur sens de fabrication.
    polygons = list(offset.geoms) if offset.geom_type == 'MultiPolygon' else [offset]
    exteriors = []
    for part in polygons:
        if part.geom_type == 'Polygon':
            coords = [(float(x), float(y)) for x, y in part.exterior.coords]
            if len(coords) >= 4:
                exteriors.append(coords)
    if not exteriors:
        raise ValueError("Aucun contour extérieur compensé exploitable.")
    return exteriors


def _pocket_scanline_paths(points, tool_diameter, stepover=None, allowance=0.0, orientation="horizontal"):
    """Ébauche raster dans une région polygonale, y compris concavités et îlots.

    Les intersections sont calculées par une bibliothèque géométrique robuste ;
    chaque segment de coupe reste à l'intérieur de la région utile pour le centre outil.
    """
    polygon = _pocket_region_from_rings(points) if points and isinstance(points[0], (list, tuple)) and points[0] and isinstance(points[0][0], (list, tuple)) else _polygon_from_ring(points)
    orientation = str(orientation).strip().lower()
    if orientation not in ("horizontal", "vertical"):
        raise ValueError("Orientation de balayage invalide.")
    rotation_origin = polygon.centroid.coords[0]
    if orientation == "vertical":
        if _rotate_polygon is None:
            raise RuntimeError("Shapely est requis pour le balayage vertical.")
        polygon = _rotate_polygon(polygon, 90, origin=rotation_origin)
    diameter = float(tool_diameter)
    pitch = float(stepover or diameter * 0.4)
    if diameter <= 0 or pitch <= 0 or pitch > diameter:
        raise ValueError("Diamètre outil et pas latéral invalides pour l’ébauche.")
    allowance = float(allowance or 0.0)
    if not math.isfinite(allowance) or allowance < 0:
        raise ValueError("La surépaisseur de poche doit être positive ou nulle.")
    region = polygon.buffer(-(diameter / 2.0 + allowance), join_style='mitre', mitre_limit=5.0)
    if region.is_empty:
        raise ValueError("La zone est trop petite pour cette fraise et cette surépaisseur : aucun parcours de poche possible.")
    components = list(region.geoms) if hasattr(region, "geoms") else [region]
    paths = []
    for component in components:
        if component.is_empty:
            continue
        minx, miny, maxx, maxy = component.bounds
        span = maxy - miny
        if span <= 1e-6:
            continue
        # Place rows across the full tool-center span, including both borders.
        # This keeps the maximum lateral gap at or below the requested stepover.
        intervals = max(1, int(math.ceil(span / pitch - 1e-9)))
        count = intervals + 1
        component_paths = []
        current_path = None
        for row in range(count):
            y = miny + span * row / intervals
            intersections = component.intersection(LineString([(minx - diameter, y), (maxx + diameter, y)]))
            segments = _line_parts(intersections)
            segments.sort(key=lambda segment: min(point[0] for point in segment))
            if row % 2:
                segments.reverse()
            for segment in segments:
                pts = [(float(x), float(y)) for x, y in segment]
                pts.sort(key=lambda point: point[0])
                if row % 2:
                    pts.reverse()
                connector = None if current_path is None else LineString([current_path[-1], pts[0]])
                if connector is not None and component.covers(connector):
                    if math.dist(current_path[-1], pts[0]) > 1e-8:
                        current_path.append(pts[0])
                    current_path.extend(pts[1:])
                else:
                    if current_path:
                        component_paths.append(current_path)
                    current_path = pts
        if current_path:
            component_paths.append(current_path)
        paths.extend(component_paths)
    if not paths:
        raise ValueError("Aucun parcours de poche possible : contour trop petit ou géométrie invalide.")
    if orientation == "vertical":
        ox, oy = rotation_origin
        paths = [[(ox + y - oy, oy - (x - ox)) for x, y in path] for path in paths]
    return paths


def _pocket_scanline_time_seconds(paths, depth, stepdown, cut_feed, plunge_feed, safe_z, rapid_feed=3000.0):
    """Estime le temps avec remontée entre trajets reliés, pas entre lignes."""
    stepdown, cut_feed, plunge_feed, safe_z, rapid_feed = map(float, (stepdown, cut_feed, plunge_feed, safe_z, rapid_feed))
    if min(stepdown, cut_feed, plunge_feed, rapid_feed) <= 0:
        raise ValueError("Les avances et profondeurs par passe doivent etre positives.")
    pass_depths = [min(float(depth), n * stepdown) for n in range(1, max(1, int(math.ceil(float(depth) / stepdown))) + 1)]
    current = (0.0, 0.0)
    seconds = 0.0
    for path in paths:
        if len(path) < 2:
            continue
        cut_length = sum(math.dist(a, b) for a, b in zip(path, path[1:]))
        seconds += math.dist(current, path[0]) * 60.0 / rapid_feed
        previous_depth = 0.0
        for target_depth in pass_depths:
            plunge_distance = safe_z + target_depth if previous_depth == 0.0 else target_depth - previous_depth
            seconds += plunge_distance * 60.0 / plunge_feed
            seconds += cut_length * 60.0 / cut_feed
            previous_depth = target_depth
        seconds += (safe_z + previous_depth) * 60.0 / rapid_feed
        closed = len(path) > 2 and math.dist(path[0], path[-1]) <= 1e-8
        current = path[-1] if closed or len(pass_depths) % 2 else path[0]
    return seconds

def _pocket_offset_paths(points, tool_diameter, stepover=None, allowance=0.0):
    """Ébauche offset robuste ; prend en charge concavités et scissions de région."""
    polygon = _pocket_region_from_rings(points) if points and isinstance(points[0], (list, tuple)) and points[0] and isinstance(points[0][0], (list, tuple)) else _polygon_from_ring(points)
    diameter = float(tool_diameter)
    pitch = float(stepover or diameter * 0.4)
    if diameter <= 0 or pitch <= 0 or pitch > diameter:
        raise ValueError("Diamètre outil et pas latéral invalides pour l’ébauche.")
    allowance = float(allowance or 0.0)
    if not math.isfinite(allowance) or allowance < 0:
        raise ValueError("La surépaisseur de poche doit être positive ou nulle.")
    current = polygon.buffer(-(diameter / 2.0 + allowance), join_style='mitre', mitre_limit=5.0)
    paths = []
    max_iterations = 10000
    for _ in range(max_iterations):
        if current.is_empty or current.area <= 1e-5:
            break
        rings = _ring_paths(current)
        if not rings:
            break
        paths.extend(rings)
        nxt = current.buffer(-pitch, join_style='mitre', mitre_limit=5.0)
        if nxt.is_empty or nxt.area >= current.area - 1e-5:
            break
        current = nxt
    if not paths:
        raise ValueError("Aucun contour de décalage possible : zone trop petite ou géométrie invalide.")
    return paths



def _pocket_finish_paths(points, tool_diameter):
    """Contours de finition à la cote finale, après une ébauche avec surépaisseur."""
    polygon = (_pocket_region_from_rings(points) if points and isinstance(points[0], (list, tuple))
               and points[0] and isinstance(points[0][0], (list, tuple)) else _polygon_from_ring(points))
    diameter = float(tool_diameter)
    if not math.isfinite(diameter) or diameter <= 0:
        raise ValueError("Diamètre outil invalide pour la finition de poche.")
    region = polygon.buffer(-diameter / 2.0, join_style='mitre', mitre_limit=5.0)
    if region.is_empty:
        raise ValueError("La zone est trop petite pour le parcours de finition.")
    paths = _ring_paths(region)
    if not paths:
        raise ValueError("Aucun contour de finition exploitable.")
    return paths

def export_dxf_gcode_files(paths, folder, settings, reader=None):
    """Génère un programme par DXF et par outil à partir des géométries importées.

    Cette voie est autonome : elle n'utilise ni self.sheets ni les résultats du nesting.
    Seules les opérations identifiées dans les données DXF sont exportées.
    """
    from types import SimpleNamespace
    if reader is None:
        from dxf_viewer import read_entities
    else:
        read_entities = reader
    os.makedirs(folder, exist_ok=True)
    output=[]
    tool_for = {'LED':'led_tool_mm', 'RAINURE':'groove_tool_mm',
                'TRAITS DE COUPE':'cut_tool_mm', 'DÉTOURAGE':'profile_tool_mm',
                'PERÇAGE':'drill_tool_mm', 'PASSE CABLE':'cable_pass_tool_mm'}
    op_for = {'LED':'LED', 'RAINURE':'RAINURE', 'TRAITS DE COUPE':'COUPE',
              'DÉTOURAGE':'DETOURAGE', 'PERÇAGE':'PERCAGE', 'PASSE CABLE':'PASSE CABLE'}
    depth_key = {'LED':'led_depth', 'RAINURE':'groove_depth', 'TRAITS DE COUPE':'cut_depth',
                 'DÉTOURAGE':'profile_depth', 'PERÇAGE':'drill_depth', 'PASSE CABLE':'cable_pass_depth'}
    for sheet_index, path in enumerate(paths, 1):
        entities = read_entities(path)
        if not entities:
            raise ValueError(f'Aucune géométrie exploitable dans {os.path.basename(path)}.')
        bounds=[]
        for ent in entities:
            pts,_ = _dxf_entity_points(ent)
            bounds.extend(pts)
        if not bounds: raise ValueError(f'Aucune primitive exploitable dans {os.path.basename(path)}.')
        minx=min(p[0] for p in bounds); maxx=max(p[0] for p in bounds)
        miny=min(p[1] for p in bounds); maxy=max(p[1] for p in bounds)
        # Réserve une marge de rayon outil autour du dessin pour les contours extérieurs.
        margin=max([float(settings.get(k, 5.0) or 5.0) / 2.0 for k in tool_for.values()] + [0.0])
        minx-=margin; miny-=margin; maxx+=margin; maxy+=margin
        width=maxx-minx; length=maxy-miny
        if width<=0 or length<=0: raise ValueError(f'Dimensions DXF invalides : {os.path.basename(path)}.')
        groups={}
        pocket_rings = {}
        for ent in entities:
            category=ent[1]
            if category not in tool_for: continue
            pts,closed=_dxf_entity_points(ent)
            if len(pts)<2: continue
            # Les coordonnées sont ramenées à l'origine du dessin DXF, sans changer
            # les dimensions ni les distances relatives entre entités.
            pts=[(x-minx,y-miny) for x,y in pts]
            # Les polylignes DXF fermées (LWPOLYLINE/POLYLINE) portent
            # souvent le drapeau is_closed sans répéter le premier sommet.
            # Normaliser ici évite de rejeter un contour valide pour la poche.
            if closed and len(pts) >= 3 and math.dist(pts[0], pts[-1]) > 1e-8:
                pts.append(pts[0])
            op=op_for[category]
            prefix = {'LED':'led','RAINURE':'groove','TRAITS DE COUPE':'cut','DÉTOURAGE':'profile','PERÇAGE':'drill','PASSE CABLE':'cable_pass'}[category]
            if not _operation_enabled(settings, prefix):
                continue
            path_mode = str(settings.get(prefix + '_path', 'Sur le trait'))
            diameter=float(settings.get(tool_for[category], 5.0))
            depth=float(settings.get(depth_key[category], settings.get('cut_depth', 3.0)))
            if diameter<=0 or depth<=0: raise ValueError(f'Outil/profondeur invalide pour {category}.')
            if path_mode in ('Contour extérieur', 'Contour intérieur'):
                if category not in ('DÉTOURAGE', 'TRAITS DE COUPE', 'PASSE CABLE'):
                    raise ValueError(f"Le parcours '{path_mode}' est réservé aux contours fermés (détourage/coupe/passe-câble), pas à {category}.")
                if not closed:
                    raise ValueError(f"Le parcours '{path_mode}' exige une polyligne fermée. Entité non fermée dans {os.path.basename(path)}.")
                offset = diameter / 2.0 * (1.0 if path_mode == 'Contour extérieur' else -1.0)
                compensated_paths = _offset_closed_paths(pts, offset)
                for compensated in compensated_paths:
                    if category == 'DÉTOURAGE':
                        compensated = _start_closed_path_on_longest_straight(compensated)
                    groups.setdefault(diameter,[]).append((op,compensated,depth))
            elif path_mode in ('Ébauche', 'Poche'):
                if category not in ('LED', 'RAINURE'):
                    raise ValueError(f"Le parcours Poche n'est pas adapté à {category}.")
                if not closed:
                    raise ValueError(f"Le parcours Poche exige une géométrie fermée pour {category}.")
                pocket_rings.setdefault(category, []).append((pts, op, diameter, depth, prefix))
            elif path_mode in ('Sur le trait', 'Perçage axial' if category == 'PERÇAGE' else 'Sur le trait'):
                if category == 'DÉTOURAGE' and closed:
                    pts = _start_closed_path_on_longest_straight(pts)
                groups.setdefault(diameter,[]).append((op,pts,depth))
            else:
                raise ValueError(f"Le parcours '{path_mode}' pour {category} n'est pas encore disponible.")
        for category, items in pocket_rings.items():
            op, diameter, depth, prefix = items[0][1], items[0][2], items[0][3], items[0][4]
            if any(abs(item[2] - diameter) > 1e-8 or abs(item[3] - depth) > 1e-8 for item in items):
                raise ValueError(f"Les contours de poche {category} doivent partager le même outil et la même profondeur.")
            stepover = float(settings.get(prefix + '_pocket_stepover', diameter * 0.4))
            strategy = str(settings.get(prefix + '_pocket_strategy', 'Balayage')).strip().lower()
            rings = [item[0] for item in items]
            finish_enabled = str(settings.get(prefix + '_pocket_finish', 'Non')).strip().lower() in ('oui', 'yes', '1', 'true', 'on')
            allowance = float(settings.get(prefix + '_pocket_allowance_mm', 0.5) if finish_enabled else 0.0)
            if not math.isfinite(allowance) or allowance < 0:
                raise ValueError(f"Surépaisseur invalide pour {category}.")
            if finish_enabled and allowance <= 0:
                raise ValueError(f"La finition de {category} exige une surépaisseur strictement positive.")
            if strategy in ("balayage", "auto", "balayage auto", "auto (plus court)"):
                candidates = [
                    _pocket_scanline_paths(rings, diameter, stepover=stepover, allowance=allowance, orientation="horizontal"),
                    _pocket_scanline_paths(rings, diameter, stepover=stepover, allowance=allowance, orientation="vertical"),
                ]
                stepdown = float(settings.get(prefix + "_stepdown", settings.get("stepdown", 3.0)))
                cut_feed = float(settings.get(prefix + "_feed", settings.get("cut_feed", 1000.0)))
                plunge_feed = float(settings.get(prefix + "_plunge", settings.get("plunge_feed", 300.0)))
                safe_z = float(settings.get("safe_z", 10.0))
                rapid_feed = float(settings.get("rapid_feed", 3000.0))
                pocket_paths = min(candidates, key=lambda candidate: _pocket_scanline_time_seconds(candidate, depth, stepdown, cut_feed, plunge_feed, safe_z, rapid_feed))
            elif strategy in ("balayage horizontal", "horizontal", "x"):
                pocket_paths = _pocket_scanline_paths(rings, diameter, stepover=stepover, allowance=allowance, orientation="horizontal")
            elif strategy in ("balayage vertical", "vertical", "y"):
                pocket_paths = _pocket_scanline_paths(rings, diameter, stepover=stepover, allowance=allowance, orientation="vertical")
            elif strategy in ("décalage", "decalage", "offset"):
                pocket_paths = _pocket_offset_paths(rings, diameter, stepover=stepover, allowance=allowance)
            else:
                raise ValueError(f"Stratégie d’ébauche inconnue pour {category} : {strategy}.")
            for pocket_path in pocket_paths:
                groups.setdefault(diameter, []).append((op, pocket_path, depth))
            if finish_enabled:
                for finish_path in _pocket_finish_paths(rings, diameter):
                    groups.setdefault(diameter, []).append((op + ' FINITION', finish_path, depth))
        if not groups:
            raise ValueError(f'Aucune opération CNC reconnue dans {os.path.basename(path)}. Vérifiez les calques et les noms des blocs.')
        sheet=SimpleNamespace(width=width,length=length,sheet_index=sheet_index,
                              material=os.path.splitext(os.path.basename(path))[0],thickness_mm='DXF')
        for (dia, tool_number), operations in sorted(
                _split_tool_groups(groups, settings).items(),
                key=lambda item: _tool_group_order(item, settings)):
            content=generate_gcode_for_tool(sheet,dia,operations,settings,tool_number=tool_number)
            ext = get_profile(settings.get('postprocessor')).extension
            tool_suffix = f'_T{tool_number}' if tool_number is not None else ''
            name=f'{_slug(os.path.splitext(os.path.basename(path))[0])}_outil_{_fmt(dia).replace(".","p")}mm{tool_suffix}{ext}'
            dest=os.path.join(folder,name)
            with open(dest,'w',encoding='ascii',newline='\n') as f: f.write(content)
            output.append(dest)
    return output
