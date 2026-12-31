from datetime import datetime, timezone
from uuid import uuid4

from .modes import MODES, GeoPoint, PhotoFormat, SessionState
from .storage import db


def new_id():
    return uuid4().hex


class Account(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    player_key = db.Column(db.String, unique=True, index=True)
    password_hash = db.Column(db.String, nullable=False)
    role = db.Column(db.String, nullable=False, default="player")
    session_hash = db.Column(db.String(64))
    expires_at = db.Column(db.DateTime)


class PhotoAsset(db.Model):
    size_bytes = db.Column(db.Integer)

    def validate(self, max_bytes):
        return self.format in tuple(PhotoFormat) and 0 < self.size_bytes <= max_bytes

    id = db.Column(db.Integer, primary_key=True)
    path = db.Column(db.String, unique=True, nullable=False)
    format = db.Column(db.Enum("JPEG", "PNG", create_constraint=True), nullable=False)


class Location(db.Model):
    label = db.Column(db.String(160))

    @classmethod
    def create(cls, data):
        item = cls()
        item.update(data)
        return item

    def update(self, data):
        self.mode = data.mode.code.value
        self.latitude, self.longitude = data.point.latitude, data.point.longitude
        self.label = data.label
        if data.photo and self.photo != data.photo:
            self.photo = data.photo
            self.versions.append(LocationPhoto(photo=data.photo))

    def deactivate(self):
        self.active = False

    id = db.Column(db.Integer, primary_key=True)
    mode = db.Column(db.String, nullable=False)
    legacy_id = db.Column(db.Integer)
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    photo_id = db.Column(db.ForeignKey("photo_asset.id"), nullable=False)
    photo = db.relationship(PhotoAsset)
    versions = db.relationship("LocationPhoto", order_by="LocationPhoto.id")
    __table_args__ = (
        db.UniqueConstraint("mode", "legacy_id"),
        db.CheckConstraint("mode IN ('sfu','kras')"),
        db.CheckConstraint("latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180"),
    )


class LocationPhoto(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    location_id = db.Column(db.ForeignKey("location.id"), nullable=False)
    photo_id = db.Column(db.ForeignKey("photo_asset.id"), nullable=False)
    photo = db.relationship(PhotoAsset)


class MovedSource(db.Model):
    """Keep the original seed key when a location changes mode."""
    mode = db.Column(db.String, primary_key=True)
    legacy_id = db.Column(db.Integer, primary_key=True)
    location_id = db.Column(db.ForeignKey("location.id"), unique=True, nullable=False)


class GameSession(db.Model):
    round_limit = db.Column(db.Integer, nullable=False)

    @classmethod
    def start(cls, mode):
        session = cls(mode=mode.code.value, round_limit=mode.rounds,
                      state=SessionState.ACTIVE.value, total_score=0, current=0)
        session.next_round()
        db.session.add(session)
        return session

    def next_round(self):
        from random import choice
        from .catalog import LocationCatalog

        if self.state != SessionState.ACTIVE or self.current >= self.round_limit:
            raise ValueError("Игра завершена.")
        if self.current:
            self.finish_round()
        choices = LocationCatalog.available(self.mode, self.rounds)
        if len(choices) < self.round_limit - self.current:
            if self.current:
                self.cancel()
                return
            raise ValueError(
                f"В режиме «{MODES[self.mode].title}» недостаточно локаций с доступными фото "
                f"({len(choices)} из {self.round_limit}). Выберите другой режим или попробуйте позже."
            )
        item = choice(choices)
        self.current += 1
        turn = Round(number=self.current, location=item, photo=item.photo,
                     target_lat=item.latitude, target_lon=item.longitude)
        self.rounds.append(turn)
        return turn

    def confirm_round(self, point):
        if self.state == SessionState.CANCELLED:
            raise ValueError("Игра остановлена.")
        turn = self.rounds[-1]
        if not turn.confirmed:
            turn.result = turn.evaluate(point)
            self.total_score += turn.result.score
        return turn.result

    def finish_round(self):
        if self.state == SessionState.CANCELLED or not self.rounds[-1].confirmed:
            raise ValueError("Сначала подтвердите ответ в текущем раунде.")
        if self.current == self.round_limit:
            self.state = SessionState.COMPLETED.value

    def cancel(self):
        if self.state == SessionState.ACTIVE:
            self.state = SessionState.CANCELLED.value

    id = db.Column(db.String(32), primary_key=True, default=new_id)
    mode = db.Column(db.String, nullable=False)
    state = db.Column(db.Enum("ACTIVE", "COMPLETED", "CANCELLED", create_constraint=True),
                      nullable=False, default="ACTIVE")
    current = db.Column(db.Integer, nullable=False, default=1)
    total_score = db.Column(db.Integer, nullable=False, default=0)
    rounds = db.relationship("Round", order_by="Round.number", back_populates="game")
    record = db.relationship("Record", uselist=False, back_populates="game")
    __table_args__ = (db.CheckConstraint("mode IN ('sfu','kras')"),)


class Round(db.Model):
    @property
    def confirmed(self):
        return self.result is not None

    def evaluate(self, guess):
        distance = GeoPoint(self.target_lat, self.target_lon).distance_to(guess)
        return RoundResult(guess_lat=guess.latitude, guess_lon=guess.longitude,
                           distance_km=distance / 1000, score=MODES[self.game.mode].score(distance))

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.ForeignKey("game_session.id"), nullable=False)
    game = db.relationship(GameSession, back_populates="rounds")
    number = db.Column(db.Integer, nullable=False)
    location_id = db.Column(db.ForeignKey("location.id"), nullable=False)
    location = db.relationship(Location)
    photo_id = db.Column(db.ForeignKey("photo_asset.id"), nullable=False)
    photo = db.relationship(PhotoAsset)
    target_lat = db.Column(db.Float, nullable=False)
    target_lon = db.Column(db.Float, nullable=False)
    result = db.relationship("RoundResult", uselist=False, back_populates="round")
    __table_args__ = (
        db.UniqueConstraint("session_id", "number"),
        db.UniqueConstraint("session_id", "location_id"),
    )


class RoundResult(db.Model):
    round_id = db.Column(db.ForeignKey("round.id"), primary_key=True)
    round = db.relationship(Round, back_populates="result")
    guess_lat = db.Column(db.Float, nullable=False)
    guess_lon = db.Column(db.Float, nullable=False)
    distance_km = db.Column(db.Float, nullable=False)
    score = db.Column(db.Integer, nullable=False)


class Record(db.Model):
    @classmethod
    def create(cls, session, name, key, player):
        return cls(game=session, mode=session.mode, name=name, guest_key=key,
                   account=player, score=sum(t.result.score for t in session.rounds),
                   saved_at=datetime.now(timezone.utc))

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.ForeignKey("game_session.id"), unique=True)
    game = db.relationship(GameSession, back_populates="record")
    legacy_id = db.Column(db.Integer)
    mode = db.Column(db.String, nullable=False)
    name = db.Column(db.String(50), nullable=False)
    score = db.Column(db.Integer, nullable=False)
    account_id = db.Column(db.ForeignKey("account.id"))
    account = db.relationship(Account)
    guest_key = db.Column(db.String)
    saved_at = db.Column(db.DateTime)
    __table_args__ = (
        db.Index("uq_guest_name", "mode", "guest_key", unique=True),
        db.UniqueConstraint("mode", "legacy_id"),
        db.CheckConstraint("mode IN ('sfu','kras')"),
        db.CheckConstraint(
            "(legacy_id IS NOT NULL AND session_id IS NULL AND saved_at IS NULL) OR "
            "(legacy_id IS NULL AND session_id IS NOT NULL AND saved_at IS NOT NULL)"
        ),
    )
