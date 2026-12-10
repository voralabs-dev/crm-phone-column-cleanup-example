#!/usr/bin/env python3
"""Clean and validate the phone column of a CRM export (CSV) with the Vora Labs "Phone Number Validator" Actor.

Actor: https://apify.com/voralabs/phone-number-validator

    export APIFY_TOKEN=...           # your Apify API token
    python clean_phone_column.py --in contacts.example.csv --phone-column phone --out cleaned_contacts.csv

Every row of your CSV is kept, in its original order, with its original columns. These columns are added:

    phone_e164, phone_international, phone_national, phone_valid, phone_possible, phone_type,
    phone_country, phone_region, phone_timezones, phone_duplicate, phone_error

Validation uses Google's libphonenumber numbering plans. It is not a live carrier or HLR lookup: a number can be
valid for its numbering plan and still be disconnected.

Running the Actor is billed by Apify pay-per-event pricing (one event per phone row plus a small start event).
A new Apify account has free monthly credit. --max-charge caps the spend for one run; the default is $0.50.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

ACTOR_ID = "voralabs/phone-number-validator"

# Added columns -> Actor output field they come from (None = computed by this script).
ADDED_COLUMNS = {
    "phone_e164": "e164",
    "phone_international": "international",
    "phone_national": "national",
    "phone_valid": "valid",
    "phone_possible": "possible",
    "phone_type": "numberType",
    "phone_country": "country",
    "phone_region": "region",
    "phone_timezones": "timeZones",
    "phone_duplicate": None,
    "phone_error": "error",
}


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Read a CSV with a header row. Returns (header, rows). Handles a UTF-8 BOM from Excel exports."""
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"{path} has no header row.")
        header = list(reader.fieldnames)
        rows = [{k: (v if v is not None else "") for k, v in row.items() if k is not None} for row in reader]
    return header, rows


def find_column(header: list[str], name: str) -> str:
    """Find a column by name, ignoring case and surrounding spaces."""
    wanted = name.strip().lower()
    for column in header:
        if column.strip().lower() == wanted:
            return column
    raise ValueError(f"Column {name!r} not found. Columns in the file: {', '.join(header)}")


def collect_numbers(rows: list[dict[str, str]], column: str) -> tuple[list[str], list[int | None]]:
    """Return (numbers to send, sent index per CSV row or None when the cell is empty).

    The Actor drops empty entries before it numbers the list, so only non-empty cells are sent and the
    sent index is the position among those.
    """
    numbers: list[str] = []
    row_to_sent: list[int | None] = []
    for row in rows:
        value = (row.get(column) or "").strip()
        if value:
            row_to_sent.append(len(numbers))
            numbers.append(value)
        else:
            row_to_sent.append(None)
    return numbers, row_to_sent


def build_input(numbers: list[str], default_region: str = "US") -> dict[str, Any]:
    """Build the Actor input. Field names match the Actor's input schema.

    onlyValid and dedupeNumbers stay off so the Actor returns exactly one row per number sent, which keeps
    the mapping back to your CSV rows simple. Duplicates are flagged locally instead (phone_duplicate).
    """
    if not numbers:
        raise ValueError("The phone column has no numbers.")
    run_input: dict[str, Any] = {"phoneNumbers": numbers, "onlyValid": False, "dedupeNumbers": False}
    region = (default_region or "").strip().upper()
    if region:
        if len(region) != 2 or not region.isalpha():
            raise ValueError("default region must be a two-letter country code such as US, GB or DE")
        run_input["defaultRegion"] = region
    else:
        run_input["defaultRegion"] = None
    return run_input


