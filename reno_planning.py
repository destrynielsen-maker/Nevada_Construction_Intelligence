"""Collect the City of Reno's public land-development cases as a planning sidecar."""

import argparse
from datetime import date, datetime, timedelta, timezone
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from collect import (
    arcgis, dump_json, load_json, merge_history, official_date, request,
    write_csv, write_csv_reader, write_text,
)


CITY_PAGE = "https://www.reno.gov/business-development/development-services/planning-engineering-applications/land-development-projects.php"
LAYER = "https://services5.arcgis.com/RjM4BJrv5ZkqP4XC/arcgis/rest/services/LDC_Projects_view/FeatureServer/0"
ASSET = "reno-planning"
LAYER_ITEM = "e1b17a849be4413da3083a99fef73fa7"
LIMITATION = (
    "Partial coverage of City of Reno planning and engineering applications shown in the city's "
    "Land Development Projects map. City newsletter cases can be absent from the map, including "
    "LDC27-00051 and LDC27-00058 in November 2026. Dates are application submissions. "
    "Confirm approvals separately with the City."
)
SOURCE_FIELDS = (
    "ObjectId", "serv_prov_code", "b1_appl_status", "b1_file_dd", "b1_per_group",
    "b1_per_type", "project_title", "case_number", "work_description", "parcel_number", "ward",
)
EXPORT_FIELDS = (
    "key", "state", "issuer", "city", "county", "record_kind", "case_id", "event_type",
    "submitted_date", "application_group", "application_type", "title", "description",
    "source_status", "parcels", "wards", "source_url", "first_observed_at", "last_observed_at",
    "revisions",
)


def layer_revision():
    with request(f"{LAYER}?f=json") as response:
        layer = json.load(response)
    if layer.get("serviceItemId") != LAYER_ITEM or layer.get("objectIdField") != "ObjectId":
        raise RuntimeError("Reno ArcGIS layer identity changed")
    stamp = layer["editingInfo"]["dataLastEditDate"]
    return datetime.fromtimestamp(stamp / 1000, timezone.utc).isoformat()


def collect_cases(start, end, page_size=100):
    revision = layer_revision()
    where = (
        "serv_prov_code = 'RENO' AND b1_per_group IN ('Planning', 'Engineering')"
        f" AND b1_file_dd >= DATE '{start}' AND b1_file_dd < DATE '{end + timedelta(days=1)}'"
    )
    count = arcgis(LAYER, where=where, returnCountOnly="true")["count"]
    identities = arcgis(LAYER, where=where, returnIdsOnly="true")["objectIds"] or []
    if len(set(identities)) != count or len(identities) != count:
        raise RuntimeError("Reno ArcGIS IDs did not reconcile to the source count")
    rows = []
    for offset in range(0, count, page_size):
        result = arcgis(
            LAYER, where=where, returnGeometry="false", outFields=",".join(SOURCE_FIELDS),
            orderByFields="ObjectId ASC", resultOffset=offset, resultRecordCount=page_size,
        )
        page = [feature["attributes"] for feature in result["features"]]
        if len(page) != min(page_size, count - offset):
            raise RuntimeError(f"Reno ArcGIS page at offset {offset} has unexpected length")
        rows.extend(page)
    if [row["ObjectId"] for row in rows] != sorted(identities) or layer_revision() != revision:
        raise RuntimeError("Reno ArcGIS content changed during pagination")
    return normalize(rows, start, end), count, revision


def normalize(rows, start, end):
    cases = {}
    for row in rows:
        case_id = (row["case_number"] or "").strip().upper()
        group = row["b1_per_group"]
        title = (row["project_title"] or "").strip()
        submitted = official_date(row["b1_file_dd"], {"date_format": "epoch_ms"}, timezone.utc)
        if (
            row["serv_prov_code"] != "RENO" or group not in {"Planning", "Engineering"}
            or not re.fullmatch(r"[A-Z]+[0-9]{2}-[0-9]+", case_id)
            or not submitted or not start <= submitted <= end or not title
        ):
            raise ValueError("Reno case lacks an official identity, title or submitted date within scope")
        record = {
            "key": f"NV:CITY OF RENO:{case_id}:SUBMITTED",
            "state": "NV", "issuer": "City of Reno", "city": "Reno", "county": "Washoe",
            "record_kind": "planning_case", "case_id": case_id, "event_type": "application_submitted",
            "submitted_date": submitted.isoformat(), "application_group": group,
            "application_type": (row["b1_per_type"] or "").strip(), "title": title,
            "description": (row["work_description"] or "").strip(),
            "source_status": (row["b1_appl_status"] or "").strip(),
            "source_url": f"{LAYER}/query?" + urlencode({
                "where": f"case_number = '{case_id}' AND serv_prov_code = 'RENO'",
                "outFields": ",".join(SOURCE_FIELDS), "returnGeometry": "false", "f": "pjson",
            }),
        }
        if case_id not in cases:
            cases[case_id] = (record, set(), set())
        first, parcels, wards = cases[case_id]
        if first != record:
            raise RuntimeError(f"Reno source contains conflicting rows for {case_id}")
        for values, field in ((parcels, "parcel_number"), (wards, "ward")):
            if value := (row[field] or "").strip():
                values.add(value)
    return {
        row["key"]: {**row, "parcels": sorted(parcels), "wards": sorted(wards)}
        for row, parcels, wards in cases.values()
    }


