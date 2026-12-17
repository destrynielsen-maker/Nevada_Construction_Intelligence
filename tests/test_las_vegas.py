import csv
from datetime import date, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import collect


CONFIG = collect.load_json(Path(__file__).resolve().parents[1] / "source.json", {})
URL = CONFIG["source_url"]
START, END = date(2026, 9, 19), date(2026, 12, 17)
KEY = "NV:LAS VEGAS:P26-01481"
OLD = {
    "APNO": "P26-01481", "APBLDGKEY": 1582643, "PRCLID": 12506821054,
    "APTYPE": "SFDTract", "WORKTYPE": "ProdHome", "ISSDTTM": 1790208000000,
    "STNO": 9261, "STNAME": "KENT FALLS", "SUFFIX": "PL", "PREDIR": None,
    "POSTDIR": None, "STSUB": None, "DECLVLTN": 250000, "ObjectId": 1,
    "SUBDIV": "AXEL AT SUNSTONE PHASE 2 PLAT BOOK 177 PAGE 10 LOT 166 ",
}
CURRENT = dict(OLD, STNO=9553, ObjectId=2)


def pull(*records):
    return collect.pull(CONFIG, START, END, timezone.utc, records=[(row, URL) for row in records])


class LasVegasTests(unittest.TestCase):
    @patch("collect.arcgis")
    def test_reconciliation_requires_live_city_observation_on_any_page(self, query):
        query.side_effect = [
            {"count": 2}, {"features": [{"attributes": OLD}]},
            {"features": [{"attributes": CURRENT}]}, {"count": 2},
        ]
        result = collect.pull(dict(CONFIG, page_size=1), START, END, timezone.utc)
        fields = query.call_args_list[1].kwargs["outFields"].split(",")
        self.assertTrue({"APBLDGKEY", "PRCLID", "WORKTYPE"}.issubset(fields))
        self.assertEqual(list(result), [KEY])
        self.assertEqual(result[KEY]["address"], "9553 KENT FALLS PL")
        self.assertEqual(result[KEY]["issue_date"], "2026-09-24")
        self.assertEqual(result, pull(CURRENT, OLD, OLD))
        self.assertEqual(result, pull(CURRENT))
        with self.assertRaisesRegex(RuntimeError, "Missing City confirmation"):
            pull(OLD, OLD)

    def test_drift_and_unreviewed_conflicts_still_fail(self):
        for change in (
            {"STNO": 9555}, {"PRCLID": None}, {"APBLDGKEY": 1582642},
            {"WORKTYPE": "Other"}, {"APTYPE": "Trade"}, {"STNAME": "OTHER"},
            {"ISSDTTM": 1790208000000 + 86400000}, {"SUBDIV": "Other lot"},
            {"DECLVLTN": 260000},
        ):
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                pull(CURRENT, dict(OLD, **change))
        with self.assertRaisesRegex(RuntimeError, "Conflicting official rows"):
            pull(dict(OLD, APNO="UNREVIEWED"), dict(CURRENT, APNO="UNREVIEWED"))

    @patch("collect.read_arcgis")
    def test_old_address_kept_in_one_revision_and_failure_retains_it(self, read):
        config = {**CONFIG, "additional_sources": [], "control": {"id": "P26-01481", "date": "2026-09-24"}}
        with TemporaryDirectory() as directory:
            data, public = Path(directory) / "data", Path(directory) / "public"
            old = collect.normalize(config, URL, OLD, date(2026, 9, 24))
            first = "2026-12-05T21:30:52+00:00"
            saved = collect.merge_history({}, {KEY: old}, first)
            collect.dump_json(data / "permits.json", {"permits": list(saved.values())})
            read.return_value = [(OLD, URL), (CURRENT, URL)]
            for _ in range(2):
                collect.run(config, data, public, END, acceptance=True)
            rows = collect.load_json(data / "permits.json", {})["permits"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["first_observed_at"], first)
            self.assertEqual(rows[0]["source_url"], old["source_url"])
            self.assertEqual([r["fields"] for r in rows[0]["revisions"]], [
                {"address": {"previous_value": "9261 KENT FALLS PL", "new_value": "9553 KENT FALLS PL"}}
            ])
            read.return_value = [(OLD, URL)]
            health = collect.run(config, data, public, END)
            self.assertEqual(health["status"], "failed")
            self.assertIsNone(health["collected_count"])
            self.assertEqual(collect.load_json(public / "data" / "permits.json", {})["permits"], rows)
            with (public / "data" / "permits.csv").open(encoding="utf-8", newline="") as stream:
                self.assertEqual([(r["key"], r["address"]) for r in csv.DictReader(stream)],
                                 [(KEY, "9553 KENT FALLS PL")])
