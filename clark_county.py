"""Read the signed-out Clark County Accela issued-permit report."""

from datetime import datetime
from html import unescape
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from io import BytesIO
import re
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import (
    HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener,
)
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile


ORIGIN = "aca-prod.accela.com"
PREFIX = "/CLARKCO/"
PARAMETER_PATH = PREFIX + "Report/ReportParameter.aspx"
EXPORT_PATH = PREFIX + "Report/ShowReport.aspx"
REPORT_NAME = "Building Issued Permits - Accela"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_REPORT_BYTES = 16 * 1024 * 1024
MAX_WORKBOOK_BYTES = 128 * 1024 * 1024
DATE_FORMAT = "%m/%d/%Y"
SHEET_XML = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
XML = {"s": SHEET_XML}
HEADERS = (
    "Permit Type", "Project Number", "Issued Dt", "Square Footage", "Units",
    "Permit Value", "Full Address", "Owner", "Contractor", "Description",
)
SCOPE = {
    "Residential Building New": re.compile(
        r"^CONSTRUCT NEW (?:CUSTOM )?(?:SFR|SINGLE[- ]FAMILY "
        r"(?:HOME|DWELLING|RESIDENCE))\b"
    ),
    "Residential Building New SFR Tract Home": re.compile(
        r"^NEW (?:SFR|TOWNHOUSE) LOT \w+\b"
    ),
    "Commercial Building New": re.compile(
        r"^CONSTRUCT (?:NEW )?(?:\d+[- ]STORY )?"
        r"(?:WAREHOUSE BUILDING|HOTEL|OFFICE BUILDING|RETAIL BUILDING|"
        r"COMMERCIAL BUILDING)\b"
    ),
}


def verified_url(base, reference, expected_path=None):
    target = urljoin(base, unescape(reference))
    parts = urlsplit(target)
    if (
        parts.scheme != "https" or parts.netloc != ORIGIN
        or not parts.path.startswith(PREFIX)
        or expected_path and parts.path != expected_path
    ):
        raise RuntimeError("Clark County report returned an unexpected public link")
    return target


class CountyRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = verified_url(req.full_url, newurl)
        return super().redirect_request(req, fp, code, msg, headers, target)


class ReportForm(HTMLParser):
    def __init__(self):
        super().__init__()
        self.action = None
        self.fields = {}
        self.active = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.active = attrs.get("id") == "form1" and attrs.get("method", "").lower() == "post"
            if self.active:
                self.action = attrs.get("action")
        if tag == "input" and self.active and attrs.get("name"):
            if attrs.get("type") in {"hidden", "text"}:
                self.fields[attrs["name"]] = attrs.get("value", "")

    def handle_endtag(self, tag):
        if tag == "form":
            self.active = False


def report_bytes(source, start, end):
    if not 0 <= (end - start).days < 31:
        raise ValueError("Clark County report must cover between one and 31 days")
    source = verified_url(source, source, PREFIX + "Cap/CapHome.aspx")
    opener = build_opener(CountyRedirects(), HTTPCookieProcessor(CookieJar()))

    def read(url, expected, referrer=None, fields=None):
        headers = {"Referer": referrer} if referrer else {}
        body = urlencode(fields).encode() if fields is not None else None
        with opener.open(Request(url, data=body, headers=headers), timeout=45) as response:
            if response.headers.get_content_type() != expected:
                raise RuntimeError("Clark County returned an unexpected report content type")
            content = response.read(MAX_REPORT_BYTES + 1)
        if len(content) > MAX_REPORT_BYTES:
            raise RuntimeError("Clark County report exceeded its response size limit")
        return content if expected == XLSX_TYPE else content.decode("utf-8-sig")

    menu = read(source, "text/html")
    link = re.search(
        rf"{re.escape(REPORT_NAME)}</a>\s*'\],\['url','([^']+)'", menu
    )
    if not link:
        raise RuntimeError("Clark County's issued-permit report is missing from the guest menu")
    parameter = verified_url(source, link.group(1), PARAMETER_PATH)
    form = ReportForm()
    form.feed(read(parameter, "text/html", referrer=source))
    required = {"ACA_CS_FIELD", "__VIEWSTATE", "Date_892", "Date_893"}
    if not form.action or not required <= form.fields.keys():
        raise RuntimeError("Clark County's issued-permit date form changed")
    action = verified_url(parameter, form.action, PARAMETER_PATH)
    form.fields.update({
        "__EVENTTARGET": "btnSave",
        "__EVENTARGUMENT": "",
        "Date_892": start.strftime(DATE_FORMAT),
        "Date_893": end.strftime(DATE_FORMAT),
    })
    result = read(action, "text/html", referrer=parameter, fields=form.fields)
    export = re.search(r"""['"]([^'"]*ShowReport\.aspx[^'"]*)['"]""", result)
    if not export:
        raise RuntimeError("Clark County did not generate a public issued-permit export")
    target = verified_url(action, export.group(1), EXPORT_PATH)
    return read(target, XLSX_TYPE, referrer=action)


