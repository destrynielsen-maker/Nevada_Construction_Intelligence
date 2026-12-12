import csv
import json
from pathlib import Path
import tempfile
import unittest

import carson_planning
import collect


class CarsonPlanningTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).parents[1] / "data/carson-city-planning-intake.json"
        self.intake = json.loads(path.read_text(encoding="utf-8"))

    def test_project_identity_and_official_stage(self):
        checked = carson_planning.verified_snapshot(self.intake)
        rows = {row["case_id"]: row for row in checked["observations"]}
        extension, map_docket, hearing = (rows[k] for k in ("SUB-2026-0183", "SUB-2025-0139", "LU-2026-0188"))
        self.assertEqual(extension["project_key"], map_docket["project_key"])
        self.assertNotEqual(extension["case_key"], map_docket["case_key"])
        self.assertEqual(extension["confirmed_action_date"], "2026-11-05")
        self.assertIn("/4507205/", extension["official_evidence_url"])
        self.assertIsNone(map_docket["confirmed_action_date"])
        self.assertEqual(map_docket["proposed_lots"], 51)
        self.assertIsNone(hearing["confirmed_action_date"])
        self.assertEqual(hearing["meeting_date"], "2026-12-15")
        self.assertEqual(hearing["proposed_square_feet"], 7500)
        self.assertEqual(checked["source_health"]["project_count"], 2)
        self.intake["cases"] *= 2
        self.assertEqual(carson_planning.verified_snapshot(self.intake), checked)

    def test_past_action_and_future_meeting_cannot_be_swapped(self):
        for record in self.intake["cases"]:
            if record["case_id"] == "LU-2026-0188":
                record["stage"] = "extension_approved"
        with self.assertRaisesRegex(ValueError, "Invalid planning stage"):
            carson_planning.verified_snapshot(self.intake)

    def test_csv_reader_evidence_parity(self):
        snapshot = carson_planning.verified_snapshot(self.intake)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "planning.csv"
            collect.write_csv(path, carson_planning.FIELDS, snapshot["observations"])
            with path.open(encoding="utf-8", newline="") as handle:
                records = list(csv.DictReader(handle))
        reader = carson_planning.render_reader(snapshot)
        self.assertEqual([r["key"] for r in records], [r["key"] for r in snapshot["observations"]])
        for record in records:
            self.assertIn(record["official_evidence_url"], reader)
        self.assertTrue(all(record["record_kind"] == "planning" for record in records))
