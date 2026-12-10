# Clean and validate a CRM phone column (CSV) to E.164

A small Python example that takes a CRM export (a CSV with a phone column), runs the [Phone Number Validator & Formatter](https://apify.com/voralabs/phone-number-validator) Apify Actor (publisher: Vora Labs) on that column, and writes the same CSV back with clean phone columns added: E.164 (`+16502530000`), international and national formats, a valid/possible flag, line type (mobile, landline, VoIP...), country, region, time zones and a duplicate flag.

**The problem:** CRM and lead-list exports mix formats (`6502530000`, `+1 650-253-0000`, `020 7183 8750`), contain typos and free text, and repeat the same number in different formats. Dialers, SMS tools and dedupe steps want one canonical format.

**What this example does:** keeps every row and every original column, in the original order, and adds:

| Column | Meaning |
| --- | --- |
| `phone_e164` | Canonical international form, e.g. `+16502530000` |
| `phone_international` | `+1 650-253-0000` |
| `phone_national` | `(650) 253-0000` |
| `phone_valid` | `true` if valid for its country's numbering plan |
| `phone_possible` | `true` if the length is possible for the country code |
| `phone_type` | `mobile`, `fixed_line`, `fixed_line_or_mobile`, `voip`, `toll_free`, ... |
| `phone_country` | Two-letter country, e.g. `US` |
| `phone_region` | Area from the numbering plan, e.g. `Mountain View, CA` |
| `phone_timezones` | IANA time zones for the number's area |
| `phone_duplicate` | `true` if the same E.164 number appeared earlier in the file |
| `phone_error` | Why a number could not be parsed, or `empty phone cell (not sent)` |

> Validation uses Google's libphonenumber numbering plans. It is **not** a live carrier or HLR lookup: a number can be valid for its numbering plan and still be disconnected.
>
> Disclosure: this example and the Actor are made by Vora Labs.

## Quick start

```bash
git clone https://github.com/voralabs-dev/crm-phone-column-cleanup-example.git
cd crm-phone-column-cleanup-example
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

export APIFY_TOKEN=...        # Apify Console > Settings > API & Integrations
python clean_phone_column.py --in contacts.example.csv --phone-column phone --out cleaned_contacts.csv
```

Options:

- `--phone-column` name of the phone column (default `phone`, case-insensitive).
- `--default-region` two-letter country used for numbers without a `+` country code (default `US`). Pass `--default-region ""` if every number already has a country code.
- `--max-charge` spend cap in USD for the run (default `0.50`).

Empty phone cells are not sent to the Actor; their rows stay in the output with `phone_error` = `empty phone cell (not sent)`.

## How rows are matched back

The Actor returns one row per number with an `index` (its position in the list sent). This script sends only the non-empty cells, in row order, with `onlyValid` and `dedupeNumbers` off, so there is exactly one result per sent number and the `index` maps straight back to the CSV row. Duplicates are flagged locally in `phone_duplicate` instead of being dropped, so you decide what to do with them.

## What it costs

Apify pay-per-event pricing for this Actor, read from the Apify API on 2026-12-07: one **Phone record** event per phone row written to the dataset, plus a $0.0005 run-start event. Per 1,000 phone rows: $0.80 on the Apify Free plan, $0.70 Bronze, $0.60 Silver, $0.50 Gold.

A new Apify account includes monthly free credit. `--max-charge` passes Apify's per-run spend cap. Check the [Store page](https://apify.com/voralabs/phone-number-validator) for current prices before you rely on these numbers.

## Sample files

- `contacts.example.csv`: a made-up CRM export with 6 contacts (placeholder names and companies). Its phone values are the Actor's own example numbers plus one empty cell.
- `sample_output.csv`: the output of this script for that file. The `phone_*` values come from a real Actor run on 2026-12-07 (dataset `q4AoQRpJwhpCdhs3A`, same 5 numbers in the same order); the script's join and duplicate flag were applied locally. It is sample data, not live data.

| contact_id | phone | phone_e164 | phone_valid | phone_type | phone_country | phone_duplicate | phone_error |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C-001 | +1 650-253-0000 | +16502530000 | true | fixed_line_or_mobile | US | false | |
| C-002 | 6502530000 | +16502530000 | true | fixed_line_or_mobile | US | true | |
| C-005 | not-a-number | | false | | | | The string supplied did not seem to be a phone number. |
| C-006 | | | | | | | empty phone cell (not sent) |

## Limits worth knowing

- Numbering-plan validation only. No live line status, WhatsApp check or owner lookup.
- The region and time zone come from the numbering plan (area code or country), not the handset's location.
- You are responsible for having the right to process the numbers you submit, and for following marketing and privacy rules.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests run offline with a fake client. They do not call Apify and cost nothing.

## License

MIT. See `LICENSE`.
