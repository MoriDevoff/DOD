"""Verify the bundled database independently of the optional map build tools."""
from contextlib import closing
import gzip
import json
from math import asinh, pi, radians, tan
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from whereiam import ROOT, SEED, create_app
from whereiam.seed import read_seed
from whereiam.modes import MODES


def block_at(lat, lon, level):
    n = 2 ** level
    return (level, int((lon + 180) * n / 360),
            int((1 - asinh(tan(radians(lat))) / pi) * n / 2))


class OfflineTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.client = create_app(Path(folder.name)).test_client()

    def test_map_coverage_and_assets(self):
        points = [(row["latitude"], row["longitude"])
                  for row in read_seed(SEED / "locations.sqlite3")]
        for mode in MODES.values():
            points.extend((p.latitude, p.longitude) for p in mode.area.boundary)
        for level in (10, 13):
            for z, x, y in {block_at(lat, lon, level) for lat, lon in points}:
                with self.client.get(f"/map/{z}/{x}/{y}") as response:
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.headers["Content-Encoding"], "gzip")
                    data = json.loads(gzip.decompress(response.data))
                    self.assertTrue(data.get("street") or data.get("primary"))
                    if level == 13:
                        self.assertTrue(data.get("building"))
        self.assertEqual(self.client.get("/map/11/0/0").status_code, 404)
        for path in ["offline-map.js", "vendor/leaflet/leaflet.js", "vendor/leaflet/leaflet.css",
                     "vendor/leaflet/images/marker-icon.png", "vendor/leaflet/images/marker-shadow.png",
                     "vendor/exo2/font.css", "vendor/exo2/files/exo-2-cyrillic-wght-normal.woff2"]:
            with self.client.get("/static/" + path) as response:
                self.assertEqual(response.status_code, 200, path)
                self.assertGreater(len(response.data), 0)

    def test_whole_archive(self):
        path = ROOT / "maps/krasnoyarsk.sqlite3"
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            for level in (10, 13):
                _, left, top = block_at(56.165, 92.56, level)
                _, right, bottom = block_at(55.865, 93.25, level)
                expected = {(x, y) for x in range(left, right + 1) for y in range(top, bottom + 1)}
                for x, y, blob in db.execute("SELECT x, y, data FROM tile WHERE z=?", (level,)):
                    self.assertTrue(json.loads(gzip.decompress(blob)))
                    expected.remove((x, y))
                self.assertFalse(expected)
