"""Placement de triangles par paires et rangées alternées."""

import math
from collections import defaultdict
from itertools import combinations

from shapely.affinity import rotate, translate
from shapely.geometry import box
from shapely.ops import unary_union
from shapely.prepared import prep

from nesting_engine import SheetLayout, _make_item

_EPS = 1e-5


def _move(p, x, y):
    return translate(p, xoff=x, yoff=y)


def _normalize(p):
    x, y = p.bounds[:2]
    return _move(p, -x, -y)


def _vertices(p):
    return list(p.convex_hull.simplify(0.01, preserve_topology=True).exterior.coords)[:-1]


def _right_pair(p, gap):
    v = _vertices(p)
    def deviation(i):
        a, b, c = v[i], v[(i+1)%3], v[(i+2)%3]
        u = (b[0]-a[0], b[1]-a[1])
        z = (c[0]-a[0], c[1]-a[1])
        return abs(u[0]*z[0]+u[1]*z[1])/(math.hypot(*u)*math.hypot(*z))
    i = min(range(3), key=deviation)
    if deviation(i) > 0.02:
        return None
    a = v[i]
    b, c = sorted([v[(i+1)%3], v[(i+2)%3]], key=lambda q: math.dist(a, q))
    angle = -math.degrees(math.atan2(b[1]-a[1], b[0]-a[0]))
    p = rotate(p, angle, origin=(0, 0))
    t = math.radians(angle)
    def turn(q):
        return (q[0]*math.cos(t)-q[1]*math.sin(t), q[0]*math.sin(t)+q[1]*math.cos(t))
    b, c = turn(b), turn(c)
    mid = ((b[0]+c[0])/2, (b[1]+c[1])/2)
    dx, dy = c[0]-b[0], c[1]-b[1]
    length = math.hypot(dx, dy)
    nx, ny = -dy/length, dx/length
    if (p.centroid.x-mid[0])*nx+(p.centroid.y-mid[1])*ny > 0:
        nx, ny = -nx, -ny
    q = _move(rotate(p, 180, origin=mid), gap*nx, gap*ny)
    x, y = unary_union([p, q]).bounds[:2]
    return [(_move(p, -x, -y), angle), (_move(q, -x, -y), angle+180)]


def _orient_row(p, up):
    v = _vertices(p)
    a, b = max(combinations(v, 2), key=lambda ab: math.dist(*ab))
    tip = max(v, key=lambda q: abs((b[0]-a[0])*(q[1]-a[1])-(b[1]-a[1])*(q[0]-a[0])))
    angle = -math.degrees(math.atan2(b[1]-a[1], b[0]-a[0]))
    q = rotate(p, angle, origin=tip)
    if (q.centroid.y > tip[1]) != up:
        q = rotate(q, 180, origin=tip)
        angle += 180
    return _normalize(q), angle


def _row(items, y, width, margin, gap, start_up):
    row = []
    for p, item in items:
        q, angle = _orient_row(p, (len(row)%2 == 0) == start_up)
        if not row:
            x = 0.0
        else:
            previous = row[-1][0]
            lo, hi = previous.bounds[0], previous.bounds[2]+gap+1
            for _ in range(40):
                mid = (lo+hi)/2
                if _move(q, mid, 0).distance(previous) < gap:
                    lo = mid
                else:
                    hi = mid
            x = hi
        q = _move(q, x, 0)
        if q.bounds[2] > width-2*margin+_EPS:
            break
        row.append((q, angle, item))
    return [(_move(q, margin, y), a, item) for q, a, item in row]


