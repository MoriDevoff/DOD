from werkzeug.security import check_password_hash

from test_leaderboard import FinishedGameCase
from whereiam.leaderboard import Leaderboard
from whereiam.models import Account, Record


class PlayerTests(FinishedGameCase):
    def auth(self, action="register", **data):
        url = "/player/" + action
        if action != "logout":
            self.assertEqual(self.client.get(url).status_code, 200)
        with self.client.session_transaction() as browser:
            fields = dict(username=" Саша ", password="test-pass", repeat="test-pass",
                          csrf=browser["player_csrf"], role="admin")
        fields.update(data)
        return self.client.post(url, data=fields)

    def test_authentication(self):
        for args in (dict(username=" "), dict(password="short"), dict(repeat="incorrect")):
            self.assertEqual(self.auth(**args).status_code, 400)
        self.assertEqual(self.auth(csrf="bad").status_code, 403)
        self.assertEqual(self.auth().status_code, 302)
        self.assertIn("Саша", self.client.get("/").text)
        self.assertEqual(self.client.get("/admin/").location, "/admin/login")
        self.assertEqual(self.auth(username="САША").status_code, 400)
        with self.app.app_context():
            player = Account.query.one()
            self.assertEqual((player.username, player.role), ("Саша", "player"))
            self.assertTrue(check_password_hash(player.password_hash, "test-pass"))
        self.assertEqual(self.auth("logout").status_code, 302)
        self.assertNotIn("Саша", self.client.get("/").text)
        with self.app.app_context():
            self.assertIsNone(Account.query.one().session_hash)
        self.assertEqual(self.auth("login", password="incorrect").status_code, 400)
        self.assertEqual(self.auth("login", username="саша").status_code, 302)
        self.assertIn("Саша", self.client.get("/").text)

    def test_profile_and_guest(self):
        self.assertEqual(self.auth().status_code, 302)
        for mode, perfect in [("sfu", False), ("sfu", True), ("sfu", False), ("kras", True)]:
            self.finish(mode, perfect)
            self.assertIn('value="Саша" readonly', self.client.get(f"/play/{mode}/").text)
            self.assertEqual(self.save("Другое имя").get_json()["position"], 1)
            self.assertEqual(self.save("").get_json()["position"], 1)
        with self.app.app_context():
            self.assertEqual(Record.query.count(), 4)
            self.assertEqual(Record.query.filter_by(account_id=Account.query.one().id).count(), 4)
            for mode in ("sfu", "kras"):
                best, = Leaderboard.list(mode)
                self.assertEqual((best.name, best.score), ("Саша", 25000))
        self.assertEqual(self.client.get("/play/records/").text.count("· Вы"), 2)
        self.auth("logout")
        self.assertNotIn("· Вы", self.client.get("/play/records/").text)
        self.finish()
        self.assertEqual(self.save("САША").status_code, 400)
        self.assertEqual(self.save("Гость").get_json()["position"], 2)
        self.assertEqual(self.auth(username="гость").status_code, 400)
        with self.app.app_context():
            self.assertIsNone(self.current().record.account_id)
