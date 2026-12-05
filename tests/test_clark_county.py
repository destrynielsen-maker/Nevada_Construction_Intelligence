from datetime import date
from io import BytesIO
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from clark_county import HEADERS, SHEET_XML, workbook_rows


START = date(2026, 12, 1)
END = date(2026, 12, 5)


def workbook(records, title="Building Issued Permits\n12/01/2026 to 12/05/2026"):
    document = ET.Element(f"{{{SHEET_XML}}}worksheet")
    sheet = ET.SubElement(document, f"{{{SHEET_XML}}}sheetData")
    for number, values in enumerate(([title], HEADERS, *records), 1):
        row = ET.SubElement(sheet, f"{{{SHEET_XML}}}row")
        for column, value in zip("ABCDEFGHIJ", values):
            cell = ET.SubElement(row, f"{{{SHEET_XML}}}c", r=f"{column}{number}", t="inlineStr")
            inline = ET.SubElement(cell, f"{{{SHEET_XML}}}is")
            ET.SubElement(inline, f"{{{SHEET_XML}}}t").text = value
    content = BytesIO()
    with ZipFile(content, "w") as result:
        result.writestr("xl/worksheets/sheet1.xml", ET.tostring(document))
    return content.getvalue()


def report_row(permit, kind, scope, issued="12/04/2026"):
    return [kind, permit, issued, "", "", "", "", "", "", scope]


class ClarkCountyTests(unittest.TestCase):
    def test_explicit_principal_buildings_with_issue_dates(self):
        content = workbook([
            report_row("BD26-1", "Residential Building New SFR Tract Home", "NEW TOWNHOUSE LOT 4"),
            report_row("BD26-2", "Residential Building New", "CONSTRUCT NEW CUSTOM SFR WITH GRADING"),
            report_row("BD26-3", "Commercial Building New", "CONSTRUCT 18-STORY HOTEL PHASED PROJECT"),
            report_row("BD26-4", "Residential Building New", "CONSTRUCT NEW DETACHED GARAGE"),
            report_row("BD26-5", "Residential Building New", "CONSTRUCT DETACHED ACCESSORY LIVING QUARTERS"),
            report_row("BD26-6", "Commercial Building New", "CONSTRUCT NEW PARKING STRUCTURE"),
            report_row("BD26-7", "Residential Plumbing", "NEW TOWNHOUSE LOT 4"),
        ])
        rows = workbook_rows(content, START, END)
        self.assertEqual([row["Project Number"] for row in rows], ["BD26-1", "BD26-2", "BD26-3"])
        self.assertEqual({row["Issued Dt"] for row in rows}, {"12/04/2026"})

    def test_mismatched_report_window_and_out_of_window_row_fail(self):
        with self.assertRaisesRegex(RuntimeError, "unexpected dates"):
            workbook_rows(workbook([], title="Building Issued Permits"), START, END)
        with self.assertRaisesRegex(RuntimeError, "out-of-window issue date"):
            workbook_rows(workbook([
                report_row("BD26-1", "Residential Building New", "CONSTRUCT NEW CUSTOM SFR", "11/30/2026"),
            ]), START, END)
