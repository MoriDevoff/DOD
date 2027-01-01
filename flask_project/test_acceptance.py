"""Local P1/P2 check. No traffic goes to the user's game or to external sites."""
from collections import defaultdict
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest import TestCase

from PIL import Image

from test_game import game_action
from whereiam import ROOT, create_app
from whereiam.admin import location_version
from whereiam.maintenance import update_database
from whereiam.models import Location, Record
from whereiam.seed import seed_if_empty
from whereiam.storage import db


def limit_png(limit):
    # A valid PNG with a private ancillary chunk, including a correct CRC.
    import struct
    import zlib

    buf = BytesIO()
    Image.new("RGB", (200, 200), "#234567").save(buf, "PNG")
    data = buf.getvalue()
    padding = bytes(limit - len(data) - 12)
    chunk = b"paDd" + padding
    return (data[:-12] + struct.pack(">I", len(padding)) + chunk
            + struct.pack(">I", zlib.crc32(chunk)) + data[-12:])


class LocalAcceptance(TestCase):
    def test_one_local_player(self):
        started = perf_counter()
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = create_app(Path(tmp.name) / "data")
        app.testing = True
        with app.app_context():
            self.addCleanup(db.engine.dispose)
            update_database()
            self.assertEqual(seed_if_empty()["location"], 51)
        cli = app.test_cli_runner()
        result = cli.invoke(args=["create-admin", "--username", "fixture"],
                            input="test-only\ntest-only\n")
        self.assertEqual(result.exit_code, 0, result.output)
        client = app.test_client()
        limits = dict(page=2, start=2, confirm=1, advance=3, record=2, upload=15, publish=3)
        timings = defaultdict(list)

        def measure(key, action):
            start = perf_counter()
            response = action()
            timings[key].append(perf_counter() - start)
            response.request.input_stream.close()
            self.assertLess(response.status_code, 400)
            return response

        for path in ("/", "/authors/", "/play/", "/play/how-to-play/", "/play/records/"):
            measure("page", lambda: client.get(path))
        for mode in ("sfu", "kras"):
            url = f"/play/{mode}/"
            measure("start", lambda: game_action(client, "start", mode, follow_redirects=True))
            with client.session_transaction() as browser:
                game = browser[mode]
                token = browser["csrf"]

            def send(**fields):
                return client.post(url, data=dict(game=game, round=n, **fields),
                                   headers={"X-CSRFToken": token})

            for n in range(1, 6):
                measure("confirm", lambda: send(confirm_guess=1, lat=56, lon=92.78))
                self.assertEqual(send(confirm_guess=1, lat=0, lon=0).headers["X-Round-Replay"], "1")
                if n < 5:
                    def advance():
                        self.assertTrue(send(next_round=1).json["success"])
                        return client.get(url)
                    measure("advance", advance)
            self.assertEqual(send(submit_name=1, name="Early").status_code, 400)
            self.assertTrue(send(finish_round=1).json["success"])
            score = measure("record", lambda: send(submit_name=1, anonymous=1)).json
            self.assertEqual(score["position"], 1)
            self.assertTrue(score["name"].startswith("Гость-"))
            self.assertEqual(send(submit_name=1, name="Again").json["name"], score["name"])

        client.get("/admin/login")
        with client.session_transaction() as browser:
            csrf = browser["admin_csrf"]
        client.post("/admin/login", data=dict(username="fixture", password="test-only", csrf=csrf))
        with client.session_transaction() as browser:
            csrf = browser["admin_csrf"]

        limit = app.config["PHOTO_LIMIT"]
        image = limit_png(limit)
        self.assertEqual(len(image), limit)
        fields = dict(mode="sfu", latitude="55.993", longitude="92.762", csrf=csrf,
                      label="Проверка границы")
        oversized = client.post("/admin/new", data=dict(
            **fields, photo=(BytesIO(image + b"x"), "big.png")))
        oversized.request.input_stream.close()
        self.assertEqual(oversized.status_code, 400)
        posted = measure("upload", lambda: client.post("/admin/new", data=dict(
            **fields, photo=(BytesIO(image), "max.png"))))
        self.assertEqual(posted.status_code, 302)
        page = client.get("/admin/", query_string=dict(q="ГРАНИЦЫ", mode="sfu", sort="oldest"))
        self.assertIn(fields["label"], page.text)
        with app.app_context():
            item = Location.query.filter_by(label=fields["label"]).one()
            self.assertEqual(item.photo.size_bytes, limit)
            edit = f"/admin/{item.id}/edit"
            fields["version"] = location_version(item)
        measure("publish", lambda: client.post(edit, data=fields))
        print("Single user, elapsed", round(perf_counter() - started, 3))
        for name, threshold in limits.items():
            maximum = max(timings[name])
            print(name, len(timings[name]), round(maximum, 4))
            self.assertLessEqual(maximum, threshold, name)

        saved = cli.invoke(args=["backup"])
        self.assertEqual(saved.exit_code, 0, saved.output)
        snapshot, = (Path(tmp.name) / "backups").iterdir()
        self.assertEqual((snapshot / "modes.py").read_bytes(),
                         (ROOT / "whereiam/modes.py").read_bytes())
        restored = create_app(snapshot)
        self.assertEqual(restored.secret_key, app.secret_key)
        with restored.app_context():
            self.addCleanup(db.engine.dispose)
            update_database()
            self.assertEqual(Record.query.count(), 2)
            self.assertEqual(Location.query.count(), 52)
            for item in Location.query.all():
                path = Path("media") / item.photo.path
                self.assertEqual((snapshot / path).read_bytes(),
                                 (Path(app.instance_path) / path).read_bytes())
            self.assertEqual(db.session.execute(db.text("PRAGMA foreign_key_check")).all(), [])
