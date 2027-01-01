import re
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from flask_migrate import upgrade
from PIL import Image
from sqlalchemy.exc import OperationalError
from werkzeug.security import check_password_hash, generate_password_hash

from whereiam import create_app
from whereiam.modes import MODES, GeoPoint
from whereiam.admin import now
from whereiam.catalog import LocationCatalog
from whereiam.models import Account, GameSession, Location, PhotoAsset
from whereiam.storage import db


def photo(fmt="JPEG", color="blue"):
    data = BytesIO()
    Image.new("RGB", (10, 10), color).save(data, fmt)
    data.seek(0)
    return data, "sample." + fmt.lower()


class CatalogTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = create_app(self.root)
        self.app.testing = True
        with self.app.app_context():
            upgrade()
            db.session.add(Account(username="admin", role="admin",
                                   password_hash=generate_password_hash("test-only")))
            db.session.commit()
            self.addCleanup(db.engine.dispose)
        self.client = self.app.test_client()

    def login(self):
        self.client.get("/admin/login")
        response = self.post("/admin/login", username="admin", password="test-only")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, "/admin/")

    def post(self, url, **data):
        with self.client.session_transaction() as browser:
            data.setdefault("csrf", browser["admin_csrf"])
        return self.client.post(url, data=data)

    def publish(self, url="/admin/new", **fields):
        data = dict(mode="sfu", latitude="56,005", longitude="92.79")
        data.update(fields)
        return self.post(url, **data)

    def assert_denied(self):
        for url in ["/admin/", "/admin/new", "/admin/1/edit", "/admin/1/remove"]:
            self.assertIn(self.client.get(url).status_code, [302, 403])
            if url != "/admin/":
                self.assertEqual(self.post(url, confirm="yes").status_code, 403)

    def test_upload_limits(self):
        self.login()
        self.app.config["PHOTO_PIXEL_LIMIT"] = 99
        self.assertIn("разрешение", self.publish(photo=photo("PNG")).text)
        self.app.config["PHOTO_PIXEL_LIMIT"] = 100
        self.assertEqual(self.publish(photo=photo("PNG")).status_code, 302)
        self.app.config["MAX_CONTENT_LENGTH"] = 300
        self.assertEqual(self.publish(photo=photo()).status_code, 413)
        with self.app.app_context():
            self.assertEqual(Location.query.count(), 1)

    def test_permissions(self):
        self.client.get("/admin/login")
        self.assert_denied()
        self.login()
        self.assertEqual(self.client.get("/admin/").status_code, 200)
        self.assertEqual(self.post("/admin/new", csrf="wrong").status_code, 403)
        with self.client.session_transaction() as browser:
            old = dict(browser)
        self.post("/admin/logout")
        self.client.get("/admin/login")
        self.assert_denied()
        with self.client.session_transaction() as browser:
            browser.update(old)
        self.assert_denied()
        self.login()
        with self.app.app_context():
            Account.query.one().expires_at = now() - timedelta(minutes=1)
            db.session.commit()
        self.assert_denied()
        self.login()
        with self.app.app_context():
            Account.query.one().role = "player"
            db.session.commit()
        self.assert_denied()
        self.assertEqual(self.post("/admin/login", username="admin", password="test-only").status_code, 403)

    def test_create_admin(self):
        result = self.app.test_cli_runner().invoke(
            args=["create-admin", "--username", "other"], input="sample-user\nsample-user\n"
        )
        self.assertEqual(result.exit_code, 0, (result.output, result.exception))
        with self.app.app_context():
            account = Account.query.filter_by(username="other").one()
            self.assertTrue(check_password_hash(account.password_hash, "sample-user"))

    def test_search_filter_sort(self):
        self.login()
        self.assertEqual(self.client.get("/admin/new").status_code, 200)
        for mode, value, fmt in [("sfu", "56.004", "PNG"), ("sfu", "56.003", "JPEG"),
                                 ("kras", "56.002", "PNG")]:
            result = self.publish(mode=mode, latitude=value, photo=photo(fmt))
            self.assertEqual(result.status_code, 302)
        page = self.client.get("/admin/?mode=sfu&q=56.00&sort=latitude").text
        self.assertLess(page.index("56.003000"), page.index("56.004000"))
        self.assertNotIn("56.002000", page)
        self.assertIn("локаций нет", self.client.get("/admin/?q=missing").text)

    def test_invalid_upload_and_coordinates(self):
        self.login()
        self.app.config["PHOTO_LIMIT"] = 1024
        for fields in [
            {"mode": ""}, {"latitude": "nan"}, {"longitude": "181"},
            {"latitude": "55.98"}, {"photo": photo("GIF")},
            {"photo": (BytesIO(b"bad"), "photo.png")},
            {"photo": (BytesIO(b"a" * 1025), "big.jpg")}, {"photo": None},
        ]:
            fields.setdefault("photo", photo())
            response = self.publish(**fields)
            self.assertEqual(response.status_code, 400)
            self.assertIn('name="longitude"', response.text)
        with self.app.app_context():
            self.assertEqual(Location.query.count(), 0)
            self.assertEqual(PhotoAsset.query.count(), 0)

    def test_rollback(self):
        self.login()
        with self.assertLogs("whereiam", level="ERROR"), \
                patch.object(db.session, "commit", side_effect=OperationalError("test", {}, None)):
            response = self.publish(photo=photo("PNG"))
        self.assertEqual(response.status_code, 400)
        self.assertIn('value="56,005"', response.text)
        self.assertFalse(any((self.root / "media/photos").iterdir()))
        with self.app.app_context():
            self.assertEqual(Location.query.count(), 0)
            self.assertEqual(PhotoAsset.query.count(), 0)

    def version(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return re.search(r'name="version" value="([^"]+)"', response.text)[1]

    def test_catalog_repeated_submit_and_stale_tabs(self):
        self.login()
        self.assertEqual(self.publish(photo=photo()).status_code, 302)
        repeat = self.publish(photo=photo())
        self.assertEqual(repeat.status_code, 400)
        self.assertIn("уже есть", repeat.text)
        edit = "/admin/1/edit"
        remove = "/admin/1/remove"
        old = self.version(edit)
        self.assertEqual(self.version(remove), old)
        self.assertEqual(self.publish(edit, version=old, label="Первое изменение").status_code, 302)
        self.assertEqual(self.publish(edit, version=old, label="Из старой вкладки").status_code, 409)
        self.assertEqual(self.post(remove, version=old, confirm="yes").status_code, 409)
        with self.app.app_context():
            item = Location.query.one()
            self.assertTrue(item.active)
            self.assertEqual(item.label, "Первое изменение")
            self.assertEqual(PhotoAsset.query.count(), 1)

    def test_preserve_issued_round(self):
        self.login()
        for i in range(5):
            self.assertEqual(self.publish(photo=photo("JPEG", (i * 40, 0, 0))).status_code, 302)
        with self.app.app_context():
            session = GameSession.start(MODES["sfu"])
            db.session.commit()
            turn = session.rounds[0]
            key, old = turn.location_id, turn.photo_id
        url = f"/admin/{key}"
        version = self.version(url + "/edit")
        self.assertEqual(self.publish(url + "/edit", version=version, latitude="56.001",
                                      photo=photo("PNG")).status_code, 302)
        version = self.version(url + "/remove")
        self.assertEqual(self.post(url + "/remove", version=version).status_code, 400)
        self.assertEqual(self.post(url + "/remove", version=version, confirm="yes").status_code, 302)
        with self.app.app_context():
            item = db.session.get(Location, key)
            self.assertFalse(item.active)
            self.assertEqual(len(item.versions), 2)
            self.assertEqual(len(LocationCatalog.available("sfu")), 4)
            session = GameSession.query.one()
            self.assertEqual(session.rounds[0].photo_id, old)
            self.assertEqual(session.confirm_round(GeoPoint(56.005, 92.79)).score, 5000)
