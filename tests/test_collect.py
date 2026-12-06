import csv
from datetime import date, datetime, timezone
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import collect


class FirstSourceTests(unittest.TestCase):
    config = {
        "state": "AZ",
        "issuer": "Phoenix",
        "attribution": "City of Phoenix",
        "source_url": "https://example.test/FeatureServer/1",
        "adapter": "arcgis",
        "id_field": "ID",
        "oid_field": "OBJECTID",
        "date_field": "ISSUED",
        "date_format": "epoch_ms",
        "date_utc_offset_minutes": -420,
        "fields": {"project_name": "NAME"},
        "scope": "Test issued commercial permits",
        "classification_fallback": "COMMERCIAL",
    }

    def test_utc_epoch_uses_phoenix_civil_date(self):
        civil = collect.source_timezone(self.config)
        utc_time = datetime(2026, 10, 22, 1, 0, tzinfo=timezone.utc)
        issue = collect.official_date(int(utc_time.timestamp() * 1000), self.config, civil)
        self.assertEqual(issue, date(2026, 10, 21))

    @patch("collect.read_arcgis")
    def test_exact_identity_duplicates_fold_and_conflicts_fail(self, read):
        config = dict(self.config, date_format="iso")
        first = {"ID": "P-1", "NAME": "Project", "ISSUED": "2026-12-01", "OBJECTID": 1}
        same = dict(first, OBJECTID=2)
        source = config["source_url"]
        start, end = date(2026, 12, 1), date(2026, 12, 5)
        read.return_value = [(first, source), (same, source)]
        output = collect.pull(config, start, end, timezone.utc)
        self.assertEqual(list(output), ["AZ:PHOENIX:P-1"])
        read.return_value = [(first, source), (dict(same, ISSUED="2026-12-02"), source)]
        with self.assertRaisesRegex(RuntimeError, "Conflicting official rows"):
            collect.pull(config, start, end, timezone.utc)

    @patch("collect.arcgis")
    def test_arcgis_count_reconciles_and_checks_all_pages(self, arcgis):
        config = dict(self.config, page_size=2)
        records = [
            {"ID": f"P-{n}", "OBJECTID": n, "ISSUED": 10, "NAME": f"Project {n}"}
            for n in (1, 2, 3)
        ]
        arcgis.side_effect = [
            {"count": 3},
            {"features": [{"attributes": item} for item in records[:2]]},
            {"features": [{"attributes": records[2]}]},
            {"count": 3},
        ]
        found = collect.read_arcgis(config, date(2026, 10, 1), date(2026, 12, 5))
        self.assertEqual([item for item, _ in found], records)
        self.assertEqual(arcgis.call_args_list[2].kwargs["resultOffset"], 2)
        arcgis.side_effect = [{"count": 3}, {"features": [{"attributes": records[0]}]}]
        with self.assertRaisesRegex(RuntimeError, "unexpected length"):
            collect.read_arcgis(config, date(2026, 10, 1), date(2026, 12, 5))

    @patch("collect.request")
    def test_csv_uses_exact_scope_then_optional_patterns(self, request):
        config = dict(self.config)
        config.update(
            adapter="csv",
            source_url="https://example.test/issued_{year}.csv",
            oid_field=None,
            date_format="iso",
            filter_values={"TYPE": ["Building Permit"]},
            include_patterns={"NAME": "(?i)new house"},
            exclude_patterns={"NAME": "(?i)renewal"},
        )
        request.side_effect = lambda _: BytesIO(
            b"ID,ISSUED,NAME,TYPE\n"
            b"1,2026-12-01,New House,Building Permit\n"
            b"2,2026-12-01,New House,Electrical Permit\n"
            b"3,2026-12-01,New House renewal,Building Permit\n"
            b"4,2026-12-01,Alteration,Building Permit\n"
        )
        found = collect.read_csv(config, date(2026, 12, 1), date(2026, 12, 5))
        self.assertEqual([row["ID"] for row, _ in found], ["1"])
        self.assertEqual(found[0][1], "https://example.test/issued_2026.csv")

    @patch("collect.pull")
    def test_replay_revision_failure_and_public_ids(self, pull):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            data, public = root / "data", root / "public"
            key = "AZ:PHOENIX:P-1"
            row = collect.normalize(
                self.config, self.config["source_url"],
                {"ID": "P-1", "ISSUED": 10, "NAME": "Original"},
                date(2026, 12, 1),
            )

            def refresh(day, accept=False):
                timestamp = datetime(2026, 12, day, 17, 0, tzinfo=timezone.utc)
                return collect.run(self.config, data, public, date(2026, 12, day), accept, timestamp)

            pull.return_value = {key: row}
            refresh(2)
            changed = dict(row, project_name="=Corrected")
            pull.return_value = {key: changed}
            refresh(3)
            success = refresh(4)
            saved_before = collect.load_json(data / "permits.json", {})["permits"]
            self.assertEqual(len(saved_before), 1)
            self.assertEqual(len(saved_before[0]["revisions"]), 1)
            self.assertEqual(saved_before[0]["revisions"][0]["fields"]["project_name"]["previous_value"], "Original")
            self.assertEqual(saved_before[0]["first_observed_at"], "2026-12-02T17:00:00+00:00")

            pull.side_effect = RuntimeError("timed out")
            failed = refresh(5)
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(failed["last_successful_refresh"], success["last_successful_refresh"])
            self.assertEqual(failed["latest_official_record_date"], "2026-12-01")
            self.assertEqual(failed["last_attempt_at"], "2026-12-05T17:00:00+00:00")
            with self.assertRaisesRegex(RuntimeError, "Official collection failed"):
                refresh(6, accept=True)
            self.assertEqual(collect.load_json(data / "permits.json", {})["permits"], saved_before)
            data_json = collect.load_json(public / "data" / "permits.json", {})["permits"]
            with (public / "data" / "permits.csv").open(newline="", encoding="utf-8") as stream:
                data_csv = list(csv.DictReader(stream))
            rss = ET.parse(public / "feeds" / "new-construction.xml")
            self.assertEqual([record["key"] for record in data_json], [key])
            self.assertEqual([record["key"] for record in data_csv], [key])
            self.assertEqual(data_json[0]["project_name"], "=Corrected")
            self.assertEqual(data_csv[0]["project_name"], "'=Corrected")
            self.assertEqual([item.text for item in rss.findall("./channel/item/guid")], [key])
            dashboard = (public / "index.html").read_text(encoding="utf-8")
            for name in ("permit-appearance-v1.js", "permit-ui-v1.css", "permit-ui-v1.js", "issued-dashboard-v1.js"):
                self.assertIn(f"assets/{name}", dashboard)
                source = Path(collect.__file__).with_name("dashboard-assets") / name
                self.assertEqual((public / "assets" / name).read_text(encoding="utf-8"), source.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
