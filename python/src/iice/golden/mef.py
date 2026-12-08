"""MEF golden files: daily index ratios (coefficienti di indicizzazione) of the BTP€i.

Sources, as observed on 2026-12-01 (dt.mef.gov.it, HTTP 200, plain HTML and CSV):

  index page   .../dati_statistici/coefficienti_di_indicizzazione_btpei/            (bonds outstanding)
  archive page .../coefficienti_di_indicizzazione_btpei/archivio_coefficienti_indicizzazione.html
                                                                                  (matured bonds)
  bond page    one per BTP€i, with a year selector: GET <bond page>?selezione-anno=YYYY lists the
               monthly files of that year. CSV files exist from 2020 on; earlier years are PDF or
               XLS only and are not read here.

CSV format (one file per bond and per month, `;` separator, decimal comma, CRLF). Two layouts:

  2020-2025 files (cp1252, the euro sign is byte 0x80):
      COEFFICIENTI DI INDICIZZAZIONE DEI BTP€I;;;
      CON BASE   15/09/2004;;;
      IT0003745541 15/09/2004 - 15/09/2035 (CEDOLA REALE 2,35% ANNUO);;;
      ;DICEMBRE   2020   ;;
      ;Data;Coefficiente indicizzazione;
      ;01-dic-20;1,24731;
      "I coefficienti [...] Il valore dell'Inflazione di Riferimento al tempo base 15/09/2004 era
       pari a 83,81258 espresso in base 2015=100 in seguito al ribasamento dell'Indice Eurostat";;;
  2026 files (UTF-8 with BOM):
      COEFFICIENTI DI INDICIZZAZIONE BTP€i;;
      IT0005588881 15/11/2023-15/05/2036 (CEDOLA REALE 1,80% ANNUO);;
      ;DATA;BASE 15/11/2023
      ;01-feb-26;1,03903
      Il valore dell'Inflazione di Riferimento al tempo base 15/11/2023 era pari a 123,84667
      espresso in base 2015=100 in seguito al ribasamento dell'Indice Eurostat;;

The parser does not rely on the layout: it reads the ISIN line (ISIN, godimento - scadenza,
real coupon), every row whose cells are a date `dd-mmm-yy` (Italian month abbreviation) followed by
a decimal, and the footer sentence (base inflation and its index base). The published CI string is
kept as is (decimal comma -> point). The footer gives the index base of the file: base 2015=100 up
to February 2026, 2025=100 from 1 March 2026 (mef-rebase-2025 §3).

Usage:
    python -m iice.golden.mef --list
    python -m iice.golden.mef --out data/golden/mef [--offline] [--instruments data/instruments]
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import io
import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from iice.golden import retrieval
from iice.ingest.common import download, repo_root, sha256_file, today, writer_lock

ISSUER = "MEF"
SITE = "https://www.dt.mef.gov.it"
INDEX_PAGE = SITE + "/it/debito_pubblico/dati_statistici/coefficienti_di_indicizzazione_btpei/"
ARCHIVE_PAGE = INDEX_PAGE + "archivio_coefficienti_indicizzazione.html"
LICENCE = "MEF-NoteLegali"  # docs/DATA_LICENCES.md: no explicit grant, profit use needs written permission
SOURCE_KEYS = {"2015=100": "mef-coefficienti-b2015", "2025=100": "mef-coefficienti-b2025"}
GOLDEN_HEADER = ["issuer", "instrument_id", "date", "quantity", "expected", "base", "source_key"]
MANIFEST_HEADER = ["issuer", "file", "url", "retrieved_on", "sha256", "licence"]
FIRST_CSV_YEAR = 2020
THROTTLE_S = 1.0  # at least 1 s between two files of the same site

_MONTHS = {"gen": 1, "feb": 2, "mar": 3, "apr": 4, "mag": 5, "giu": 6,
           "lug": 7, "ago": 8, "set": 9, "ott": 10, "nov": 11, "dic": 12}
_BOND_PAGE = re.compile(r'href="(/it/debito_pubblico/dati_statistici/coefficienti_di_indicizzazione_btpei/'
                        r'coefficienti_indicizzazione_[^"/]+/)(?:index\.html)?"')
_YEAR_OPT = re.compile(r'<option value="(\d{4})"')
_CSV_LINK = re.compile(r'href="([^"]+\.csv)"', re.IGNORECASE)
_TITLE = re.compile(r"<title>(.*?)</title>", re.S)
_ISIN_LINE = re.compile(
    r"\b(IT\d{10})\s+(\d{2}/\d{2}/\d{4})\s*-\s*(\d{2}/\d{2}/\d{4})\s*\(CEDOLA REALE\s+(\d+(?:,\d+)?)\s*%\s*ANNUO\)")
_FOOTER = re.compile(
    r"al tempo base\s+(\d{2}/\d{2}/\d{4})\s+era\s+pari\s+a\s+(\d+,\d+)\s+espresso\s+in\s+base\s+(\d{4})\s*=\s*100")
_ROW_DATE = re.compile(r"(\d{2})-([a-z]{3})-(\d{2})")
_DEC_COMMA = re.compile(r"\d+(?:,\d+)?")
DECIMALS = 5


# ---------------------------------------------------------------------------------------------
# Inventory (HTML pages)

@dataclass
class BondPage:
    url: str
    title: str
    status: str  # "outstanding" | "matured"
    years: list[int] = field(default_factory=list)
    csv_urls: list[str] = field(default_factory=list)


def _html(path: Path) -> str:
    return path.read_bytes().decode("utf-8", errors="replace")


def _get(url: str, dest: Path, count: Callable[[str], list], shrink_ok: bool = False) -> str:
    """An inventory page; `count` gives the links or options that prove it is the expected page.
    Only the outstanding listing may hold fewer of them than the stored page (bonds mature)."""
    data = download(url, dest, lambda p: count(_html(p)), shrink_ok=shrink_ok)
    time.sleep(THROTTLE_S)
    return data.decode("utf-8", errors="replace")


def _year_options(page_html: str) -> list:
    return _YEAR_OPT.findall(page_html) + csv_links(page_html)


def _bond_page(page_html: str) -> list:
    """A bond page: its title and years (its CSV links follow the year shown, so they are not
    counted). Some bonds listed in the archive lead to the site's « Errore 404 » page (served with
    HTTP 200, no year): kept as the site serves it, it lists no file, and it never replaces a stored
    page that listed years. Any other page without a year is not a bond page."""
    titles, years = _TITLE.findall(page_html), _YEAR_OPT.findall(page_html)
    if not years and not any(t.strip().startswith("Errore 404") for t in titles):
        raise ValueError(f"no year and not the site's 404 page (title {titles[:1]})")
    return titles + years


def _csv_values(path: Path) -> list:
    cf = parse_csv(path.read_bytes(), path.name)
    return [(cf.isin, cf.dated_date, cf.maturity_date, cf.coupon, cf.base, cf.base_date, cf.base_ir)] + cf.rows


def bond_pages(listing_html: str) -> list[str]:
    seen: list[str] = []
    for m in _BOND_PAGE.finditer(listing_html):
        u = SITE + m.group(1)
        if u not in seen:
            seen.append(u)
    return seen


def csv_links(page_html: str) -> list[str]:
    out = []
    for m in _CSV_LINK.finditer(page_html):
        u = html.unescape(m.group(1))
        u = u if u.startswith("http") else SITE + u
        if u not in out:
            out.append(u)
    return out


def inventory(raw_dir: Path) -> list[BondPage]:
    pages_dir = raw_dir / "pages"
    out: list[BondPage] = []
    for listing, status in ((INDEX_PAGE, "outstanding"), (ARCHIVE_PAGE, "matured")):
        text = _get(listing, pages_dir / f"{status}.html", bond_pages, shrink_ok=status == "outstanding")
        for url in bond_pages(text):
            slug = url.rstrip("/").rsplit("/", 1)[-1]
            first = _get(url + "index.html", pages_dir / slug / "index.html", _bond_page)
            m = _TITLE.search(first)
            title = html.unescape(re.sub(r"\s+", " ", m.group(1))).split(" - MEF")[0].strip() if m else slug
            years = sorted({int(y) for y in _YEAR_OPT.findall(first)})
            bp = BondPage(url, title, status, years)
            for y in years:
                if y < FIRST_CSV_YEAR:
                    continue
                t = _get(f"{url}index.html?selezione-anno={y}", pages_dir / slug / f"{y}.html", _year_options)
                for u in csv_links(t):
                    if u not in bp.csv_urls:
                        bp.csv_urls.append(u)
            out.append(bp)
    return out


def raw_path(raw_dir: Path, url: str) -> Path:
    """data/raw/mef/<series folder>/<file name>, from the CSV URL."""
    parts = url.split("/")
    return raw_dir / "csv" / parts[-2] / parts[-1]


# ---------------------------------------------------------------------------------------------
# CSV parser

@dataclass
class CoeffFile:
    file: str
    isin: str
    dated_date: str  # godimento, ISO
    maturity_date: str  # scadenza, ISO
    coupon: str  # real coupon, percent
    base: str  # index base of the file, "2015=100" | "2025=100"
    base_date: str  # "tempo base" of the footer, ISO
    base_ir: str  # base reference inflation of the footer
    rows: list[tuple[str, str]]  # (ISO date, CI as published)
    nonempty_values: int  # number of decimal cells next to a date in the file


def decode(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252")


def five_decimals(published: str) -> str:
    """Published CI string with a decimal point, padded with trailing zeros to 5 decimals.

    Most files print 5 decimals; a few print fewer when the trailing digits are zeros (« 1 » for
    1,00000, « 1,0001 » for 1,00010), as a spreadsheet export does. Padding does not change the
    value; a string with more than 5 decimals is an error."""
    intpart, _, frac = published.partition(",")
    if len(frac) > DECIMALS:
        raise ValueError(f"{published!r} has more than {DECIMALS} decimals")
    return f"{intpart}.{frac.ljust(DECIMALS, '0')}"


def _it_date(s: str) -> str:
    return dt.datetime.strptime(s, "%d/%m/%Y").date().isoformat()


def parse_csv(data: bytes, name: str) -> CoeffFile:
    text = decode(data)
    flat = re.sub(r"\s+", " ", text)
    m = _ISIN_LINE.search(flat)
    if not m:
        raise ValueError(f"{name}: no ISIN line")
    isin, god, scad, cpn = m.groups()
    f = _FOOTER.search(flat)
    if not f:
        raise ValueError(f"{name}: no base inflation footer")
    base_date, base_ir, base_year = f.groups()
    base = f"{base_year}=100"
    if base not in SOURCE_KEYS:
        raise ValueError(f"{name}: unexpected index base {base}")
    rows: list[tuple[str, str]] = []
    nonempty = 0
    for rec in csv.reader(io.StringIO(text), delimiter=";"):
        cells = [c.strip() for c in rec]
        for i, c in enumerate(cells):
            dm = _ROW_DATE.fullmatch(c)
            if not dm:
                continue
            dd, mon, yy = dm.groups()
            if mon not in _MONTHS:
                raise ValueError(f"{name}: unknown month {mon!r} in {c!r}")
            rest = [x for x in cells[i + 1:] if x]
            if not rest:
                continue  # date without a published value
            if not _DEC_COMMA.fullmatch(rest[0]):
                raise ValueError(f"{name}: bad value {rest[0]!r} for {c}")
            nonempty += 1
            d = dt.date(2000 + int(yy), _MONTHS[mon], int(dd)).isoformat()
            rows.append((d, five_decimals(rest[0])))
            break
    if not rows:
        raise ValueError(f"{name}: no data row")
    dates = [d for d, _ in rows]
    if dates != sorted(set(dates)):
        raise ValueError(f"{name}: dates not strictly increasing")
    if _it_date(base_date) != _it_date(god):
        raise ValueError(f"{name}: footer base date {base_date} differs from godimento {god}")
    return CoeffFile(name, isin, _it_date(god), _it_date(scad), cpn.replace(",", "."), base,
                     _it_date(base_date), base_ir.replace(",", "."), rows, nonempty)


# ---------------------------------------------------------------------------------------------
# Outputs

def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")


def _toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def instrument_toml(isin: str, files: list[CoeffFile], name: str) -> str:
    """data/instruments/<ISIN>.toml (SPEC §4.5) from the CSV headers and footers of every file."""
    f0 = files[0]
    for f in files[1:]:
        for k in ("dated_date", "maturity_date", "coupon"):
            if getattr(f, k) != getattr(f0, k):
                raise ValueError(f"{isin}: {k} differs ({getattr(f0, k)} in {f0.file}, {getattr(f, k)} in {f.file})")
    per_base: dict[str, str] = {}
    for f in files:
        prev = per_base.setdefault(f.base, f.base_ir)
        if prev != f.base_ir:
            raise ValueError(f"{isin}: base inflation {f.base} differs ({prev} vs {f.base_ir} in {f.file})")
    lines = [
        "# Generated by iice.golden.mef from the MEF coefficient CSV files; do not edit by hand.",
        "# dated_date = godimento (header line « <ISIN> <godimento> - <scadenza> »), equal to the",
        "# « tempo base » of the footer. base_reference_index = footer « Il valore dell'Inflazione di",
        "# Riferimento al tempo base [...] era pari a [...] espresso in base <base> ». The files give no",
        "# issue date and no first coupon date.",
        f"id = {_toml_str(isin)}",
        'family = "BTP_EI"',
        f"name = {_toml_str(name)}",
        f"dated_date = {_toml_str(f0.dated_date)}",
        f"maturity_date = {_toml_str(f0.maturity_date)}",
        f"coupon_percent = {_toml_str(f0.coupon)}",
        f"source = {_toml_str(SOURCE_KEYS[sorted(per_base)[0]])}",
        "",
    ]
    for base in sorted(per_base):
        lines += [
            "[[base_reference_index]]",
            f"base = {_toml_str(base)}",
            f"value = {_toml_str(per_base[base])}",
            f"source = {_toml_str(SOURCE_KEYS[base])}",
            "",
        ]
    return "\n".join(lines)


def _save_inventory(raw_dir: Path, inv: list[BondPage]) -> None:
    """Write the inventory, unless it lost a CSV file of the stored one: the golden build reads only
    the files listed there."""
    path = raw_dir / "inventory.json"
    if path.exists():
        lost = {u for b in _load_inventory(raw_dir) for u in b.csv_urls} - {u for b in inv for u in b.csv_urls}
        if lost:
            raise ValueError(f"inventory lost {len(lost)} CSV files of the stored one (first {min(lost)});"
                             f" {path} kept")
    raw_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([asdict(b) for b in inv], indent=1), encoding="utf-8")


def _load_inventory(raw_dir: Path) -> list[BondPage]:
    return [BondPage(**d) for d in json.loads((raw_dir / "inventory.json").read_text(encoding="utf-8"))]


def print_inventory(inv: list[BondPage], raw_dir: Path, offline: bool) -> None:
    for bp in inv:
        print(f"== {bp.status}: {bp.title}")
        print(f"   page: {bp.url}")
        print(f"   years listed: {bp.years[0] if bp.years else '-'}..{bp.years[-1] if bp.years else '-'};"
              f" CSV files ({FIRST_CSV_YEAR}+): {len(bp.csv_urls)}")
        if bp.csv_urls:
            url = bp.csv_urls[0]  # most recent first, as listed
            p = raw_path(raw_dir, url)
            if not offline and not p.exists():
                with writer_lock(raw_dir):  # through the record: see retrieval.record_download
                    retrieval.record_download(raw_dir, manifest_file(p), p, download(url, p, _csv_values), today())
                time.sleep(THROTTLE_S)
            cf = parse_csv(p.read_bytes(), p.name)
            print(f"   ISIN {cf.isin}  godimento {cf.dated_date}  scadenza {cf.maturity_date}"
                  f"  cedola reale {cf.coupon}%")
        for u in bp.csv_urls:
            print(f"   {u}")


def manifest_file(p: Path) -> str:
    return f"{p.parent.name}/{p.name}"


def run(out_dir: Path, raw_dir: Path, offline: bool, retrieved_on: str | None,
        instruments_dir: Path | None) -> tuple[int, int]:
    """Build the golden files from the inventory. A CSV file already in `raw_dir` with a known
    retrieval date is not downloaded again (slow site, files of past months). Each download is dated
    `retrieved_on`, or else the day it is received (a run may pass midnight), and a cached file keeps
    the day it was retrieved (iice.golden.retrieval)."""
    inv = _load_inventory(raw_dir) if offline else inventory(raw_dir)
    if not offline:
        _save_inventory(raw_dir, inv)
    csvs: list[tuple[str, Path]] = []
    by_isin: dict[str, list[CoeffFile]] = {}
    names: dict[str, str] = {}
    known = retrieval.dates(raw_dir, out_dir / "manifest.csv")

    def dated(p: Path) -> bool:
        try:
            known(manifest_file(p), sha256_file(p))
            return True
        except ValueError:
            return False

    for bp in inv:
        for url in bp.csv_urls:
            p = raw_path(raw_dir, url)
            # A cached file with no date for its content (a run stopped before recording it) comes again.
            if not offline and not (p.exists() and dated(p)):
                with writer_lock(raw_dir):  # through the record: see retrieval.record_download
                    retrieval.record_download(raw_dir, manifest_file(p), p, download(url, p, _csv_values),
                                              retrieved_on or today(), out_dir / "manifest.csv")
                time.sleep(THROTTLE_S)
            cf = parse_csv(p.read_bytes(), p.name)
            by_isin.setdefault(cf.isin, []).append(cf)
            names.setdefault(cf.isin, bp.title)
            csvs.append((url, p))
    date = retrieval.dates(raw_dir, out_dir / "manifest.csv")
    manifest = [[ISSUER, manifest_file(p), url, date(manifest_file(p), h), h, LICENCE]
                for url, p in csvs for h in [sha256_file(p)]]
    total_values = total_rows = 0
    seen_dates: dict[tuple[str, str], str] = {}
    for isin, files in sorted(by_isin.items()):
        rows: list[list[str]] = []
        for f in sorted(files, key=lambda f: f.rows[0][0]):
            total_values += f.nonempty_values
            for d, v in f.rows:
                k = (isin, d)
                if k in seen_dates:
                    if seen_dates[k] != v:
                        raise ValueError(f"{isin} {d}: {seen_dates[k]} vs {v} in {f.file}")
                    continue  # same date in two files: kept once
                seen_dates[k] = v
                rows.append([ISSUER, isin, d, "index_ratio", v, f.base, SOURCE_KEYS[f.base]])
        rows.sort(key=lambda r: r[2])
        _write_csv(out_dir / f"{isin}.csv", GOLDEN_HEADER, rows)
        total_rows += len(rows)
        print(f"{isin}: files={len(files)} values={sum(f.nonempty_values for f in files)} rows written={len(rows)}")
    manifest.sort(key=lambda r: r[1])
    _write_csv(out_dir / "manifest.csv", MANIFEST_HEADER, manifest)
    if instruments_dir is not None:
        instruments_dir.mkdir(parents=True, exist_ok=True)
        for isin, files in sorted(by_isin.items()):
            (instruments_dir / f"{isin}.toml").write_text(instrument_toml(isin, files, names[isin]), encoding="utf-8")
        print(f"instruments written: {len(by_isin)}")
    print(f"total: CSV files={len(manifest)} non-empty values={total_values} golden rows written={total_rows}"
          f" ({'OK' if total_values == total_rows else 'MISMATCH (duplicate dates across files)'})")
    return total_values, total_rows


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--list", action="store_true", help="print the inventory of BTP€i and their CSV files")
    p.add_argument("--out", default=str(root / "data" / "golden" / "mef"))
    p.add_argument("--raw", default=str(root / "data" / "raw" / "mef"))
    p.add_argument("--instruments", default=str(root / "data" / "instruments"),
                   help="write data/instruments/<ISIN>.toml ('' to skip)")
    p.add_argument("--offline", action="store_true", help="use the inventory and files already on disk")
    p.add_argument("--retrieved-on", default=None)
    a = p.parse_args(argv)
    raw = Path(a.raw)
    if a.list:
        inv = _load_inventory(raw) if a.offline else inventory(raw)
        if not a.offline:
            _save_inventory(raw, inv)
        print_inventory(inv, raw, a.offline)
        return 0
    values, rows = run(Path(a.out), raw, a.offline, a.retrieved_on,
                       Path(a.instruments) if a.instruments else None)
    return 0 if values == rows else 1


if __name__ == "__main__":
    sys.exit(main())
