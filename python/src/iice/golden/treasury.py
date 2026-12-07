"""US Treasury golden files: TIPS Ref CPI and daily index ratios from Fiscal Data.

Datasets (Fiscal Data API, no key), as observed on 2026-12-01:

  tips_cpi_data_summary  one row per TIPS: cusip, series, interest_rate, original_issue_date,
                         dated_date, maturity_date, ref_cpi_on_dated_date (6 decimals, e.g.
                         "161.740000"), additional_issue_date
  tips_cpi_data_detail   one row per (cusip, index_date): ref_cpi and index_ratio (5 decimals),
                         pdf_link / xml_link of the TreasuryDirect file that published them

Each dataset is downloaded page by page (page[size] = 10000, a fixed sort so the page boundaries
are reproducible), one request at most every second. Pages are stored as received in
data/raw/treasury/<dataset>/page-NNNN.json. The sha256 in the manifest is the sha256 of the pages
concatenated in page order; its retrieved_on is the day a fetch replaced or confirmed the pages
(iice.golden.retrieval). A download is accepted only when the rows received equal the
`total-count` announced by the API.

Values are kept as published strings. The ISIN of a TIPS is "US" + CUSIP + ISO 6166 check digit.

Usage:
    python -m iice.golden.treasury fetch       [--raw data/raw/treasury]
    python -m iice.golden.treasury instruments [--raw ...] --out data/instruments
    python -m iice.golden.treasury golden      [--raw ...] --out data/golden/treasury
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from iice.golden import retrieval
from iice.ingest.common import download, repo_root, today

ISSUER = "US_TREASURY"
FAMILY = "TIPS"
BASE = "1982-84=100"
API = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/"
PAGE_SIZE = 10000
MIN_INTERVAL = 1.0  # seconds between two requests
RETRY_INTERVAL = 1.0
LICENCE = "FiscalData-open"  # docs/DATA_LICENCES.md

# dataset -> (sort, source key)
DATASETS = {
    "tips_cpi_data_summary": ("cusip,dated_date", "fiscaldata-tips-summary"),
    "tips_cpi_data_detail": ("index_date,cusip", "fiscaldata-tips-detail"),
}
SUMMARY, DETAIL = "tips_cpi_data_summary", "tips_cpi_data_detail"

GOLDEN_HEADER = ["issuer", "instrument_id", "date", "quantity", "expected", "base", "source_key"]
MANIFEST_HEADER = ["issuer", "file", "url", "retrieved_on", "sha256", "licence"]

_CUSIP = re.compile(r"^[0-9A-Z]{8}[0-9]$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DEC = re.compile(r"^\d+\.\d+$")


# ---------------------------------------------------------------- ISIN

def isin_check_digit(body: str) -> str:
    """ISO 6166 check digit of an 11-character ISIN body (country code + national code).

    Letters become two digits (A=10 .. Z=35); the Luhn algorithm runs on the digit string,
    doubling every second digit from the right."""
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}", body):
        raise ValueError(f"bad ISIN body {body!r}")
    digits = "".join(str(int(c, 36)) for c in body)
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 0:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return str((10 - total % 10) % 10)


def cusip_to_isin(cusip: str) -> str:
    if not _CUSIP.match(cusip):
        raise ValueError(f"bad CUSIP {cusip!r}")
    body = "US" + cusip
    return body + isin_check_digit(body)


# ---------------------------------------------------------------- download

def query_url(dataset: str) -> str:
    """Exact request URL, without the page number."""
    sort, _ = DATASETS[dataset]
    return f"{API}{dataset}?sort={sort}&page%5Bsize%5D={PAGE_SIZE}"


def page_path(raw_dir: Path, dataset: str, number: int) -> Path:
    return raw_dir / dataset / f"page-{number:04d}.json"


def _page_rows(path: Path) -> list:
    return json.loads(path.read_bytes())["data"]


def _get(url: str, dest: Path, last: list[float]) -> bytes:
    wait = MIN_INTERVAL - (time.monotonic() - last[0])
    if wait > 0:
        time.sleep(wait)
    try:
        return download(url, dest, _page_rows)
    finally:
        last[0] = time.monotonic()


def fetch_dataset(dataset: str, raw_dir: Path, retries: int = 3) -> tuple[int, int, list[int]]:
    """Download every page of `dataset`. Returns (total-count announced, rows received, missing pages).

    Pages go first to a staging directory of this run only, <raw_dir>/.part-<unique>/<dataset>/. The
    stored pages are replaced, as a whole, only when every page arrived, the rows add up to
    total-count, every row holds what the golden build reads (CHECKS) and they are not fewer than the
    stored rows; otherwise the stored pages stay and ValueError says why (missing pages are returned).
    The stored pages are moved into the staging directory before the new ones go in, and moved back if
    that fails; the run removes its staging directory and nothing else."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".part-", dir=raw_dir))
    try:
        return _fetch_staged(dataset, raw_dir, stage, retries)
    finally:
        if (stage / ".old").exists() and not (raw_dir / dataset).exists():
            # Install and restore both failed: the backup is the only copy, so the stage stays.
            print(f"{dataset}: stored pages could not be put back; they are in {stage / '.old'}", file=sys.stderr)
        else:
            shutil.rmtree(stage, ignore_errors=True)


