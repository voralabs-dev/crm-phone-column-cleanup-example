"""Offline tests. No network, no Apify account, no spend."""

import csv
import sys
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import clean_phone_column as c  # noqa: E402


def _write(tmp_path, text):
    f = tmp_path / "in.csv"
    f.write_text(text, encoding="utf-8")
    return f


def test_read_csv_handles_bom_and_blank_cells(tmp_path):
    f = _write(tmp_path, "\ufeffname,phone\nA,+1 650-253-0000\nB,\n")
    header, rows = c.read_csv(f)
    assert header == ["name", "phone"]
    assert rows == [{"name": "A", "phone": "+1 650-253-0000"}, {"name": "B", "phone": ""}]


def test_find_column_ignores_case(tmp_path):
    assert c.find_column(["Name", " Phone "], "phone") == " Phone "
    with pytest.raises(ValueError):
        c.find_column(["Name"], "phone")


def test_collect_numbers_skips_empty_cells_but_keeps_row_mapping():
    rows = [{"phone": " +1 1 "}, {"phone": ""}, {"phone": "x"}]
    numbers, mapping = c.collect_numbers(rows, "phone")
    assert numbers == ["+1 1", "x"]
    assert mapping == [0, None, 1]


def test_build_input_matches_actor_schema_field_names():
    assert c.build_input(["6502530000"], "us") == {
        "phoneNumbers": ["6502530000"],
        "onlyValid": False,
        "dedupeNumbers": False,
        "defaultRegion": "US",
    }
    assert c.build_input(["+16502530000"], "")["defaultRegion"] is None
    with pytest.raises(ValueError):
        c.build_input([])
    with pytest.raises(ValueError):
        c.build_input(["1"], "USA")


def test_enrich_rows_maps_by_index_and_flags_duplicates():
    rows = [{"phone": "a"}, {"phone": ""}, {"phone": "b"}, {"phone": "c"}]
    mapping = [0, None, 1, 2]
    items = [
        {"index": 1, "e164": "+16502530000", "valid": True, "timeZones": ["America/Los_Angeles"]},
        {"index": 0, "e164": "+16502530000", "valid": True, "numberType": "mobile"},
        {"index": 2, "e164": None, "valid": False, "error": "bad"},
    ]
    out = c.enrich_rows(rows, mapping, c.index_results(items))
    assert out[0]["phone_e164"] == "+16502530000"
    assert out[0]["phone_type"] == "mobile"
    assert out[0]["phone_duplicate"] == "false"
    assert out[1]["phone_error"] == "empty phone cell (not sent)"
    assert out[2]["phone_duplicate"] == "true"
    assert out[2]["phone_timezones"] == "America/Los_Angeles"
    assert out[3]["phone_valid"] == "false"
    assert out[3]["phone_error"] == "bad"
    assert out[3]["phone_duplicate"] == ""


def test_enrich_rows_marks_missing_results():
    out = c.enrich_rows([{"phone": "a"}], [0], {})
    assert "no result" in out[0]["phone_error"]


def test_summarize_counts():
    rows = [
        {"phone_valid": "true", "phone_duplicate": "false"},
        {"phone_valid": "true", "phone_duplicate": "true"},
        {"phone_valid": "false", "phone_duplicate": ""},
        {"phone_valid": "", "phone_duplicate": ""},
    ]
    assert dict(c.summarize(rows)) == {"valid": 2, "duplicate": 1, "invalid": 1, "not checked": 1}


class _Run:
    status = "SUCCEEDED"
    default_dataset_id = "DS1"


class _FakeActor:
    def __init__(self, calls):
        self.calls = calls

    def call(self, **kwargs):
        self.calls.append(kwargs)
        return _Run()


class _FakeDataset:
    def iterate_items(self):
        yield {"index": 0, "e164": "+16502530000"}


class _FakeClient:
    def __init__(self):
        self.calls = []
        self.actor_id = None

    def actor(self, actor_id):
        self.actor_id = actor_id
        return _FakeActor(self.calls)

    def dataset(self, dataset_id):
        assert dataset_id == "DS1"
        return _FakeDataset()


def test_fetch_items_passes_spend_cap_and_reads_dataset():
    client = _FakeClient()
    items = c.fetch_items(client, {"phoneNumbers": ["x"]}, Decimal("0.25"))
    assert client.actor_id == "voralabs/phone-number-validator"
    assert client.calls[0]["max_total_charge_usd"] == Decimal("0.25")
    assert items[0]["index"] == 0


def test_sample_files_line_up():
    header, rows = c.read_csv(ROOT / "contacts.example.csv")
    out_header = next(csv.reader((ROOT / "sample_output.csv").open(encoding="utf-8")))
    assert out_header == c.output_header(header)
    out_rows = list(csv.DictReader((ROOT / "sample_output.csv").open(encoding="utf-8")))
    assert [r["contact_id"] for r in out_rows] == [r["contact_id"] for r in rows]