def index_results(items: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """Map each Actor row by its `index` (position in the list that was sent)."""
    by_index: dict[int, dict[str, Any]] = {}
    for item in items:
        index = item.get("index")
        if isinstance(index, int):
            by_index[index] = item
    return by_index


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return " | ".join(str(v) for v in value)
    return str(value)


def enrich_rows(
    rows: list[dict[str, str]],
    row_to_sent: list[int | None],
    by_index: dict[int, dict[str, Any]],
) -> list[dict[str, str]]:
    """Add the phone_* columns to every CSV row."""
    seen_e164: set[str] = set()
    out: list[dict[str, str]] = []
    for row, sent in zip(rows, row_to_sent):
        new = dict(row)
        for column in ADDED_COLUMNS:
            new[column] = ""
        if sent is None:
            new["phone_error"] = "empty phone cell (not sent)"
            out.append(new)
            continue
        result = by_index.get(sent)
        if result is None:
            new["phone_error"] = "no result returned (for example the run hit its spend cap)"
            out.append(new)
            continue
        for column, field in ADDED_COLUMNS.items():
            if field is not None:
                new[column] = _cell(result.get(field))
        e164 = result.get("e164")
        if e164:
            new["phone_duplicate"] = "true" if e164 in seen_e164 else "false"
            seen_e164.add(e164)
        out.append(new)
    return out


def output_header(header: list[str]) -> list[str]:
    return header + [c for c in ADDED_COLUMNS if c not in header]


def write_csv(header: list[str], rows: list[dict[str, str]], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def summarize(rows: list[dict[str, str]]) -> Counter:
    counts: Counter = Counter()
    for row in rows:
        if row.get("phone_valid") == "true":
            counts["valid"] += 1
        elif row.get("phone_valid") == "false":
            counts["invalid"] += 1
        else:
            counts["not checked"] += 1
        if row.get("phone_duplicate") == "true":
            counts["duplicate"] += 1
    return counts


def _run_field(run: Any, attr: str, key: str) -> Any:
    # apify-client 3.x returns a model object; older versions return a dict.
    value = getattr(run, attr, None)
    if value is None and isinstance(run, dict):
        value = run.get(key)
    return value


def fetch_items(client: Any, run_input: dict[str, Any], max_charge: Decimal) -> list[dict[str, Any]]:
    """Run the Actor, wait for it to finish, and return the default dataset items."""
    run = client.actor(ACTOR_ID).call(run_input=run_input, max_total_charge_usd=max_charge)
    if run is None:
        raise RuntimeError("The Actor run did not return a run object.")
    status = _run_field(run, "status", "status")
    if status and status != "SUCCEEDED":
        raise RuntimeError(f"The Actor run finished with status {status}.")
    dataset_id = _run_field(run, "default_dataset_id", "defaultDatasetId")
    return list(client.dataset(dataset_id).iterate_items())


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--in", dest="input_csv", type=Path, required=True, help="CRM export CSV with a header row")
    parser.add_argument("--phone-column", default="phone", help="Name of the phone column (default: phone)")
    parser.add_argument("--out", type=Path, default=Path("cleaned_contacts.csv"), help="CSV to write")
    parser.add_argument(
        "--default-region",
        default="US",
        help="Two-letter country for numbers without a + country code (default US). Use '' if every number has +.",
    )
    parser.add_argument("--max-charge", default="0.50", help="Spend cap in USD for this run (default 0.50)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    token = os.environ.get("APIFY_TOKEN")
    if not token:
        print("Set APIFY_TOKEN to your Apify API token.", file=sys.stderr)
        return 2

    header, rows = read_csv(args.input_csv)
    column = find_column(header, args.phone_column)
    numbers, row_to_sent = collect_numbers(rows, column)
    run_input = build_input(numbers, args.default_region)

    from apify_client import ApifyClient  # imported late so the helpers above work without it

    items = fetch_items(ApifyClient(token), run_input, Decimal(args.max_charge))
    enriched = enrich_rows(rows, row_to_sent, index_results(items))
    write_csv(output_header(header), enriched, args.out)
    counts = ", ".join(f"{k}: {v}" for k, v in sorted(summarize(enriched).items()))
    print(f"Wrote {len(enriched)} rows to {args.out} ({counts})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
