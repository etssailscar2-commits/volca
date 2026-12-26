"""Simulation 2.5D de l'enlèvement de matière pour VOLCA CUT.

Modèle height-field à fraise cylindrique plate. Il s'agit d'une simulation
prévisualisation (pas d'un jumeau machine ni d'une validation collision).
Toutes les dimensions sont en mm et les profondeurs sont positives vers le bas.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Sequence


@dataclass(frozen=True)
class StockSimulationResult:
    width_mm: float
    length_mm: float
    thickness_mm: float
    resolution_mm: float
    columns: int
    rows: int
    heights_mm: tuple[tuple[float, ...], ...]
    removed_volume_mm3: float
    remaining_volume_mm3: float
    removed_area_mm2: float
    warnings: tuple[str, ...] = ()

    @property
    def minimum_remaining_thickness_mm(self) -> float:
        return min(min(row) for row in self.heights_mm)


def _finite_positive(value: float, name: str) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} doit être un nombre strictement positif.")
    return value


def _segments(points: Sequence[Sequence[float]]):
    if len(points) < 2:
        raise ValueError("Chaque trajectoire doit contenir au moins deux points.")
    clean = []
    for point in points:
        if len(point) < 2:
            raise ValueError("Coordonnée XY invalide dans une trajectoire.")
        x, y = float(point[0]), float(point[1])
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError("Coordonnée non finie dans une trajectoire.")
        clean.append((x, y))
    return list(zip(clean, clean[1:]))


def simulate_stock(width_mm: float, length_mm: float, thickness_mm: float,
                   operations: Iterable[dict], resolution_mm: float = 2.0,
                   max_cells: int = 1_000_000) -> StockSimulationResult:
    """Simule des passes de fraisage sur une feuille rectangulaire.

    `operations` contient des dictionnaires avec `points` (liste XY), `tool_diameter`
    et `depth` (profondeur finale positive). Les points sont en coordonnées feuille.
    Le modèle suppose une fraise cylindrique à fond plat et un enlèvement constant
    dans l'empreinte de l'outil. La profondeur est plafonnée à l'épaisseur du stock.
    """
    width = _finite_positive(width_mm, "Largeur")
    length = _finite_positive(length_mm, "Longueur")
    thickness = _finite_positive(thickness_mm, "Épaisseur")
    resolution = _finite_positive(resolution_mm, "Résolution")
    cols = max(1, int(math.ceil(width / resolution)))
    rows = max(1, int(math.ceil(length / resolution)))
    if cols * rows > int(max_cells):
        raise ValueError(f"Simulation trop volumineuse ({cols * rows} cellules). Augmentez la résolution.")

    # Hauteur restante par cellule, initialisée à l'épaisseur du panneau.
    heights = [[thickness for _ in range(cols)] for _ in range(rows)]
    warnings = []
    for index, operation in enumerate(operations, 1):
        try:
            diameter = _finite_positive(operation["tool_diameter"], "Diamètre outil")
            depth = _finite_positive(operation["depth"], "Profondeur")
            path = _segments(operation["points"])
        except (KeyError, TypeError) as exc:
            raise ValueError(f"Opération {index} incomplète : {exc}.") from exc
        if depth > thickness:
            warnings.append(f"Opération {index} : profondeur limitée à l'épaisseur du panneau.")
            depth = thickness
        radius = diameter / 2.0
        target_height = thickness - depth
        # Bounding box global du parcours pour limiter le nombre de cellules testées.
        min_x = min(min(a[0], b[0]) for a, b in path) - radius
        max_x = max(max(a[0], b[0]) for a, b in path) + radius
        min_y = min(min(a[1], b[1]) for a, b in path) - radius
        max_y = max(max(a[1], b[1]) for a, b in path) + radius
        if min_x < -resolution or min_y < -resolution or max_x > width + resolution or max_y > length + resolution:
            warnings.append(f"Opération {index} : trajectoire ou empreinte outil proche/hors feuille.")
        c0 = max(0, int(math.floor(min_x / resolution)))
        c1 = min(cols - 1, int(math.ceil(max_x / resolution)))
        r0 = max(0, int(math.floor(min_y / resolution)))
        r1 = min(rows - 1, int(math.ceil(max_y / resolution)))
        for ri in range(r0, r1 + 1):
            cy = min(length, (ri + 0.5) * resolution)
            for ci in range(c0, c1 + 1):
                cx = min(width, (ci + 0.5) * resolution)
                inside = False
                for (ax, ay), (bx, by) in path:
                    dx, dy = bx - ax, by - ay
                    denom = dx * dx + dy * dy
                    t = 0.0 if denom <= 1e-18 else max(0.0, min(1.0, ((cx-ax)*dx + (cy-ay)*dy) / denom))
                    qx, qy = ax + t * dx, ay + t * dy
                    if (cx-qx) ** 2 + (cy-qy) ** 2 <= radius ** 2:
                        inside = True
                        break
                if inside and target_height < heights[ri][ci]:
                    heights[ri][ci] = target_height

    cell_area = resolution * resolution
    removed_volume = 0.0
    removed_cells = 0
    remaining_volume = 0.0
    for row in heights:
        for remaining in row:
            remaining_volume += remaining * cell_area
            removed = thickness - remaining
            if removed > 1e-9:
                removed_volume += removed * cell_area
                removed_cells += 1
    # Corrige le volume de bord : les cellules partielles ne dépassent pas le panneau.
    simulated_area = cols * rows * cell_area
    actual_area = width * length
    if simulated_area > actual_area:
        factor = actual_area / simulated_area
        removed_volume *= factor
        remaining_volume *= factor
    return StockSimulationResult(width, length, thickness, resolution, cols, rows,
        tuple(tuple(row) for row in heights), removed_volume, remaining_volume,
        removed_cells * cell_area, tuple(warnings))
