#!/usr/bin/env python3
"""Tests for scripts/reuse-previous.py (no network). Run: python3 scripts/test_reuse_previous.py"""
import datetime
import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("reuse_previous", os.path.join(HERE, "reuse-previous.py"))
rp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rp)

BASE = "https://example.org/o/r/releases/"
TAG = BASE + "download/data-1/"
TODAY = datetime.date(2026, 12, 21)


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Reuse(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out, self.cities = os.path.join(tmp.name, "out"), os.path.join(tmp.name, "cities")
        os.mkdir(self.out)
        os.mkdir(self.cities)
        open(os.path.join(self.cities, "sevilla.json"), "w").close()
        self.site = {TAG + "cams.bin": b"cams", TAG + "transit-sevilla.umti": b"index", TAG + "transit-sevilla.json": b"{}"}
        self.site[TAG + "SHA256SUMS"] = f"{sha(b'{}')}  transit-sevilla.json\n".encode()
        self.catalog = {
            "catalogVersion": "2026-12-14",
            "cameras": {"url": TAG + "cams.bin", "file": "cams.bin", "size": 4, "sha256": sha(b"cams")},
            "transit": [{"id": "sevilla", "url": TAG + "transit-sevilla.umti", "file": "transit-sevilla.umti", "size": 5,
                         "sha256": sha(b"index"), "validTo": "2026-12-31"}],
        }

    def run_it(self, today=TODAY):
        self.site[BASE + "latest/download/catalog.json"] = json.dumps(self.catalog).encode()

        def get(url):
            if url not in self.site:
                raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
            return self.site[url]
        return rp.reuse(self.out, BASE, self.cities, today, get, log=lambda m: None)

    def files(self):
        return sorted(os.listdir(self.out))

    def test_missing_files_come_back_with_their_date(self):
        self.assertEqual(self.run_it(), {"cams.bin": "2026-12-14", "transit-sevilla.umti": "2026-12-14"})
        self.assertEqual(self.files(), ["cams.bin", "reused.json", "transit-sevilla.json", "transit-sevilla.umti"])

    def test_what_was_built_today_is_not_touched(self):
        for name in ("cams.bin", "transit-sevilla.umti"):
            with open(os.path.join(self.out, name), "w") as f:
                f.write("new")
        self.assertEqual(self.run_it(), {})
        self.assertEqual(self.files(), ["cams.bin", "transit-sevilla.umti"])
        with open(os.path.join(self.out, "cams.bin")) as f:
            self.assertEqual(f.read(), "new")

    def test_the_real_age_survives_several_weeks_and_has_a_limit(self):
        self.site[BASE + "latest/download/reused.json"] = b'{"cams.bin": "2026-11-20"}'
        self.assertEqual(self.run_it()["cams.bin"], "2026-11-20")
        os.remove(os.path.join(self.out, "cams.bin"))
        self.site[BASE + "latest/download/reused.json"] = b'{"cams.bin": "2026-11-01"}'
        self.assertNotIn("cams.bin", self.run_it())

    def test_expired_timetables_and_removed_cities_are_left_out(self):
        self.assertNotIn("transit-sevilla.umti", self.run_it(datetime.date(2027, 1, 1)))
        os.remove(os.path.join(self.cities, "sevilla.json"))
        self.assertNotIn("transit-sevilla.umti", self.run_it())

    def test_damaged_files_and_foreign_addresses_are_left_out(self):
        self.site[TAG + "cams.bin"] = b"cbms"
        self.site[TAG + "transit-sevilla.json"] = b"{ }"
        self.assertEqual(self.run_it(), {})
        self.assertEqual(self.files(), [])
        self.catalog["cameras"]["url"] = "https://other.example/cams.bin"
        self.catalog["transit"][0]["file"] = "../x"
        self.assertEqual(self.run_it(), {})


if __name__ == "__main__":
    unittest.main()