def _fetch_staged(dataset: str, raw_dir: Path, stage: Path, retries: int) -> tuple[int, int, list[int]]:
    base = query_url(dataset)
    last = [0.0]
    first = json.loads(_get(base + "&page%5Bnumber%5D=1", page_path(stage, dataset, 1), last))
    total, pages = int(first["meta"]["total-count"]), int(first["meta"]["total-pages"])
    missing = []
    for n in range(2, pages + 1):
        try:
            _get(f"{base}&page%5Bnumber%5D={n}", page_path(stage, dataset, n), last)
        except Exception as e:  # noqa: BLE001 - retried below, page by page
            print(f"{dataset}: page {n} failed ({e}); will retry", file=sys.stderr)
            missing.append(n)
    for _ in range(retries):
        if not missing:
            break
        still = []
        for n in missing:
            time.sleep(RETRY_INTERVAL)
            try:
                _get(f"{base}&page%5Bnumber%5D={n}", page_path(stage, dataset, n), last)
            except Exception as e:  # noqa: BLE001
                print(f"{dataset}: page {n} failed again ({e})", file=sys.stderr)
                still.append(n)
        missing = still
    if missing:
        return total, 0, missing
    rows = load_rows(stage, dataset)
    try:
        CHECKS[dataset](rows)  # what the golden build reads, checked before the stored pages go
    except (KeyError, TypeError, ValueError) as e:
        raise ValueError(f"{dataset}: content rejected ({type(e).__name__}: {e}); stored pages kept") from e
    received = len(rows)
    try:
        stored = len(load_rows(raw_dir, dataset))
    except (OSError, ValueError, KeyError):  # no stored pages, or pages that no longer add up
        stored = 0
    if received < stored:
        raise ValueError(f"{dataset}: {received} rows received, fewer than the {stored} stored; stored pages kept")
    dest, backup = raw_dir / dataset, stage / ".old"
    if dest.exists():
        os.replace(dest, backup)
    try:
        os.replace(stage / dataset, dest)
    except BaseException:
        if backup.exists():
            os.replace(backup, dest)
        raise
    return total, received, missing


# ---------------------------------------------------------------- parsing

def page_files(raw_dir: Path, dataset: str) -> list[Path]:
    files = sorted((raw_dir / dataset).glob("page-*.json"))
    if not files:
        raise FileNotFoundError(f"no pages under {raw_dir / dataset}; run `fetch` first")
    return files


