from datetime import datetime
from unittest.mock import patch

from sqlalchemy.exc import IntegrityError, OperationalError

from test_game import SessionCase, game_action
from whereiam.leaderboard import Leaderboard
from whereiam.models import GameSession, Record
from whereiam.storage import db


class FinishedGameCase(SessionCase):
    def finish(self, mode="sfu", perfect=True):
        self.start(mode)
        for n in range(1, 6):
            with self.app.app_context():
                lat = self.current().rounds[n-1].target_lat
            self.assertEqual(self.guess(n, lat=lat if perfect else 0).status_code, 200)
            if n < 5:
                self.assertEqual(self.send(n, next_round=1).status_code, 200)

        self.assertEqual(self.send(5, finish_round=1).status_code, 200)

    def save(self, name):
        return self.send(5, submit_name=1, name=name)


class GuestTests(FinishedGameCase):
    def test_incomplete_and_skipped(self):
        self.start()
        self.assertEqual(self.send(1, submit_name=1, name="Test").status_code, 400)
        with self.app.app_context():
            for state in ("CANCELLED", "COMPLETED"):
                with self.assertRaises(ValueError):
                    Leaderboard.save(GameSession(mode="sfu", state=state), "Test")
        self.finish()
        self.assertIn("Выйти без сохранения", self.client.get("/play/sfu/").text)
        game_action(self.client, "reset", "sfu")
        with self.app.app_context():
            self.assertEqual(Record.query.count(), 0)

    def test_name_and_mode(self):
        for mode in ("sfu", "kras"):
            self.finish(mode)
            for name in ("", "  ", "x" * 51):
                self.assertEqual(self.save(name).status_code, 400)
            self.assertEqual(self.save("  АлЁна ").get_json()["position"], 1)
            with self.app.app_context():
                row = self.current().record
                self.assertEqual((row.name, row.mode, row.session_id, row.score),
                                 ("АлЁна", mode, self.key, 25000))
                self.assertIsNotNone(row.saved_at)
            self.finish(mode)
            self.assertEqual(self.save("алёна").status_code, 400)
            with self.app.app_context():
                db.session.add(Record(legacy_id=8, mode=mode, name="Алёна",
                                      guest_key="алёна", score=1))
                with self.assertRaises(IntegrityError):
                    db.session.commit()
                db.session.rollback()
                self.assertEqual(Record.query.filter_by(mode=mode).count(), 1)

    def test_save_retry_and_ties(self):
        self.finish()
        with self.assertLogs("whereiam", level="ERROR"), patch.object(
            db.session, "commit", side_effect=OperationalError("test", {}, None)
        ):
            self.assertEqual(self.save("Первый").status_code, 503)
        with self.app.app_context():
            self.assertEqual(Record.query.count(), 0)
            self.assertEqual(self.current().total_score, 25000)
        first = self.save("Первый").get_json()
        repeated = self.save("Другое имя").get_json()
        self.assertTrue(repeated.pop("previous"))
        self.assertFalse(first.pop("previous"))
        self.assertEqual(repeated, first)
        self.finish()
        self.assertEqual(self.save("Второй").get_json()["position"], 2)
        with self.app.app_context():
            rows = Leaderboard.list("sfu")
            self.assertEqual([r.name for r in rows], ["Первый", "Второй"])
            rows[1].saved_at = datetime(2025, 1, 2)
            db.session.commit()
            self.assertEqual(Leaderboard.rank(rows[1]), 1)
            rows[0].saved_at = rows[1].saved_at
            db.session.commit()
            self.assertEqual(Leaderboard.rank(rows[1]), 2)
        page = self.client.get("/play/records/").text
        self.assertIn("02.01.2025", page)
        self.assertLess(page.index("Первый"), page.index("Второй"))
