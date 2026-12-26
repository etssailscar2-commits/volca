"""Lecteur de géométries DXF pour les exports CNC de VOLCA CUT.

Développe les INSERT/blocs avec leurs transformations via ezdxf. Ce module
ne contient plus d’interface graphique : l’affichage G-code est assuré par
le nouveau visualiseur 2D/3D.
"""
import math

COLORS = {
    'LED': '#ff4545', 'RAINURE': '#ffd43b', 'TRAITS DE COUPE': '#42a5ff',
    'DÉTOURAGE': '#35d07f', 'PERÇAGE': '#bd83ff', 'PASSE CABLE': '#00a6a6',
    'AUTRE': '#aab4c0'
}


def _category(block_name, layer):
    n = (block_name or '').upper()
    l = (layer or '').upper()
    # Les calques DXF priment sur le suffixe du bloc : un bloc _R
    # peut contenir à la fois le contour de pièce et la trajectoire rainure.
    if l in ('LED',) or 'LED' in l: return 'LED'
    if l in ('RAINURE', 'RAINURAGE') or 'RAIN' in l: return 'RAINURE'
    if 'PASSE' in l and 'CABLE' in l: return 'PASSE CABLE'
    if l in ('DECOUPE', 'DÉCOUPE', 'DETOURAGE', 'DÉTOURAGE'): return 'DÉTOURAGE'
    if 'PERC' in l or 'DRILL' in l: return 'PERÇAGE'
    if any(x in l for x in ('COUPE', 'CUT')): return 'TRAITS DE COUPE'
    if 'LED' in n: return 'LED'
    if n.endswith('_R') or 'RAIN' in n: return 'RAINURE'
    if 'PASSE' in n and 'CABLE' in n: return 'PASSE CABLE'
    if 'PERC' in n or 'DRILL' in n: return 'PERÇAGE'
    if 'DET' in n or 'CONTOUR' in n: return 'DÉTOURAGE'
    if n.endswith('_ET'): return 'AUTRE'
    return 'AUTRE'


def read_entities(path):
    """Retourne les primitives en coordonnées monde, y compris les blocs INSERT."""
    try:
        import ezdxf
        from ezdxf import path as ezpath
    except ImportError as exc:
        raise RuntimeError('Le module ezdxf est nécessaire pour lire les blocs DXF. Installez-le avec : pip install ezdxf') from exc
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    out = []

    def add_entity(ent, block_name='', inherited_layer='0'):
        typ = ent.dxftype()
        layer = ent.dxf.layer if ent.dxf.hasattr('layer') else inherited_layer
        if layer == '0' and inherited_layer not in ('0', ''):
            layer = inherited_layer
        cat = _category(block_name, layer)
        try:
            if typ == 'LINE':
                a, b = ent.dxf.start, ent.dxf.end
                out.append((layer, cat, 'line', (a.x,a.y), (b.x,b.y), block_name))
            elif typ in ('LWPOLYLINE', 'POLYLINE'):
                pts = [(v[0],v[1]) for v in ent.get_points('xy')] if typ == 'LWPOLYLINE' else [(v.dxf.location.x,v.dxf.location.y) for v in ent.vertices]
                closed = bool(ent.closed)
                if closed and len(pts) > 2 and math.dist(pts[0], pts[-1]) > 1e-8:
                    pts.append(pts[0])
                if closed and cat == 'AUTRE': cat = 'DÉTOURAGE'
                if len(pts)>1: out.append((layer,cat,'poly',pts,closed,block_name))
            elif typ == 'CIRCLE':
                c=ent.dxf.center
                if cat == 'AUTRE': cat = 'DÉTOURAGE'
                out.append((layer,cat,'circle',(c.x,c.y),float(ent.dxf.radius),block_name))
            elif typ == 'ARC':
                c=ent.dxf.center; out.append((layer,cat,'arc',(c.x,c.y),float(ent.dxf.radius),float(ent.dxf.start_angle),float(ent.dxf.end_angle),block_name))
            elif typ == 'ELLIPSE':
                p=ezpath.make_path(ent); pts=[(v.x,v.y) for v in p.flattening(0.1)]
                closed = len(pts) > 2 and math.dist(pts[0], pts[-1]) <= 1e-6
                if closed and cat == 'AUTRE': cat = 'DÉTOURAGE'
                if len(pts)>1: out.append((layer,cat,'poly',pts,closed,block_name))
            elif typ == 'SPLINE':
                p=ezpath.make_path(ent); pts=[(v.x,v.y) for v in p.flattening(0.5)]
                closed = bool(ent.closed) or (len(pts) > 2 and math.dist(pts[0], pts[-1]) <= 1e-6)
                if closed and len(pts) > 2 and math.dist(pts[0], pts[-1]) > 1e-8:
                    pts.append(pts[0])
                if closed and cat == 'AUTRE': cat = 'DÉTOURAGE'
                if len(pts)>1: out.append((layer,cat,'poly',pts,closed,block_name))
        except (AttributeError, ValueError, TypeError):
            pass

    for ent in msp:
        if ent.dxftype() == 'INSERT':
            name = ent.dxf.name
            try:
                virtual_entities = list(ent.virtual_entities())
                # HATCH boundaries duplicate decorative detail splines in this
                # file. Keep them out of CNC contours; INSERT spline entities
                # are the actual drawable geometry used by the G-code preview.
                for virtual in virtual_entities:
                    if virtual.dxftype() == 'HATCH':
                        continue
                    add_entity(virtual, name, ent.dxf.layer)
            except Exception as exc:
                print('Bloc DXF ignoré:', name, exc)
        else:
            add_entity(ent)
    return out