def parse_pages(pages: list[bytes], dataset: str) -> list[dict[str, str]]:
    """Rows of the pages, in order. Checks page numbering and the announced total-count."""
    rows: list[dict[str, str]] = []
    total = None
    for i, raw in enumerate(pages, start=1):
        doc = json.loads(raw)
        meta = doc["meta"]
        if total is None:
            total = int(meta["total-count"])
        elif int(meta["total-count"]) != total:
            raise ValueError(f"{dataset}: total-count changed between pages ({total} -> {meta['total-count']})")
        if int(meta["total-pages"]) != len(pages):
            raise ValueError(f"{dataset}: {len(pages)} pages on disk, API announces {meta['total-pages']}")
        if f"page%5Bnumber%5D={i}&" not in doc["links"]["self"]:
            raise ValueError(f"{dataset}: page {i} is {doc['links']['self']!r}")
        rows.extend(doc["data"])
    if total is None or len(rows) != total:
        raise ValueError(f"{dataset}: {len(rows)} rows received, total-count {total}")
    return rows


def load_rows(raw_dir: Path, dataset: str) -> list[dict[str, str]]:
    return parse_pages([p.read_bytes() for p in page_files(raw_dir, dataset)], dataset)


def raw_sha256(raw_dir: Path, dataset: str) -> str:
    h = hashlib.sha256()
    for p in page_files(raw_dir, dataset):
        h.update(p.read_bytes())
    return h.hexdigest()


@dataclass(frozen=True)
class Tips:
    cusip: str
    isin: str
    series: str
    coupon: str
    issue_date: str
    dated_date: str
    maturity_date: str
    ref_cpi_dated: str  # as published (6 decimals)


def summary_instruments(rows: list[dict[str, str]]) -> dict[str, Tips]:
    """One Tips per CUSIP. Several summary rows for a CUSIP (reopenings) must agree on every
    field read here."""
    out: dict[str, Tips] = {}
    for r in rows:
        cusip = r["cusip"].strip()
        for k in ("dated_date", "maturity_date", "original_issue_date"):
            if not _DATE.match(r[k]):
                raise ValueError(f"{cusip}: {k} = {r[k]!r}")
        for k in ("interest_rate", "ref_cpi_on_dated_date"):
            if not _DEC.match(r[k]):
                raise ValueError(f"{cusip}: {k} = {r[k]!r}")
        t = Tips(cusip, cusip_to_isin(cusip), r["series"].strip(), r["interest_rate"], r["original_issue_date"],
                 r["dated_date"], r["maturity_date"], r["ref_cpi_on_dated_date"])
        if cusip in out and out[cusip] != t:
            raise ValueError(f"{cusip}: summary rows disagree ({out[cusip]} vs {t})")
        out[cusip] = t
    return out


def _toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def instrument_toml(t: Tips) -> str:
    src = DATASETS[SUMMARY][1]
    return "\n".join([
        "# Generated by iice.golden.treasury from Fiscal Data tips_cpi_data_summary; do not edit by hand.",
        "# id = ISIN computed from the CUSIP (ISO 6166). base_reference_index = ref_cpi_on_dated_date",
        "# as published (6 decimals).",
        f"id = {_toml_str(t.isin)}",
        f"name = {_toml_str(f'{t.series} (CUSIP {t.cusip})')}",
        f"family = {_toml_str(FAMILY)}",
        f"issue_date = {_toml_str(t.issue_date)}",
        f"dated_date = {_toml_str(t.dated_date)}",
        f"maturity_date = {_toml_str(t.maturity_date)}",
        f"coupon_percent = {_toml_str(t.coupon)}",
        f"source = {_toml_str(src)}",
        "",
        "[[base_reference_index]]",
        f"base = {_toml_str(BASE)}",
        f"value = {_toml_str(t.ref_cpi_dated)}",
        f"source = {_toml_str(src)}",
        "",
    ])


