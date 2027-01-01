import sqlite3
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from flask_migrate import upgrade
from PIL import Image
from sqlalchemy.exc import IntegrityError

from test_game import game_action
from whereiam import SEED, create_app
from whereiam.catalog import publish
from whereiam.maintenance import update_database
from whereiam.seed import import_data, read_seed, seed_if_empty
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
        self.media = SEED / "media"
        self.fixture = SEED / "locations.sqlite3"

    def test_empty_database_with_header(self):
        directory = self.root / "empty"
        app = create_app(directory)
        conn = sqlite3.connect(directory / "whereiam.sqlite3")
        try:
            conn.execute("VACUUM")
        finally:
            conn.close()
        with app.app_context():
            self.addCleanup(db.engine.dispose)
            update_database()
            self.assertEqual(Location.query.count(), 0)

    def test_clean_install_and_retry(self):
        self.assertEqual(seed_if_empty()["location"], 51)
        self.assertIsNone(seed_if_empty())
        self.assertEqual(import_data(read_seed(self.fixture), self.media)["location"], 0)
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
        rows = list(read_seed(self.fixture))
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

    def test_rollback_on_missing_photo(self):
        rows = list(read_seed(self.fixture))
        rows[1]["photo"] = "missing.jpg"
        with self.assertRaises(FileNotFoundError):
            import_data(rows, self.media)
        self.assertEqual(Location.query.count(), 0)
        self.assertEqual(PhotoAsset.query.count(), 0)
        self.assertFalse(any((self.root / "data/media/photos").iterdir()))

    def test_round_and_record_constraints(self):
        import_data(read_seed(self.fixture), self.media)
        for page in ["/", "/authors/", "/play/", "/play/how-to-play/", "/play/records/"]:
            self.assertEqual(self.client.get(page).status_code, 200)
        for mode in ("sfu", "kras"):
            response = game_action(self.client, "start", mode, follow_redirects=True)
            self.assertEqual(response.status_code, 200)
            with self.client.session_transaction() as browser:
                game_id = browser[mode]
                token = browser["csrf"]
            for number in range(1, 6):
                game = db.session.get(GameSession, game_id)
                self.assertEqual(len(game.rounds), number)
                lat, lon = game.rounds[-1].target_lat, game.rounds[-1].target_lon
                db.session.remove()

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
            self.assertTrue(submit(finish_round=1)["success"])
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
