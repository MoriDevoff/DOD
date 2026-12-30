from functools import lru_cache
from math import asin, cos, radians, sin, sqrt
from random import sample

from flask import current_app
from PIL import Image

from .catalog import available
from .models import GameSession, Round, RoundResult
from .modes import MODES
from .storage import db


def haversine(lat1, lon1, lat2, lon2):
    a = sin(radians(lat2 - lat1) / 2) ** 2
    a += cos(radians(lat1)) * cos(radians(lat2)) * sin(radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(min(1, a)))


@lru_cache(maxsize=256)
def _decodes(path, modified_ns, size):
    # Recheck a file whenever it changes. Never cache the decoded image.
    with Image.open(path, formats=("JPEG", "PNG")) as image:
        image.load()
    return True


def readable(photo):
    path = current_app.config["MEDIA_ROOT"] / photo.path
    try:
        info = path.stat()
        return _decodes(path, info.st_mtime_ns, info.st_size)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return False


def candidates(mode, issued=()):
    used = {turn.location_id for turn in issued}
    photos = {turn.photo_id for turn in issued}
    choices = []
    for location in available(mode):
        if location.id in used or location.photo_id in photos:
            continue
        if not MODES[mode].contains(location.latitude, location.longitude):
            continue
        if readable(location.photo):
            choices.append(location)
            photos.add(location.photo_id)
    return choices


def snapshot(turn, location):
    turn.location = location
    turn.photo = location.photo
    turn.target_lat = location.latitude
    turn.target_lon = location.longitude


def start(mode):
    config = MODES[mode]
    locations = candidates(mode)
    if len(locations) < config.rounds:
        raise ValueError(
            f"В режиме «{config.title}» недостаточно локаций с доступными фото "
            f"({len(locations)} из {config.rounds}). Выберите другой режим или попробуйте позже."
        )
    game = GameSession(mode=mode)
    for number, location in enumerate(sample(locations, config.rounds), 1):
        turn = Round(number=number)
        snapshot(turn, location)
        game.rounds.append(turn)
    db.session.add(game)
    return game


def cancel(game):
    if game is not None and game.state == "ACTIVE":
        game.state = "CANCELLED"


def advance(game):
    if game.state != "ACTIVE" or game.rounds[game.current - 1].result is None:
        raise ValueError("Сначала подтвердите ответ в текущем раунде.")

    # Only issued rounds are immutable. Recheck all remaining reservations
    # under the same SQLite write lock as edits to the catalog.
    future = game.rounds[game.current:]
    choices = candidates(game.mode, game.rounds[:game.current])
    if len(choices) < len(future):
        cancel(game)
        return
    by_id = {location.id: location for location in choices}
    reserved = {turn.location_id for turn in future}
    spares = [item for item in choices if item.id not in reserved]
    missing = sum(turn.location_id not in by_id for turn in future)
    replacements = iter(sample(spares, missing))
    for turn in future:
        snapshot(turn, by_id.get(turn.location_id) or next(replacements))
    game.current += 1


def confirm(game, latitude, longitude):
    if game.state == "CANCELLED":
        raise ValueError("Игра остановлена.")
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
