import math
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Segment:
    start: tuple[float, float, float]
    end: tuple[float, float, float]
    rapid: bool
    line_number: int
    command: str
    feed_rate_mm_min: float | None


def _numbers(line: str) -> dict[str, float]:
    values: dict[str, float] = {}
    for match in re.finditer(r"([A-Za-z])\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))", line):
        values[match.group(1).upper()] = float(match.group(2))
    return values


def parse_gcode(text: str) -> list[Segment]:
    segments: list[Segment] = []
    position = [0.0, 0.0, 0.0]
    absolute = True
    scale = 1.0
    modal_motion: str | None = None
    feed_rate_mm_min: float | None = None

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.split(";", 1)[0].strip()
        if not line:
            continue
        line = re.sub(r"\([^)]*\)", "", line).upper()
        values = _numbers(line)

        g_codes = [
            str(int(float(code))) if float(code).is_integer() else code
            for code in re.findall(r"G([0-9]+(?:\.[0-9]+)?)", line)
        ]
        if "20" in g_codes:
            scale = 25.4
        elif "21" in g_codes:
            scale = 1.0
        if "F" in values:
            feed_rate_mm_min = values["F"] * scale
        if "90" in g_codes:
            absolute = True
        elif "91" in g_codes:
            absolute = False

        for code in g_codes:
            if code in {"0", "1", "2", "3"}:
                modal_motion = code
                break
        motion = modal_motion
        if motion is None:
            continue

        target = position.copy()
        for index, axis in enumerate("XYZ"):
            if axis in values:
                coordinate = values[axis] * scale
                target[index] = coordinate if absolute else target[index] + coordinate

        start = tuple(position)
        end = tuple(target)
        if start == end:
            position = target
            continue

        if motion in {"2", "3"} and "I" in values or motion in {"2", "3"} and "J" in values:
            center_x = start[0] + (values.get("I", 0.0) * scale)
            center_y = start[1] + (values.get("J", 0.0) * scale)
            radius = math.hypot(start[0] - center_x, start[1] - center_y)
            start_angle = math.atan2(start[1] - center_y, start[0] - center_x)
            end_angle = math.atan2(end[1] - center_y, end[0] - center_x)
            if motion == "2":
                sweep = (start_angle - end_angle) % (2 * math.pi)
                angles = [start_angle - sweep * i / 24 for i in range(25)]
            else:
                sweep = (end_angle - start_angle) % (2 * math.pi)
                angles = [start_angle + sweep * i / 24 for i in range(25)]
            previous = start
            for index, angle in enumerate(angles[1:], start=1):
                point = (center_x + radius * math.cos(angle),
                         center_y + radius * math.sin(angle),
                         start[2] + (end[2] - start[2]) * index / 24)
                segments.append(Segment(previous, point, False, line_number, f"G{motion}", feed_rate_mm_min))
                previous = point
        else:
            segments.append(Segment(start, end, motion == "0", line_number, f"G{motion}", feed_rate_mm_min))

        position = target
    return segments
