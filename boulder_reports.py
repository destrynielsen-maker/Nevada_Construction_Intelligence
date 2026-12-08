"""Read Boulder City's monthly building permit registers."""

from calendar import monthrange
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from io import BytesIO
import re
from urllib.parse import parse_qs, urljoin, urlsplit
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile


ARCHIVE_LABEL = re.compile(r"Monthly Building Permit Report_(\d{2})_([A-Za-z]+ 20\d{2}) \(Excel\)", re.I)
TOTAL_LABEL = re.compile(r"(\d+) Permits Issued for ([A-Za-z]+ 20\d{2})", re.I)
NUMBER = re.compile(r"BD\d{2}-\d{5}")
HEADERS = {
    "A": "Permit Number", "B": "Permit Type", "C": "Permit Name", "D": "Location",
    "F": "Status", "G": "Date Issued", "H": "Project Valuation",
}
CATEGORIES = {
    "Residential New - Production": "SINGLE_FAMILY", "Residential New - SFR": "SINGLE_FAMILY",
    "Residential New - Multi-Family": "MULTIFAMILY",
}


def report_id(url):
    location = urlsplit(url)
    if location.scheme == "https" and location.netloc in {"www.bcnv.org", "bcnv.org"}:
        if location.path == "/Archive.aspx":
            ids = parse_qs(location.query).get("ADID", [])
            if len(ids) == 1 and ids[0].isdigit():
                return ids[0]
        match = re.fullmatch(r"/ArchiveCenter/ViewFile/Item/(\d+)", location.path)
        if match:
            return match[1]
    return None


class ArchiveLinks(HTMLParser):
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.anchor = None
        self.reports = {}

    def handle_starttag(self, tag, attributes):
        if tag == "a":
            self.anchor = (dict(attributes).get("href", ""), [])

    def handle_data(self, data):
        if self.anchor:
            self.anchor[1].append(data)

    def handle_endtag(self, tag):
        if tag != "a" or not self.anchor:
            return
        href, parts = self.anchor
        self.anchor = None
        label = ARCHIVE_LABEL.fullmatch(" ".join("".join(parts).split()))
        if not label:
            return
        period = datetime.strptime(label[2], "%B %Y").date()
        source = urljoin(self.base, href)
        if period.month != int(label[1]) or not report_id(source):
            raise ValueError(f"Invalid Boulder City archive entry for {period:%B %Y}")
        if self.reports.setdefault(period, source) != source:
            raise ValueError(f"Conflicting Boulder City archive entries for {period:%B %Y}")


def download(url, request, index=False):
    with request(url) as response:
        final = urlsplit(response.geturl())
        if index:
            valid = (final.scheme == "https" and final.netloc in {"www.bcnv.org", "bcnv.org"}
                     and final.path == "/Archive.aspx" and parse_qs(final.query).get("AMID") == ["37"])
        else:
            valid = report_id(response.geturl()) == report_id(url) and report_id(url) is not None
        if not valid:
            raise ValueError("Boulder City download redirected outside its official archive")
        contents = response.read(2_000_001)
    if len(contents) > 2_000_000:
        raise ValueError("Boulder City archive download exceeds its size limit")
    return contents


def xml_part(book, path):
    if book.getinfo(path).file_size > 4_000_000:
        raise ValueError(f"Boulder City workbook part exceeds its limit: {path}")
    return ET.fromstring(book.read(path))


