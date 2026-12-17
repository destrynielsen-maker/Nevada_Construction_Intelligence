"""Collect and publish the verified issued-building scope in source.json."""

import argparse
import csv
from datetime import date, datetime, time, timedelta, timezone
from email.utils import format_datetime
from html import escape
import io
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

import carson_planning
from boulder_reports import read_boulder_reports
from elko_reports import read_elko_reports
from lyon_reports import read_lyon_reports


USER_AGENT = "Construction Intelligence public building permit collector"
FORMULA_PREFIXES = ("=", "+", "-", "@", "＝", "＋", "－", "＠")
FEEDS = {
    "new-construction": None,
    "single-family": "SINGLE_FAMILY",
    "multifamily": "MULTIFAMILY",
    "commercial": "COMMERCIAL",
    "top-opportunities": None,
}
OPTIONAL_FIELDS = (
    "address", "project_name", "description", "permit_type", "source_status",
    "contractor", "valuation", "units", "city", "county",
)
PERMIT_FIELDS = (
    "key", "state", "jurisdiction", "issuer", "permit_number", "permit_id",
    "record_kind", "stage", "issue_date", "issued_date", "issued_flag",
    "classification", *OPTIONAL_FIELDS, "source_name", "source_url",
    "first_observed_at", "last_observed_at", "revisions",
)
HEALTH_FIELDS = (
    "state", "issuer", "record_kind", "source_name", "source_url", "status",
    "freshness", "last_attempt_at", "last_successful_refresh",
    "latest_official_record_date", "latest_collected_record_date",
    "coverage_start", "coverage_end", "collected_count", "retained_count",
    "limitation",
)


def request(url):
    return urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=45)


