import os
from pathlib import Path
from secrets import token_hex

from flask import Flask
from sqlalchemy import URL

from .modes import MODES
from .storage import db, migrate

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "seed"


def create_app(data_dir=None):
    default = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "WhereIAm" / "data"
    data = Path(data_dir or os.environ.get("WHEREIAM_DATA", default)).resolve()
    data.mkdir(parents=True, exist_ok=True)
    app = Flask(__name__, instance_path=str(data))
    key = data / "session.key"
    if not key.exists():
        with key.open("x", encoding="ascii") as output:
            output.write(token_hex(32))
    app.config.update(
        SECRET_KEY=key.read_text(encoding="ascii"),
        SQLALCHEMY_DATABASE_URI=URL.create("sqlite", database=str(data / "whereiam.sqlite3")),
        MEDIA_ROOT=data / "media",
        SESSION_COOKIE_NAME="whereiam_game",
        SESSION_COOKIE_SAMESITE="Lax",
        PHOTO_LIMIT=5 * 1024 * 1024,
        AREAS={code: [(p.latitude, p.longitude) for p in mode.area.boundary] for code, mode in MODES.items()},
    )
    db.init_app(app)
    migrate.init_app(app, db, directory=str(ROOT / "migrations"))
    from .maintenance import backup_command
    from .routes import web
    from .players import players
    from .seed import import_command
    from .admin import admin, create_admin

    app.register_blueprint(web)
    app.register_blueprint(players)
    app.register_blueprint(admin)
    app.cli.add_command(backup_command)
    app.cli.add_command(create_admin)
    app.cli.add_command(import_command)
    return app
