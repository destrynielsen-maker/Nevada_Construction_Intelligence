"""Validate the reviewed Carson City planning calendar and action intake."""

from datetime import date, datetime
from html import escape
import re
from urllib.parse import parse_qs, urlsplit


ISSUER = "Carson City"
INDEX = "https://carsoncity.granicus.com/ViewPublisher.php?view_id=1"
EXPORT = "carson-city-planning"
STAGES = {
    "extension_approved": "Tentative map extension approved",
    "docket_reviewed": "Final map docketed. Board outcome unverified.",
    "hearing_scheduled": "Hearing scheduled in reviewed agenda",
}
FIELDS = ("key", "case_key", "project_key", "record_kind", "issuer", "case_id", "project_name", "meeting_date",
          "confirmed_action_date", "milestone", "site", "proposed_lots", "proposed_square_feet", "summary",
          "official_agenda_url", "official_evidence_url")


def verify_official_urls(agenda, document):
    agenda = urlsplit(agenda)
    document = urlsplit(document)
    query = parse_qs(agenda.query)
    if (
        any(url.scheme != "https" or url.netloc != "carsoncity.granicus.com" for url in (agenda, document))
        or agenda.path != "/AgendaViewer.php" or agenda.fragment or set(query) != {"view_id", "event_id"}
        or query["view_id"] != ["1"] or len(query["event_id"]) != 1 or not query["event_id"][0].isascii()
        or not query["event_id"][0].isdigit()
        or not re.fullmatch(r"/services/legistar/download/pdf/[0-9]+/[A-Za-z0-9_\-.]+\.pdf", document.path)
        or document.query or not re.fullmatch(r"page=[1-9][0-9]*", document.fragment)
    ):
        raise ValueError("Official Carson City agenda and exact PDF page required")


def verified_snapshot(intake):
    checked = datetime.fromisoformat(intake["reviewed_at"])
    if intake["issuer"] != ISSUER or checked.tzinfo is None:
        raise ValueError("Issuer and dated Carson City review required")
    rows = {}
    for case in intake["cases"]:
        stage = case["stage"]
        number = case["case_id"]
        meeting = date.fromisoformat(case["meeting_date"])
        project = case["project_id"]
        lots, area = (case.get(field) for field in ("proposed_lots", "proposed_square_feet"))
        if (
            stage not in STAGES or not re.fullmatch(r"(?:SUB|LU)-[0-9]{4}-[0-9]+", number)
            or (meeting > checked.date()) != (stage == "hearing_scheduled")
            or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", project)
            or any(not case[field].strip() for field in ("project_name", "site", "summary"))
            or any(value is not None and (type(value) is not int or value < 1) for value in (lots, area))
            or not re.fullmatch(r"[0-9a-f]{64}", case["official_pdf_sha256"])
        ):
            raise ValueError(f"Invalid planning stage or fields for {number}")
        agenda, evidence = case["official_agenda_url"], case["official_evidence_url"]
        verify_official_urls(agenda, evidence)
        case_key = f"NV:CARSON CITY:PLANNING:{number}"
        key = f"{case_key}:{meeting}:{stage}"
        row = dict(
            key=key, case_key=case_key, project_key=f"NV:CARSON CITY:PROJECT:{project}",
            record_kind="planning", issuer=ISSUER, case_id=number, project_name=case["project_name"],
            meeting_date=meeting.isoformat(), confirmed_action_date=meeting.isoformat() if stage == "extension_approved" else None,
            milestone=STAGES[stage], site=case["site"], proposed_lots=lots, proposed_square_feet=area, summary=case["summary"],
            official_agenda_url=agenda, official_evidence_url=evidence, official_pdf_sha256=case["official_pdf_sha256"],
        )
        if key in rows and rows[key] != row:
            raise ValueError(f"Conflicting Carson City planning observation {key}")
        rows[key] = row
    observations = sorted(rows.values(), key=lambda row: (row["meeting_date"], row["key"]), reverse=True)
    latest_confirmed = max((r["confirmed_action_date"] for r in observations if r["confirmed_action_date"]), default=None)
    scheduled = min((r["meeting_date"] for r in observations if r["meeting_date"] > checked.date().isoformat()), default=None)
    latest_reviewed = max((r["meeting_date"] for r in observations if r["meeting_date"] <= checked.date().isoformat()), default=None)
    return dict(
        schema_version=1, issuer=ISSUER, record_kind="planning", source_url=INDEX, reviewed_at=checked.isoformat(),
        scope="Selected Board and Planning Commission records for subdivision and construction-related proposals.",
        source_health=dict(status="manual", latest_official_record_date=latest_confirmed,
                           latest_reviewed_past_meeting_date=latest_reviewed, next_scheduled_hearing_date=scheduled,
                           case_count=len({row["case_key"] for row in observations}),
                           project_count=len({row["project_key"] for row in observations}), observation_count=len(observations)),
        observations=observations,
    )


def render_reader(snapshot):
    columns = (("case_id", "Case"), ("meeting_date", "Meeting date"), ("milestone", "Planning stage"),
               ("project_name", "Project"), ("site", "Site"), ("summary", "Scope"))
    rows = []
    for row in snapshot["observations"]:
        cells = "".join(f'<td data-label="{label}">{escape(row[field])}</td>' for field, label in columns)
        rows.append(f'<tr>{cells}<td><a href="{escape(row["official_agenda_url"])}">Official agenda</a> · '
                    f'<a href="{escape(row["official_evidence_url"])}">Official evidence</a></td></tr>')
    headers = "".join(f"<th>{label}</th>" for _, label in columns)
    checked = snapshot["reviewed_at"][:10]
    confirmed = snapshot["source_health"]["latest_official_record_date"] or "None verified"
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Carson City planning activity</title>'
        '<style>body{max-width:76rem;margin:1rem auto;padding:0 1rem;font:1rem/1.5 system-ui;color-scheme:light dark}'
        'table{width:100%;border-collapse:collapse;overflow-wrap:anywhere}th,td{text-align:left;padding:.5rem;border-bottom:1px solid GrayText}'
        '@media(max-width:52rem){table,tbody,tr,td{display:block}'
        'thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}'
        'td{border:0;padding:.16rem 0}td[data-label]::before{content:attr(data-label) " · ";font-weight:bold}'
        'tr{border-top:1px solid GrayText;padding:.5rem 0}}</style>'
        '<h1>Carson City planning activity</h1>'
        f'<p>Reviewed {escape(checked)}. Latest confirmed Board action {escape(confirmed)}. {escape(snapshot["scope"])}</p>'
        '<p>Agenda entries report a docket or scheduled hearing. Lot and square-foot figures describe the proposed work.</p>'
        f'<p><a href="{EXPORT}.csv">CSV</a> · <a href="{EXPORT}.json">JSON and source health</a> · '
        f'<a href="{INDEX}">City meeting archive</a></p>'
        f'<table><thead><tr>{headers}<th>Evidence</th></tr></thead><tbody>{"".join(rows)}</tbody></table></html>\n'
    )
