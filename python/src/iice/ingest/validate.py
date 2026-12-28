"""Schema checks for the data directory (SPEC §4, §10 layer 5).

Checks:
  - sources.toml and sources/*.toml (keys unique across files): every entry has document, url, section, retrieved_on;
  - every `source` key used anywhere in data/ (TOML and CSV source_key) exists in sources.toml;
  - indices/*.toml: required fields, bases, rebasings;
  - conventions/*.toml: every required field is {value, source, status}, status VERIFIED|UNVERIFIED,
    rounding chains well formed, the index exists;
  - instruments/*.toml: required fields, ISO dates, family = a known convention,
    base_reference_index per base of the index;
  - Basisindex rescaling (information, outside the convention): for each ISIN published in both
    bases of a rebasing, base_new = base_old x new_value/old_value, compared after T6->R5
    (truncate to 6 then HalfUp to 5) and after R5 (HalfUp to 5) of the exact quotient; an ISIN
    matching neither variant is an error. For a positive quotient the two variants always coincide
    (both round up iff the remainder below the 5th decimal is >= 0.000005); both are printed so
    the report states it per ISIN;
  - fixings/*.csv: header, index_id = file name, months, vintages, value strings > 0 with no more
    decimals than the index's published_decimals (except MEF substitutes), per chain (month, base, publisher, vintage, with
    `revised` in the chain of `final`, as merge_fixings numbers them) no revision seen twice and
    revisions contiguous from 0, no `revised` row at revision 0;
  - golden/*/*.csv: header, quantity, expected strings, one value per (instrument, date, quantity,
    base) across all files, no row repeated by the same source; manifest.csv header;
  - no retrieved_on (sources, fixings, manifests) after today;
  - calendars/business/*.csv: `# coverage:` header, columns, one row per date, sorted, inside the
    coverage; calendars/publication/*.csv: `# coverage:` in reference months, columns, release and
    status vocabularies, the index exists, no duplicate (month, release), no gap in the coverage,
    published releases strictly before today and before scheduled releases.

Usage:
    python -m iice.ingest.validate data
Exit code 0 when no error is found.
"""

from __future__ import annotations

import csv
import datetime as dt
import re
import sys
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, localcontext
from pathlib import Path

import tomllib

from iice.ingest.common import FIXINGS_HEADER, VINTAGES, Fixing, _chain

CONVENTION_FIELDS = [
    "index", "lag_months", "interpolation", "anchor_day", "interpolation_daycount",
    "ref_index_rounding", "index_ratio_rounding", "ratio_inputs", "deflation_floor",
    "fixing_policy", "rebasing_rule", "missing_fixing",
]
OPTIONAL_CONVENTION_FIELDS = {"accepts_substitutes", "coupon_floor"}
FIELD_KEYS = {"value", "source", "status"}
FIELD_DOC_KEYS = {"extract", "note"}  # documentation, carried into the trace
ROUNDING_FIELDS = {"ref_index_rounding", "index_ratio_rounding"}
VOCAB = {
    "interpolation": {"daily_linear", "flat_monthly"},
    "interpolation_daycount": {"actual_days_between_anchors"},
    "fixing_policy": {"FirstPublication", "Final"},
    "ratio_inputs": {"rounded_ref", "raw_ref"},
    "deflation_floor": {"none", "principal_at_maturity"},
    "missing_fixing": {"error"},
    "rebasing_rule": {"published_base_index", "rescale_by_link_month", "none"},
    "coupon_floor": {"none", "coupon_floor"},
}
ROUNDING_MODES = {"HalfUp", "HalfEven", "Truncate", "Up", "Down"}
STATUSES = {"VERIFIED", "UNVERIFIED"}
INSTRUMENT_FIELDS = ["id", "family", "dated_date", "maturity_date", "base_reference_index"]
INSTRUMENT_OPTIONAL = {"name", "coupon_percent", "first_coupon_date", "issue_date", "source"}
INSTRUMENT_DATES = ("dated_date", "maturity_date", "first_coupon_date", "issue_date")
INDEX_FIELDS = {"id", "name", "publisher", "series", "published_decimals", "current_base", "in_flash",
                "bases", "rebasings"}
