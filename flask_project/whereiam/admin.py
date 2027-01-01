from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import compare_digest, token_hex

import click
from flask import (
    Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for,
)
from flask.cli import with_appcontext
from whereiam.maintenance import update_database
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.security import check_password_hash, generate_password_hash

from . import catalog
from .modes import MODES
from .models import Account, Location
from .storage import db

admin = Blueprint("admin", __name__, url_prefix="/admin")


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


@click.command("create-admin")
@click.option("--username", prompt="Имя администратора")
@click.password_option(prompt="Пароль", confirmation_prompt="Повторите пароль")
@with_appcontext
def create_admin(username, password):
    """Create a local administrator with a password entered at the terminal."""
    username = username.strip()
    if not 1 <= len(username) <= 80 or len(password) < 8:
        raise click.ClickException("Укажите имя до 80 символов и пароль от 8 символов.")
    update_database()
    if Account.query.filter_by(username=username).first():
        raise click.ClickException("Имя уже занято.")
    db.session.add(Account(username=username, password_hash=generate_password_hash(password),
                           role="admin"))
    db.session.commit()
    click.echo("Администратор создан.")


@admin.before_request
def require_admin():
    if request.method == "POST":
        expected = session.get("admin_csrf")
        supplied = request.form.get("csrf", "").encode()
        if not expected or not compare_digest(expected.encode(), supplied):
            abort(403)
    if request.endpoint == "admin.login":
        return
    token = session.get("admin_token")
    if not token:
        if request.method == "GET":
            return redirect(url_for("admin.login"))
        abort(403)
    if request.method == "POST":
        db.session.execute(db.text("BEGIN IMMEDIATE"))
    account = Account.query.filter_by(
        role="admin", session_hash=sha256(token.encode()).hexdigest()
    ).first()
    if not account or not account.expires_at or account.expires_at <= now():
        session.pop("admin_token", None)
        abort(403)
    g.admin = account


@admin.context_processor
def common_fields():
    return dict(csrf=session.setdefault("admin_csrf", token_hex(24)), modes=MODES)


@admin.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("admin/login.html")
    username = request.form.get("username", "").strip()
    account = Account.query.filter_by(username=username, role="admin").first()
    if not account or not check_password_hash(account.password_hash, request.form.get("password", "")):
        return render_template("admin/login.html", error="Проверьте имя и пароль."), 403
    token = token_hex(32)
    account.session_hash = sha256(token.encode()).hexdigest()
    account.expires_at = now() + timedelta(hours=8)
    db.session.commit()
    session.update(admin_token=token, admin_csrf=token_hex(24))
    return redirect(url_for("admin.index"))


@admin.post("/logout")
def logout():
    g.admin.session_hash = None
    g.admin.expires_at = None
    db.session.commit()
    session.pop("admin_token", None)
    session.pop("admin_csrf", None)
    return redirect(url_for("admin.login"))


@admin.get("/")
def index():
    mode = request.args.get("mode", "")
    query = request.args.get("q", "").strip()
    order = request.args.get("sort", "newest")
    rows = catalog.LocationCatalog.find(mode, query, order)
    return render_template("admin/index.html", rows=rows, mode=mode, query=query,
                           order=order, sorts=catalog.SORTS)


def location_version(item):
    fields = (item.id, item.mode, item.latitude, item.longitude, item.label, item.photo_id)
    return sha256(repr(fields).encode()).hexdigest()


def active_location(location_id):
    item = Location.query.filter_by(id=location_id, active=True).first_or_404()
    # Called after taking the SQLite writer lock on POST.
    g.location_version = location_version(item)
    if request.method == "POST" and request.form.get("version") != g.location_version:
        abort(409)
    return item


@admin.route("/new", methods=["GET", "POST"])
@admin.route("/<int:location_id>/edit", methods=["GET", "POST"])
def edit(location_id=None):
    item = active_location(location_id) if location_id is not None else None
    values = dict(mode=item.mode, label=item.label or "", latitude=item.latitude, longitude=item.longitude) if item else {}
    errors = {}
    if request.method == "POST":
        values = request.form
        try:
            errors = catalog.publish(item, values, request.files.get("photo"))
        except (OSError, SQLAlchemyError):
            current_app.logger.exception("Ошибка публикации локации")
            errors["save"] = "Изменения не сохранены. Повторите попытку."
        if not errors:
            flash("Изменения сохранены." if item else "Локация добавлена.")
            return redirect(url_for("admin.index"))
    return render_template("admin/edit.html", item=item, values=values, errors=errors,
                           limit=current_app.config["PHOTO_LIMIT"] / 1048576), 400 if errors else 200


@admin.route("/<int:location_id>/remove", methods=["GET", "POST"])
def remove(location_id):
    item = active_location(location_id)
    if request.method == "POST":
        if request.form.get("confirm") != "yes":
            abort(400)
        catalog.LocationCatalog.remove(item)
        flash("Локация исключена из новых игр.")
        return redirect(url_for("admin.index"))
    return render_template("admin/remove.html", item=item)
