import csv
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import collect


STATE_CONFIG = collect.load_json(Path(__file__).resolve().parents[1] / "source.json", {})
HENDERSON = next(source for source in STATE_CONFIG["additional_sources"] if source["issuer"] == "Henderson")
CONFIG = {**STATE_CONFIG, "additional_sources": [HENDERSON]}


def epoch(value):
    return int(datetime.fromisoformat(value).timestamp() * 1000)


def feature(oid, identifier, issued, work="SFR - Production", status="Active - Issued",
            permit_type="BLDG - Dwelling"):
    return {
        "OBJECTID": oid,
        "CASENUMBER": identifier,
        "ISSUEDATE": epoch(issued),
        "CASETYPE": permit_type,
        "CASEWORKCLASS": work,
        "STATUS": status,
        "PROJECTNAME": None,
        "DESCRIPTION": "New detached house",
        "MAIN_ADDRESS_LINE1": "1 Example Street",
    }


class HendersonTests(unittest.TestCase):
    @patch("collect.arcgis")
    def test_civil_issue_date_scope_and_boundaries(self, query):
        controls = [
            feature(1, "BSFD2025365128", "2026-11-12T00:00:00+00:00", "SFR - Custom"),
            feature(2, "BSFD2026408120", "2026-12-03T00:00:00+00:00"),
        ]
        query.side_effect = [
            {"count": 2},
            {"features": [{"attributes": item} for item in controls]},
            {"count": 2},
        ]
        start, end = date(2026, 11, 12), date(2026, 12, 3)
        local_calendar = collect.source_timezone(HENDERSON)
        accepted = collect.pull(HENDERSON, start, end, local_calendar)
        self.assertEqual(
            {row["permit_id"]: row["issue_date"] for row in accepted.values()},
            {"BSFD2025365128": "2026-11-12", "BSFD2026408120": "2026-12-03"},
        )
        where = query.call_args_list[0].kwargs["where"]
        self.assertIn("ISSUEDATE >= TIMESTAMP '2026-11-12 00:00:00'", where)
        self.assertIn("ISSUEDATE < TIMESTAMP '2026-12-04 00:00:00'", where)
        self.assertIn("STATUS = 'Active - Issued'", where)
        self.assertTrue(all(row["classification"] == "SINGLE_FAMILY" for row in accepted.values()))
        self.assertTrue(all(row["issuer"] == "Henderson" for row in accepted.values()))
        collect.check_controls(HENDERSON, accepted, start, end)

        with self.assertRaisesRegex(ValueError, "UTC midnight"):
            collect.official_date(epoch("2026-12-03T01:00:00+00:00"), HENDERSON, local_calendar)

        for work, status in [
            ("Guest House", "Active - Issued"),
            ("SFR - Standard Plan", "Active - Issued"),
            ("Production - Apartment", "Active - Issued"),
            ("Production- Condo Unit", "Active - Issued"),
            ("SFR - Model", "Active - Issued"),
            ("Attached - Production", "Active - Issued"),
            ("Addition", "Active - Issued"),
            ("SFR - Production", "Applied"),
        ]:
            with self.subTest(work=work, status=status):
                bad = feature(3, "BSFD-EXCLUDED", "2026-11-24T00:00:00+00:00", work, status)
                query.side_effect = [{"count": 1}, {"features": [{"attributes": bad}]}]
                with self.assertRaisesRegex(RuntimeError, "outside the configured source scope"):
                    collect.pull(HENDERSON, start, end, local_calendar)

    @patch("collect.arcgis")
    def test_new_residential_classes_require_exact_official_pairs(self, query):
        homes = [
            feature(9, "BSFD2026408839", "2026-11-30T00:00:00+00:00", "Townhouse - Production"),
            feature(10, "BMFD2023266094", "2026-10-06T00:00:00+00:00", "Production - Apartment",
                    permit_type="BLDG - Multi-Fam Residential"),
        ]
        query.side_effect = [{"count": 2}, {"features": [{"attributes": row} for row in homes]}, {"count": 2}]
        start, end = date(2026, 10, 1), date(2026, 11, 30)
        timezone = collect.source_timezone(HENDERSON)
        items = collect.pull(HENDERSON, start, end, timezone)
        self.assertEqual({
            row["permit_id"]: (row["issued_date"], row["classification"], row["units"])
            for row in items.values()
        }, {
            "BSFD2026408839": ("2026-11-30", "MULTIFAMILY", None),
            "BMFD2023266094": ("2026-10-06", "MULTIFAMILY", None),
        })
        for row in [
            {**homes[0], "CASETYPE": "BLDG - Multi-Fam Residential"},
            {**homes[1], "CASETYPE": "BLDG - Dwelling"},
            {**homes[1], "CASEWORKCLASS": "Apartment - Model"},
        ]:
            with self.subTest(work=row["CASEWORKCLASS"], permit_type=row["CASETYPE"]):
                query.side_effect = [{"count": 1}, {"features": [{"attributes": row}]}]
                with self.assertRaisesRegex(RuntimeError, "outside the configured source scope"):
                    collect.pull(HENDERSON, start, end, timezone)

    def test_retained_las_vegas_and_henderson_history_and_identity(self):
        primary = {key: value for key, value in CONFIG.items() if key != "additional_sources"}
        las_vegas_id = primary["control"]["id"]
        las_vegas_issue = date.fromisoformat(primary["control"]["date"])
        raw = {field: None for field in collect.configured_fields(primary)}
        raw[primary["id_field"]] = las_vegas_id
        las_vegas = collect.normalize(primary, primary["source_url"], raw, las_vegas_issue)
        henderson = collect.normalize(
            HENDERSON, HENDERSON["source_url"],
            feature(2, "BSFD2026408120", "2026-12-03T00:00:00+00:00"),
            date(2026, 12, 3),
        )
        records_by_issuer = {row["issuer"]: row for row in [las_vegas, henderson]}

        def healthy(source, *_):
            row = records_by_issuer[source["issuer"]]
            return {row["key"]: row}

        def henderson_failed(source, *args):
            if source["issuer"] == "Henderson":
                raise OSError("source timeout")
            return healthy(source, *args)

        with TemporaryDirectory() as tmp:
            data, public = Path(tmp) / "data", Path(tmp) / "public"

            def run(config, day, loader, acceptance=False):
                attempt = datetime(2026, 12, day, 18, tzinfo=timezone.utc)
                with patch("collect.pull", side_effect=loader):
                    return collect.run(config, data, public, attempt.date(), acceptance, attempt)

            initial = run(primary, 3, healthy)
            self.assertEqual(initial["issuer"], "Las Vegas")
            added = run(CONFIG, 4, healthy)["sources"]
            failed = run(CONFIG, 5, henderson_failed)["sources"]
            self.assertEqual([source["issuer"] for source in failed], ["Las Vegas", "Henderson"])
            self.assertEqual([source["status"] for source in failed], ["successful", "failed"])
            self.assertEqual(failed[1]["last_successful_refresh"], added[1]["last_successful_refresh"])
            self.assertEqual(failed[1]["latest_official_record_date"], "2026-12-03")
            self.assertEqual(failed[1]["coverage_end"], "2026-12-04")
            rows = collect.load_json(public / "data" / "permits.json", {})["permits"]
            actual = {row["issuer"]: row for row in rows}
            self.assertEqual(actual["Las Vegas"]["first_observed_at"], initial["last_attempt_at"])
            self.assertEqual(actual["Henderson"]["last_observed_at"], added[1]["last_attempt_at"])
            self.assertTrue(all(not row["revisions"] for row in rows))
            with (public / "data" / "permits.csv").open(encoding="utf-8", newline="") as stream:
                self.assertEqual([row["key"] for row in csv.DictReader(stream)], [row["key"] for row in rows])
            for feed in ["new-construction", "single-family", "top-opportunities"]:
                rss = ET.parse(public / "feeds" / (feed + ".xml"))
                self.assertEqual([node.text for node in rss.findall("./channel/item/guid")],
                                 [row["key"] for row in rows])
            with self.assertRaisesRegex(RuntimeError, "Official collection failed for Henderson"):
                run(CONFIG, 6, henderson_failed, acceptance=True)
            self.assertEqual(collect.load_json(public / "data" / "permits.json", {})["permits"], rows)


if __name__ == "__main__":
    unittest.main()