def _fill_gap(p, item, placed, width, height, margin, gap, bottom, ceiling, quick=False):
    obstacle = prep(unary_union([g for g, _, _ in placed]).buffer(max(0, gap-_EPS)))
    best = None
    first_angles = [0, 90, 180, 270]
    if quick:
        pair = _right_pair(p, gap)
        if pair:
            first_angles += [(pair[0][1]+a) % 360 for a in (0, 90, 180, 270)]
    angles = first_angles + list(range(0, 360, 15)) if quick else range(0, 360, 15)
    for index, angle in enumerate(angles):
        if quick and index == len(first_angles) and best is not None:
            break
        shape = _normalize(rotate(p, angle, origin=(0, 0)))
        w, h = shape.bounds[2:]
        if w > width-2*margin or h > ceiling-bottom:
            continue
        positions = {(margin, bottom), (width-margin-w, bottom), (margin, ceiling-h)}
        sv = _vertices(shape)
        for g, _, _ in placed:
            for y in (g.bounds[3]+gap, g.bounds[1]-h-gap):
                positions.add((margin, y))
                positions.add((width-margin-w, y))
            if g.bounds[3] < bottom-_EPS:
                continue
            for x, y in _vertices(g):
                for qx, qy in sv:
                    for dx, dy in ((gap, 0), (-gap, 0), (0, gap), (0, -gap),
                                   (1.5*gap, 1.5*gap), (-1.5*gap, 1.5*gap)):
                        positions.add((round(x-qx+dx, 4), round(y-qy+dy, 4)))
        for y in range(math.ceil(bottom), int(ceiling-h)+1, 10):
            for x in range(max(math.ceil(margin), int(width-margin-w-300)), int(width-margin-w)+1, 10):
                positions.add((x, y))
        for x, y in sorted(positions, key=lambda xy: (xy[1], xy[0])):
            if x < margin-_EPS or y < bottom-_EPS or x+w > width-margin+_EPS or y+h > ceiling+_EPS:
                continue
            q = _move(shape, x, y)
            if not obstacle.intersects(q):
                score = (q.bounds[3], q.bounds[2])
                if best is None or score < best[0]:
                    best = (score, (q, angle, item))
                break
    return None if best is None else best[1]


def _placement(p, angle, item):
    x, y, right, top = p.bounds
    local = _move(p, -x, -y)
    fields = ('material', 'thickness_mm', 'grain_locked', 'furniture', 'operation_code',
              'cable_pass_enabled', 'cable_pass_shape', 'cable_pass_diameter_mm',
              'cable_pass_width_mm', 'cable_pass_height_mm', 'cable_pass_left',
              'cable_pass_right', 'cable_pass_front_mm', 'cable_pass_side_mm',
              'cable_pass_center_front', 'cable_pass_center_left')
    result = {key: item[key] for key in fields}
    result.update(panel_id=item['panel_id'], panel_name=item['name'], x=x, y=y,
                  w=right-x, h=top-y, rotation_deg=angle % 360,
                  rotated=abs(angle % 360) > _EPS,
                  dxf_contour=list(local.exterior.coords))
    return result


