"""Read Elko County's monthly issued building permit PDFs."""

from calendar import monthrange
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from io import BytesIO
import re
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

COUNTY_HOST = "www.elkocountynv.net"
DATE = r"\d{1,2}/\d{1,2}/20\d{2}"
PERMIT = r"\d{2}-\d{4}"
MONTH_TITLE = re.compile(r"([A-Za-z]+) (20\d{2})")
PERMIT_LINE = re.compile(rf"^\s*({PERMIT})\s{{2,}}(.*)")
DETAIL_LINE = re.compile(
    rf"^\s*({PERMIT})\s{{2,}}(.+?)\s{{2,}}(.*?)(?<!\d)({DATE})\s+"
    r"(\$[\d,]+\.\d{2})(?:\s{2,}(.*?))?\s*$"
)
EXCLUDED_WORK = re.compile(r"\b(?:as[ -]built|addition|duplex|model home|guest house|adu|foundation only)\b", re.I)
DETACHED = re.compile(r"^new\b.{0,65}\b(?:SFD|SFR|single[ -]family (?:dwelling|home|residence))\b", re.I)
COMMERCIAL = re.compile(r"^new\b.{0,85}\b(?:office building|caregiver residence for business)\b", re.I)
LAYOUT_CELL = re.compile(r"\S(?:.*?\S)?(?=\s{2,}|$)")
ROAD_SUFFIX = re.compile(r"(?:AVE(?:NUE)?|BLVD|CIR(?:CLE)?|CT|COURT|DR(?:IVE)?|HWY|LANE|LN|PKWY|PL(?:ACE)?|RD|ROAD|ST(?:REET)?|WAY)", re.I)


class ReportIndex(HTMLParser):
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.building = False
        self.year = None
        self.tag = None
        self.parts = []
        self.href = None
        self.reports = {}

    def handle_starttag(self, tag, attrs):
        if tag in {"h3", "h4"} or (tag == "a" and self.building and self.year):
            self.tag, self.parts = tag, []
            self.href = dict(attrs).get("href")

    def handle_data(self, data):
        if self.tag:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag != self.tag:
            return
        title = " ".join(" ".join(self.parts).split())
        self.tag = None
        if tag == "h3":
            self.building = bool(re.match(r"^Building & Safety\b", title, re.I))
            self.year = None
        elif tag == "h4":
            heading = re.match(r"^(20\d{2}) Reports\b", title, re.I)
            self.year = int(heading[1]) if self.building and heading else None
        elif (month := MONTH_TITLE.fullmatch(title)) and int(month[2]) == self.year and self.href:
            period = datetime.strptime(title, "%B %Y").date()
            url = urlsplit(urljoin(self.base, self.href))
            if url.scheme != "https" or url.netloc != COUNTY_HOST or not url.path.lower().endswith(".pdf"):
                raise ValueError(f"Unexpected Elko County monthly report link for {title}")
            link = urlunsplit((url.scheme, url.netloc, quote(url.path, safe="/%"), url.query, ""))
            if period in self.reports and self.reports[period] != link:
                raise ValueError(f"Conflicting Elko County reports for {title}")
            self.reports[period] = link


def document(url, request, maximum, pdf=False):
    with request(url) as response:
        final = urlsplit(response.geturl())
        county_cdn = (pdf and final.netloc == "cms2.revize.com" and
                      final.path.startswith("/revize/elkocounty/") and final.path.lower().endswith(".pdf"))
        if final.scheme != "https" or not (final.netloc == COUNTY_HOST or county_cdn):
            raise ValueError("Elko County document redirected outside the official host")
        data = response.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("Elko County document exceeded its size limit")
    return data


def classification(kind, description):
    description = description.replace("_", " ")
    if EXCLUDED_WORK.search(description):
        return None
    if kind == "RESIDENTIAL" and DETACHED.search(description):
        return "SINGLE_FAMILY"
    if kind in {"COMMERCIAL", "COMMERICAL"} and COMMERCIAL.search(description):
        return "COMMERCIAL"
    return None


