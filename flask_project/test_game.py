from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch

from flask_migrate import upgrade
from PIL import Image
from sqlalchemy.exc import OperationalError
from werkzeug.datastructures import FileStorage

from whereiam import create_app
from whereiam.modes import MODES, GeoPoint
from whereiam.catalog import LocationCatalog, publish
from whereiam.models import GameSession, Location, RoundResult
from whereiam.storage import db


def upload(number):
    data = BytesIO()
    Image.new("RGB", (4, 4), (number, 0, 0)).save(data, "PNG")
    data.seek(0)
    return FileStorage(stream=data, filename="test.png")


def game_action(client, action, mode, follow_redirects=False):
    if action == "start":
        client.get("/play/")
    with client.session_transaction() as browser:
        fields = dict(csrf=browser["csrf"], game=browser.get(mode, ""))
    return client.post(f"/play/{action}/{mode}/", data=fields, follow_redirects=follow_redirects)


class SessionCase(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = create_app(Path(tmp.name))
        self.app.testing = True
        self.client = self.app.test_client()
        with self.app.app_context():
            upgrade()
            self.addCleanup(db.engine.dispose)
            for mode in MODES:
                for i in range(6):
                    self.add(mode, i)

    def add(self, mode, i):
        fields = dict(mode=mode, latitude="56.00" + str(i), longitude="92.78")
        self.assertEqual(publish(None, fields, upload(i)), {})

    def start(self, mode="sfu"):
        response = game_action(self.client, "start", mode, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as browser:
            self.token = browser["csrf"]
            self.key = browser[mode]
        self.mode = mode
        return response

    def send(self, number, client=None, **fields):
        return (client or self.client).post(
            f"/play/{self.mode}/", headers={"X-CSRFToken": self.token},
            data=dict(game=self.key, round=number, **fields),
        )

    def guess(self, number=1, **options):
        return self.send(number, confirm_guess=1, lat=options.pop("lat", 56),
                         lon=92.78, **options)

    def current(self):
        return db.session.get(GameSession, self.key)


class GameTests(SessionCase):
    def test_double_start(self):
        self.client.get("/play/")
        with self.client.session_transaction() as browser:
            fields = dict(game="", csrf=browser["csrf"])
        cookie_name = self.app.config["SESSION_COOKIE_NAME"]
        cookie = self.client.get_cookie(cookie_name).value
        barrier = Barrier(2)

        def start_once(_):
            client = self.app.test_client()
            client.set_cookie(cookie_name, cookie)
            barrier.wait(timeout=10)
            response = client.post("/play/start/sfu/", data=fields)
            self.assertEqual(response.status_code, 302)
            with client.session_transaction() as browser:
                return browser["sfu"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(start_once, [1, 2])
        self.assertEqual(first, second)
        with self.app.app_context():
            self.assertEqual(GameSession.query.one().id, first)

    def test_resume_and_retry_next(self):
        self.start()
        self.guess()
        self.assertEqual(self.send(1, finish_round=1).status_code, 400)
        first = self.send(1, next_round=1).json
        self.assertEqual(first["current_round"], 2)
        self.assertEqual(self.send(1, next_round=1).json, first)
        self.assertIn("Продолжить · 2/5", self.client.get("/play/").text)
        self.assertIn("Раунд 2 из 5", self.client.get("/play/sfu/").text)
        with self.app.app_context():
            self.assertEqual(len(self.current().rounds), 2)
            self.assertEqual(RoundResult.query.count(), 1)

    def test_recover_after_database_busy(self):
        self.start()
        previous = self.key
        with self.assertLogs("whereiam", level="ERROR"), patch.object(
            db.session, "commit", side_effect=OperationalError("busy", {}, None)
        ):
            response = game_action(self.client, "start", "sfu")
        self.assertEqual(response.status_code, 503)
        self.assertIn("временно недоступна", response.text)
        self.assertEqual(self.guess().status_code, 200)
        with self.app.app_context():
            self.assertEqual(GameSession.query.one().id, previous)

    def test_navigation_errors(self):
        for path, code in (("/unknown/", 404), ("/play/reset/sfu/", 405)):
            response = self.client.get(path)
            self.assertEqual(response.status_code, code)
            self.assertIn("На главную", response.text)
        self.assertIn("POST", response.headers["Allow"])

    def test_actions_require_current_form(self):
        self.start()
        old_id = self.key
        self.start()
        for action in ("reset", "start"):
            url = f"/play/{action}/sfu/"
            self.assertEqual(self.client.get(url).status_code, 405)
            self.assertEqual(self.client.post(url, data=dict(game=self.key)).status_code, 403)
            stale = self.client.post(url, data=dict(game=old_id, csrf=self.token))
            self.assertEqual(stale.status_code, 409)
        with self.app.app_context():
            self.assertEqual(GameSession.query.count(), 2)
            self.assertEqual(self.current().state, "ACTIVE")
        self.assertEqual(self.guess().status_code, 200)

    def test_local_response_policy(self):
        page = self.client.get("/play/")
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        self.assertEqual(page.headers["X-Content-Type-Options"], "nosniff")
        policy = page.headers["Content-Security-Policy"]
        nonce = policy.split("'nonce-")[1].split("'")[0]
        self.assertIn(f'nonce="{nonce}"', page.text)
        self.assertNotIn(nonce, self.client.get("/play/").text)
        self.assertEqual(self.client.get("/", base_url="http://example.invalid").status_code, 400)

    def test_scales(self):
        self.assertAlmostEqual(GeoPoint(0, 0).distance_to(GeoPoint(0, 1)), 111194.927, places=3)
        for code, perfect, cutoff in [("sfu", 10, 2000), ("kras", 50, 25000)]:
            config = MODES[code]
            scores = [config.score(m) for m in range(30001)]
            self.assertEqual(scores[perfect], 5000)
            self.assertLess(scores[perfect + 1], 5000)
            self.assertEqual(scores[cutoff], 0)
            self.assertEqual(scores, sorted(scores, reverse=True))
            self.assertEqual([(p.latitude, p.longitude) for p in config.area.boundary], self.app.config["AREAS"][code])

    def test_selection_and_failed_restart(self):
        for mode in MODES:
            with self.app.app_context():
                rows = Location.query.filter_by(mode=mode).order_by(Location.id).all()
                rows[0].active = False
                rows[1].photo = rows[2].photo
                rows[3].latitude = 20
                db.session.commit()
            with patch.dict(MODES, {mode: replace(MODES[mode], rounds=3)}):
                self.assertIn("Раунд 1 из 3", self.start(mode).text)
                with self.app.app_context():
                    turns = self.current().rounds
                    self.assertEqual(len(turns), 1)
                    self.assertTrue(all(t.location.mode == mode and t.location.active for t in turns))
                    path = self.app.config["MEDIA_ROOT"] / turns[-1].photo.path
                    original = path.read_bytes()
                    path.write_bytes(b"corrupt")
                response = game_action(self.client, "start", mode)
                self.assertEqual(response.status_code, 409)
                self.assertIn("2 из 3", response.text)
                path.write_bytes(original)
                with self.app.app_context():
                    self.assertEqual(self.current().state, "ACTIVE")
                    self.assertEqual(GameSession.query.filter_by(mode=mode).count(), 1)

    def test_isolated_reset_and_restart(self):
        self.start("sfu")
        old = self.key
        self.assertEqual(self.send(1, next_round=1).status_code, 400)
        self.assertEqual(self.guess().status_code, 200)
        self.start("kras")
        city = self.key
        game_action(self.client, "reset", "sfu")
        with self.app.app_context():
            stopped = db.session.get(GameSession, old)
            self.assertEqual(stopped.state, "CANCELLED")
            self.assertEqual(stopped.total_score, stopped.rounds[0].result.score)
            self.assertEqual(self.current().state, "ACTIVE")
        with self.client.session_transaction() as browser:
            self.assertNotIn("sfu", browser)
            self.assertEqual(browser["kras"], city)
        self.start("kras")
        with self.app.app_context():
            self.assertEqual(db.session.get(GameSession, city).state, "CANCELLED")
            self.assertEqual((self.current().total_score, self.current().current), (0, 1))

    def test_full_games_and_late_retry(self):
        for mode in MODES:
            self.start(mode)
            issued = set()
            for number in range(1, 6):
                with self.app.app_context():
                    active = self.current()
                    self.assertEqual(active.state, "ACTIVE")
                    turn = active.rounds[number - 1]
                    self.assertNotIn(turn.location_id, issued)
                    issued.add(turn.location_id)
                    latitude = turn.target_lat
                reply = self.guess(number, lat=latitude).get_json()
                self.assertEqual(reply["total_score"], 5000 * number)
                self.assertEqual(reply["is_last_round"], number == 5)
                if number == 1:
                    first = reply
                self.assertEqual(self.guess(number, lat=0).get_json(), reply)
                self.assertEqual(self.send(number, next_round=1).status_code,
                                 200 if number < 5 else 400)
            self.assertEqual(self.send(5, finish_round=1).status_code, 200)
            self.assertEqual(self.guess(1, lat=0).get_json(), first)
            with self.app.app_context():
                self.assertEqual(self.current().state, "COMPLETED")
                self.assertEqual(self.current().total_score, 25000)
            game_action(self.client, "reset", mode)
            with self.app.app_context():
                self.assertEqual(self.current().state, "COMPLETED")

    def test_concurrent_confirm(self):
        for mode in MODES:
            self.start(mode)
            key = self.app.config["SESSION_COOKIE_NAME"]
            cookie = self.client.get_cookie(key).value
            barrier = Barrier(2)

            def confirm(lat):
                client = self.app.test_client()
                client.set_cookie(key, cookie)
                barrier.wait(timeout=10)
                response = self.guess(client=client, lat=lat)
                self.assertEqual(response.status_code, 200)
                return response.get_json()

            with ThreadPoolExecutor(max_workers=2) as pool:
                a, b = pool.map(confirm, [56, 55])
            self.assertEqual(a, b)
            with self.app.app_context():
                active = self.current()
                self.assertEqual(active.total_score, a["score"])
                self.assertEqual(RoundResult.query.filter_by(round_id=active.rounds[0].id).count(), 1)

    def test_retry_after_database_error(self):
        self.start()
        self.assertEqual(self.guess(lat="nan").status_code, 400)

        def fail_after_flush():
            db.session.flush()
            raise OperationalError("test", {}, None)

        with self.assertLogs("whereiam", level="ERROR"), patch.object(
            db.session, "commit", side_effect=fail_after_flush
        ):
            self.assertEqual(self.guess().status_code, 503)
        with self.app.app_context():
            self.assertEqual(RoundResult.query.count(), 0)
            self.assertEqual(self.current().total_score, 0)
            self.assertEqual(self.current().state, "ACTIVE")
        self.assertEqual(self.guess().status_code, 200)
        with self.app.app_context():
            self.assertEqual(RoundResult.query.count(), 1)
            self.assertEqual(self.current().total_score, RoundResult.query.one().score)

    def test_catalog_changes_during_game(self):
        for mode in MODES:
            self.start(mode)
            with self.app.app_context():
                active = self.current()
                first, = active.rounds
                second, third = [item for item in LocationCatalog.available(mode)
                                 if item.id != first.location_id][:2]
                original = (first.target_lat, first.photo_id)
                removed = second.id
                changed = third.id
                fields = dict(mode=mode, latitude="56.008", longitude="92.78")
                self.assertEqual(publish(first.location, fields, upload(101)), {})
                self.assertEqual(publish(third, fields, upload(102)), {})
                first.location.active = second.active = False
                db.session.commit()
            self.assertIn(f'/photo/{original[1]}', self.client.get(f"/play/{mode}/").text)
            self.assertEqual(self.guess(lat=original[0]).get_json()["score"], 5000)
            self.assertEqual(self.send(1, next_round=1).status_code, 200)
            for n in range(2, 5):
                self.assertEqual(self.guess(n).status_code, 200)
                self.assertEqual(self.send(n, next_round=1).status_code, 200)
            with self.app.app_context():
                turns = self.current().rounds
                self.assertEqual(len({t.location_id for t in turns}), 5)
                self.assertNotIn(removed, {t.location_id for t in turns})
                self.assertEqual((turns[0].target_lat, turns[0].photo_id), original)
                edited, = [turn for turn in turns if turn.location_id == changed]
                self.assertEqual(edited.target_lat, 56.008)
                self.assertEqual(edited.photo_id, edited.location.photo_id)

    def test_shortage_keeps_confirmed_score(self):
        for mode in MODES:
            self.start(mode)
            with self.app.app_context():
                first = self.current().rounds[0]
                latitude = first.target_lat
                for item in LocationCatalog.available(mode):
                    if item.id != first.location_id:
                        item.active = False
                db.session.commit()
            reply = self.guess(lat=latitude).get_json()
            self.assertEqual(reply["score"], 5000)
            stopped = self.send(1, next_round=1)
            self.assertEqual(stopped.status_code, 409)
            self.assertTrue(stopped.get_json()["stopped"])
            self.assertIn("Сохранено очков: 5000", self.client.get(f"/play/{mode}/").text)
            self.assertEqual(self.guess().get_json(), reply)
            with self.app.app_context():
                session = self.current()
                self.assertEqual((session.state, session.current, session.total_score),
                                 ("CANCELLED", 1, 5000))
                self.assertEqual(session.rounds[0].result.score, 5000)
                self.assertIsNone(session.record)

    def test_missing_current_file(self):
        self.start()
        self.assertEqual(self.guess().status_code, 200)
        self.assertEqual(self.send(1, next_round=1).status_code, 200)
        with self.app.app_context():
            turn = self.current().rounds[1]
            score = self.current().total_score
            (self.app.config["MEDIA_ROOT"] / turn.photo.path).unlink()
        response = self.client.get("/play/sfu/")
        self.assertEqual(response.status_code, 409)
        self.assertIn(f"Сохранено очков: {score}", response.text)
        self.assertEqual(self.guess(2).status_code, 409)
        with self.app.app_context():
            self.assertEqual(self.current().state, "CANCELLED")
            self.assertEqual(self.current().total_score, score)
            self.assertEqual(RoundResult.query.count(), 1)
