from dataclasses import dataclass
from io import BytesIO

from flask import current_app
from PIL import Image
from sqlalchemy import or_
from sqlalchemy.orm import joinedload

from .modes import MODES, GeoPoint, GameMode
from .models import Location, MovedSource, PhotoAsset
from .photos import readable, rollback_files, store_photo
from .storage import db

SORTS = {
    "newest": ("Сначала новые", Location.id.desc()),
    "oldest": ("Сначала старые", Location.id),
    "mode": ("По режиму", Location.mode),
    "latitude": ("По широте", Location.latitude),
    "longitude": ("По долготе", Location.longitude),
}


@dataclass(frozen=True)
class LocationData:
    mode: GameMode
    point: GeoPoint
    photo: PhotoAsset | None
    label: str | None


class LocationCatalog:
    @staticmethod
    def available(mode, issued=()):
        used = {turn.location_id for turn in issued}
        photos = {turn.photo_id for turn in issued}
        query = db.select(Location).filter_by(mode=mode, active=True).options(joinedload(Location.photo))
        choices = []
        for location in db.session.scalars(query):
            if location.id in used or location.photo_id in photos:
                continue
            if (MODES[mode].contains(GeoPoint(location.latitude, location.longitude))
                    and readable(location.photo)):
                choices.append(location)
                photos.add(location.photo_id)
        return choices

    @staticmethod
    def add(data):
        item = Location.create(data)
        db.session.add(item)
        return item

    @staticmethod
    def edit(item, data):
        if data.mode.code != item.mode and item.legacy_id is not None:
            db.session.add(MovedSource(location_id=item.id, mode=item.mode,
                                       legacy_id=item.legacy_id))
            item.legacy_id = None
        item.update(data)

    @staticmethod
    def remove(item):
        item.deactivate()
        db.session.commit()

    @staticmethod
    def find(mode, query, order):
        rows = db.select(Location).filter_by(active=True).options(joinedload(Location.photo))
        if mode:
            rows = rows.filter_by(mode=mode)
        if query:
            rows = rows.join(Location.photo).where(or_(
                db.func.casefold(Location.label).contains(query.casefold(), autoescape=True),
                db.cast(Location.id, db.String) == query.lstrip("#"),
                db.cast(Location.latitude, db.String).contains(query, autoescape=True),
                db.cast(Location.longitude, db.String).contains(query, autoescape=True),
                PhotoAsset.path.contains(query, autoescape=True),
            ))
        ordering = SORTS.get(order, SORTS["newest"])[1]
        return list(db.session.scalars(rows.order_by(ordering, Location.id)))


def validate_photo(upload, errors):
    limit = current_app.config["PHOTO_LIMIT"]
    content = upload.stream.read(limit + 1)
    if len(content) > limit:
        errors["photo"] = f"Размер превышает {limit / 1048576:g} МиБ."
        return
    try:
        with Image.open(BytesIO(content), formats=("JPEG", "PNG")) as image:
            if image.width * image.height > current_app.config["PHOTO_PIXEL_LIMIT"]:
                errors["photo"] = "Уменьшите разрешение фотографии до 24 мегапикселей."
                return
            image.verify()
        with Image.open(BytesIO(content), formats=("JPEG", "PNG")) as image:
            image.load()
            if PhotoAsset(format=image.format, size_bytes=len(content)).validate(limit):
                return content, image.format
            errors["photo"] = "Неверный размер или формат."
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        errors["photo"] = "Выберите исправный файл JPEG или PNG."


def publish(item, fields, upload):
    errors = {}
    mode = fields.get("mode")
    config = MODES.get(mode)
    if config is None:
        errors["mode"] = "Выберите режим."
    coords = {}
    for key, limit in (("latitude", 90), ("longitude", 180)):
        try:
            value = float(fields.get(key, "").replace(",", "."))
            if not -limit <= value <= limit:
                raise ValueError
            coords[key] = value
        except ValueError:
            errors[key] = f"Введите число от −{limit} до {limit}."
    if config and len(coords) == 2:
        point = GeoPoint(**coords)
        if not config.contains(point):
            errors["area"] = "Точка за пределами выбранной территории."
    label = fields.get("label", item.label if item else "") or ""
    if len(label.strip()) > 160:
        errors["label"] = "Описание должно быть не длиннее 160 символов."
    photo = None
    if upload and upload.filename:
        photo = validate_photo(upload, errors)
    elif item is None:
        errors["photo"] = "Добавьте фотографию."
    if errors:
        return errors

    created = []
    try:
        asset = store_photo(*photo, created) if photo else None
        data = LocationData(config, point, asset, label.strip() or None)
        if item is None:
            duplicate = Location.query.filter_by(
                mode=mode, active=True, latitude=point.latitude, longitude=point.longitude,
                photo=asset, label=data.label,
            ).first()
            if duplicate:
                number = duplicate.id
                rollback_files(created)
                return {"save": f"Такая локация уже есть в каталоге под номером {number}."}
            LocationCatalog.add(data)
        else:
            LocationCatalog.edit(item, data)
        db.session.commit()
    except Exception:
        rollback_files(created)
        raise
    return {}