def workbook_rows(content, start, end):
    try:
        with ZipFile(BytesIO(content)) as workbook:
            if sum(member.file_size for member in workbook.infolist()) > MAX_WORKBOOK_BYTES:
                raise RuntimeError("Clark County workbook exceeded its expanded size limit")
            sheets = [
                name for name in workbook.namelist()
                if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)
            ]
            if len(sheets) != 1:
                raise RuntimeError("Clark County workbook must contain one issued-permit sheet")
            sheet = ET.fromstring(workbook.read(sheets[0]))
            shared = []
            if "xl/sharedStrings.xml" in workbook.namelist():
                shared = [
                    "".join(t.text or "" for t in node.findall(".//s:t", XML))
                    for node in ET.fromstring(workbook.read("xl/sharedStrings.xml"))
                ]
    except (BadZipFile, ET.ParseError) as error:
        raise RuntimeError("Clark County download could not be read as an issued-permit workbook") from error

    def cell_value(cell):
        kind = cell.get("t")
        if kind == "inlineStr":
            return "".join(text.text or "" for text in cell.findall(".//s:t", XML))
        value = cell.findtext("s:v", "", XML)
        if kind == "s":
            try:
                index = int(value)
                if index < 0:
                    raise IndexError(index)
                return shared[index]
            except (IndexError, ValueError) as error:
                raise RuntimeError("Clark County workbook has an invalid shared string") from error
        return value

    rows = []
    for row in sheet.findall("s:sheetData/s:row", XML):
        cells = {}
        for cell in row.findall("s:c", XML):
            column = re.match(r"[A-Z]+", cell.get("r", ""))
            if not column:
                raise RuntimeError("Clark County workbook has an invalid cell address")
            value = cell_value(cell).strip()
            if value:
                cells[column.group()] = value
        if cells:
            rows.append(cells)

    title = f"Building Issued Permits {start:{DATE_FORMAT}} to {end:{DATE_FORMAT}}"
    columns = "ABCDEFGHIJ"
    if (
        len(rows) < 2 or " ".join(rows[0].get("A", "").split()) != title
        or tuple(rows[1].get(column) for column in columns) != HEADERS
    ):
        raise RuntimeError("Clark County workbook has unexpected dates or permit columns")

    matched = []
    for cells in rows[2:]:
        raw = {name: cells.get(column, "") for column, name in zip(columns, HEADERS)}
        number = raw["Project Number"]
        issued = datetime.strptime(raw["Issued Dt"], DATE_FORMAT).date()
        if not number or not start <= issued <= end:
            raise RuntimeError("Clark County workbook contains a missing ID or out-of-window issue date")
        scope = SCOPE.get(raw["Permit Type"])
        if scope and scope.search(" ".join(raw["Description"].upper().split())):
            if not re.fullmatch(r"BD\d{2}-\d+", number):
                raise RuntimeError("A qualified Clark County building lacks its expected permit ID")
            matched.append(raw)
    return matched


def read_clark_county(config, start, end):
    source = config["source_url"]
    return [(row, source) for row in workbook_rows(report_bytes(source, start, end), start, end)]
