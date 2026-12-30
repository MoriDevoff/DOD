from datetime import datetime, timezone

from .models import Record
from .storage import db


def standings(mode):
    query = db.select(Record).filter_by(mode=mode).order_by(
        Record.score.desc(), Record.saved_at.is_(None), Record.saved_at, Record.id
    )
    return list(db.session.scalars(query))


def save(game, name):
    if game.state != "COMPLETED":
        raise ValueError("Сначала завершите игру")
    if game.record:
        return game.record
    name = name.strip()
    if not 1 <= len(name) <= 50:
        raise ValueError("Введите имя от 1 до 50 символов")
    if any(entry.name.strip().casefold() == name.casefold() for entry in standings(game.mode)):
        raise ValueError("Имя уже занято")
    record = Record(game=game, mode=game.mode, score=game.total_score,
                    name=name, saved_at=datetime.now(timezone.utc))
    db.session.add(record)
    return record