@dataclass
class GoldenSet:
    by_year: dict[str, list[list[str]]]
    ratio_rows: int
    ref_rows: int
    dates: int
    excluded_cusips: dict[str, int]  # CUSIP absent from the summary -> detail rows excluded


def check_detail(detail: list[dict[str, str]]) -> None:
    """Every detail row has a CUSIP, an index_date, a ref_cpi and an index_ratio as published, and
    appears once. The Ref CPI of a date is the same for every CUSIP."""
    seen: set[tuple[str, str]] = set()
    ref_of: dict[str, str] = {}
    for r in detail:
        cusip, d = r.get("cusip"), r.get("index_date")
        if not isinstance(cusip, str) or not cusip.strip() or not isinstance(d, str) or not _DATE.match(d):
            raise ValueError(f"detail row with CUSIP {cusip!r}, index_date {d!r}")
        cusip = cusip.strip()
        for k in ("ref_cpi", "index_ratio"):
            if not isinstance(r.get(k), str) or not _DEC.match(r[k]):
                raise ValueError(f"{cusip} {d}: {k} = {r.get(k)!r}")
        if (cusip, d) in seen:
            raise ValueError(f"duplicate detail row {cusip} {d}")
        seen.add((cusip, d))
        if ref_of.setdefault(d, r["ref_cpi"]) != r["ref_cpi"]:
            raise ValueError(f"{d}: Ref CPI differs between CUSIPs: {sorted({ref_of[d], r['ref_cpi']})}")


def golden_rows(detail: list[dict[str, str]], instruments: dict[str, Tips]) -> GoldenSet:
    """index_ratio: every detail row (CUSIP in the summary). ref_index: one row per index_date,
    attached to the first CUSIP (sorted) alive that date."""
    src = DATASETS[DETAIL][1]
    check_detail(detail)
    excluded: dict[str, int] = {}
    per_date: dict[str, list[dict[str, str]]] = {}
    for r in detail:
        cusip, d = r["cusip"].strip(), r["index_date"]
        if cusip not in instruments:
            excluded[cusip] = excluded.get(cusip, 0) + 1
            continue
        per_date.setdefault(d, []).append(r)
    by_year: dict[str, list[list[str]]] = {}
    ratio_rows = ref_rows = 0
    for d in sorted(per_date):
        rows = sorted(per_date[d], key=lambda r: r["cusip"].strip())
        out = by_year.setdefault(d[:4], [])
        first = instruments[rows[0]["cusip"].strip()].isin
        out.append([ISSUER, first, d, "ref_index", rows[0]["ref_cpi"], BASE, src])
        ref_rows += 1
        for r in rows:
            out.append([ISSUER, instruments[r["cusip"].strip()].isin, d, "index_ratio", r["index_ratio"], BASE, src])
            ratio_rows += 1
    return GoldenSet(by_year, ratio_rows, ref_rows, len(per_date), excluded)


# dataset -> check of its rows, run on a download before it replaces the stored pages
CHECKS = {SUMMARY: summary_instruments, DETAIL: check_detail}


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    data = buf.getvalue().encode("utf-8")
    path.write_bytes(data)
    return len(data)


def manifest_file(dataset: str) -> str:
    return f"{dataset}/page-*.json (pages concatenated in order)"


# ---------------------------------------------------------------- commands

def cmd_fetch(raw_dir: Path) -> int:
    ok = True
    for ds in DATASETS:
        total, received, missing = fetch_dataset(ds, raw_dir)
        status = "OK" if not missing and total == received else "MISMATCH"
        if status == "OK":
            retrieval.record(raw_dir, manifest_file(ds), raw_sha256(raw_dir, ds), today())
        print(f"{ds}: total-count={total} rows received={received} ({status})"
              + (f" missing pages: {missing}" if missing else ""))
        ok &= status == "OK"
    return 0 if ok else 1


