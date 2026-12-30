"""Read the four Django tables from a consistent copy, never from a live cursor."""

import json
import sqlite3
from contextlib import closing
from io import BytesIO
from pathlib import Path

import click
from flask.cli import with_appcontext
from PIL import Image

from . import DJANGO
from .models import Location, LocationPhoto, MovedSource, Record
from .names import name_key
from .photos import rollback_files, store_photo
from .storage import db

MODES = ("sfu", "kras")


def read_snapshot(source):
    with closing(sqlite3.connect(":memory:")) as copy:
        uri = source.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as original:
            original.backup(copy)
        copy.row_factory = sqlite3.Row
        for mode in MODES:
            for kind in ("location", "record"):
                table = f"mainpage_{mode}{kind}"
                for row in copy.execute(f"SELECT * FROM {table} ORDER BY id"):
                    yield mode, kind, dict(row)


def read_fixture(path):
    for item in json.loads(path.read_text(encoding="utf-8-sig")):
        for mode in MODES:
            if item["model"] == f"mainpage.{mode}location":
                yield mode, "location", dict(item["fields"], id=item["pk"])


def import_photo(media, name, created):
    source = (media / name).resolve()
    if not source.is_relative_to(media.resolve()):
        raise ValueError(f"Недопустимый путь к фото: {name}")
    content = source.read_bytes()
    with Image.open(BytesIO(content)) as image:
        image.load()
        fmt = image.format
        if fmt == "WEBP":
            converted = BytesIO()
            image.save(converted, "PNG")
            content = converted.getvalue()
            fmt = "PNG"
        if fmt not in ("JPEG", "PNG"):
            raise ValueError(f"Неизвестный формат: {name}")

    return store_photo(content, fmt, created)


def import_data(rows, media):
    counts = {"location": 0, "record": 0}
    created = []
    try:
        # Serialize imports before checking legacy IDs or creating shared files.
        db.session.execute(db.text("BEGIN IMMEDIATE"))
        for mode, kind, row in rows:
            model = Location if kind == "location" else Record
            key = dict(mode=mode, legacy_id=row["id"])
            existing = db.session.scalar(db.select(model).filter_by(**key))
            if existing is not None:
                continue
            if model is Location:
                if db.session.get(MovedSource, (mode, row["id"])) is not None:
                    continue
                photo = import_photo(media, row["photo"], created)
                item = Location(**key, photo=photo, latitude=row["latitude"],
                                longitude=row["longitude"])
                item.versions.append(LocationPhoto(photo=photo))
            else:
                # Keep every historical row, including duplicate display names.
                guest = name_key(row["name"])
                if Record.query.filter_by(mode=mode, guest_key=guest).first():
                    guest = None
                item = Record(**key, name=row["name"], score=row["score"], guest_key=guest or None)
            db.session.add(item)
            counts[kind] += 1
        db.session.commit()
    except Exception:
        rollback_files(created)
        raise
    return counts


def seed_if_empty(source=None):
    if db.session.scalar(db.select(Location.id).limit(1)) is not None:
        return
    db.session.rollback()
    source = source or DJANGO / "db.sqlite3"
    if source.is_file():
        rows = read_snapshot(source)
    else:
        rows = read_fixture(DJANGO / "mainpage/fixtures/initial_locations.json")
    return import_data(rows, DJANGO / "media")


@click.command("import-django")
@click.argument("database", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--media", type=click.Path(exists=True, file_okay=False, path_type=Path))
@with_appcontext
def import_command(database, media):
    """Import a Django database with its adjacent media directory."""
    counts = import_data(read_snapshot(database), media or database.parent / "media")
    click.echo(f"Локаций добавлено: {counts['location']}, рекордов: {counts['record']}")
