from uuid import uuid4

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
    id = db.Column(db.Integer, primary_key=True)
    path = db.Column(db.String, unique=True, nullable=False)
    format = db.Column(db.Enum("JPEG", "PNG", create_constraint=True), nullable=False)


class Location(db.Model):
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
    """Keep the original Django key when a location changes mode."""
    mode = db.Column(db.String, primary_key=True)
    legacy_id = db.Column(db.Integer, primary_key=True)
    location_id = db.Column(db.ForeignKey("location.id"), unique=True, nullable=False)


class GameSession(db.Model):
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
