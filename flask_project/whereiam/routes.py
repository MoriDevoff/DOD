from secrets import compare_digest, token_hex

from flask import (
    Blueprint, abort, current_app, redirect, render_template, request,
    send_from_directory, session, url_for,
)
from sqlalchemy.exc import SQLAlchemyError

from . import game, leaderboard
from .models import GameSession, PhotoAsset
from .storage import db

web = Blueprint("web", __name__)


@web.get("/")
def home():
    return render_template("home.html")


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
    return render_template("records.html", sfu_records=leaderboard.standings("sfu"),
                           kras_records=leaderboard.standings("kras"))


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
    previous = current_game(mode)
    if previous and previous.state == "ACTIVE":
        previous.state = "CANCELLED"
        db.session.commit()
    session.pop(mode, None)
    return redirect(url_for("web.home"))


@web.get("/play/start/<mode>/")
def start_game(mode):
    previous = current_game(mode)
    try:
        active = game.start(mode)
    except ValueError as error:
        return render_template("play.html", error=str(error)), 409
    if previous and previous.state == "ACTIVE":
        previous.state = "CANCELLED"
    db.session.commit()
    session[mode] = active.id
    return redirect(url_for("web.round_page", mode=mode))


def result_data(turn):
    result = turn.result
    return dict(score=result.score, distance=round(result.distance_km, 2),
                user_lat=result.guess_lat, user_lon=result.guess_lon,
                correct_lat=turn.target_lat, correct_lon=turn.target_lon,
                total_score=turn.game.total_score,
                is_last_round=turn.game.state == "COMPLETED")


@web.get("/play/<mode>/")
def round_page(mode):
    active = current_game(mode)
    if not active or active.state == "CANCELLED":
        return redirect(url_for("web.play"))
    turn = active.rounds[active.current - 1]
    return render_template(
        "round.html", mode=mode, config_mode=game.MODES[mode],
        csrf_token=session.setdefault("csrf", token_hex(24)), game_token=active.id,
        current_round=active.current, total_rounds=len(active.rounds),
        total=active.total_score, saved=result_data(turn) if turn.result else None,
        photo_url=url_for("web.photo", asset_id=turn.photo_id),
    )


@web.post("/play/<mode>/")
def submit(mode):
    token = session.get("csrf")
    if not token or not compare_digest(request.headers.get("X-CSRFToken", ""), token):
        abort(403)
    try:
        db.session.execute(db.text("BEGIN IMMEDIATE"))
        active = current_game(mode)
        if not active or active.state == "CANCELLED" or request.form.get("game") != active.id:
            raise ValueError("Сессия устарела. Обновите страницу.")
        if request.form.get("round", type=int) != active.current:
            raise ValueError("Раунд изменился. Обновите страницу.")
        turn = active.rounds[active.current - 1]
        if "confirm_guess" in request.form:
            game.confirm(active, float(request.form["lat"]), float(request.form["lon"]))
            reply = result_data(turn)
        elif "next_round" in request.form:
            if turn.result is None or active.state != "ACTIVE":
                raise ValueError("Переход к следующему раунду недоступен")
            active.current += 1
            reply = {}
        elif "submit_name" in request.form:
            record = leaderboard.save(active, request.form.get("name", ""))
            db.session.flush()
            reply = dict(position=leaderboard.standings(mode).index(record) + 1)
        else:
            abort(400)
        reply["total_score"] = active.total_score
        db.session.commit()
        return dict(success=True, **reply)
    except ValueError as error:
        db.session.rollback()
        return dict(success=False, error=str(error)), 400
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Ошибка сохранения")
        return dict(success=False, error="Не удалось сохранить данные. Повторите попытку."), 503
