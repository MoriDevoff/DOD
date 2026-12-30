import sqlite3
import tempfile
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path

from flask_migrate import upgrade
from PIL import Image
from sqlalchemy.exc import IntegrityError

from whereiam import DJANGO, create_app
from whereiam.catalog import publish
from whereiam.legacy import import_data, read_fixture, read_snapshot, seed_if_empty
from whereiam.models import GameSession, Location, PhotoAsset, Record
from whereiam.storage import db


class MigrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.app = create_app(self.root / "data")
        self.app.testing = True
        self.client = self.app.test_client()
        self.enterContext(self.app.app_context())
        self.addCleanup(db.engine.dispose)
        self.addCleanup(db.session.remove)
        upgrade()
        self.media = DJANGO / "media"
        self.fixture = DJANGO / "mainpage/fixtures/initial_locations.json"

    def test_clean_install_and_retry(self):
        self.assertEqual(seed_if_empty(self.root / "absent.sqlite3")["location"], 51)
        self.assertIsNone(seed_if_empty())
        self.assertEqual(import_data(read_fixture(self.fixture), self.media)["location"], 0)
        for mode, count in (("sfu", 30), ("kras", 21)):
            self.assertEqual(Location.query.filter_by(mode=mode).count(), count)
        for location in Location.query.all():
            response = self.client.get(f"/photo/{location.photo_id}")
            with response:
                self.assertEqual(response.status_code, 200)
                with Image.open(BytesIO(response.data)) as image:
                    image.load()
                    self.assertIn(image.format, {"JPEG", "PNG"})

    def test_changed_mode_survives_reimport(self):
        rows = list(read_fixture(self.fixture))
        import_data(rows, self.media)
        item = Location.query.filter_by(mode="sfu").first()
        key = item.id
        self.assertEqual(publish(item, dict(mode="kras", latitude="56.0",
                                            longitude="92.8"), None), {})
        self.assertEqual(import_data(rows, self.media)["location"], 0)
        self.assertEqual(Location.query.count(), 51)
        moved = db.session.get(Location, key)
        self.assertEqual(moved.mode, "kras")
        self.assertEqual(len(moved.versions), 1)

    def test_legacy_records_and_rollback(self):
        source = self.root / "copy.sqlite3"
        with closing(sqlite3.connect(source)) as conn:
            for mode in ("sfu", "kras"):
                conn.execute(f"CREATE TABLE mainpage_{mode}location "
                             "(id INTEGER, photo TEXT, latitude REAL, longitude REAL)")
                conn.execute(f"CREATE TABLE mainpage_{mode}record "
                             "(id INTEGER, name TEXT, score INTEGER)")
                conn.execute(f"INSERT INTO mainpage_{mode}record VALUES (1, 'Player', 123)")
            conn.commit()
        original = source.read_bytes()
        self.assertEqual(import_data(read_snapshot(source), self.media)["record"], 2)
        self.assertEqual(import_data(read_snapshot(source), self.media)["record"], 0)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual({row.mode for row in Record.query.all()}, {"sfu", "kras"})
        for row in Record.query.all():
            self.assertEqual((row.name, row.score, row.legacy_id), ("Player", 123, 1))
            self.assertIsNone(row.saved_at)
            self.assertIsNone(row.session_id)
        db.session.remove()
        rows = list(read_fixture(self.fixture))
        rows[1][2]["photo"] = "missing.jpg"
        with self.assertRaises(FileNotFoundError):
            import_data(rows, self.media)
        self.assertEqual(Location.query.count(), 0)
        self.assertEqual(PhotoAsset.query.count(), 0)
        self.assertFalse(any((self.root / "data/media/photos").iterdir()))

    def test_round_and_record_constraints(self):
        import_data(read_fixture(self.fixture), self.media)
        for page in ["/", "/authors/", "/play/", "/play/how-to-play/", "/play/records/"]:
            self.assertEqual(self.client.get(page).status_code, 200)
        for mode in ("sfu", "kras"):
            response = self.client.get(f"/play/start/{mode}/", follow_redirects=True)
            self.assertEqual(response.status_code, 200)
            with self.client.session_transaction() as browser:
                game_id = browser[mode]
                token = browser["csrf"]
            game = db.session.get(GameSession, game_id)
            guesses = [(turn.target_lat, turn.target_lon) for turn in game.rounds]
            self.assertEqual(len(guesses), 5)
            db.session.remove()
            for number, (lat, lon) in enumerate(guesses, 1):
                def submit(**fields):
                    return self.client.post(
                        f"/play/{mode}/", headers={"X-CSRFToken": token},
                        data={"game": game_id, "round": number, **fields},
                    ).get_json()

                result = submit(confirm_guess=1, lat=lat, lon=lon)
                self.assertEqual(result["total_score"], 5000 * number)
                self.assertEqual(result, submit(confirm_guess=1, lat=0, lon=0))
                self.assertEqual(self.client.get(f"/play/{mode}/").status_code, 200)
                db.session.remove()
                if number < 5:
                    self.assertTrue(submit(next_round=1)["success"])
            self.assertEqual(submit(submit_name=1, name="Player")["position"], 1)
            self.assertEqual(submit(submit_name=1, name="Player")["position"], 1)
            self.assertEqual(Record.query.filter_by(session_id=game_id).count(), 1)
            db.session.remove()

        for table in ("record", "round_result"):
            with self.assertRaises(IntegrityError):
                if table == "round_result":
                    db.session.execute(db.text("INSERT INTO round_result SELECT * FROM round_result LIMIT 1"))
                else:
                    db.session.execute(db.text(
                        "INSERT INTO record (session_id, mode, name, score, saved_at) "
                        "SELECT session_id, mode, 'Other', score, saved_at FROM record LIMIT 1"
                    ))
            db.session.rollback()
