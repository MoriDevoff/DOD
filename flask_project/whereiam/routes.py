from secrets import compare_digest, token_hex

from flask import (
    Blueprint, abort, current_app, redirect, render_template, request,
    send_from_directory, session, url_for,
)
from sqlalchemy.exc import SQLAlchemyError

from . import game
from .leaderboard import Leaderboard
from .models import GameSession, PhotoAsset
from .players import current_player
from .storage import db

web = Blueprint("web", __name__)


@web.get("/")
def home():
    return render_template("home.html", player=current_player(),
                           csrf=session.setdefault("player_csrf", token_hex(24)))


@web.get("/authors/")
def authors():
    return render_template("authors.html")


@web.get("/play/")
def play():
    return render_template("play.html")


@web.get("/play/how-to-play/")
def how_to_play():
    return render_template("how_to_play.html")


@web.get("/play/records/")
def records():
    return render_template("records.html", player=current_player(),
                           sfu_records=Leaderboard.list("sfu"),
                           kras_records=Leaderboard.list("kras"))


@web.get("/photo/<int:asset_id>")
def photo(asset_id):
    asset = db.get_or_404(PhotoAsset, asset_id)
    return send_from_directory(current_app.config["MEDIA_ROOT"], asset.path)


def current_game(mode):
    if mode not in game.MODES:
        abort(404)
    identifier = session.get(mode)
    return db.session.get(GameSession, identifier) if identifier else None


@web.get("/play/reset/<mode>/")
def reset_game(mode):
    db.session.execute(db.text("BEGIN IMMEDIATE"))
    game.cancel(current_game(mode))
    db.session.commit()
    session.pop(mode, None)
    return redirect(url_for("web.home"))


@web.get("/play/start/<mode>/")
def start_game(mode):
    db.session.execute(db.text("BEGIN IMMEDIATE"))
    previous = current_game(mode)
    try:
        active = game.start(mode)
    except ValueError as error:
        db.session.rollback()
        return render_template("play.html", error=str(error)), 409
    game.cancel(previous)
    db.session.commit()
    session[mode] = active.id
    return redirect(url_for("web.round_page", mode=mode))


def result_data(turn):
    result = turn.result
    # Delayed retries must receive the original total, even on a later round.
    total = sum(t.result.score for t in turn.game.rounds[:turn.number])
    return dict(score=result.score, distance=round(result.distance_km, 2),
                user_lat=result.guess_lat, user_lon=result.guess_lon,
                correct_lat=turn.target_lat, correct_lon=turn.target_lon,
                total_score=total, is_last_round=turn.number == len(turn.game.rounds))


def stop_message(active):
    return (f"Игра «{game.MODES[active.mode].title}» остановлена. Недостаточно доступных "
            f"заданий. Сохранено очков: {active.total_score}. Выберите режим для новой игры.")


@web.get("/play/<mode>/")
def round_page(mode):
    active = current_game(mode)
    if not active:
        return redirect(url_for("web.play"))
    turn = active.rounds[active.current - 1]
    if active.state == "ACTIVE" and not turn.result and not game.readable(turn.photo):
        # A file disappeared. Recheck after locking so a concurrent answer wins.
        db.session.rollback()
        db.session.execute(db.text("BEGIN IMMEDIATE"))
        active = current_game(mode)
        turn = active.rounds[active.current - 1]
        if not turn.result and not game.readable(turn.photo):
            game.cancel(active)
        db.session.commit()
    if active.state == "CANCELLED":
        return render_template("play.html", error=stop_message(active)), 409
    return render_template(
        "round.html", mode=mode, config_mode=game.MODES[mode], player=current_player(),
        csrf_token=session.setdefault("csrf", token_hex(24)), game_token=active.id,
        current_round=active.current, total_rounds=len(active.rounds),
        total=active.total_score, saved=result_data(turn) if turn.result else None,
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
    if number != active.current:
        raise ValueError("Раунд изменился. Обновите страницу.")
    if "confirm_guess" in request.form:
        if not game.readable(turn.photo):
            game.cancel(active)
            return {}
        lat = request.form.get("lat", type=float)
        lon = request.form.get("lon", type=float)
        if lat is None or lon is None:
            raise ValueError("Укажите координаты точки.")
        game.confirm(active, lat, lon)
        return result_data(turn)
    if "next_round" in request.form:
        game.advance(active)
        return {}
    if "submit_name" in request.form:
        record = Leaderboard.save(active, request.form.get("name", ""), current_player())
        return dict(position=Leaderboard.rank(record))
    abort(400)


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
        reply = submit_round(active)
        if active.state == "CANCELLED" and not reply:
            message = stop_message(active)
            total = active.total_score
            db.session.commit()
            return dict(success=False, stopped=True, error=message, total_score=total), 409
        reply.setdefault("total_score", active.total_score)
        db.session.commit()
        return dict(success=True, **reply)
    except ValueError as error:
        db.session.rollback()
        return dict(success=False, error=str(error)), 400
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Ошибка сохранения")
        return dict(success=False, error="Не удалось сохранить данные. Повторите попытку."), 503
