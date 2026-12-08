from datetime import date, datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

import collect
from elko_reports import ReportIndex, classification, parse_report


START, END = date(2026, 9, 1), date(2026, 9, 30)
SAMPLE_PAGE = """Elko County                  9/1/2026 THRU 9/30/2026
26-0101            8/19/2026    RESIDENTIAL               NEW SINGLE STORY SFD_FINISH               611 SPRING VALLEY           CONTRACTOR
                                                            BASEMENT_2ND STORY COVER DECK             PKWY
    PERMIT NO          PERMIT TYPE             DESCRIPTION                                   ISSUE DATE       VALUATION       SUBCONTRACTOR(S)
    26-0101            RESIDENTIAL             NEW SINGLE STORY SFD_FINISH                   9/10/2026        $436,855.42     Example Builder
                                               BASEMENT_2ND STORY COVER DECK
26-0102            8/19/2026    RESIDENTIAL               NEW ADDITION TO SFD                       121 SAMPLE ROAD            CONTRACTOR
    26-0102            RESIDENTIAL             NEW ADDITION TO SFD                           9/10/2026        $310.00        Example Builder
    GRAND TOTAL ISSUED: 2
"""


class ElkoTests(unittest.TestCase):
    def test_archive_uses_report_titles_in_the_correct_section(self):
        archive = ReportIndex("https://www.elkocountynv.net/your_services_2/document_center.php")
        archive.feed("""
            <h3>County Clerk</h3><h4>2026 Reports</h4><a href="/clerk.pdf">November 2026</a>
            <h3>Building &amp; Safety</h3><h4>2026 Reports<small>2 documents</small></h4>
            <a href="/September permits.pdf?t=1">September 2026</a>
            <a href="/Centers/Documents/Nov Report.pdf?t=2">November 2026</a>
            <h3>Road Department</h3><h4>2026 Reports</h4><a href="/road.pdf">October 2026</a>
        """)
        self.assertEqual(archive.reports, {
            START: "https://www.elkocountynv.net/September%20permits.pdf?t=1",
            date(2026, 11, 1): "https://www.elkocountynv.net/Centers/Documents/Nov%20Report.pdf?t=2",
        })

    def test_issued_total_address_and_scope_reconcile(self):
        records, total = parse_report([SAMPLE_PAGE], START, END)
        self.assertEqual(total, 2)
        self.assertEqual(len(records), 1)
        row, page = records[0]
        self.assertEqual((row["number"], row["issue_date"], row["address"], page),
                         ("26-0101", "2026-09-10", "611 SPRING VALLEY PKWY", 1))
        self.assertEqual(row["category"], "SINGLE_FAMILY")
        self.assertEqual(classification("COMMERICAL", "NEW 4196 SQ FT CAREGIVER RESIDENCE FOR BUSINESS"), "COMMERCIAL")
        self.assertIsNone(classification("COMMERICAL", "NEW 4866 SQ FT COMMERCIAL ATTACHED GARAGE"))
        for text in [SAMPLE_PAGE.replace("ISSUED: 2", "ISSUED: 3"),
                     SAMPLE_PAGE.replace("9/10/2026", "10/10/2026"),
                     SAMPLE_PAGE.replace("26-0102            8/19/2026", "26-0202            8/19/2026")]:
            with self.assertRaises(ValueError):
                parse_report([text], START, END)

    def test_repeat_and_source_failure_preserve_published_history(self):
        state = json.loads(Path("source.json").read_text(encoding="utf-8"))
        elko = state["additional_sources"][-1]
        config = {**elko, "controls": []}
        row = parse_report([SAMPLE_PAGE], START, END)[0][0][0]
        official = "https://www.elkocountynv.net/September%20permits.pdf?t=1#page=1"
        files = ([(row, official)], START, END, {"2026-09": 2})

        with TemporaryDirectory() as root:
            data, public = Path(root) / "data", Path(root) / "public"

            def run(day, **mock):
                now = datetime(2026, 12, day, 18, tzinfo=timezone.utc)
                with patch("collect.read_elko_reports", **mock):
                    return collect.run(config, data, public, timestamp=now)

            def guid_dates():
                items = ElementTree.parse(public / "feeds/new-construction.xml").findall("./channel/item")
                return [(item.findtext("guid"), item.findtext("pubDate")) for item in items]

            first = run(8, return_value=files)
            identities = guid_dates()
            second = run(9, return_value=files)
            failed = run(10, side_effect=OSError("county incomplete"))
            permits = collect.load_json(data / "permits.json", {})["permits"]
            self.assertEqual(len(permits), 1)
            self.assertFalse(permits[0]["revisions"])
            self.assertEqual(permits[0]["first_observed_at"], first["last_attempt_at"])
            self.assertEqual(len(identities), 1)
            self.assertEqual(guid_dates(), identities)
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(failed["last_successful_refresh"], second["last_successful_refresh"])
            self.assertEqual(failed["official_report_issue_totals"], {"2026-09": 2})
            self.assertEqual(failed["coverage_end"], "2026-09-30")