def _try_one_sheet(width, height, panels, *, gap, margin, allow_rotation,
                   start_index, polygon_for_item):
    """Retourne une feuille complète si ce placement convient, sinon None."""
    if not allow_rotation or not panels or any(getattr(p, 'grain_locked', False) or
            not getattr(p, 'dxf_contour', None) for p in panels):
        return None
    items = []
    for panel in panels:
        item = _make_item(panel)
        p = polygon_for_item(item)
        if len(_vertices(p)) != 3 or abs(p.convex_hull.area-p.area) > max(_EPS, p.area*1e-5):
            return None
        items.extend([(p, item)] * max(0, int(getattr(panel, 'quantity', 1) or 1)))
    if not items:
        return None
    if sum(p.area for p, _ in items) > (width-2*margin)*(height-2*margin)+_EPS:
        return None
    areas = sorted({round(p.area, 2) for p, _ in items})
    if len(areas) < 2 or areas[-1] < 1.5*areas[0]:
        return None
    threshold = (areas[0]+areas[-1])/2
    big, small = defaultdict(list), []
    for p, item in items:
        if p.area > threshold:
            big[item['panel_id']].append((p, item))
        else:
            small.append((p, item))
    if not big or len(small) < 5:
        return None
    pairs, singles = [], []
    for group in big.values():
        for i in range(0, len(group)-1, 2):
            p, item = group[i]
            pair = _right_pair(p, gap)
            if pair is None:
                return None
            pairs.append([(g, a, group[i+j][1]) for j, (g, a) in enumerate(pair)])
        if len(group)%2:
            singles.append(group[-1])
    if not pairs:
        return None
    pw = max(unary_union([g for g, _, _ in pair]).bounds[2] for pair in pairs)
    ph = max(unary_union([g for g, _, _ in pair]).bounds[3] for pair in pairs)
    columns = int((width-2*margin+gap)//(pw+gap))
    if columns < 1:
        return None
    placed = []
    for i, pair in enumerate(pairs):
        x, y = margin+(i%columns)*(pw+gap), margin+(i//columns)*(ph+gap)
        placed.extend((_move(g, x, y), a, item) for g, a, item in pair)
    bottom = margin+math.ceil(len(pairs)/columns)*(ph+gap)
    if bottom-gap > height-margin+_EPS:
        return None
    big_placed = placed
    best = None
    # Comparer les deux sens de départ des rangées. Les pièces restantes
    # peuvent pivoter pour occuper les espaces latéraux et les creux.
    for start_up in (True, False):
        trial = list(big_placed)
        index, y = 0, bottom
        used_columns = len(pairs) % columns
        if used_columns:
            # Utiliser les cases libres à côté des dernières paires.
            offset = used_columns*(pw+gap)
            cavity_y = margin+(len(pairs)//columns)*(ph+gap)
            for _ in range(2):
                row = _row(small[index:], cavity_y, width-offset, margin, gap, start_up)
                if not row:
                    break
                row_top = max(g.bounds[3] for g, _, _ in row)
                if row_top > cavity_y+ph+_EPS:
                    break
                trial.extend((_move(g, offset, 0), a, item) for g, a, item in row)
                index += len(row)
                cavity_y = row_top+gap
        for _ in range(3):
            if index == len(small):
                break
            row = _row(small[index:], y, width, margin, gap, start_up)
            if not row or max(g.bounds[3] for g, _, _ in row) > height-margin+_EPS:
                break
            trial.extend(row)
            index += len(row)
            y = max(g.bounds[3] for g, _, _ in row)+gap
        if index < len(small):
            row_height = max(_orient_row(p, True)[0].bounds[3] for p, _ in small)
            ceiling = min(height-margin, y-gap+2*row_height)
            for p, item in small[index:]:
                found = _fill_gap(p, item, trial, width, height, margin, gap, bottom, ceiling)
                if found is None:
                    break
                trial.append(found)
                index += 1
        if index != len(small):
            continue
        for p, item in singles:
            found = _fill_gap(p, item, trial, width, height, margin, gap, margin, height-margin, quick=True)
            if found is None:
                break
            trial.append(found)
        if len(trial) != len(items):
            continue
        score = max(g.bounds[3] for g, _, _ in trial)
        if best is None or score < best[0]:
            best = (score, trial)
    if best is None:
        return None
    placed = best[1]
    usable = box(margin-_EPS, margin-_EPS, width-margin+_EPS, height-margin+_EPS)
    if len(placed) != len(items) or any(not usable.covers(g) for g, _, _ in placed):
        return None
    if any(a[0].distance(b[0]) < gap-_EPS or
           a[0].intersection(b[0]).area > _EPS for a, b in combinations(placed, 2)):
        return None
    sheet = SheetLayout(start_index, width, height, material=items[0][1]['material'],
                        thickness_mm=items[0][1]['thickness_mm'])
    sheet.placements.extend(_placement(g, a, item) for g, a, item in placed)
    return [sheet]


def _multiple_sheets(width, height, panels, *, gap, margin, allow_rotation,
                     start_index, polygon_for_item):
    if not allow_rotation or not panels or any(getattr(p, 'grain_locked', False) or
            not getattr(p, 'dxf_contour', None) for p in panels):
        return None
    groups = defaultdict(list)
    for panel in panels:
        item = _make_item(panel)
        p = polygon_for_item(item)
        if len(_vertices(p)) != 3 or abs(p.convex_hull.area-p.area) > max(_EPS, p.area*1e-5):
            return None
        groups[item['panel_id']].extend([(p, item)] * max(0, int(getattr(panel, 'quantity', 1) or 1)))
    groups = [g for g in groups.values() if g]
    areas = sorted({round(g[0][0].area, 2) for g in groups})
    if len(areas) < 2 or areas[-1] < 1.5*areas[0]:
        return None
    threshold = (areas[0]+areas[-1])/2
    blocks, singles, small = [], [], []
    for group in sorted(groups, key=lambda g: g[0][0].area, reverse=True):
        if group[0][0].area <= threshold:
            small.extend(group)
            continue
        for i in range(0, len(group)-1, 2):
            pair = _right_pair(group[i][0], gap)
            if pair is None:
                return None
            blocks.append([(g, a, group[i+j][1]) for j, (g, a) in enumerate(pair)])
        if len(group)%2:
            p, item = group[-1]
            pair = _right_pair(p, gap)
            if pair is None:
                return None
            singles.append([( _normalize(pair[0][0]), pair[0][1], item)])
    blocks.extend(singles)
    if not blocks:
        return None
    pw = max(unary_union([g for g, _, _ in b]).bounds[2] for b in blocks)
    ph = max(unary_union([g for g, _, _ in b]).bounds[3] for b in blocks)
    cols = int((width-2*margin+gap)//(pw+gap))
    rows = int((height-2*margin+gap)//(ph+gap))
    if cols < 1 or rows < 1:
        return None
    capacity = cols*rows
    sheets, block_index, small_index = [], 0, 0
    while block_index < len(blocks) or small_index < len(small):
        placed = []
        count = min(capacity, len(blocks)-block_index)
        for i in range(count):
            x, y = margin+(i%cols)*(pw+gap), margin+(i//cols)*(ph+gap)
            placed.extend((_move(g, x, y), a, item) for g, a, item in blocks[block_index+i])
        block_index += count
        regions = []
        if count and count%cols:
            x = margin+(count%cols)*(pw+gap)
            y = margin+(count//cols)*(ph+gap)
            regions.append((x, y, width-margin-x, min(ph, height-margin-y)))
        y = margin+math.ceil(count/cols)*(ph+gap) if count else margin
        if y < height-margin:
            regions.append((margin, y, width-2*margin, height-margin-y))
        for x, y, rw, rh in regions:
            while small_index < len(small):
                row = _row(small[small_index:], y, rw, 0, gap, small_index%2 == 0)
                if not row:
                    break
                top = max(g.bounds[3] for g, _, _ in row)
                if top > y+rh+_EPS:
                    break
                placed.extend((_move(g, x, 0), a, item) for g, a, item in row)
                small_index += len(row)
                rh -= top-y+gap
                y = top+gap
                if rh <= 0:
                    break
        if not placed:
            return None
        usable = box(margin-_EPS, margin-_EPS, width-margin+_EPS, height-margin+_EPS)
        if any(not usable.covers(g) for g, _, _ in placed):
            return None
        if any(a[0].distance(b[0]) < gap-_EPS or a[0].intersection(b[0]).area > _EPS
               for a, b in combinations(placed, 2)):
            return None
        sheet = SheetLayout(start_index+len(sheets), width, height,
                            material=placed[0][2]['material'], thickness_mm=placed[0][2]['thickness_mm'])
        sheet.placements.extend(_placement(g, a, item) for g, a, item in placed)
        sheets.append(sheet)
    return sheets


def _uniform_triangle_sheets(width, height, panels, *, gap, margin, allow_rotation,
                             start_index, polygon_for_item):
    """Conserve les rangées alternées lorsqu'il ne reste qu'une taille."""
    if not allow_rotation or not panels or any(getattr(p, 'grain_locked', False) or
            not getattr(p, 'dxf_contour', None) for p in panels):
        return None
    items = []
    for panel in panels:
        item = _make_item(panel)
        p = polygon_for_item(item)
        if len(_vertices(p)) != 3 or abs(p.convex_hull.area-p.area) > max(_EPS, p.area*1e-5):
            return None
        items.extend([(p, item)] * max(0, int(getattr(panel, 'quantity', 1) or 1)))
    if not items or max(p.area for p, _ in items) > min(p.area for p, _ in items)*1.01:
        return None

    def layout(remaining, w, h, vertical):
        placed, index, y = [], 0, margin
        while index < len(remaining):
            row = _row(remaining[index:], y, w, margin, gap, len(placed)%2 == 0)
            if not row:
                break
            top = max(g.bounds[3] for g, _, _ in row)
            if top > h-margin+_EPS:
                break
            placed.extend(row)
            index += len(row)
            y = top+gap
        if vertical:
            placed = [(_move(rotate(g, -90, origin=(0, 0)), 0, height), a-90, item)
                      for g, a, item in placed]
        return placed, index

    sheets, index = [], 0
    while index < len(items):
        horizontal = layout(items[index:], width, height, False)
        vertical = layout(items[index:], height, width, True)
        placed, count = max((horizontal, vertical), key=lambda result: result[1])
        if not count:
            return None
        usable = box(margin-_EPS, margin-_EPS, width-margin+_EPS, height-margin+_EPS)
        if any(not usable.covers(g) for g, _, _ in placed) or any(
                a[0].distance(b[0]) < gap-_EPS or a[0].intersection(b[0]).area > _EPS
                for a, b in combinations(placed, 2)):
            return None
        sheet = SheetLayout(start_index+len(sheets), width, height,
                            material=placed[0][2]['material'], thickness_mm=placed[0][2]['thickness_mm'])
        sheet.placements.extend(_placement(g, a, item) for g, a, item in placed)
        sheets.append(sheet)
        index += count
    return sheets


def try_triangle_nesting(width, height, panels, *, gap, margin, allow_rotation,
                         start_index, polygon_for_item):
    options = dict(gap=gap, margin=margin, allow_rotation=allow_rotation,
                   start_index=start_index, polygon_for_item=polygon_for_item)
    result = _try_one_sheet(width, height, panels, **options)
    if result is not None:
        return result
    result = _uniform_triangle_sheets(width, height, panels, **options)
    if result is not None:
        return result
    return _multiple_sheets(width, height, panels, **options)
