from dataclasses import dataclass
from math import exp


@dataclass(frozen=True)
class GameMode:
    title: str
    latitude: float
    longitude: float
    zoom: int
    perfect_km: float
    limit_km: float
    scale_km: float
    bounds: tuple[float, float, float, float]  # south, north, west, east
    rounds: int = 5

    def contains(self, latitude, longitude):
        south, north, west, east = self.bounds
        return south <= latitude <= north and west <= longitude <= east

    def points(self, distance_km):
        if distance_km <= self.perfect_km:
            return 5000
        if distance_km >= self.limit_km:
            return 0
        minimum = exp(-self.limit_km / self.scale_km)
        weight = (exp(-distance_km / self.scale_km) - minimum) / (1 - minimum)
        return round(5000 * weight)


MODES = {
    "sfu": GameMode("СФУ", 56.001, 92.782, 14, 0.01, 2, 0.45,
                    (55.993, 56.009, 92.762, 92.802)),
    "kras": GameMode("Красноярск", 55.990, 92.845, 11, 0.05, 25, 7,
                     (55.950, 56.030, 92.750, 92.940)),
}
