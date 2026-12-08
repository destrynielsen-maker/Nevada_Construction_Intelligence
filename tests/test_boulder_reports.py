from datetime import date, datetime, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import collect
from boulder_reports import HEADERS, parse_report


START, END = date(2026, 10, 1), date(2026, 10, 31)
ISSUED = {
    "A": "BD25-00001", "B": "Residential New - Multi-Family", "C": "New duplex", "D": "100 Sample St",
    "F": "ISSUED", "G": "46309.7", "H": "200000",
}
APPROVED = {**ISSUED, "A": "BD26-00002", "B": "Residential New - Production", "F": "APPROVED"}
WORKBOOK = '<workbook xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet r:id="rId1"/></sheets></workbook>'
RELATIONSHIPS = '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>'


def workbook(rows):
    sheet = ET.Element("worksheet")
    cells = ET.SubElement(sheet, "sheetData")
    for index, values in enumerate(rows, 1):
        row = ET.SubElement(cells, "row", r=str(index))
        for column, value in values.items():
            cell = ET.SubElement(row, "c", r=f"{column}{index}", t="inlineStr")
            ET.SubElement(ET.SubElement(cell, "is"), "t").text = value
    stream = BytesIO()
    with ZipFile(stream, "w") as book:
        book.writestr("xl/workbook.xml", WORKBOOK)
        book.writestr("xl/_rels/workbook.xml.rels", RELATIONSHIPS)
        book.writestr("xl/worksheets/sheet1.xml", ET.tostring(sheet))
    return stream.getvalue()


class BoulderTests(unittest.TestCase):
    def test_report_total_and_exact_issued_scope(self):
        footer = {"D": "2 Permits Issued for October 2026"}
        rows, total = parse_report(workbook([HEADERS, ISSUED, APPROVED, footer]), START, END)
        self.assertEqual(total, 2)
        self.assertEqual([(row["number"], row["issue_date"], row["category"]) for row in rows],
                         [("BD25-00001", "2026-10-14", "MULTIFAMILY")])
        for other, last in [(ISSUED, footer), (APPROVED, {"D": "3 Permits Issued for October 2026"}),
                            ({**APPROVED, "G": "2026-09-30"}, footer)]:
            with self.assertRaises(ValueError):
                parse_report(workbook([HEADERS, ISSUED, other, last]), START, END)

    def test_duplicate_pull_and_failed_register_preserve_history_and_rss(self):
        state = collect.load_json(Path("source.json"), {})
        config = next(source for source in collect.configured_sources(state) if source["issuer"] == "Boulder City")
        config = {**config, "controls": []}
        rows, _ = parse_report(workbook([HEADERS, ISSUED, {"D": "1 Permits Issued for October 2026"}]), START, END)
        official = "https://www.bcnv.org/Archive.aspx?ADID=123"
        result = ([(rows[0], official)], START, END, {"2026-10": 1})
        with TemporaryDirectory() as directory:
            data, public = Path(directory) / "data", Path(directory) / "public"

            def replay(day, **mock):
                now = datetime(2026, 12, day, 18, tzinfo=timezone.utc)
                with patch("collect.read_boulder_reports", **mock):
                    return collect.run(config, data, public, timestamp=now)

            first = replay(8, return_value=result)
            rss = (public / "feeds" / "multifamily.xml").read_bytes()
            second = replay(9, return_value=result)
            failed = replay(10, side_effect=OSError("Boulder City connection failed"))
            permits = collect.load_json(data / "permits.json", {})["permits"]
            self.assertEqual(len(permits), 1)
            self.assertEqual(permits[0]["revisions"], [])
            self.assertEqual(permits[0]["first_observed_at"], first["last_attempt_at"])
            self.assertEqual((public / "feeds" / "multifamily.xml").read_bytes(), rss)
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(failed["last_successful_refresh"], second["last_successful_refresh"])
            self.assertEqual(failed["official_report_issue_totals"], {"2026-10": 1})
            self.assertEqual(failed["coverage_end"], "2026-10-31")
