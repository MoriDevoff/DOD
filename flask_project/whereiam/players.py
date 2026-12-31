from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import compare_digest, token_hex

from flask import Blueprint, abort, redirect, render_template, request, session, url_for
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from .models import Account, Record
from .names import name_key
from .storage import db

players = Blueprint("players", __name__, url_prefix="/player")


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def current_player():
    token = session.get("player_token")
    if token:
        return Account.query.filter_by(
            role="player", session_hash=sha256(token.encode()).hexdigest()
        ).filter(Account.expires_at > now()).first()
    return None


@players.before_request
def check_csrf():
    if request.method == "POST":
        expected = session.get("player_csrf")
        if not expected or not compare_digest(expected.encode(), request.form.get("csrf", "").encode()):
            abort(403)


def form(error=None):
    return render_template("player.html", register=request.endpoint == "players.register",
                           csrf=session.setdefault("player_csrf", token_hex(24)),
                           error=error), 400 if error else 200


def sign_in(account):
    token = token_hex(32)
    account.session_hash = sha256(token.encode()).hexdigest()
    account.expires_at = now() + timedelta(hours=8)
    db.session.commit()
    session.update(player_token=token, player_csrf=token_hex(24))
    mode = request.args.get("mode")
    if mode in ("sfu", "kras") and session.get(mode):
        return redirect(url_for("web.round_page", mode=mode))
    return redirect(url_for("web.home"))


@players.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return form()
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if not 1 <= len(username) <= 50 or not username.isprintable():
        return form("Введите имя от 1 до 50 символов.")
    if not 8 <= len(password) <= 128 or not password.strip():
        return form("Пароль должен содержать от 8 до 128 символов.")
    if password != request.form.get("repeat"):
        return form("Пароли не совпадают.")
    key = name_key(username)
    password_hash = generate_password_hash(password)
    try:
        db.session.execute(db.text("BEGIN IMMEDIATE"))
        if (Account.query.filter_by(player_key=key).first()
                or Record.query.filter_by(guest_key=key).first()):
            db.session.rollback()
            return form("Имя уже занято. Выберите другое.")
        account = Account(username=username, player_key=key, role="player",
                          password_hash=password_hash)
        db.session.add(account)
        return sign_in(account)
    except IntegrityError:
        db.session.rollback()
        return form("Имя уже занято. Выберите другое.")


@players.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return form()
    key = name_key(request.form.get("username", ""))
    account = Account.query.filter_by(player_key=key, role="player").first()
    if not account or not check_password_hash(account.password_hash, request.form.get("password", "")):
        return form("Проверьте имя и пароль.")
    return sign_in(account)


@players.post("/logout")
def logout():
    db.session.execute(db.text("BEGIN IMMEDIATE"))
    account = current_player()
    if account:
        account.session_hash = None
        account.expires_at = None
    db.session.commit()
    session.pop("player_token", None)
    session.pop("player_csrf", None)
    return redirect(url_for("web.home"))