def publish(public, payload):
    records = payload["records"]
    health = payload["source_health"]
    folder = public / "data"
    dump_json(folder / f"{ASSET}.json", payload)
    csv_path = folder / f"{ASSET}.csv"
    write_csv(csv_path, EXPORT_FIELDS, records)
    write_csv_reader(csv_path, "City of Reno planning applications")
    rows = "".join(
        '<article id="' + escape(row["case_id"]) + '">'
        '<h2>' + escape(row["title"]) + '</h2>'
        '<p><strong>' + escape(row["case_id"]) + '</strong> · Submitted '
        + escape(row["submitted_date"]) + ' · ' + escape(row["application_type"])
        + '</p><p>' + escape(row["description"]) + '</p>'
        + ('<p>City status ' + escape(row["source_status"]) + '</p>' if row["source_status"] else '')
        + '<p><a href="' + escape(row["source_url"]) + '">Official City case evidence</a></p></article>\n'
        for row in records
    )
    heading = (
        f"{len(records)} retained cases. "
        f"Latest verified submission {health['latest_official_record_date'] or 'unknown'}. "
        f"Last successful collection {health['last_successful_refresh'] or 'unknown'}. "
        f"Last collection attempt {health['last_attempt_at']}. "
        f"Collection status {health['status']}. "
        f"Last successful search window {health['coverage_start'] or 'unknown'} "
        f"through {health['coverage_end'] or 'unknown'}."
    )
    write_text(public / f"{ASSET}.html", f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>City of Reno planning applications</title>
<script src="assets/permit-appearance-v1.js"></script>
<link rel="stylesheet" href="assets/permit-ui-v1.css">
<style>
body {{ color: var(--text); background: var(--page); margin: 0; font: 16px/1.5 system-ui, sans-serif; }}
main {{ max-width: 58rem; margin: auto; padding: 1rem; overflow-wrap: anywhere; }}
nav {{ display: flex; flex-wrap: wrap; gap: .25rem 1rem; }}
a {{ display: inline-flex; align-items: center; min-height: 44px; }}
article {{ border-block-start: 1px solid var(--line); margin: 1rem 0; }}
h2 {{ font-size: 1.2rem; }}
</style>
</head>
<body><main>
<h1>City of Reno planning applications</h1>
<nav aria-label="Data and coverage">
<a href="index.html">Nevada issued permits</a>
<a href="data/{ASSET}.json">JSON and source health</a>
<a href="data/{ASSET}.csv">CSV</a>
<a href="data/{ASSET}.csv.html">Readable CSV</a>
<a href="{CITY_PAGE}">Official City project map and newsletters</a>
</nav>
<p>{escape(heading)}</p>
<p>{escape(health['limitation'])}</p>
{rows}</main></body></html>
""")


def run(data, public, as_of=None, acceptance=False, timestamp=None):
    now = timestamp or datetime.now(timezone.utc)
    attempted = now.isoformat(timespec="seconds")
    end = as_of or now.astimezone(ZoneInfo("America/Los_Angeles")).date()
    start = end - timedelta(days=89)
    path = data / f"{ASSET}.json"
    previous = load_json(path, {"records": [], "source_health": {}})
    previous_health = previous["source_health"]
    retained = {row["key"]: row for row in previous["records"]}
    failure = None
    try:
        collected, count, revision = collect_cases(start, end)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError) as error:
        if acceptance:
            raise
        collected, count, revision = {}, None, previous_health.get("source_last_edit")
        failure = str(error)
    failed = failure is not None
    records = sorted(
        merge_history(retained, collected, attempted).values(),
        key=lambda row: (row["submitted_date"], row["case_id"]), reverse=True,
    )
    health = {
        "issuer": "City of Reno", "source_url": CITY_PAGE, "record_kind": "planning_case",
        "status": "failed" if failed else "successful", "scope": "partial",
        "last_attempt_at": attempted,
        "last_successful_refresh": previous_health.get("last_successful_refresh") if failed else attempted,
        "latest_official_record_date": records[0]["submitted_date"] if records else None,
        "coverage_start": previous_health.get("coverage_start") if failed else start.isoformat(),
        "coverage_end": previous_health.get("coverage_end") if failed else end.isoformat(),
        "collected_count": None if failed else len(collected),
        "source_row_count": count, "retained_count": len(records), "source_last_edit": revision,
        "limitation": LIMITATION + (f" Latest collection failed. {failure}" if failed else ""),
    }
    payload = {"schema_version": 1, "state": "NV", "source_health": health, "records": records}
    dump_json(path, payload)
    publish(public, payload)
    return health


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default=Path("data"), type=Path)
    parser.add_argument("--public", default=Path("public"), type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--acceptance", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run(args.data, args.public, args.as_of, args.acceptance)))


if __name__ == "__main__":
    main()