def parse_report(pages, start, end):
    period_headers = set(re.findall(rf"({DATE})\s+THRU\s+({DATE})", "\n".join(pages), re.I))
    periods = {tuple(datetime.strptime(day, "%m/%d/%Y").date() for day in pair) for pair in period_headers}
    totals = re.findall(r"^\s*GRAND TOTAL ISSUED:\s*(\d+)\s*$", "\n".join(pages), re.M)
    if periods != {(start, end)} or len(totals) != 1:
        raise ValueError(f"Elko County report {start:%B %Y} has an unexpected period or grand total")
    parents, details = {}, {}
    for page, text in enumerate(pages, start=1):
        lines = text.splitlines()
        for index, line in enumerate(lines):
            entry = PERMIT_LINE.match(line)
            if not entry:
                continue
            number, fields = entry.groups()
            parts = re.split(r"\s{2,}", fields.strip())
            if re.fullmatch(DATE, parts[0]):
                if number in parents:
                    raise ValueError(f"Duplicate Elko County address row {number}")
                addresses = list(LAYOUT_CELL.finditer(line))
                address = parts[3] if len(parts) >= 4 else ""
                if address and len(addresses) >= 5 and index + 1 < len(lines):
                    address_column = addresses[4].start()
                    for cell in LAYOUT_CELL.finditer(lines[index + 1]):
                        if abs(cell.start() - address_column) <= 2 and ROAD_SUFFIX.fullmatch(cell[0]):
                            address += " " + cell[0]
                            break
                parents[number] = (parts[1] if len(parts) > 1 else "", address)
                continue
            match = DETAIL_LINE.match(line)
            if not match or number in details:
                raise ValueError(f"Unrecognized or duplicate Elko County issuance row {number}")
            _, kind, description, issued, valuation, contractor = match.groups()
            day = datetime.strptime(issued, "%m/%d/%Y").date()
            if not start <= day <= end:
                raise ValueError(f"Elko County issuance {number} is outside its official report month")
            for next_line in lines[index + 1:]:
                first = len(next_line) - len(next_line.lstrip())
                if not next_line.strip() or PERMIT_LINE.match(next_line) or first < match.start(3) - 2:
                    break
                continuation = next_line[match.start(3) - 2:match.start(4)].strip()
                if first < match.start(4) - 2 and continuation:
                    description += " " + continuation
                if contractor:
                    for cell in LAYOUT_CELL.finditer(next_line):
                        if abs(cell.start() - match.start(6)) <= 2:
                            contractor += " " + cell[0]
                            break
            description = " ".join(description.replace("_", " ").split())
            details[number] = (kind.strip(), description, day, valuation, contractor, page)

    if len(details) != int(totals[0]) or parents.keys() != details.keys():
        raise ValueError(f"Elko County {start:%B %Y} issued total did not reconcile: {len(details)} / {totals[0]}")

    records = []
    for number, (kind, description, day, valuation, contractor, page) in details.items():
        category = classification(kind, description)
        if not category:
            continue
        address_kind, address = parents[number]
        if address_kind != kind or not re.match(r"^\d+\b", address):
            raise ValueError(f"Elko County qualifying issuance {number} lacks a verified jobsite and type")
        records.append(({
            "number": number, "issue_date": day.isoformat(), "address": address,
            "description": description, "category": category, "valuation": valuation,
            "contractor": None if contractor == "Owner_Builder" else contractor,
            "status": "Issued",
        }, page))
    return records, len(details)


def read_elko_reports(config, as_of, request):
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    index_url = config["source_url"]
    archive = ReportIndex(index_url)
    archive.feed(document(index_url, request, 6_000_000).decode("utf-8-sig"))
    archive.close()
    months = sorted(month for month in archive.reports if month < as_of.replace(day=1))[-4:]
    if len(months) != 4 or any((current - timedelta(days=1)).replace(day=1) != previous
                               for previous, current in zip(months, months[1:])):
        raise ValueError("Elko County archive did not expose four consecutive complete monthly reports")

    results, counts = [], {}
    for period in months:
        url = archive.reports[period]
        end = period.replace(day=monthrange(period.year, period.month)[1])
        try:
            pdf = PdfReader(BytesIO(document(url, request, 10_000_000, pdf=True)))
            pages = [page.extract_text(extraction_mode="layout") for page in pdf.pages]
        except PyPdfError as exc:
            raise ValueError(f"Elko County report {period:%B %Y} could not be read as a PDF") from exc
        records, counts[period.strftime("%Y-%m")] = parse_report(pages, period, end)
        results.extend((row, f"{url}#page={page}") for row, page in records)
    return results, months[0], end, counts
