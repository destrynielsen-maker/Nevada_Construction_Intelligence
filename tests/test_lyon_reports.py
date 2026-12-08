from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import collect
from lyon_reports import ArchiveLinks, QUALIFYING_TYPES, page_rows


START = date(2026, 11, 1)
END = date(2026, 11, 30)
INDEX = "https://www.lyon-county.org/639/Building-Permit-Summary"
REPORT = "https://www.lyon-county.org/DocumentCenter/View/14517/November-2026"
LAYOUT = """
                                                                     Residential / Single Family -
26-1131   029-894-19   916 CHILLIWACK CT   MARK TWAIN   Repeats   11/17/2026
26-1129   029-894-26   902 CHILLIWACK CT   MARK TWAIN   Residential / Single Family -   11/17/2026
26-0752   018-271-10   2810 WINNEMUCCA ST   SILVER SPRINGS   Manufactured Home   11/23/2026
"""
PLAIN = "26-1131 26-1129 26-0752"


class LyonTests(unittest.TestCase):
    def test_wrapped_types_require_exact_repeat_and_reconcile_ids(self):
        rows = page_rows(LAYOUT, PLAIN, START, END)
        self.assertEqual(tuple(row["number"] for row in rows.values() if row["permit_type"] in QUALIFYING_TYPES),
                         ("26-1131",))
        for altered, plain in [(LAYOUT, "26-1131 26-1129"), (LAYOUT.replace("11/17/2026", "10/17/2026"), PLAIN),
                               (LAYOUT.replace("26-1129", "26-1131"), PLAIN)]:
            with self.assertRaises(ValueError):
                page_rows(altered, plain, START, END)

    def test_discovery_only_accepts_the_official_archive(self):
        official = ArchiveLinks(INDEX)
        official.feed('<a href="/DocumentCenter/View/14517/November-2026"><span>November 2026 Permits</span></a>')
        self.assertEqual(official.reports[START], REPORT)
        with self.assertRaises(ValueError):
            official.feed('<a href="https://other.example/14517">December 2026 Permits</a>')

    def test_failed_report_retains_history_health_and_rss_dates(self):
        state = collect.load_json(Path("source.json"), {})
        config = next(source for source in collect.configured_sources(state) if source["issuer"] == "Lyon County")
        config = {**config, "controls": []}
        row = page_rows(LAYOUT, PLAIN, START, END)["26-1131"]
        data_points = ([(row, REPORT + "#page=1")], START, END, {"2026-11": 3})
        with TemporaryDirectory() as directory:
            data, public = Path(directory) / "data", Path(directory) / "public"

            def replay(day, **mock):
                now = datetime(2026, 12, day, 18, tzinfo=timezone.utc)
                with patch("collect.read_lyon_reports", **mock):
                    return collect.run(config, data, public, timestamp=now)

            original = replay(8, return_value=data_points)
            rss = (public / "feeds" / "single-family.xml").read_bytes()
            repeated = replay(9, return_value=data_points)
            failed = replay(10, side_effect=OSError("Lyon County report unavailable"))
            rows = collect.load_json(data / "permits.json", {})["permits"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["first_observed_at"], original["last_attempt_at"])
            self.assertEqual(rows[0]["revisions"], [])
            self.assertEqual((public / "feeds" / "single-family.xml").read_bytes(), rss)
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(failed["last_successful_refresh"], repeated["last_successful_refresh"])
            self.assertEqual(failed["official_report_issue_totals"], {"2026-11": 3})
