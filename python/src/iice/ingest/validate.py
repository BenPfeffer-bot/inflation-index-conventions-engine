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
  - fixings/*.csv: header, months, vintages, value strings, no duplicate (month, base, publisher, revision);
  - golden/*/*.csv: header, quantity, expected strings; manifest.csv header.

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

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib  # type: ignore[no-redef]

from iice.ingest.common import FIXINGS_HEADER, VINTAGES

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
    "fixing_policy": {"FirstPublication", "LatestAsOf", "Final"},
    "ratio_inputs": {"rounded_ref", "raw_ref"},
    "deflation_floor": {"none", "principal_at_maturity"},
    "missing_fixing": {"error"},
    "rebasing_rule": {"published_base_index", "none"},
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
_DEC = re.compile(r"^-?\d+(\.\d+)?$")
_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_ISIN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}\d$")


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.used_sources: dict[str, str] = {}
        self.rescale: list[str] = []  # Basisindex rescaling report (information)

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


def validate(data: Path) -> Report:
    rep = Report()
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

    conventions: dict[str, dict] = {}
    for p in sorted((data / "conventions").glob("*.toml")):
        d = _load(p, rep)
        if d is None:
            continue
        _collect_sources(d, rep, p.name)
        if d.get("id") != p.stem:
            rep.err(p.name, f"id {d.get('id')!r} != file name")
        if d.get("kind") not in ("bond", "swap"):
            rep.err(p.name, "kind must be bond or swap")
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
                    if not isinstance(x, dict) or set(x) != {"from_base", "to_base", "effective_from"} \
                            or not _is_date(x.get("effective_from")):
                        rep.err(where, f"bad switch {x!r}")
                    else:
                        dates.append(x["effective_from"])
                if dates != sorted(dates):
                    rep.err(where, "switches not in effective_from order")
                switch_bases = [(x.get("from_base"), x.get("to_base")) for x in sw if isinstance(x, dict)]
        if isinstance(d.get("index"), dict) and d["index"].get("value") not in indices:
            rep.err(p.name, f"unknown index {d['index'].get('value')!r}")
        else:
            ib = {b.get("id") for b in indices[d["index"]["value"]].get("bases", [])}
            for fb, tb in switch_bases:
                if fb not in ib or tb not in ib:
                    rep.err(p.name, f"rebasing switch {fb!r}->{tb!r}: unknown base")
        conventions[p.stem] = d

    for p in sorted((data / "instruments").glob("*.toml")):
        d = _load(p, rep)
        if d is None:
            continue
        _collect_sources(d, rep, p.name)
        for e in check_instrument_keys(d):
            rep.err(p.name, e)
        if d.get("id") != p.stem or not _ISIN.match(str(d.get("id"))):
            rep.err(p.name, "id must be the ISIN and match the file name")
        conv = conventions.get(str(d.get("family")))
        if conv is None:
            rep.err(p.name, f"unknown family {d.get('family')!r}")
            continue
        idx = indices.get(conv["index"]["value"], {})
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
            keys = set()
            for i, row in enumerate(r, start=2):
                where = f"{p.name}:{i}"
                if row["index_id"] not in indices:
                    rep.err(where, f"unknown index {row['index_id']}")
                elif row["base"] not in {b.get("id") for b in indices[row["index_id"]].get("bases", [])}:
                    rep.err(where, f"unknown base {row['base']}")
                if not _MONTH.match(row["ref_month"]):
                    rep.err(where, "bad ref_month")
                if not _DEC.match(row["value"]):
                    rep.err(where, "value is not a decimal string")
                if row["vintage"] not in VINTAGES:
                    rep.err(where, f"bad vintage {row['vintage']}")
                if not row["revision"].isdigit():
                    rep.err(where, "bad revision")
                if row["published_on"] and not _is_date(row["published_on"]):
                    rep.err(where, "bad published_on")
                if not _is_date(row["retrieved_on"]):
                    rep.err(where, "bad retrieved_on")
                k = (row["index_id"], row["ref_month"], row["base"], row["publisher"], row["revision"])
                if k in keys:
                    rep.err(where, f"duplicate {k}")
                keys.add(k)
                rep.use(row["source_key"], where)

    all_bases = {b.get("id") for i in indices.values() for b in i.get("bases", [])}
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
                continue
            for i, row in enumerate(r, start=2):
                where = f"{p.parent.name}/{p.name}:{i}"
                if row["quantity"] not in ("ref_index", "index_ratio"):
                    rep.err(where, f"bad quantity {row['quantity']}")
                if not _DEC.match(row["expected"]):
                    rep.err(where, "expected is not a decimal string")
                if not _is_date(row["date"]):
                    rep.err(where, "bad date")
                if row["base"] and row["base"] not in all_bases:
                    rep.err(where, f"unknown base {row['base']!r}")
                if not (data / "instruments" / f"{row['instrument_id']}.toml").exists():
                    rep.err(where, f"unknown instrument {row['instrument_id']}")
                rep.use(row["source_key"], where)

    for key, where in sorted(rep.used_sources.items()):
        if key not in sources:
            rep.err(where, f"source key {key!r} not in the source bibliography")
    return rep


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    data = Path(argv[0]) if argv else Path("data")
    rep = validate(data)
    for line in rep.rescale:
        print("basisindex", line)
    for e in rep.errors:
        print("ERROR", e)
    print(f"validate {data}: {len(rep.errors)} error(s), {len(rep.used_sources)} source keys used")
    return 1 if rep.errors else 0


if __name__ == "__main__":
    sys.exit(main())
