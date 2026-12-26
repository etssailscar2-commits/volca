"""Positionne les attaches sur les côtés qui se font face dans un nesting."""

import math


def _dot(a, b):
    return a[0]*b[0]+a[1]*b[1]


def _sub(a, b):
    return a[0]-b[0], a[1]-b[1]


def _segments(points):
    area = sum(a[0]*b[1]-b[0]*a[1] for a, b in zip(points, points[1:]))
    sign = 1 if area > 0 else -1
    segments, distance = [], 0.0
    for a, b in zip(points, points[1:]):
        length = math.dist(a, b)
        if length > 1e-8:
            u = ((b[0]-a[0])/length, (b[1]-a[1])/length)
            normal = (sign*u[1], -sign*u[0])
            segments.append((a, b, u, normal, length, distance))
        distance += length
    return segments, distance


def paired_positions(operations, count, width, tool_diameter, max_gap):
    """Renvoie les distances des centres le long de chaque contour fermé.

    Les attaches communes sont choisies sur deux côtés opposés. Les places
    restantes sont réparties sur le contour pour conserver un lien à la chute.
    """
    paths = {}
    for op, points, _ in operations:
        if not op.startswith('CONTOUR PIECE') or len(points) < 3 or math.dist(points[0], points[-1]) > 1e-6:
            continue
        segments, length = _segments(points)
        if length <= count*width:
            raise ValueError('Nombre ou largeur des attaches incompatible avec le contour.')
        bounds = (min(p[0] for p in points), min(p[1] for p in points),
                  max(p[0] for p in points), max(p[1] for p in points))
        paths[op] = (segments, length, bounds)
    positions = {op: [] for op in paths}
    facing = {op: [] for op in paths}
    candidates = []
    clearance = width/2+tool_diameter/2+0.1
    names = list(paths)
    for i, first in enumerate(names):
        seg_a, _, ba = paths[first]
        for second in names[i+1:]:
            seg_b, _, bb = paths[second]
            if ba[2]+max_gap < bb[0] or bb[2]+max_gap < ba[0] or ba[3]+max_gap < bb[1] or bb[3]+max_gap < ba[1]:
                continue
            for a, _, u, normal, length, start in seg_a:
                if length < 2*clearance:
                    continue
                for c, d, v, other_normal, other_length, other_start in seg_b:
                    if other_length < 2*clearance or _dot(normal, other_normal) > -0.9994:
                        continue
                    separation = _dot(_sub(c, a), normal)
                    if not 0 < separation <= max_gap:
                        continue
                    t0, t1 = sorted((_dot(_sub(c, a), u), _dot(_sub(d, a), u)))
                    lo, hi = max(clearance, t0+clearance), min(length-clearance, t1-clearance)
                    if hi < lo:
                        continue
                    # Ces intervalles se font face. Toute attache qui y est
                    # placée doit avoir son correspondant sur l'autre pièce.
                    projected = [_dot(_sub((a[0]+u[0]*t, a[1]+u[1]*t), c), v) for t in (lo, hi)]
                    facing[first].append((start+lo, start+hi))
                    facing[second].append((other_start+min(projected), other_start+max(projected)))
                    for fraction in (0.5, 0.25, 0.75, 0.125, 0.375, 0.625, 0.875):
                        t = lo+(hi-lo)*fraction
                        point = (a[0]+u[0]*t, a[1]+u[1]*t)
                        s = _dot(_sub(point, c), v)
                        if not clearance <= s <= other_length-clearance:
                            continue
                        candidates.append((separation, -min(t-lo, hi-t), first, start+t,
                                           second, other_start+s))

    def available(op, value):
        length = paths[op][1]
        if value < width/2+0.01 or value > length-width/2-0.01:
            return False
        return all(min(abs(value-old), length-abs(value-old)) >= width+tool_diameter
                   for old in positions[op])

    candidates.sort()
    linked = set()
    def link(first, a, second, b):
        positions[first].append(a)
        positions[second].append(b)
        linked.add((first, second))

    # Relier d'abord chaque voisin une fois, avant de multiplier les attaches
    # sur un même côté. Les deux centres viennent de la même projection XY.
    for _, _, first, a, second, b in candidates:
        if ((first, second) not in linked and len(positions[first]) < count and
                len(positions[second]) < count and available(first, a) and available(second, b)):
            link(first, a, second, b)
    paired_limit = max(1, count-1)
    for _, _, first, a, second, b in candidates:
        if len(positions[first]) < paired_limit and len(positions[second]) < paired_limit and available(first, a) and available(second, b):
            link(first, a, second, b)
    # Si un contour est entouré de voisins, compléter par des paires alignées.
    for _, _, first, a, second, b in candidates:
        if len(positions[first]) < count and len(positions[second]) < count and available(first, a) and available(second, b):
            link(first, a, second, b)

    for op, (segments, length, _) in paths.items():
        corners = [s[5] for s in segments]
        bounds = paths[op][2]
        nearby = [s for other, (other_segments, _, b) in paths.items() if other != op and
                  not (bounds[2]+max_gap < b[0] or b[2]+max_gap < bounds[0] or
                       bounds[3]+max_gap < b[1] or b[3]+max_gap < bounds[1])
                  for s in other_segments]
        def neighbour_distance(value):
            segment = next((s for s in segments if s[5]+s[4] >= value), segments[-1])
            a, _, u, _, size, start = segment
            t = max(0, min(size, value-start))
            p = (a[0]+u[0]*t, a[1]+u[1]*t)
            distance = max_gap+width
            for c, _, v, _, length_b, _ in nearby:
                t_b = max(0, min(length_b, _dot(_sub(p, c), v)))
                distance = min(distance, math.dist(p, (c[0]+v[0]*t_b, c[1]+v[1]*t_b)))
            return distance
        while len(positions[op]) < count:
            choices = [length*(i+0.5)/(count*12) for i in range(count*12)]
            choices = [v for v in choices if available(op, v) and
                       all(v+width/2 < lo or v-width/2 > hi for lo, hi in facing[op])]
            if not choices:
                if positions[op]:
                    break
                raise ValueError(f'Aucune attache alignée ou libre possible sur {op}. Vérifiez le placement.')
            def score(v):
                corner_distance = min(min(abs(v-c), length-abs(v-c)) for c in corners)
                spread = min((min(abs(v-c), length-abs(v-c)) for c in positions[op]), default=length)
                return neighbour_distance(v), min(corner_distance, clearance), spread
            positions[op].append(max(choices, key=score))
        positions[op].sort()
    return positions