BASE_FIELDS = {"id", "series_key", "valid_from_ref_month"}
REBASING_FIELDS = {"from_base", "to_base", "link_month", "old_value", "new_value", "source"}
SOURCE_FIELDS = ["document", "url", "section", "retrieved_on"]
GOLDEN_HEADER = ["issuer", "instrument_id", "date", "quantity", "expected", "base", "source_key"]
MANIFEST_HEADER = ["issuer", "file", "url", "retrieved_on", "sha256", "licence"]
BUSINESS_HEADER = ["date", "name", "source_key"]
PUBLICATION_HEADER = ["index_id", "ref_month", "release", "release_date", "release_time", "tz", "status",
                      "source_key", "source_url"]
RELEASES = ("flash", "provisional", "final")
RELEASE_STATUSES = ("scheduled", "published")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
# published_on: a date, or a UTC instant (ADR-0020).
_INSTANT = re.compile(r"^(\d{4}-\d{2}-\d{2})T([01]\d|2[0-3]):[0-5]\d:[0-5]\dZ$")
_COVERAGE = re.compile(r"^# coverage: (\S+)\.\.(\S+)$")
_DEC = re.compile(r"^-?\d+(\.\d+)?$")
_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_ISIN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}\d$")
# ADR-0016: JGBi have no free official ISIN; their id is the MoF issue number.
_JGBI_ID = re.compile(r"^JGBI-\d{3}$")


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.used_sources: dict[str, str] = {}
        self.rescale: list[str] = []  # Basisindex rescaling report (information)
        self.calendar_lines: list[str] = []  # rows per calendar (information)

    def err(self, where: str, msg: str) -> None:
        self.errors.append(f"{where}: {msg}")

    def use(self, key: object, where: str) -> None:
        if not isinstance(key, str) or not key:
            self.err(where, f"bad source key {key!r}")
        else:
            self.used_sources.setdefault(key, where)


def _is_date(s: object) -> bool:
    if not isinstance(s, str):
        return False
    try:
        dt.date.fromisoformat(s)
        return True
    except ValueError:
        return False


