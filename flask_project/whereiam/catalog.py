from io import BytesIO

from flask import current_app
from PIL import Image
from sqlalchemy import or_
from sqlalchemy.orm import joinedload

from .models import Location, LocationPhoto, MovedSource, PhotoAsset
from .photos import rollback_files, store_photo
from .storage import db

SORTS = {
    "newest": ("Сначала новые", Location.id.desc()),
    "oldest": ("Сначала старые", Location.id),
    "mode": ("По режиму", Location.mode),
    "latitude": ("По широте", Location.latitude),
    "longitude": ("По долготе", Location.longitude),
}


def available(mode):
    query = db.select(Location).filter_by(mode=mode, active=True).options(joinedload(Location.photo))
    return list(db.session.scalars(query))


def find(mode, query, order):
    rows = db.select(Location).filter_by(active=True).options(joinedload(Location.photo))
    if mode:
        rows = rows.filter_by(mode=mode)
    if query:
        rows = rows.join(Location.photo).where(or_(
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
            image.verify()
        with Image.open(BytesIO(content), formats=("JPEG", "PNG")) as image:
            image.load()
            return content, image.format
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        errors["photo"] = "Выберите исправный файл JPEG или PNG."


def publish(item, fields, upload):
    errors = {}
    mode = fields.get("mode")
    bounds = current_app.config["AREAS"].get(mode)
    if bounds is None:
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
    if bounds and len(coords) == 2:
        south, north, west, east = bounds
        if not (south <= coords["latitude"] <= north and west <= coords["longitude"] <= east):
            errors["area"] = "Точка за пределами выбранной территории."
    photo = None
    if upload and upload.filename:
        photo = validate_photo(upload, errors)
    elif item is None:
        errors["photo"] = "Добавьте фотографию."
    if errors:
        return errors

    created = []
    try:
        if item is None:
            item = Location()
        elif mode != item.mode and item.legacy_id is not None:
            db.session.add(MovedSource(location_id=item.id, mode=item.mode,
                                       legacy_id=item.legacy_id))
            item.legacy_id = None
        if photo:
            asset = store_photo(*photo, created)
            if item.photo != asset:
                item.photo = asset
                item.versions.append(LocationPhoto(photo=asset))
        item.mode = mode
        item.latitude = coords["latitude"]
        item.longitude = coords["longitude"]
        db.session.add(item)
        db.session.commit()
    except Exception:
        rollback_files(created)
        raise
    return {}
