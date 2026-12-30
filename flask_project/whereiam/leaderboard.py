from datetime import datetime, timezone

from .models import Account, Record
from .names import name_key
from .storage import db


class Leaderboard:
    @staticmethod
    def list(mode):
        query = db.select(Record).filter_by(mode=mode).order_by(
            Record.score.desc(), Record.saved_at.is_(None), Record.saved_at, Record.id
        )
        # The first result for a player in score/time/ID order is their best.
        ranked = []
        seen = set()
        for row in db.session.scalars(query):
            if row.account_id is not None:
                if row.account_id in seen:
                    continue
                seen.add(row.account_id)
            ranked.append(row)
        return ranked

    @classmethod
    def rank(cls, record):
        for position, row in enumerate(cls.list(record.mode), 1):
            if row.id == record.id or (record.account_id and row.account_id == record.account_id):
                return position
        raise ValueError("Запись не найдена в рейтинге.")

    @staticmethod
    def save(game, name, player=None):
        if (game.state != "COMPLETED" or not game.rounds
                or any(turn.result is None for turn in game.rounds)):
            raise ValueError("Сначала завершите игру.")
        if game.record:
            return game.record

        key = None
        if player is not None:
            name = player.username
        else:
            name = name.strip()
            if not 1 <= len(name) <= 50 or not name.isprintable():
                raise ValueError("Введите имя от 1 до 50 символов.")
            key = name_key(name)
            if (Record.query.filter_by(mode=game.mode, guest_key=key).first()
                    or Account.query.filter_by(player_key=key).first()):
                raise ValueError("Имя уже занято. Выберите другое.")
        record = Record(game=game, mode=game.mode, score=game.total_score,
                        account=player, name=name, guest_key=key,
                        saved_at=datetime.now(timezone.utc))
        db.session.add(record)
        db.session.flush()
        return record
