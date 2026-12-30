from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from flask import current_app

from .models import PhotoAsset
from .storage import db


def store_photo(content, fmt, created):
    suffix = ".jpg" if fmt == "JPEG" else ".png"
    path = "photos/" + sha256(content).hexdigest() + suffix
    target = current_app.config["MEDIA_ROOT"] / path
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists() or target.read_bytes() != content:
        temp = NamedTemporaryFile(dir=target.parent, delete=False)
        temporary = Path(temp.name)
        try:
            with temp:
                temp.write(content)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
        created.append(target)
    asset = db.session.scalar(db.select(PhotoAsset).filter_by(path=path))
    if asset is None:
        asset = PhotoAsset(path=path, format=fmt)
        db.session.add(asset)
    return asset


def rollback_files(created):
    db.session.rollback()
    if not created:
        return
    db.session.execute(db.text("BEGIN IMMEDIATE"))
    try:
        for path in created:
            relative = path.relative_to(current_app.config["MEDIA_ROOT"]).as_posix()
            if db.session.scalar(db.select(PhotoAsset.id).filter_by(path=relative)) is None:
                path.unlink(missing_ok=True)
    finally:
        db.session.rollback()