def write_text(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
    ) as target:
        target.write(value)
        temp = Path(target.name)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def load_json(path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8-sig"))
    return default


def dump_json(path, value):
    write_text(path, json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def csv_cell(value):
    if isinstance(value, (bool, list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(FORMULA_PREFIXES)
    ):
        return "'" + value
    return value


def write_csv(path, fields, rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({field: csv_cell(row.get(field)) for field in fields})
    write_text(path, stream.getvalue())


def write_csv_reader(path, title):
    content = path.read_text(encoding="utf-8")
    write_text(path.with_suffix(".csv.html"), (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        f'<title>{escape(title)}</title><h1>{escape(title)}</h1>'
        f'<p><a href="{escape(path.name)}">Download the original CSV</a></p>'
        f'<pre>{escape(content, quote=False)}</pre></html>\n'
    ))


def source_timezone(config):
    if "date_utc_offset_minutes" in config:
        return timezone(timedelta(minutes=config["date_utc_offset_minutes"]))
    return ZoneInfo(config["date_timezone"]) if config.get("date_timezone") else timezone.utc


def official_date(value, config, civil_timezone):
    if value in ("", None):
        return None
    date_format = config.get("date_format", "iso")
    if date_format == "epoch_ms":
        return datetime.fromtimestamp(int(value) / 1000, civil_timezone).date()
    if date_format == "epoch_ms_utc_date":
        encoded = int(value)
        if encoded % 86_400_000:
            raise ValueError("Official date-only value is not encoded at UTC midnight")
        return datetime.fromtimestamp(encoded / 1000, timezone.utc).date()
    if date_format == "iso":
        return date.fromisoformat(str(value).strip()[:10])
    return datetime.strptime(str(value).strip(), date_format).date()


def configured_fields(config):
    return sorted(set(filter(None, [
        config["id_field"],
        config["date_field"],
        config.get("oid_field"),
        config.get("classification_field"),
        *config.get("fields", {}).values(),
        *config.get("filter_values", {}),
        *config.get("filter_pair", {}).get("fields", []),
        *config.get("include_patterns", {}),
        *config.get("exclude_patterns", {}),
        *config.get("address_parts", []),
    ])))


def arcgis(source, **params):
    url = f"{source.rstrip('/')}/query?{urlencode({'f': 'json', **params})}"
    with request(url) as response:
        result = json.load(response)
    if "error" in result:
        message = result["error"].get("message", "unknown error")
        raise RuntimeError(f"ArcGIS returned an error: {message}")
    return result


def read_arcgis(config, start, end):
    source = config["source_url"]
    date_field, id_field, oid_field = (
        config["date_field"], config["id_field"], config["oid_field"]
    )
    stop = end + timedelta(days=1)
    scope = config.get("where", "1=1")
    where = (
        f"({scope}) AND {id_field} IS NOT NULL"
        f" AND {date_field} >= TIMESTAMP '{start} 00:00:00'"
        f" AND {date_field} < TIMESTAMP '{stop} 00:00:00'"
    )
    limit = config.get("page_size", 500)
    fields = set(configured_fields(config))
    if config.get("reviewed_situs"):
        # Check the City application and parcel without changing historical evidence URLs.
        fields.update(("APBLDGKEY", "PRCLID", "WORKTYPE"))
    count = arcgis(source, where=where, returnCountOnly="true")["count"]
    records = []
    for offset in range(0, count, limit):
        result = arcgis(
            source, where=where, returnGeometry="false",
            outFields=",".join(sorted(fields)),
            orderByFields=f"{oid_field} ASC", resultOffset=offset, resultRecordCount=limit,
        )
        page = [feature["attributes"] for feature in result["features"]]
        if len(page) != min(limit, count - offset):
            raise RuntimeError(f"ArcGIS page at offset {offset} has unexpected length")
        filters = config.get("filter_values", {})
        if any(row[field] not in allowed for row in page for field, allowed in filters.items()):
            raise RuntimeError("ArcGIS returned a row outside the configured source scope")
        pair = config.get("filter_pair")
        if pair:
            primary, secondary = pair["fields"]
            allowed = pair["allowed"]
            if any(row[secondary] not in allowed.get(row[primary], []) for row in page):
                raise RuntimeError("ArcGIS returned a row outside the configured source scope")
        records.extend(page)
    oids = [row[oid_field] for row in records]
    if len(set(oids)) != count or any(oid is None for oid in oids):
        raise RuntimeError("ArcGIS object identifiers did not reconcile to the count")
    if arcgis(source, where=where, returnCountOnly="true")["count"] != count:
        raise RuntimeError("ArcGIS count changed during pagination")
    return [(record, source) for record in records]


def read_csv(config, start, end):
    template = config["source_url"]
    urls = (
        [template.format(year=year) for year in range(start.year, end.year + 1)]
        if "{year}" in template else [template]
    )
    expected = set(configured_fields(config))
    filters = config.get("filter_values", {})
    include = {field: re.compile(pattern) for field, pattern in config.get("include_patterns", {}).items()}
    exclude = {field: re.compile(pattern) for field, pattern in config.get("exclude_patterns", {}).items()}
    records = []
    for url in urls:
        with request(url) as response, io.TextIOWrapper(
            response, encoding="utf-8-sig", newline=""
        ) as stream:
            reader = csv.DictReader(stream, strict=True)
            missing = expected - set(reader.fieldnames or [])
            if missing:
                raise RuntimeError(f"Official CSV is missing fields: {', '.join(sorted(missing))}")
            records.extend(
                (row, url) for row in reader
                if all((row[field] or "").strip() in values for field, values in filters.items())
                and all(regex.search(row[field] or "") for field, regex in include.items())
                and not any(regex.search(row[field] or "") for field, regex in exclude.items())
            )
    return records


def detail_url(config, link, number):
    if config["adapter"] != "arcgis":
        return link
    safe_number = number.replace("'", "''")
    params = {
        "f": "pjson",
        "where": f"{config['id_field']} = '{safe_number}'",
        "outFields": ",".join(configured_fields(config)),
        "returnGeometry": "false",
    }
    return f"{link.rstrip('/')}/query?{urlencode(params)}"


def usable(value):
    return value.strip() or None if isinstance(value, str) else value


def optional_number(value, kind):
    if value is None:
        return None
    number = float(str(value).replace(",", "").replace("$", "").strip())
    if kind == "valuation":
        return number
    if not number.is_integer():
        raise ValueError("Official dwelling unit count is not an integer")
    return int(number)


def normalize(config, source, row, issued):
    number = usable(row[config["id_field"]])
    if number is None:
        raise RuntimeError("A qualified record has no official permit identifier")
    number = str(number)
    issuer, state = config["issuer"], config["state"]
    date_iso = issued.isoformat()
    mapped = {name: usable(row[column]) for name, column in config.get("fields", {}).items()}
    facts = {field: mapped.get(field) for field in OPTIONAL_FIELDS}
    if not facts["address"] and config.get("address_parts"):
        parts = [usable(row[column]) for column in config["address_parts"]]
        facts["address"] = " ".join(str(part) for part in parts if part) or None
    for field in ("valuation", "units"):
        facts[field] = optional_number(facts[field], field)
    facts["city"] = facts["city"] or config.get("city")
    facts["county"] = facts["county"] or config.get("county")
    cl_field = config.get("classification_field")
    cl_value = usable(row[cl_field]) if cl_field else None
    classification = config.get("classification_by_value", {}).get(
        cl_value, config.get("classification_fallback")
    )
    return {
        "key": f"{state}:{issuer.upper()}:{number.upper()}",
        "state": state,
        "jurisdiction": issuer,
        "issuer": issuer,
        "permit_number": number,
        "permit_id": number,
        "record_kind": "building_permit",
        "stage": "issued",
        "issue_date": date_iso,
        "issued_date": date_iso,
        "issued_flag": True,
        "classification": classification,
        **facts,
        "source_name": config["attribution"],
        "source_url": detail_url(config, source, number),
    }


def pull(config, start, end, civil_timezone, records=None):
    readers = {"arcgis": read_arcgis, "csv": read_csv}
    if records is None:
        records = readers[config["adapter"]](config, start, end)
    accepted = {}
    reviews = config.get("reviewed_situs", {})
    confirmed = set()
    for raw, source in records:
        issued = official_date(raw[config["date_field"]], config, civil_timezone)
        if issued is None or not start <= issued <= end:
            continue
        normalized = normalize(config, source, raw, issued)
        key = normalized["key"]
        if key in reviews:
            review = reviews[key]
            # Only a documented change of street number on the same legal lot
            # may be reconciled. Require current evidence from the City itself.
            if (raw["APBLDGKEY"] != review["application"] or raw["PRCLID"] != review["parcel"]
                    or raw["WORKTYPE"] != "ProdHome" or raw["APTYPE"] != "SFDTract"
                    or normalized["issue_date"] != review["issue_date"]
                    or normalized["description"] != review["legal_description"]
                    or normalized["address"] not in (review["previous"], review["current"])):
                raise RuntimeError(f"Official rows disagree with the reviewed jobsite for {key}")
            if normalized["address"] == review["current"]:
                confirmed.add(key)
            normalized["address"] = review["current"]
        if key in accepted and accepted[key] != normalized:
            raise RuntimeError(f"Conflicting official rows for {key}")
        accepted[key] = normalized
    missing = sorted((reviews.keys() & accepted.keys()) - confirmed)
    if missing:
        raise RuntimeError(f"Missing City confirmation of reviewed addresses for {', '.join(missing)}")
    return accepted


def check_controls(config, collected, start, end):
    for control in config.get("controls", [config["control"]] if "control" in config else []):
        issue = date.fromisoformat(control["date"])
        if start <= issue <= end:
            key = f"{config['state']}:{config['issuer'].upper()}:{control['id'].upper()}"
            if collected.get(key, {}).get("issue_date") != control["date"]:
                raise RuntimeError(f"Official source control {key} did not match its issue date")
    excluded = set(config.get("excluded_ids", []))
    if excluded.intersection(permit["permit_id"] for permit in collected.values()):
        raise RuntimeError("A source control that should be excluded passed the filter")


def merge_history(retained, collected, observed_at):
    history = dict(retained)
    for key, row in collected.items():
        old = history.get(key, {})
        revisions = list(old.get("revisions", []))
        changes = {
            field: {"previous_value": old.get(field), "new_value": value}
            for field, value in row.items()
            if old and old.get(field) != value
        }
        if changes:
            revisions.append({"observed_at": observed_at, "fields": changes})
        history[key] = {
            **row,
            "first_observed_at": old.get("first_observed_at") or observed_at,
            "last_observed_at": observed_at,
            "revisions": revisions,
        }
    return history


def latest(rows):
    return max((row["issue_date"] for row in rows.values()), default=None)


def make_health(config, previous, retained, collected, start, end, now, error, as_of=None):
    latest_date = latest(retained)
    days_old = ((as_of or end) - date.fromisoformat(latest_date)).days if latest_date else None
    stale_days = config.get("freshness_days", 45)
    freshness = "unknown" if days_old is None else "stale" if days_old > stale_days else "fresh"
    if error:
        freshness = "unknown" if freshness == "unknown" else "stale"
    return {
        "state": config["state"],
        "issuer": config["issuer"],
        "record_kind": "building_permit",
        "source_name": config["attribution"],
        "source_url": config["source_url"].replace("{year}", str(end.year)),
        "status": "failed" if error else "successful",
        "freshness": freshness,
        "last_attempt_at": now,
        "last_successful_refresh": previous.get("last_successful_refresh") if error else now,
        "latest_official_record_date": latest_date,
        "latest_collected_record_date": previous.get("latest_collected_record_date") if error else latest(collected),
        "coverage_start": previous.get("coverage_start") if error else start.isoformat(),
        "coverage_end": previous.get("coverage_end") if error else end.isoformat(),
        "collected_count": None if error else len(collected),
        "retained_count": len(retained),
        "limitation": f"{config['scope']} Latest collection failed. {error}" if error else config["scope"],
    }


def write_feeds(folder, config, rows, source):
    for name, category in FEEDS.items():
        root = ET.Element("rss", version="2.0")
        channel = ET.SubElement(root, "channel")
        ET.SubElement(channel, "title").text = f"{config['state']} issued permits | {name.replace('-', ' ')}"
        ET.SubElement(channel, "description").text = config["scope"]
        ET.SubElement(channel, "link").text = config.get("site_url", source)
        selected = [row for row in rows if category is None or row["classification"] == category]
        for row in selected[:200]:
            item = ET.SubElement(channel, "item")
            title = row["project_name"] or row["address"] or row["permit_type"] or "Building permit"
            ET.SubElement(item, "title").text = f"{title} ({row['permit_number']})"
            ET.SubElement(item, "description").text = f"Issued {row['issue_date']} by {row['issuer']}"
            ET.SubElement(item, "link").text = row["source_url"]
            ET.SubElement(item, "guid", isPermaLink="false").text = row["key"]
            civil_date = date.fromisoformat(row["issue_date"])
            stamp = datetime.combine(civil_date, time(), tzinfo=timezone.utc)
            ET.SubElement(item, "pubDate").text = format_datetime(stamp, usegmt=True)
        body = ET.tostring(root, encoding="unicode")
        write_text(folder / f"{name}.xml", f'<?xml version="1.0" encoding="UTF-8"?>\n{body}\n')


def publish(public, data, config, rows, health):
    intake_path = Path(__file__).with_name("data") / "carson-city-planning-intake.json"
    planning = carson_planning.verified_snapshot(load_json(intake_path, {}))
    attempted = health[0]["last_attempt_at"]
    snapshot = {
        "schema_version": 1,
        "state": config["state"],
        "generated_at": attempted,
        "permits": rows,
    }
    health_snapshot = {
        "schema_version": 1,
        "generated_at": attempted,
        "sources": health,
        "source_health": health,
    }
    dump_json(data / "permits.json", snapshot)
    dump_json(data / "source-health.json", health[0] if len(health) == 1 else health_snapshot)
    dump_json(public / "data" / "permits.json", snapshot)
    dump_json(public / "data" / "sources.json", health_snapshot)
    write_csv(public / "data" / "permits.csv", PERMIT_FIELDS, rows)
    write_csv(public / "data" / "source-health.csv", HEALTH_FIELDS, health)
    area = config["issuer"] if len(health) == 1 else config["state"]
    write_csv_reader(public / "data" / "permits.csv", f"{area} issued building permits")
    write_csv_reader(public / "data" / "source-health.csv", f"{area} source health")
    feed_config = {
        **config,
        "scope": " ".join(source["scope"] for source in configured_sources(config)),
    }
    write_feeds(public / "feeds", feed_config, rows, health[0]["source_url"])
    planning_path = public / "data" / carson_planning.EXPORT
    dump_json(planning_path.with_suffix(".json"), planning)
    write_csv(planning_path.with_suffix(".csv"), carson_planning.FIELDS, planning["observations"])
    write_text(planning_path.with_suffix(".csv.html"), carson_planning.render_reader(planning))
    dashboard = Path(__file__).with_name("dashboard.html")
    write_text(public / "index.html", dashboard.read_text(encoding="utf-8"))
    assets = dashboard.with_name("dashboard-assets")
    for name in (
        "permit-appearance-v1.js", "permit-ui-v1.css", "permit-ui-v1.js", "issued-dashboard-v1.js",
        "permit-geography-v1.css", "permit-geography-v1.js", "dashboard-layout-v1.css",
    ):
        write_text(public / "assets" / name, (assets / name).read_text(encoding="utf-8"))


def configured_sources(config):
    sources = [config, *config.get("additional_sources", [])]
    names = set()
    for source in sources:
        issuer = source["issuer"].strip().casefold()
        if not issuer or issuer in names or source["state"] != config["state"]:
            raise ValueError("Source issuers must be unique within the configured state")
        names.add(issuer)
    return sources


def previous_sources(saved):
    rows = saved["sources"] if "sources" in saved else [saved] if saved.get("issuer") else []
    return {row["issuer"]: row for row in rows}


def run(config, data, public, as_of=None, acceptance=False, timestamp=None):
    now = timestamp or datetime.now(timezone.utc)
    attempted = now.isoformat(timespec="seconds")
    history_path = data / "permits.json"
    saved = load_json(history_path, {"permits": []})
    history = {row["key"]: row for row in saved["permits"]}
    previous_health = previous_sources(load_json(data / "source-health.json", {}))
    source_health = []
    for source in configured_sources(config):
        issuer = source["issuer"]
        civil_timezone = source_timezone(source)
        observed_day = as_of or now.astimezone(civil_timezone).date()
        end = observed_day
        start = end - timedelta(days=source.get("window_days", 90) - 1)
        retained = {key: row for key, row in history.items() if row["issuer"] == issuer}
        error = None
        monthly_reader = {
            "elko_monthly_pdf": read_elko_reports, "boulder_monthly_xlsx": read_boulder_reports,
            "lyon_monthly_pdf": read_lyon_reports,
        }.get(source["adapter"])
        report_counts = None
        try:
            if monthly_reader:
                records, start, end, report_counts = monthly_reader(source, observed_day, request)
                collected = pull(source, start, end, civil_timezone, records=records)
            else:
                collected = pull(source, start, end, civil_timezone)
            check_controls(source, collected, start, end)
        except (OSError, KeyError, ValueError, RuntimeError, csv.Error) as failure:
            if acceptance or not history_path.is_file():
                raise RuntimeError(f"Official collection failed for {issuer}: {failure}") from failure
            collected = {}
            error = str(failure)
        issuer_history = merge_history(retained, collected, attempted)
        history.update(issuer_history)
        source_health.append(make_health(
            source, previous_health.get(issuer, {}), issuer_history, collected,
            start, end, attempted, error, as_of=observed_day,
        ))
        if monthly_reader:
            source_health[-1]["official_report_issue_totals"] = (
                previous_health.get(issuer, {}).get("official_report_issue_totals") if error else report_counts
            )
    rows = sorted(history.values(), key=lambda item: (item["issue_date"], item["key"]), reverse=True)
    publish(public, data, config, rows, source_health)
    if len(source_health) == 1:
        return source_health[0]
    return {"state": config["state"], "sources": source_health}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=Path("source.json"), type=Path)
    parser.add_argument("--data", default=Path("data"), type=Path)
    parser.add_argument("--public", default=Path("public"), type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--acceptance", action="store_true")
    args = parser.parse_args()
    try:
        health = run(
            load_json(args.config, {}), args.data, args.public,
            args.as_of, args.acceptance,
        )
    except (OSError, KeyError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(health, ensure_ascii=False))


if __name__ == "__main__":
    main()
