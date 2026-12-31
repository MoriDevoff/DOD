from dataclasses import dataclass
from enum import Enum
from math import asin, cos, exp, radians, sin, sqrt
from typing import Callable


class ModeCode(str, Enum):
    CAMPUS = "sfu"
    CITY = "kras"


class SessionState(str, Enum):
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class PhotoFormat(str, Enum):
    JPEG = "JPEG"
    PNG = "PNG"


@dataclass(frozen=True)
class GeoPoint:
    latitude: float
    longitude: float

    def __post_init__(self):
        if not (-90 <= self.latitude <= 90 and -180 <= self.longitude <= 180):
            raise ValueError("Проверьте координаты точки.")

    def distance_to(self, other):
        a = sin(radians(other.latitude - self.latitude) / 2) ** 2
        a += (cos(radians(self.latitude)) * cos(radians(other.latitude))
              * sin(radians(other.longitude - self.longitude) / 2) ** 2)
        return 2 * 6371000 * asin(sqrt(min(1, a)))


@dataclass(frozen=True)
class Area:
    boundary: tuple[GeoPoint, ...]

    def __post_init__(self):
        if len(set(self.boundary)) < 3:
            raise ValueError("Для контура нужны три разные точки.")

    def contains(self, point):
        # Ray crossing, including points exactly on an edge.
        x, y = point.longitude, point.latitude
        inside = False
        a = self.boundary[-1]
        for b in self.boundary:
            dx, dy = b.longitude - a.longitude, b.latitude - a.latitude
            cross = (x - a.longitude) * dy - (y - a.latitude) * dx
            if (abs(cross) < 1e-12 and min(a.latitude, b.latitude) <= y <= max(a.latitude, b.latitude)
                    and min(a.longitude, b.longitude) <= x <= max(a.longitude, b.longitude)):
                return True
            if (a.latitude > y) != (b.latitude > y) and cross / dy < 0:
                inside = not inside
            a = b
        return inside


@dataclass(frozen=True)
class ScoreScale:
    max_points: int
    rule: Callable[[float], int]

    def points_for(self, distance_m):
        return min(self.max_points, max(0, self.rule(distance_m)))


def exponential(perfect, cutoff, scale):
    minimum = exp(-cutoff / scale)

    def points(distance):
        if distance <= perfect:
            return 5000
        if distance >= cutoff:
            return 0
        return round(5000 * (exp(-distance / scale) - minimum) / (1 - minimum))

    return ScoreScale(5000, points)


@dataclass(frozen=True)
class GameMode:
    code: ModeCode
    title: str
    latitude: float
    longitude: float
    zoom: int
    area: Area
    score_scale: ScoreScale
    rounds: int = 5

    def contains(self, point):
        return self.area.contains(point)

    def score(self, distance_m):
        return self.score_scale.points_for(distance_m)


def rectangle(south, north, west, east):
    return Area((GeoPoint(south, west), GeoPoint(south, east),
                 GeoPoint(north, east), GeoPoint(north, west)))


MODES = {mode.code.value: mode for mode in (
    GameMode(ModeCode.CAMPUS, "СФУ", 56.001, 92.782, 14,
             rectangle(55.993, 56.009, 92.762, 92.802), exponential(10, 2000, 450)),
    GameMode(ModeCode.CITY, "Красноярск", 55.990, 92.845, 11,
             rectangle(55.950, 56.030, 92.750, 92.940), exponential(50, 25000, 7000)),
)}