def cmd_instruments(raw_dir: Path, out_dir: Path) -> int:
    rows = load_rows(raw_dir, SUMMARY)
    tips = summary_instruments(rows)
    distinct = {r["cusip"].strip() for r in rows}
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("US*.toml"):
        old.unlink()
    for t in tips.values():
        (out_dir / f"{t.isin}.toml").write_text(instrument_toml(t), encoding="utf-8")
    n = len(list(out_dir.glob("US*.toml")))
    print(f"summary rows={len(rows)} distinct CUSIPs={len(distinct)} instruments written={n}"
          f" ({'OK' if n == len(distinct) else 'MISMATCH'})")
    return 0 if n == len(distinct) else 1


def unknown_instruments(tips: dict[str, Tips], instruments_dir: Path) -> list[str]:
    """CUSIPs of the summary with no <instruments_dir>/<ISIN>.toml (a TIPS issued since the
    instrument definitions were generated), sorted."""
    return sorted(c for c, t in tips.items() if not (instruments_dir / f"{t.isin}.toml").is_file())


def cmd_golden(raw_dir: Path, out_dir: Path, instruments_dir: Path | None = None) -> int:
    """Write the golden files. With `instruments_dir`, the rows of a TIPS that has no instrument
    definition there are left out (listed, not an error): the engine could not price them."""
    tips = summary_instruments(load_rows(raw_dir, SUMMARY))
    unknown = unknown_instruments(tips, instruments_dir) if instruments_dir is not None else []
    tips = {c: t for c, t in tips.items() if c not in unknown}
    detail = load_rows(raw_dir, DETAIL)
    g = golden_rows(detail, tips)
    if not g.by_year:
        print("no golden row left (no TIPS with an instrument definition); golden files kept")
        return 1
    if unknown:
        print(f"TIPS without an instrument definition, rows left out: {', '.join(unknown)}")
    date = retrieval.dates(raw_dir, out_dir / "manifest.csv")  # before the stored manifest goes
    # One hash per dataset, for both fields: a fetch replacing the pages in between cannot split them.
    manifest = [[ISSUER, manifest_file(ds), query_url(ds), date(manifest_file(ds), h), h, LICENCE]
                for ds in DATASETS for h in [raw_sha256(raw_dir, ds)]]
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.csv"):
        old.unlink()
    size = 0
    for year, rows in sorted(g.by_year.items()):
        size += _write_csv(out_dir / f"{year}.csv", GOLDEN_HEADER, rows)
    size += _write_csv(out_dir / "manifest.csv", MANIFEST_HEADER, manifest)
    excluded = sum(g.excluded_cusips.values())
    ok_ratio = g.ratio_rows + excluded == len(detail)
    print(f"detail rows={len(detail)} index_ratio rows={g.ratio_rows} excluded rows={excluded}"
          f" (CUSIPs absent from the summary or without a definition: {sorted(g.excluded_cusips) or 'none'})"
          f" ({'OK' if ok_ratio else 'MISMATCH'})")
    print(f"distinct dates={g.dates} ref_index rows={g.ref_rows} ({'OK' if g.dates == g.ref_rows else 'MISMATCH'})")
    print(f"files={len(g.by_year)} years {min(g.by_year)}..{max(g.by_year)}; total size {size} bytes"
          f" ({size / 1e6:.2f} MB)")
    return 0 if ok_ratio and g.dates == g.ref_rows else 1


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("command", choices=["fetch", "instruments", "golden"])
    p.add_argument("--raw", default=str(root / "data" / "raw" / "treasury"))
    p.add_argument("--out", default=None)
    a = p.parse_args(argv)
    raw = Path(a.raw)
    if a.command == "fetch":
        return cmd_fetch(raw)
    if a.command == "instruments":
        return cmd_instruments(raw, Path(a.out or root / "data" / "instruments"))
    return cmd_golden(raw, Path(a.out or root / "data" / "golden" / "treasury"), root / "data" / "instruments")


if __name__ == "__main__":
    sys.exit(main())
