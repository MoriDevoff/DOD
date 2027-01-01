import sqlite3
from contextlib import closing
from secrets import compare_digest, token_hex

from flask import (
    Blueprint, Response, abort, current_app, redirect, render_template, request,
    send_from_directory, session, url_for,
)
from sqlalchemy.exc import SQLAlchemyError

from . import ROOT
from .modes import MODES, GeoPoint
from .photos import readable
from .leaderboard import Leaderboard
from .models import GameSession, PhotoAsset
from .players import current_player
from .storage import db

web = Blueprint("web", __name__)


@web.get("/")
def home():
    return render_template("home.html", player=current_player(),
                           csrf=session.setdefault("player_csrf", token_hex(24)))


@web.get("/favicon.ico")
def favicon():
    return send_from_directory(current_app.static_folder, "mainpage/institute-logo.png")


@web.get("/authors/")
def authors():
    return render_template("authors.html")


@web.get("/play/")
def play():
    return mode_page()


def mode_page(error=None):
    resumable = {}
    for mode in MODES:
        active = current_game(mode)
        if active and active.state != "CANCELLED" and not active.record:
            resumable[mode] = active
        # The same signed browser session may send a start form twice.
        session.setdefault(f"start_{mode}", token_hex(16))
    return render_template("play.html", error=error, resumable=resumable,
                           csrf=session.setdefault("csrf", token_hex(24)))


def check_game_form(mode):
    if mode not in MODES:
        abort(404)
    expected = session.get("csrf")
    if not expected or not compare_digest(request.form.get("csrf", "").encode(), expected.encode()):
        abort(403)
    if request.form.get("game") != session.get(mode, ""):
        abort(409, "Игра изменилась. Обновите страницу.")


@web.get("/play/how-to-play/")
def how_to_play():
    return render_template("how_to_play.html")


@web.get("/play/records/")
def records():
    return render_template("records.html", player=current_player(),
                           sfu_records=Leaderboard.list("sfu"),
                           kras_records=Leaderboard.list("kras"))


@web.get("/map/<int:level>/<int:x>/<int:y>")
def map_block(level, x, y):
    if level not in (10, 13) or max(x, y) >= 1 << level:
        abort(404)
    path = ROOT / "maps" / "krasnoyarsk.sqlite3"
    try:
        uri = path.as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            row = conn.execute("SELECT data FROM tile WHERE z=? AND x=? AND y=?",
                               (level, x, y)).fetchone()
    except sqlite3.Error:
        abort(503)
    if not row:
        abort(404)
    return Response(row[0], mimetype="application/octet-stream", headers={
        "Content-Encoding": "gzip", "Cache-Control": "private, max-age=3600",
    })


@web.get("/photo/<int:asset_id>")
def photo(asset_id):
    asset = db.get_or_404(PhotoAsset, asset_id)
    return send_from_directory(current_app.config["MEDIA_ROOT"], asset.path)


def current_game(mode):
    if mode not in MODES:
        abort(404)
    identifier = session.get(mode)
    return db.session.get(GameSession, identifier) if identifier else None


@web.post("/play/reset/<mode>/")
def reset_game(mode):
    check_game_form(mode)
    db.session.execute(db.text("BEGIN IMMEDIATE"))
    previous = current_game(mode)
    if previous:
        previous.cancel()
    db.session.commit()
    session.pop(mode, None)
    return redirect(url_for("web.home"))


@web.post("/play/start/<mode>/")
def start_game(mode):
    check_game_form(mode)
    key = f"start_{mode}"
    identifier = session.get(key)
    if not identifier:
        abort(409)
    db.session.execute(db.text("BEGIN IMMEDIATE"))
    if db.session.get(GameSession, identifier) is None:
        previous = current_game(mode)
        try:
            active = GameSession.start(MODES[mode])
        except ValueError as error:
            db.session.rollback()
            return mode_page(str(error)), 409
        active.id = identifier
        if previous:
            previous.cancel()
    db.session.commit()
    session[mode] = session.pop(key)
    return redirect(url_for("web.round_page", mode=mode))


def result_data(turn):
    result = turn.result
    # Delayed retries must receive the original total, even on a later round.
    total = sum(t.result.score for t in turn.game.rounds[:turn.number])
    return dict(score=result.score, distance=round(result.distance_km, 2),
                user_lat=result.guess_lat, user_lon=result.guess_lon,
                correct_lat=turn.target_lat, correct_lon=turn.target_lon,
                total_score=total, is_last_round=turn.number == turn.game.round_limit)


