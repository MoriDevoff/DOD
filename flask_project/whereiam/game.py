from dataclasses import dataclass
from math import asin, cos, exp, radians, sin, sqrt
from random import sample

from .catalog import available
from .models import GameSession, Round, RoundResult
from .storage import db


@dataclass(frozen=True)
class Mode:
    title: str
    latitude: float
    longitude: float
    zoom: int
    perfect_km: float
    limit_km: float
    scale_km: float
    rounds: int = 5

    def points(self, distance_km):
        if distance_km <= self.perfect_km:
            return 5000
        if distance_km >= self.limit_km:
            return 0
        minimum = exp(-self.limit_km / self.scale_km)
        weight = (exp(-distance_km / self.scale_km) - minimum) / (1 - minimum)
        return round(5000 * weight)


MODES = {
    "sfu": Mode("СФУ", 56.005, 92.815, 12, 0.01, 2, 0.45),
    "kras": Mode("Красноярск", 56.015, 92.893, 11, 0.05, 25, 7),
}


def haversine(lat1, lon1, lat2, lon2):
    a = sin(radians(lat2 - lat1) / 2) ** 2
    a += cos(radians(lat1)) * cos(radians(lat2)) * sin(radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(min(1, a)))


def start(mode):
    count = MODES[mode].rounds
    locations = available(mode)
    if len(locations) < count:
        raise ValueError("Недостаточно локаций для полной игры")
    game = GameSession(mode=mode)
    for number, location in enumerate(sample(locations, count), 1):
        game.rounds.append(Round(number=number, location=location, photo=location.photo,
                                 target_lat=location.latitude, target_lon=location.longitude))
    db.session.add(game)
    return game


def confirm(game, latitude, longitude):
    turn = game.rounds[game.current - 1]
    if turn.result is not None:
        return turn.result
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("Проверьте координаты")
    distance = haversine(turn.target_lat, turn.target_lon, latitude, longitude)
    points = MODES[game.mode].points(distance)
    turn.result = RoundResult(guess_lat=latitude, guess_lon=longitude,
                              distance_km=distance, score=points)
    game.total_score += points
    if game.current == len(game.rounds):
        game.state = "COMPLETED"
    return turn.result
