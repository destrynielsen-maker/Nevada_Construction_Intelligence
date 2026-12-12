import csv
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from collect import load_json
from reno_planning import collect_cases, normalize, run


START = date(2026, 11, 9)
END = date(2026, 11, 15)
KEY = "NV:CITY OF RENO:LDC27-00050:SUBMITTED"
PUBLIC_ROW = {
    "ObjectId": 192, "serv_prov_code": "RENO", "b1_appl_status": "In Review",
    "b1_file_dd": 1794207600000, "b1_per_group": "Planning", "b1_per_type": "Land Development Case",
    "project_title": "Renown Cancer Tower Expansion", "case_number": "LDC27-00050",
    "work_description": "Minor site plan review for height", "parcel_number": "012-150-24", "ward": "3",
}


class RenoPlanningTests(unittest.TestCase):
    def test_exact_source_ids_and_duplicate_parcels(self):
        def query(_, **params):
            if "returnCountOnly" in params:
                return {"count": 2}
            if "returnIdsOnly" in params:
                return {"objectIds": [193, 192]}
            return {"features": [{"attributes": {**PUBLIC_ROW, "ObjectId": 192 + params["resultOffset"]}}]}

        with patch("reno_planning.arcgis", side_effect=query), patch("reno_planning.layer_revision", return_value="revision"):
            rows, count, _ = collect_cases(START, END, page_size=1)
        self.assertEqual(count, 2)
        self.assertEqual(tuple(rows), (KEY,))
        self.assertEqual(rows[KEY]["parcels"], ["012-150-24"])
        self.assertEqual(rows[KEY]["submitted_date"], "2026-11-09")
        self.assertEqual(rows[KEY]["event_type"], "application_submitted")
        self.assertEqual(rows[KEY]["record_kind"], "planning_case")
        self.assertNotIn("issue_date", rows[KEY])

    def test_incomplete_snapshot_and_conflicting_duplicates_are_rejected(self):
        with (
            patch("reno_planning.arcgis", side_effect=[{"count": 1}, {"objectIds": [192]}, {"features": []}]),
            patch("reno_planning.layer_revision", return_value="revision"),
        ):
            with self.assertRaisesRegex(RuntimeError, "unexpected length"):
                collect_cases(START, END)
        with self.assertRaisesRegex(RuntimeError, "conflicting rows"):
            normalize([PUBLIC_ROW, {**PUBLIC_ROW, "b1_appl_status": "In Progress"}], START, END)
        with self.assertRaisesRegex(ValueError, "within scope"):
            normalize([{**PUBLIC_ROW, "serv_prov_code": "WASHOE"}], START, END)

    def test_separate_history_parity_and_failure(self):
        with TemporaryDirectory() as folder:
            data, public = Path(folder) / "data", Path(folder) / "public"
            rows = normalize([PUBLIC_ROW], START, END)
            updated = {KEY: {**rows[KEY], "source_status": "In Progress"}}

            def replay(day, **outcome):
                with patch("reno_planning.collect_cases", **outcome):
                    return run(data, public, END, timestamp=datetime(2026, 12, day, tzinfo=timezone.utc))

            original = replay(8, return_value=(rows, 1, "revision-1"))
            replay(9, return_value=(updated, 1, "revision-2"))
            repeated = replay(10, return_value=(updated, 1, "revision-2"))
            failed = replay(11, side_effect=OSError("GIS unavailable"))
            replay(12, return_value=({}, 0, "revision-3"))

            snapshot = load_json(public / "data" / "reno-planning.json", {})
            self.assertEqual(len(snapshot["records"]), 1)
            row = snapshot["records"][0]
            self.assertEqual(row["first_observed_at"], original["last_attempt_at"])
            self.assertEqual(row["last_observed_at"], repeated["last_attempt_at"])
            self.assertEqual(len(row["revisions"]), 1)
            self.assertEqual(row["source_status"], "In Progress")
            self.assertEqual(failed["status"], "failed")
            self.assertIsNone(failed["collected_count"])
            self.assertEqual(failed["last_successful_refresh"], repeated["last_successful_refresh"])
            self.assertEqual(snapshot["source_health"]["collected_count"], 0)
            self.assertEqual(snapshot["source_health"]["retained_count"], 1)
            with (public / "data" / "reno-planning.csv").open(encoding="utf-8", newline="") as target:
                exported = list(csv.DictReader(target))
            self.assertEqual([(item["key"], item["submitted_date"]) for item in exported], [(KEY, "2026-11-09")])
            self.assertFalse((public / "data" / "permits.json").exists())
            self.assertFalse((public / "feeds").exists())