def _collect_sources(obj: object, rep: Report, where: str) -> None:
    """Register every `source` value found anywhere in a TOML document."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "source":
                rep.use(v, where)
            else:
                _collect_sources(v, rep, f"{where}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _collect_sources(v, rep, f"{where}[{i}]")


def _load(path: Path, rep: Report) -> dict | None:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        rep.err(str(path), f"cannot parse: {e}")
        return None


def check_instrument_keys(d: dict) -> list[str]:
    """Contract errors on the top-level keys of an instrument TOML (missing, unknown, dates)."""
    errs = [f"missing {f}" for f in INSTRUMENT_FIELDS if f not in d]
    errs += [f"unknown key {k!r}" for k in sorted(set(d) - set(INSTRUMENT_FIELDS) - INSTRUMENT_OPTIONAL)]
    errs += [f"{f} is not an ISO date" for f in INSTRUMENT_DATES if f in d and not _is_date(d[f])]
    if "coupon_percent" in d and not _DEC.match(str(d["coupon_percent"])):
        errs.append("coupon_percent is not a decimal string")
    return errs


_Q5, _Q6 = Decimal("1e-5"), Decimal("1e-6")


def rescale_variants(old_base_index: str, old_value: str, new_value: str) -> tuple[str, str]:
    """(T6->R5, R5) of old_base_index x new_value / old_value, from the exact quotient."""
    with localcontext() as ctx:
        ctx.prec = 60
        q = Decimal(old_base_index) * Decimal(new_value) / Decimal(old_value)
        t6r5 = q.quantize(_Q6, rounding=ROUND_DOWN).quantize(_Q5, rounding=ROUND_HALF_UP)
        r5 = q.quantize(_Q5, rounding=ROUND_HALF_UP)
    return str(t6r5), str(r5)


def check_rounding(chain: object, rep: Report, where: str) -> None:
    if not isinstance(chain, list) or not chain:
        rep.err(where, "rounding must be a non-empty list of {decimals, mode}")
        return
    for step in chain:
        if not isinstance(step, dict) or set(step) != {"decimals", "mode"}:
            rep.err(where, f"bad rounding step {step!r}")
        elif not isinstance(step["decimals"], int) or step["decimals"] < 0 or step["mode"] not in ROUNDING_MODES:
            rep.err(where, f"bad rounding step {step!r}")


def _read_calendar(path: Path, rep: Report) -> tuple[str, str, list[str], list[dict[str, str]]] | None:
    """Coverage bounds as written, header and rows of a calendar CSV; None after reporting an error."""
    lines = path.read_text(encoding="utf-8").splitlines()
    cov = next((_COVERAGE.match(ln) for ln in lines if ln.startswith("#") and "coverage" in ln), None)
    if cov is None:
        rep.err(path.name, "missing '# coverage: A..B' header comment")
        return None
    body = [ln for ln in lines if ln and not ln.startswith("#")]
    reader = csv.DictReader(body)
    return cov.group(1), cov.group(2), list(reader.fieldnames or []), list(reader)


def check_calendars(data: Path, rep: Report, indices: dict[str, dict], *, today: str | None = None) -> None:
    if today is None:
        today = dt.date.today().isoformat()
    for p in sorted((data / "calendars" / "business").glob("*.csv")):
        got = _read_calendar(p, rep)
        if got is None:
            continue
        lo, hi, header, rows = got
        if header != BUSINESS_HEADER:
            rep.err(p.name, f"header {header}")
            continue
        if not (_is_date(lo) and _is_date(hi) and lo <= hi):
            rep.err(p.name, f"bad coverage {lo}..{hi}")
            continue
        prev = ""
        for i, row in enumerate(rows, start=1):
            where = f"calendars/business/{p.name}:{i}"
            if not _is_date(row["date"]):
                rep.err(where, "bad date")
                continue
            if not lo <= row["date"] <= hi:
                rep.err(where, f"{row['date']} outside coverage {lo}..{hi}")
            if row["date"] <= prev:
                rep.err(where, "dates not strictly increasing")
            prev = row["date"]
            if not row["name"]:
                rep.err(where, "empty name")
            rep.use(row["source_key"], where)
        rep.calendar_lines.append(f"business {p.stem}: {len(rows)} holidays, coverage {lo}..{hi}")
    for p in sorted((data / "calendars" / "publication").glob("*.csv")):
        got = _read_calendar(p, rep)
        if got is None:
            continue
        lo, hi, header, rows = got
        if header != PUBLICATION_HEADER:
            rep.err(p.name, f"header {header}")
            continue
        if not (_MONTH.match(lo) and _MONTH.match(hi) and lo <= hi):
            rep.err(p.name, f"bad coverage {lo}..{hi}")
            continue
        if p.stem not in indices:
            rep.err(p.name, f"no data/indices/{p.stem}.toml")
        months: set[str] = set()
        keys: set[tuple[str, str]] = set()
        for i, row in enumerate(rows, start=1):
            where = f"calendars/publication/{p.name}:{i}"
            if row["index_id"] != p.stem:
                rep.err(where, f"index_id {row['index_id']!r} != file name")
            if not _MONTH.match(row["ref_month"]):
                rep.err(where, "bad ref_month")
                continue
            if not lo <= row["ref_month"] <= hi:
                rep.err(where, f"{row['ref_month']} outside coverage {lo}..{hi}")
            months.add(row["ref_month"])
            if row["release"] not in RELEASES:
                rep.err(where, f"bad release {row['release']!r}")
            elif row["release"] == "flash" and not indices.get(p.stem, {}).get("in_flash"):
                rep.err(where, "flash release for an index whose definition has no in_flash = true")
            if (row["ref_month"], row["release"]) in keys:
                rep.err(where, "duplicate (ref_month, release)")
            keys.add((row["ref_month"], row["release"]))
            if not _is_date(row["release_date"]):
                rep.err(where, "bad release_date")
            elif row["release_date"][:7] < row["ref_month"]:
                rep.err(where, "released before its reference month")
            elif row["status"] == "published" and row["release_date"] >= today:
                rep.err(where, f"published release {row['release_date']} must be before {today}")
            if row["release_time"] and not _TIME.match(row["release_time"]):
                rep.err(where, f"bad release_time {row['release_time']!r}")
            if not row["tz"]:
                rep.err(where, "empty tz")
            if row["status"] not in RELEASE_STATUSES:
                rep.err(where, f"bad status {row['status']!r}")
            rep.use(row["source_key"], where)
        # Statuses must be a clean split by date: no scheduled row before a published one.
        dated = sorted((r["release_date"], r["status"]) for r in rows if _is_date(r["release_date"]))
        seen_scheduled = False
        for d, s in dated:
            if s == "scheduled":
                seen_scheduled = True
            elif seen_scheduled:
                rep.err(p.name, f"published row dated {d} after a scheduled row")
                break
        y, m = int(lo[:4]), int(lo[5:])
        while f"{y:04d}-{m:02d}" <= hi:
            if f"{y:04d}-{m:02d}" not in months:
                rep.err(p.name, f"reference month {y:04d}-{m:02d} inside the coverage has no release")
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        n_pub = sum(1 for r in rows if r["status"] == "published")
        rep.calendar_lines.append(
            f"publication {p.stem}: {len(rows)} rows ({n_pub} published), reference months {lo}..{hi}")


def validate(data: Path) -> Report:
    rep = Report()
    today = dt.date.today().isoformat()
    sources: dict = {}
    source_files = ([data / "sources.toml"] if (data / "sources.toml").exists() else []) + sorted(
        (data / "sources").glob("*.toml")
    )
    for sf in source_files:
        for key, entry in (_load(sf, rep) or {}).items():
            if key in sources:
                rep.err(f"{sf.name}[{key}]", "source key defined twice")
            sources[key] = entry
    for key, entry in sources.items():
        for f in SOURCE_FIELDS:
            if not isinstance(entry, dict) or not entry.get(f):
                rep.err(f"sources.toml[{key}]", f"missing {f}")
        if isinstance(entry, dict) and not _is_date(entry.get("retrieved_on")):
            rep.err(f"sources.toml[{key}]", "retrieved_on is not an ISO date")
        elif isinstance(entry, dict) and entry["retrieved_on"] > today:
            rep.err(f"sources.toml[{key}]", f"retrieved_on {entry['retrieved_on']} is in the future")

    indices: dict[str, dict] = {}
    for p in sorted((data / "indices").glob("*.toml")):
        d = _load(p, rep)
        if d is None:
            continue
        _collect_sources(d, rep, p.name)
        for f in ("id", "name", "publisher", "series", "published_decimals", "current_base", "bases"):
            if f not in d:
                rep.err(p.name, f"missing {f}")
        if d.get("id") != p.stem:
            rep.err(p.name, f"id {d.get('id')!r} != file name")
        for k in set(d) - INDEX_FIELDS:
            rep.err(p.name, f"unknown key {k!r}")
        for b in d.get("bases", []):
            for k in set(b) - BASE_FIELDS:
                rep.err(p.name, f"bases: unknown key {k!r}")
        for r in d.get("rebasings", []):
            for k in set(r) - REBASING_FIELDS:
                rep.err(p.name, f"rebasings: unknown key {k!r}")
        bases = {b.get("id") for b in d.get("bases", [])}
        if d.get("current_base") not in bases:
            rep.err(p.name, "current_base not in bases")
        for r in d.get("rebasings", []):
            for f in ("from_base", "to_base", "link_month", "old_value", "new_value", "source"):
                if f not in r:
                    rep.err(p.name, f"rebasing missing {f}")
            if r.get("from_base") not in bases or r.get("to_base") not in bases:
                rep.err(p.name, "rebasing refers to an unknown base")
            if not _MONTH.match(str(r.get("link_month", ""))):
                rep.err(p.name, "bad link_month")
            for f in ("old_value", "new_value"):
                if not _DEC.match(str(r.get(f, ""))):
                    rep.err(p.name, f"{f} is not a decimal string")
        indices[p.stem] = d

    conventions: dict[str, str | None] = {}  # convention id -> index id
    for p in sorted((data / "conventions").glob("*.toml")):
        d = _load(p, rep)
        if d is None:
            continue
        _collect_sources(d, rep, p.name)
        if d.get("id") != p.stem:
            rep.err(p.name, f"id {d.get('id')!r} != file name")
        if d.get("kind", "bond") != "bond":
            rep.err(p.name, "kind must be bond")
        for f in CONVENTION_FIELDS:
            if f not in d:
                rep.err(p.name, f"missing field {f}")
        switch_bases: list = []
        for name, v in d.items():
            if name in ("id", "kind"):
                continue
            where = f"{p.name}.{name}"
            if name not in CONVENTION_FIELDS and name not in OPTIONAL_CONVENTION_FIELDS:
                rep.err(where, "unknown field")
                continue
            allowed = FIELD_KEYS | FIELD_DOC_KEYS | ({"switches"} if name == "rebasing_rule" else set())
            if not isinstance(v, dict) or not FIELD_KEYS <= set(v) or set(v) - allowed:
                rep.err(where, f"field needs {sorted(FIELD_KEYS)}, may add {sorted(allowed - FIELD_KEYS)}")
                continue
            for k in FIELD_DOC_KEYS & set(v):
                if not isinstance(v[k], str) or not v[k].strip():
                    rep.err(where, f"{k} must be a non-empty string")
            if v["status"] not in STATUSES:
                rep.err(where, f"status {v['status']!r}")
            if name in ROUNDING_FIELDS:
                check_rounding(v["value"], rep, where)
            if name in VOCAB and v["value"] not in VOCAB[name]:
                rep.err(where, f"value {v['value']!r} not in {sorted(VOCAB[name])}")
            if name in ("lag_months", "anchor_day") and (not isinstance(v["value"], int) or v["value"] < 0):
                rep.err(where, "must be a non-negative integer")
            if name == "rebasing_rule":
                sw = v.get("switches", [])
                if v["value"] == "none":
                    if "switches" in v:
                        rep.err(where, "switches not allowed when the rebasing rule is 'none'")
                    sw = []
                elif not isinstance(sw, list) or not sw:
                    rep.err(where, "switches must be a non-empty list")
                    sw = []
                dates = []
                for x in sw:
                    if not isinstance(x, dict) or not {"from_base", "to_base", "effective_from"} <= set(x) \
                            or set(x) - {"from_base", "to_base", "effective_from", "source"} \
                            or not _is_date(x.get("effective_from")):
                        rep.err(where, f"bad switch {x!r}")
                    else:
                        dates.append(x["effective_from"])
                if dates != sorted(dates):
                    rep.err(where, "switches not in effective_from order")
                switch_bases = [(x.get("from_base"), x.get("to_base")) for x in sw if isinstance(x, dict)]
        # A missing or malformed [index] table is already reported above.
        index_id = d["index"].get("value") if isinstance(d.get("index"), dict) else None
        if index_id is not None and index_id not in indices:
            rep.err(p.name, f"unknown index {index_id!r}")
        elif index_id is not None:
            ib = {b.get("id") for b in indices[index_id].get("bases", [])}
            for fb, tb in switch_bases:
                if fb not in ib or tb not in ib:
                    rep.err(p.name, f"rebasing switch {fb!r}->{tb!r}: unknown base")
        conventions[p.stem] = index_id

    for p in sorted((data / "instruments").glob("*.toml")):
        d = _load(p, rep)
        if d is None:
            continue
        _collect_sources(d, rep, p.name)
        for e in check_instrument_keys(d):
            rep.err(p.name, e)
        ident = str(d.get("id"))
        if d.get("id") != p.stem or not (_ISIN.match(ident) or (_JGBI_ID.match(ident) and d.get("family") == "JGBI")):
            rep.err(p.name, "id must be the ISIN (or JGBI-NNN for the JGBI family, ADR-0016) and match the file name")
        if d.get("family") not in conventions:
            rep.err(p.name, f"unknown family {d.get('family')!r}")
            continue
        if conventions[d["family"]] not in indices:
            continue  # reported on the convention
        idx = indices[conventions[d["family"]]]
        idx_bases = {b.get("id") for b in idx.get("bases", [])}
        seen = set()
        for b in d.get("base_reference_index", []):
            if set(b) != {"base", "value", "source"}:
                rep.err(p.name, f"base_reference_index entry {b!r} needs base, value, source")
                continue
            if b["base"] not in idx_bases:
                rep.err(p.name, f"unknown base {b['base']!r}")
            if b["base"] in seen:
                rep.err(p.name, f"duplicate base {b['base']!r}")
            seen.add(b["base"])
            if not _DEC.match(str(b["value"])):
                rep.err(p.name, f"base value {b['value']!r} is not a decimal string")
        published = {b.get("base"): str(b.get("value")) for b in d.get("base_reference_index", [])
                     if isinstance(b, dict)}
        for r in idx.get("rebasings", []):
            old, new = published.get(r.get("from_base")), published.get(r.get("to_base"))
            if old is None or new is None or not _DEC.match(old) or not _DEC.match(new):
                continue
            t6r5, r5 = rescale_variants(old, r["old_value"], r["new_value"])
            ok = [n for n, x in (("T6->R5", t6r5), ("R5", r5)) if x == new]
            rep.rescale.append(
                f"{d['id']}: {r['to_base']} published {new}; {old} x {r['new_value']}/{r['old_value']}"
                f" -> T6->R5 {t6r5}, R5 {r5}; "
                f"{'variants coincide' if t6r5 == r5 else 'variants differ'}; "
                f"match: {', '.join(ok) if ok else 'NONE'}")
            if not ok:
                rep.err(p.name, f"published {r['to_base']} Basisindex {new} matches no rescale variant")

    for p in sorted((data / "fixings").glob("*.csv")):
        with open(p, newline="", encoding="utf-8") as fh:
            r = csv.DictReader(fh)
            if r.fieldnames != FIXINGS_HEADER:
                rep.err(p.name, f"header {r.fieldnames}")
                continue
            revisions: dict[tuple, set[int]] = {}
            for i, row in enumerate(r, start=2):
                where = f"{p.name}:{i}"
                if row["index_id"] != p.stem:
                    rep.err(where, f"index_id {row['index_id']!r} != file name")
                if row["index_id"] not in indices:
                    rep.err(where, f"unknown index {row['index_id']}")
                elif row["base"] not in {b.get("id") for b in indices[row["index_id"]].get("bases", [])}:
                    rep.err(where, f"unknown base {row['base']}")
                if not _MONTH.match(row["ref_month"]):
                    rep.err(where, "bad ref_month")
                # Read as text: int, and Decimal without its C version, refuse more than 4300 digits.
                digits = row["value"].replace(".", "").lstrip("0")
                if not _DEC.fullmatch(row["value"]):
                    rep.err(where, "value is not a decimal string")
                elif digits.startswith("-") or not any(map(int, digits)):
                    rep.err(where, f"value {row['value']} is not positive")
                else:
                    # Fewer decimals is legitimate: older publications (BLS before 2007, INSEE) were less precise.
                    places = len(row["value"].partition(".")[2])
                    published = indices.get(row["index_id"], {}).get("published_decimals")
                    # Article 16 gives no rounding rule for the MEF substitute.
                    mef = (row["index_id"], row["vintage"], row["publisher"]) == ("HICPXT_EA", "substitute", "MEF")
                    if mef and places > 15:
                        rep.err(where, "MEF substitute exceeds the decimal range for interpolation (at most 15 decimal places)")
                    # Interpolation multiplies the mantissa by the days of the month, up to 31, in int64.
                    elif mef and (len(digits) > 18 or int(digits) > 2**63 // 31):
                        rep.err(where, "MEF substitute exceeds the decimal range for interpolation "
                                       f"(at most {2**63 // 31} without the decimal point)")
                    elif not mef and isinstance(published, int) and places > published:
                        rep.err(where, f"value {row['value']} has {places} decimals, the index publishes {published}")
                if row["vintage"] not in VINTAGES:
                    rep.err(where, f"bad vintage {row['vintage']}")
                rev = int(row["revision"]) if row["revision"].isascii() and row["revision"].isdigit() else None
                if rev is None:
                    rep.err(where, "bad revision")
                else:
                    chain = _chain(Fixing.from_row(row))  # merge_fixings' numbering
                    seen = revisions.setdefault(chain, set())
                    if rev in seen:
                        rep.err(where, f"duplicate {(*chain, rev)}")
                    seen.add(rev)
                    if row["vintage"] == "revised" and rev == 0:
                        rep.err(where, "vintage revised at revision 0")
                instant = _INSTANT.match(row["published_on"])
                if row["published_on"] and not _is_date(instant.group(1) if instant else row["published_on"]):
                    rep.err(where, "bad published_on")
                if not _is_date(row["retrieved_on"]):
                    rep.err(where, "bad retrieved_on")
                elif row["retrieved_on"] > today:
                    rep.err(where, f"retrieved_on {row['retrieved_on']} is in the future")
                rep.use(row["source_key"], where)
            for group, revs in revisions.items():
                if revs != set(range(len(revs))):
                    rep.err(p.name, f"revisions of {group} are {sorted(revs)}, not contiguous from 0")

    all_bases = {b.get("id") for i in indices.values() for b in i.get("bases", [])}
    # key -> (expected, where) of its first row, and source_key -> where of each source seen for it
    golden: dict[tuple[str, str, str, str], tuple[str, str, dict[str, str]]] = {}
    for p in sorted((data / "golden").glob("*/*.csv")):
        with open(p, newline="", encoding="utf-8") as fh:
            r = csv.DictReader(fh)
            want = MANIFEST_HEADER if p.name == "manifest.csv" else GOLDEN_HEADER
            if r.fieldnames != want:
                rep.err(str(p), f"header {r.fieldnames}")
                continue
            if p.name == "manifest.csv":
                for row in r:
                    if not re.fullmatch(r"[0-9a-f]{64}", row["sha256"]) or not _is_date(row["retrieved_on"]):
                        rep.err(str(p), f"bad manifest row {row}")
                    elif row["retrieved_on"] > today:
                        rep.err(str(p), f"{row['file']}: retrieved_on {row['retrieved_on']} is in the future")
                continue
            for i, row in enumerate(r, start=2):
                where = f"{p.parent.name}/{p.name}:{i}"
                if row["quantity"] not in ("ref_index", "index_ratio"):
                    rep.err(where, f"bad quantity {row['quantity']}")
                if not _DEC.match(row["expected"]):
                    rep.err(where, "expected is not a decimal string")
                else:
                    # The same value from two sources (a prospectus example and the daily table) is fine.
                    gk = (row["instrument_id"], row["date"], row["quantity"], row["base"])
                    expected, first, by_source = golden.setdefault(gk, (row["expected"], where, {}))
                    if Decimal(expected) != Decimal(row["expected"]):
                        rep.err(where, f"{gk}: expected {row['expected']} conflicts with {expected} at {first}")
                    elif row["source_key"] in by_source:
                        rep.err(where, f"{gk}: duplicates {by_source[row['source_key']]}")
                    by_source.setdefault(row["source_key"], where)
                if not _is_date(row["date"]):
                    rep.err(where, "bad date")
                if row["base"] and row["base"] not in all_bases:
                    rep.err(where, f"unknown base {row['base']!r}")
                if not (data / "instruments" / f"{row['instrument_id']}.toml").exists():
                    rep.err(where, f"unknown instrument {row['instrument_id']}")
                rep.use(row["source_key"], where)

    check_calendars(data, rep, indices, today=today)

    for key, where in sorted(rep.used_sources.items()):
        if key not in sources:
            message = f"source key {key!r} not in the source bibliography"
            if key.startswith(("fed-k8-", "sifma-holidays-")):
                message += f". Document this edition in sources/calendars.toml under [{key}]"
            rep.err(where, message)
    return rep


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    data = Path(argv[0]) if argv else Path("data")
    rep = validate(data)
    for line in rep.rescale:
        print("basisindex", line)
    for line in rep.calendar_lines:
        print("calendar", line)
    for e in rep.errors:
        print("ERROR", e)
    print(f"validate {data}: {len(rep.errors)} error(s), {len(rep.used_sources)} source keys used")
    return 1 if rep.errors else 0


if __name__ == "__main__":
    sys.exit(main())
