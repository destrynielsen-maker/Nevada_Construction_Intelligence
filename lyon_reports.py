"""Read Lyon County's published monthly issued permit registers."""

from calendar import monthrange
from datetime import datetime, timedelta
from html.parser import HTMLParser
from io import BytesIO
import re
from time import sleep
from urllib.parse import urljoin, urlsplit


HOST = "www.lyon-county.org"
INDEX_PATH = "/639/Building-Permit-Summary"
REPORT_PATH = re.compile(r"/DocumentCenter/View/([1-9]\d*)(?:/[^/]+)?")
LABEL = re.compile(r"([A-Za-z]+ 20\d{2}) Permits", re.I)
PERMIT = re.compile(r"\d{2}-\d{4}")
PARCEL = re.compile(r"\d{3}-\d{3}-\d{2}")
HEADER = ("Permit #", "Parcel ID", "Address", "City", "Permit Type", "Issued Date")
QUALIFYING_TYPES = {
    "Residential / Single Family - New Const.",
    "Residential / Single Family - Repeats",
}


def document_id(url):
    location = urlsplit(url)
    match = REPORT_PATH.fullmatch(location.path)
    if location.scheme == "https" and location.netloc == HOST and match:
        return match[1]
    return None


class ArchiveLinks(HTMLParser):
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.link = None
        self.reports = {}

    def handle_starttag(self, tag, attributes):
        if tag == "a":
            self.link = (dict(attributes).get("href", ""), [])

    def handle_data(self, value):
        if self.link:
            self.link[1].append(value)

    def handle_endtag(self, tag):
        if tag != "a" or not self.link:
            return
        href, title = self.link
        self.link = None
        if match := LABEL.fullmatch(" ".join("".join(title).split())):
            source = urljoin(self.base, href)
            period = datetime.strptime(match[1], "%B %Y").date()
            if not document_id(source):
                raise ValueError(f"Lyon County report is outside the official archive: {period:%B %Y}")
            if self.reports.setdefault(period, source) != source:
                raise ValueError(f"Conflicting Lyon County reports for {period:%B %Y}")


def download(url, request, report=False):
    with request(url) as response:
        actual = response.geturl()
        target = urlsplit(actual)
        valid = (
            document_id(url) is not None and document_id(actual) == document_id(url)
            if report else target.scheme == "https" and target.netloc == HOST and target.path == INDEX_PATH
        )
        if not valid:
            raise ValueError("Lyon County download left the official published route")
        data = response.read(2_000_001)
    if len(data) > 2_000_000:
        raise ValueError("Lyon County document exceeds its size limit")
    return data


def page_rows(layout, plain, start, end):
    indexed = {}
    previous = ""
    for line in layout.splitlines():
        fields = re.split(r"\s{2,}", line.strip())
        if not PERMIT.fullmatch(fields[0]):
            previous = line
            continue
        if len(fields) != len(HEADER):
            raise ValueError(f"Lyon County row {fields[0]} no longer has the expected six columns")
        number, parcel, address, community, work, date = fields
        issued = datetime.strptime(date, "%m/%d/%Y").date()
        if number in indexed or not PARCEL.fullmatch(parcel) or not start <= issued <= end:
            raise ValueError(f"Lyon County row {number} has a duplicate ID or an invalid parcel or issue date")

        # A wrapped work type can begin above its row because the other cells are bottom-aligned.
        if work in {"Repeats", "New Const."} and previous.strip() == "Residential / Single Family -":
            work = f"{previous.strip()} {work}"
        indexed[number] = {
            "number": number, "issue_date": issued.isoformat(), "address": address,
            "city": community.title(), "permit_type": work,
        }
        previous = line
    if not indexed or set(indexed) != set(re.findall(r"\b\d{2}-\d{4}\b", plain)):
        raise ValueError("Lyon County permit IDs do not reconcile between PDF text representations")
    return indexed


def parse_report(payload, start, end):
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    if not payload.startswith(b"%PDF-"):
        raise ValueError("Lyon County did not return a PDF report")
    try:
        report = PdfReader(BytesIO(payload))
        pages = [(page.extract_text(extraction_mode="layout"), page.extract_text()) for page in report.pages]
    except PyPdfError as failure:
        raise ValueError("Lyon County report could not be read") from failure
    if not pages or len(pages) > 20:
        raise ValueError(f"Unexpected Lyon County report page count for {start:%B %Y}")
    header = next((line for line in pages[0][0].splitlines() if line.strip()), "")
    if tuple(re.split(r"\s{2,}", header.strip())) != HEADER:
        raise ValueError(f"Lyon County monthly issued report columns changed for {start:%B %Y}")

    selected, ids, per_page = [], set(), []
    for page, (layout, plain) in enumerate(pages, 1):
        rows = page_rows(layout, plain, start, end)
        if ids.intersection(rows):
            raise ValueError(f"Repeated Lyon County permit IDs across pages for {start:%B %Y}")
        ids.update(rows)
        per_page.append(len(rows))
        for row in rows.values():
            if row["permit_type"] not in QUALIFYING_TYPES:
                continue
            if not re.match(r"^\d+\b", row["address"]) or not row["city"]:
                raise ValueError(f"Lyon County qualifying permit {row['number']} lacks a jobsite")
            selected.append((row, page))
    return selected, per_page


def read_lyon_reports(config, as_of, request):
    index = config["source_url"]
    archive = ArchiveLinks(index)
    archive.feed(download(index, request).decode("utf-8-sig"))
    archive.close()
    months = sorted(month for month in archive.reports if month < as_of.replace(day=1))[-2:]
    if len(months) != 2 or (months[-1] - timedelta(days=1)).replace(day=1) != months[0]:
        raise ValueError("Lyon County archive did not list two consecutive complete monthly reports")

    results, counts = [], {}
    for month in months:
        # The county publishes a ten-second crawl delay for this site.
        sleep(10)
        url = archive.reports[month]
        end = month.replace(day=monthrange(month.year, month.month)[1])
        rows, per_page = parse_report(download(url, request, report=True), month, end)
        results.extend((row, f"{url}#page={page}") for row, page in rows)
        counts[month.strftime("%Y-%m")] = sum(per_page)
    return results, months[0], end, counts
