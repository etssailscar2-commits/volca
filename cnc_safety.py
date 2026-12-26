"""Contrôles géométriques pré-usinage pour VOLCA CUT.

Analyse hors ligne des segments G-code : enveloppe machine XYZ et zones de
bridage rectangulaires. Ce contrôle conservateur ne remplace pas la simulation
cinématique du contrôleur ni la validation physique de la machine.
Toutes les coordonnées sont en mm ; Z croissant vers le haut.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable, Sequence


@dataclass(frozen=True)
class SafetyIssue:
    severity: str
    code: str
    message: str
    segment_index: int
    line: int | None = None


@dataclass(frozen=True)
class SafetyReport:
    checked_segments: int
    issues: tuple[SafetyIssue, ...]

    @property
    def safe(self) -> bool:
        return not any(issue.severity == "error" for issue in self.issues)

    @property
    def errors(self) -> tuple[SafetyIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "error")

    @property
    def warnings(self) -> tuple[SafetyIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "warning")


@dataclass(frozen=True)
class Fixture:
    """Bridage rectangulaire ; top_z est la cote supérieure du bridage."""
    name: str
    x_min: float
    y_min: float
    x_max: float
    y_max: float
    top_z: float


def _finite(value: float, label: str) -> float:
    v = float(value)
    if not math.isfinite(v):
        raise ValueError(f"{label} doit être fini.")
    return v


def _validate_bounds(bounds: dict) -> dict:
    required = ("x_min", "x_max", "y_min", "y_max", "z_min", "z_max")
    try:
        b = {key: _finite(bounds[key], key) for key in required}
    except KeyError as exc:
        raise ValueError(f"Limite machine manquante : {exc.args[0]}.") from exc
    for axis in ("x", "y", "z"):
        if b[f"{axis}_min"] >= b[f"{axis}_max"]:
            raise ValueError(f"Limites {axis.upper()} invalides : minimum doit être inférieur au maximum.")
    return b


def _segment_rect_interval(a, b, xmin, ymin, xmax, ymax):
    """Intervalle t où le segment XY intersecte le rectangle (méthode slab)."""
    t0, t1 = 0.0, 1.0
    for p, q, lo, hi in ((a[0], b[0]-a[0], xmin, xmax),
                         (a[1], b[1]-a[1], ymin, ymax)):
        if abs(q) < 1e-12:
            if p < lo or p > hi:
                return None
            continue
        u0, u1 = (lo-p)/q, (hi-p)/q
        if u0 > u1:
            u0, u1 = u1, u0
        t0, t1 = max(t0, u0), min(t1, u1)
        if t0 > t1:
            return None
    return t0, t1


def check_toolpath_safety(segments: Iterable[dict], machine_bounds: dict,
                          fixtures: Sequence[Fixture] = (),
                          tool_radius_mm: float = 0.0,
                          clearance_mm: float = 0.0) -> SafetyReport:
    """Contrôle les limites XYZ et les collisions outil/bridage.

    Chaque segment doit contenir start/end=(X,Y,Z). L'empreinte XY est élargie
    du rayon outil. Un bridage est considéré collisionné si le segment passe
    dans son rectangle élargi à une cote Z <= top_z + clearance.
    """
    bounds = _validate_bounds(machine_bounds)
    radius = _finite(tool_radius_mm, "Rayon outil")
    clearance = _finite(clearance_mm, "Marge de sécurité")
    if radius < 0 or clearance < 0:
        raise ValueError("Rayon outil et marge de sécurité ne peuvent pas être négatifs.")
    issues: list[SafetyIssue] = []
    checked = 0
    for index, segment in enumerate(segments, 1):
        checked += 1
        try:
            start = tuple(_finite(v, "Coordonnée départ") for v in segment["start"][:3])
            end = tuple(_finite(v, "Coordonnée arrivée") for v in segment["end"][:3])
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise ValueError(f"Segment {index} invalide : {exc}.") from exc
        if len(start) != 3 or len(end) != 3:
            raise ValueError(f"Segment {index} : coordonnées XYZ requises.")
        line = segment.get("line")
        for point_name, point in (("départ", start), ("arrivée", end)):
            for axis, value in zip(("x", "y", "z"), point):
                if value < bounds[f"{axis}_min"]-1e-8 or value > bounds[f"{axis}_max"]+1e-8:
                    issues.append(SafetyIssue("error", "MACHINE_LIMIT",
                        f"Segment {index}, {point_name} : {axis.upper()}={value:.3f} mm hors limites machine.", index, line))
        for fixture in fixtures:
            vals = (fixture.x_min, fixture.y_min, fixture.x_max, fixture.y_max, fixture.top_z)
            if not all(math.isfinite(float(v)) for v in vals) or fixture.x_min >= fixture.x_max or fixture.y_min >= fixture.y_max:
                raise ValueError(f"Bridage invalide : {fixture.name}.")
            interval = _segment_rect_interval(start, end,
                fixture.x_min-radius, fixture.y_min-radius,
                fixture.x_max+radius, fixture.y_max+radius)
            if interval is None:
                continue
            t0, t1 = interval
            z0 = start[2] + (end[2]-start[2])*t0
            z1 = start[2] + (end[2]-start[2])*t1
            if min(z0, z1) <= fixture.top_z + clearance + 1e-8:
                issues.append(SafetyIssue("error", "FIXTURE_COLLISION",
                    f"Collision potentielle avec le bridage « {fixture.name} » au segment {index}.", index, line))
    return SafetyReport(checked, tuple(issues))