def sheet_rows(payload):
    with ZipFile(BytesIO(payload)) as book:
        workbook = xml_part(book, "xl/workbook.xml")
        sheets = workbook.findall("{*}sheets/{*}sheet")
        if len(sheets) != 1:
            raise ValueError("Expected one Boulder City issued-register worksheet")
        relation = sheets[0].get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        relations = xml_part(book, "xl/_rels/workbook.xml.rels")
        paths = [item.get("Target", "").lstrip("/") for item in relations if item.get("Id") == relation]
        if len(paths) != 1 or not re.fullmatch(r"(?:xl/)?worksheets/[^/]+\.xml", paths[0]):
            raise ValueError("Unexpected Boulder City workbook worksheet path")
        sheet = xml_part(book, paths[0] if paths[0].startswith("xl/") else f"xl/{paths[0]}")
        strings = (xml_part(book, "xl/sharedStrings.xml") if "xl/sharedStrings.xml" in book.namelist() else [])
        shared = ["".join(node.text or "" for node in item.iterfind(".//{*}t")) for item in strings]
        settings = workbook.find("{*}workbookPr")
        epoch = date(1904, 1, 1) if settings is not None and settings.get("date1904") in {"1", "true"} else date(1899, 12, 30)

    def read_value(cell):
        kind = cell.get("t")
        value = cell.findtext("{*}v", "")
        if kind == "s" and value:
            value = shared[int(value)]
        if kind == "inlineStr":
            value = "".join(node.text or "" for node in cell.iterfind(".//{*}t"))
        return " ".join(value.split())

    rows = [
        {re.sub(r"\d+$", "", cell.get("r", "")): read_value(cell) for cell in row.findall("{*}c")}
        for row in sheet.findall("{*}sheetData/{*}row")
    ]
    return rows, epoch


def issue_date(value, epoch):
    if re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]+)?", value):
        return epoch + timedelta(days=int(value.split(".")[0]))
    if "/" in value:
        return datetime.strptime(value, "%m/%d/%Y").date()
    return date.fromisoformat(value)


def parse_report(payload, start, end):
    try:
        rows, epoch = sheet_rows(payload)
    except (BadZipFile, ET.ParseError, KeyError, IndexError, OverflowError) as failure:
        raise ValueError(f"Boulder City {start:%B %Y} is not a readable Excel register") from failure
    if not rows or any(rows[0].get(column) != title for column, title in HEADERS.items()):
        raise ValueError(f"Boulder City {start:%B %Y} permit headers changed")

    included, all_numbers, totals = [], set(), []
    for row in rows[1:]:
        number = row.get("A", "")
        if not number:
            if total := TOTAL_LABEL.fullmatch(row.get("D", "")):
                totals.append(total)
            elif any(row.values()):
                raise ValueError(f"Boulder City {start:%B %Y} contains a row without a permit ID")
            continue
        if not NUMBER.fullmatch(number) or number in all_numbers:
            raise ValueError(f"Invalid or duplicate Boulder City permit ID {number}")
        all_numbers.add(number)
        issued = issue_date(row.get("G", ""), epoch)
        if not start <= issued <= end:
            raise ValueError(f"Boulder City row {number} falls outside the named report period")
        status = row.get("F", "")
        if not status:
            raise ValueError(f"Boulder City row {number} has no source status")
        category = CATEGORIES.get(row.get("B"))
        if status != "ISSUED" or not category:
            continue
        address, description = row.get("D", ""), row.get("C", "")
        if not re.match(r"^\d+\b", address) or not description:
            raise ValueError(f"Boulder City qualifying row {number} lacks a jobsite or work description")
        included.append({
            "number": number, "issue_date": issued.isoformat(), "address": address,
            "description": description, "permit_type": row["B"], "status": status,
            "category": category, "valuation": row.get("H", ""),
        })

    if (len(totals) != 1 or int(totals[0][1]) != len(all_numbers)
            or datetime.strptime(totals[0][2], "%B %Y").date() != start):
        raise ValueError(f"Boulder City {start:%B %Y} report total did not reconcile: {len(all_numbers)} rows")
    return included, len(all_numbers)


def read_boulder_reports(config, as_of, request):
    index = config["source_url"]
    archive = ArchiveLinks(index)
    archive.feed(download(index, request, index=True).decode("utf-8-sig"))
    archive.close()
    months = sorted(period for period in archive.reports if period < as_of.replace(day=1))[-2:]
    if len(months) != 2 or (months[-1] - timedelta(days=1)).replace(day=1) != months[0]:
        raise ValueError("Boulder City archive did not expose two consecutive complete monthly registers")

    records, counts = [], {}
    for period in months:
        source = archive.reports[period]
        end = period.replace(day=monthrange(period.year, period.month)[1])
        rows, count = parse_report(download(source, request), period, end)
        records.extend((row, source) for row in rows)
        counts[period.strftime("%Y-%m")] = count
    return records, months[0], end, counts