def stop_message(active):
    return (f"Игра «{MODES[active.mode].title}» остановлена. Недостаточно доступных "
            f"заданий. Сохранено очков: {active.total_score}. Выберите режим для новой игры.")


@web.get("/play/<mode>/")
def round_page(mode):
    active = current_game(mode)
    if not active:
        return redirect(url_for("web.play"))
    turn = active.rounds[active.current - 1]
    if active.state == "ACTIVE" and not turn.result and not readable(turn.photo):
        # A file disappeared. Recheck after locking so a concurrent answer wins.
        db.session.rollback()
        db.session.execute(db.text("BEGIN IMMEDIATE"))
        active = current_game(mode)
        turn = active.rounds[active.current - 1]
        if not turn.result and not readable(turn.photo):
            active.cancel()
        db.session.commit()
    if active.state == "CANCELLED":
        return mode_page(stop_message(active)), 409
    return render_template(
        "round.html", mode=mode, config_mode=MODES[mode], player=current_player(),
        csrf_token=session.setdefault("csrf", token_hex(24)), game_token=active.id,
        current_round=active.current, total_rounds=active.round_limit,
        total=active.total_score, saved=result_data(turn) if turn.result else None,
        receipt=receipt_data(active.record, True) if active.record else None,
        photo_url=url_for("web.photo", asset_id=turn.photo_id),
    )


def submit_round(active):
    number = request.form.get("round", type=int)
    if not number or not 1 <= number <= active.current:
        raise ValueError("Раунд изменился. Обновите страницу.")
    turn = active.rounds[number - 1]
    if "confirm_guess" in request.form and turn.result:
        return result_data(turn)
    if active.state == "CANCELLED":
        return {}
    if "next_round" in request.form and number < active.current and turn.confirmed:
        # The transition committed but the browser may not have received the reply.
        return {"current_round": active.current}
    if number != active.current:
        raise ValueError("Раунд изменился. Обновите страницу.")
    if "confirm_guess" in request.form:
        if not readable(turn.photo):
            active.cancel()
            return {}
        lat = request.form.get("lat", type=float)
        lon = request.form.get("lon", type=float)
        if lat is None or lon is None:
            raise ValueError("Укажите координаты точки.")
        active.confirm_round(GeoPoint(lat, lon))
        return result_data(turn)
    if "finish_round" in request.form:
        if active.current != active.round_limit:
            raise ValueError("Сначала пройдите все раунды.")
        active.finish_round()
        return {}
    if "next_round" in request.form:
        active.next_round()
        return {} if active.state == "CANCELLED" else {"current_round": active.current}
    if "submit_name" in request.form:
        previous = active.record is not None
        name = request.form.get("name", "")
        if "anonymous" in request.form:
            name = "Гость-" + active.id[:12]
        player = current_player()
        # A second tab may have signed in or out since the result was displayed.
        if request.form.get("expected_player", "") != (str(player.id) if player else ""):
            raise ValueError("Профиль изменился. Обновите страницу и проверьте имя перед записью.")
        record = Leaderboard.save(active, name, player)
        return receipt_data(record, previous)
    abort(400)


def receipt_data(record, previous):
    return dict(position=Leaderboard.rank(record), previous=previous, name=record.name,
                mode=MODES[record.mode].title, score=record.score,
                saved_at=record.saved_at.isoformat() + "Z")


@web.post("/play/<mode>/")
def submit(mode):
    token = session.get("csrf")
    supplied = request.headers.get("X-CSRFToken", "").encode()
    if not token or not compare_digest(supplied, token.encode()):
        abort(403)
    try:
        # Acquire the SQLite writer lock before reading the session/round.
        db.session.execute(db.text("BEGIN IMMEDIATE"))
        active = current_game(mode)
        if not active or request.form.get("game") != active.id:
            raise ValueError("Сессия устарела. Обновите страницу.")
        number = request.form.get("round", type=int)
        repeated = ("confirm_guess" in request.form and number and 1 <= number <= active.current
                    and active.rounds[number - 1].confirmed)
        reply = submit_round(active)
        if active.state == "CANCELLED" and not reply:
            message = stop_message(active)
            total = active.total_score
            db.session.commit()
            return dict(success=False, stopped=True, error=message, total_score=total), 409
        reply.setdefault("total_score", active.total_score)
        if "position" not in reply:
            db.session.commit()
        headers = {"X-Round-Replay": "1"} if repeated else {}
        return dict(success=True, **reply), 200, headers
    except ValueError as error:
        db.session.rollback()
        return dict(success=False, error=str(error)), 400
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Ошибка сохранения")
        return dict(success=False, error="Не удалось сохранить данные. Повторите попытку."), 503
