"""Install the public collection without replacing existing edits."""
import sqlite3
from contextlib import closing
from io import BytesIO

import click
from flask.cli import with_appcontext
from PIL import Image

from . import SEED
from .models import Location, LocationPhoto, MovedSource
from .photos import rollback_files, store_photo
from .storage import db


def read_seed(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        source.row_factory = sqlite3.Row
        for row in source.execute("SELECT * FROM location ORDER BY mode DESC, id"):
            yield dict(row)


def import_data(rows, media):
    created = []
    count = 0
    try:
        db.session.execute(db.text("BEGIN IMMEDIATE"))
        for row in rows:
            mode, key = row["mode"], row["id"]
            if (Location.query.filter_by(mode=mode, legacy_id=key).first()
                    or db.session.get(MovedSource, (mode, key))):
                continue
            path = (media / row["photo"]).resolve()
            if not path.is_relative_to(media.resolve()):
                raise ValueError("Недопустимый путь к фото")
            content = path.read_bytes()
            with Image.open(BytesIO(content), formats=("JPEG", "PNG")) as image:
                image.load()
                asset = store_photo(content, image.format, created)
            item = Location(mode=mode, legacy_id=key, photo=asset,
                            latitude=row["latitude"], longitude=row["longitude"])
            item.versions.append(LocationPhoto(photo=asset))
            db.session.add(item)
            count += 1
        db.session.commit()
    except Exception:
        rollback_files(created)
        raise
    return {"location": count}


def seed_if_empty():
    if db.session.scalar(db.select(Location.id).limit(1)) is None:
        db.session.rollback()
        return import_data(read_seed(SEED / "locations.sqlite3"), SEED / "media")


@click.command("seed")
@with_appcontext
def import_command():
    """Add missing locations from the bundled SQLite collection."""
    result = import_data(read_seed(SEED / "locations.sqlite3"), SEED / "media")
    click.echo(f"Добавлено локаций — {result['location']}")
