from datetime import datetime, timezone

from .models import Record
from .names import name_key
from .storage import db


class Leaderboard:
    @staticmethod
    def list(mode):
        query = db.select(Record).filter_by(mode=mode).order_by(
            Record.score.desc(), Record.saved_at.is_(None), Record.saved_at, Record.id
        )
        return list(db.session.scalars(query))

    @classmethod
    def rank(cls, record):
        return cls.list(record.mode).index(record) + 1

    @staticmethod
    def save(game, name):
        if (game.state != "COMPLETED" or not game.rounds
                or any(turn.result is None for turn in game.rounds)):
            raise ValueError("Сначала завершите игру.")
        if game.record:
            return game.record

        name = name.strip()
        if not 1 <= len(name) <= 50:
            raise ValueError("Введите имя от 1 до 50 символов.")
        key = name_key(name)
        if Record.query.filter_by(mode=game.mode, guest_key=key).first():
            raise ValueError("Имя уже занято. Выберите другое.")
        record = Record(game=game, mode=game.mode, score=game.total_score,
                        name=name, guest_key=key, saved_at=datetime.now(timezone.utc))
        db.session.add(record)
        db.session.flush()
        return record
