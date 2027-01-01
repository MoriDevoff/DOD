import os
from pathlib import Path
from secrets import token_hex

from flask import Flask, g, render_template, request
from sqlalchemy import URL
from sqlalchemy.exc import OperationalError
from werkzeug.exceptions import HTTPException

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
        TRUSTED_HOSTS=["127.0.0.1", "localhost"],
        PHOTO_LIMIT=5 * 1024 * 1024,
        PHOTO_PIXEL_LIMIT=24_000_000,
        MAX_CONTENT_LENGTH=6 * 1024 * 1024,
        MAX_FORM_PARTS=16,
        AREAS={code: [(p.latitude, p.longitude) for p in mode.area.boundary] for code, mode in MODES.items()},
    )

    @app.before_request
    def prepare_request():
        g.script_nonce = token_hex(24)
        if request.endpoint != "admin.edit":
            request.max_content_length = 64 * 1024

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if response.mimetype == "text/html":
            nonce = getattr(g, "script_nonce", None)
            scripts = f"'nonce-{nonce}'" if nonce else "'none'"
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; base-uri 'none'; form-action 'self'; "
                "frame-ancestors 'none'; object-src 'none'; "
                f"script-src {scripts}; "
                "style-src 'self' 'unsafe-inline' https://unpkg.com https://fonts.googleapis.com; "
                "font-src 'self' https://fonts.gstatic.com; "
                "img-src 'self' data: https://unpkg.com https://tile.openstreetmap.org"
            )
        if response.mimetype in ("text/html", "application/json"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(OperationalError)
    def database_busy(error):
        db.session.rollback()
        app.logger.exception("Ошибка доступа к базе данных")
        message = "База данных временно недоступна. Повторите действие через несколько секунд."
        return render_template("error.html", message=message), 503

    @app.errorhandler(HTTPException)
    def request_error(error):
        messages = {
            400: "Не удалось прочитать данные. Вернитесь к форме и проверьте поля.",
            403: "Нет доступа или сеанс закончился. Откройте страницу заново и проверьте вход.",
            404: "Страница или запись не найдена.",
            405: "Для этого действия откройте соответствующую страницу игры.",
            409: "Данные в другой вкладке изменились. Откройте актуальную версию.",
            413: "Слишком большой запрос. Уменьшите объём данных или фото (до 5 МиБ).",
        }
        if error.code not in messages:
            return error
        message = messages[error.code]
        if request.endpoint == "web.submit":
            return dict(success=False, error=message), error.code
        response = error.get_response()
        response.set_data(render_template("error.html", message=message))
        return response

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
