from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .models import KrasLocation, KrasRecord, SfuLocation, SfuRecord
from .views import calculate_score_kras, calculate_score_sfu, haversine


class DistanceAndScoreTests(SimpleTestCase):
    def test_haversine_in_kilometres(self):
        self.assertEqual(haversine(56, 92, 56, 92), 0)
        self.assertAlmostEqual(haversine(0, 0, 0, 1), 111.194927, places=5)
        self.assertAlmostEqual(haversine(60, 0, 60, 1), 55.596934, places=5)

    def test_scoring_boundaries(self):
        for score, radius, limit in (
            (calculate_score_sfu, 0.010, 2),
            (calculate_score_kras, 0.050, 25),
        ):
            with self.subTest(mode=score.__name__):
                self.assertEqual(score(0), 5000)
                self.assertEqual(score(radius), 5000)
                self.assertLess(score(radius + 0.001), 5000)
                self.assertGreater(score(limit - 0.1), 0)
                self.assertEqual(score(limit), 0)
                self.assertEqual(score(limit + 1), 0)

    def test_scores_never_increase_with_distance(self):
        for score in (calculate_score_sfu, calculate_score_kras):
            with self.subTest(mode=score.__name__):
                previous = 5000
                for metres in range(0, 30001):
                    points = score(metres / 1000)
                    self.assertLessEqual(points, previous, msg=metres)
                    self.assertGreaterEqual(points, 0, msg=metres)
                    previous = points


class GameSessionTests(TestCase):
    fixtures = ["initial_locations.json"]

    def start_game(self, mode):
        response = self.client.get(reverse("start_game", args=[mode]), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["current_round"], 1)
        self.assertEqual(response.context["total_rounds"], 5)
        session = self.client.session
        self.assertEqual(session[f"{mode}_scores"], [])
        location_ids = session[f"{mode}_location_ids"]
        self.assertEqual(len(location_ids), 5)
        self.assertEqual(len(set(location_ids)), 5)

    def confirm_exact_guess(self, mode, model):
        first_id = self.client.session[f"{mode}_location_ids"][0]
        location = model.objects.get(pk=first_id)
        response = self.client.post(
            reverse(f"{mode}_mode"),
            {"confirm_guess": "true", "lat": location.latitude, "lon": location.longitude},
        )
        self.assertEqual(response.json()["score"], 5000)
        self.assertEqual(response.json()["total_score"], 5000)

    def test_restart_clears_previous_result(self):
        for mode, model in (("sfu", SfuLocation), ("kras", KrasLocation)):
            with self.subTest(mode=mode):
                self.start_game(mode)
                self.confirm_exact_guess(mode, model)
                self.start_game(mode)
                self.confirm_exact_guess(mode, model)

    def test_reset_preserves_other_mode_and_records(self):
        SfuRecord.objects.create(name="Campus", score=100)
        KrasRecord.objects.create(name="City", score=200)
        for reset, keep in (("sfu", "kras"), ("kras", "sfu")):
            with self.subTest(reset=reset):
                for mode, model in (("sfu", SfuLocation), ("kras", KrasLocation)):
                    self.start_game(mode)
                    self.confirm_exact_guess(mode, model)

                before = dict(self.client.session)
                response = self.client.get(reverse("reset_game", args=[reset]))
                self.assertRedirects(response, reverse("home"))
                after = dict(self.client.session)
                self.assertFalse(any(key.startswith(reset + "_") for key in after))
                self.assertEqual(after[f"{keep}_scores"], [5000])
                for key, value in before.items():
                    if key.startswith(keep + "_"):
                        self.assertEqual(after[key], value)
                self.assertEqual(SfuRecord.objects.get(name="Campus").score, 100)
                self.assertEqual(KrasRecord.objects.get(name="City").score, 200)
