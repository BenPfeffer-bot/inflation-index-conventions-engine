"""French CPI excluding tobacco (INSEE BDM, SDMX 2.1, no key) with first publications attested by
the AFT long series of price indexes used for the OATi (`2026-11_IPC.xls`).

Candidate series (one per base and area; titles as served by the BDM on 2026-12-01):

    base 2025  011814056  France                  011814062  France métropolitaine
    base 2015  001763852  France (arrêtée)        001764305  France métropolitaine (arrêtée)
    base 1998  000641194  France entière (arrêtée) 000641266  France métropolitaine (arrêtée)

Endpoint: https://bdm.insee.fr/series/sdmx/data/SERIES_BDM/<idbank>. Response layout:

    <Series IDBANK="011814056" FREQ="M" TITLE_FR="Indice des prix à la consommation - Base 2025 - ...
            - France - Ensemble hors Tabac" ... LAST_UPDATE="2026-11-13" DECIMALS="2">
      <Obs TIME_PERIOD="2026-10" OBS_VALUE="103.46" OBS_STATUS="A" OBS_QUAL="DEF" OBS_TYPE="A"
           DATE_JO="2026-11-15"/> ...

`OBS_VALUE` is kept as the published string. The BDM serves current values only.

AFT file (sheet Ind_FR, read with xlrd): one row per month from 1997-10, columns « indice »,
« m/m-12 », « base 2025 », « base 2015 », « base 1998 », « base 1990 ». A cell with at most 2
decimals is an INSEE publication; a cell with more decimals is an AFT base conversion and is never
used as a fixing. Exception: the « base 1998 » cells before 1999-01 are all conversions of the
« base 1990 » column (see AFT_1998_FROM), including four that print as 100.0.

Series choice (ADR-0011): for each base, every candidate is compared with the AFT publications;
a month discriminates when the candidates differ there. The series kept is the one equal to the
AFT on every discriminating month (at least one) while the other candidate is not. Anything else
stops the run.

Fixings (ADR-0010): for the chosen series, a month the AFT publishes in that base is stored with
the AFT value as `vintage=final, revision=0, source_key=aft-oati-ipc`; a differing current INSEE
value follows as `vintage=revised, revision=1, source_key=insee-bdm-<idbank>`. Other months keep the
INSEE value alone (revision 0, source insee-bdm-<idbank>) and are listed as not attested. The AFT
string is the INSEE string when both are the same number.

Precision: the BDM drops a trailing zero (2026-02 is served as « 100.2 », the AFT shows 100.2 too)
although the series says DECIMALS="2"; base 1998 has 1 decimal up to 2005-12 and 2 from 2006-01.
Strings are stored as served, never padded.
`published_on` stays empty: `DATE_JO` is a date per observation but the base 2025 values before
2026 are back-calculations published later, so it is not used as the publication date.

Usage:
    python -m iice.ingest.insee fetch  [--raw data/raw/insee] [--report PATH]
    python -m iice.ingest.insee choose [--raw ...] [--aft data/raw/aft-oati/2026-11_IPC.xls] [--report PATH]
    python -m iice.ingest.insee build  --out data/fixings/FRCPI_XT.csv [--raw ...] [--aft ...] [--report PATH]
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from iice.ingest.common import Fixing, download, merge_fixings, read_fixings, repo_root, today, write_fixings

INDEX_ID = "FRCPI_XT"
PUBLISHER = "INSEE"
AFT_SOURCE = "aft-oati-ipc"
BDM_API = "https://bdm.insee.fr/series/sdmx/data/SERIES_BDM/{idbank}"
AFT_SHEET = "Ind_FR"

# base id -> candidate idbanks (France first, then metropolitan France)
CANDIDATES: dict[str, list[str]] = {
    "1998=100": ["000641194", "000641266"],
    "2015=100": ["001763852", "001764305"],
    "2025=100": ["011814056", "011814062"],
}
# AFT column header (newlines removed) -> base id
AFT_COLUMNS = {"base 2025": "2025=100", "base2015": "2015=100", "base1998": "1998=100"}
AFT_MAX_PUBLISHED_DECIMALS = 2
# Before January 1999 (base 1998 started with the January 1999 index), the AFT « base 1998 » cells
# are the « base 1990 » cell x 100 / 114.9 at 5 decimals (114.9 = August 1998 in base 1990), even the
# four that print as 100.0. They are conversions; parse_aft_xls checks that each one reproduces.
AFT_1990_COLUMN = "base1990"
AFT_1998_FROM = "1999-01"
AFT_1998_KEY = Decimal("114.9")

_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_VALUE = re.compile(r"^\d+(\.\d+)?$")
_BASE_IN_TITLE = re.compile(r"Base (\d{4})")


def source_key(idbank: str) -> str:
    return f"insee-bdm-{idbank}"


# --- INSEE BDM -----------------------------------------------------------------------------------

@dataclass
class Series:
    idbank: str
    title_fr: str
    title_en: str
    decimals: int
    last_update: str
    values: dict[str, str] = field(default_factory=dict)  # ref_month -> published string
    qual: dict[str, str] = field(default_factory=dict)  # ref_month -> OBS_QUAL (DEF, PROV, ...)

    @property
    def base(self) -> str:
        m = _BASE_IN_TITLE.search(self.title_fr)
        return f"{m.group(1)}=100" if m else "?"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_sdmx(text: str | bytes, idbank: str) -> Series:
    """Parse one BDM SDMX 2.1 structure-specific response holding exactly one series `idbank`."""
    root = ET.fromstring(text)
    if _local(root.tag) == "Error":
        msg = " ".join(t.text or "" for t in root.iter() if _local(t.tag) == "Text")
        raise ValueError(f"BDM error for {idbank}: {msg.strip()}")
    series = [e for e in root.iter() if _local(e.tag) == "Series"]
    if len(series) != 1 or series[0].get("IDBANK") != idbank:
        raise ValueError(f"BDM: expected one series {idbank}, got {[s.get('IDBANK') for s in series]}")
    s = series[0]
    if s.get("FREQ") != "M":
        raise ValueError(f"BDM {idbank}: FREQ {s.get('FREQ')!r}, expected M")
    out = Series(idbank, s.get("TITLE_FR", ""), s.get("TITLE_EN", ""), int(s.get("DECIMALS", "-1")),
                 s.get("LAST_UPDATE", ""))
    for o in s:
        if _local(o.tag) != "Obs":
            continue
        month, value = o.get("TIME_PERIOD", ""), o.get("OBS_VALUE", "")
        if not _MONTH.match(month):
            raise ValueError(f"BDM {idbank}: bad TIME_PERIOD {month!r}")
        if month in out.values:
            raise ValueError(f"BDM {idbank}: duplicate month {month}")
        if not _VALUE.match(value):
            raise ValueError(f"BDM {idbank}: bad OBS_VALUE {value!r} for {month}")
        out.values[month] = value
        out.qual[month] = o.get("OBS_QUAL", "")
    if not out.values:
        raise ValueError(f"BDM {idbank}: no observation")
    return out


def raw_path(raw_dir: Path, idbank: str) -> Path:
    return Path(raw_dir) / f"{idbank}.xml"


def load_series(raw_dir: Path, idbank: str) -> Series:
    p = raw_path(raw_dir, idbank)
    if not p.exists():
        raise FileNotFoundError(f"{p} missing (run `fetch` first)")
    return parse_sdmx(p.read_bytes(), idbank)


def fetch(raw_dir: Path) -> list[Series]:
    out = []
    for idbanks in CANDIDATES.values():
        for idbank in idbanks:
            url = BDM_API.format(idbank=idbank)
            data = download(url, raw_path(raw_dir, idbank))
            try:
                out.append(parse_sdmx(data, idbank))
            except (ValueError, ET.ParseError) as e:
                raise ValueError(f"{url}: {e}\n{data[:2000]!r}") from e
    return out


def series_report(series: list[Series]) -> str:
    lines = ["idbank     base      first    last     n    decimals last_update  title"]
    for s in series:
        months = sorted(s.values)
        quals = sorted(set(s.qual.values()))
        lines.append(f"{s.idbank}  {s.base:<8}  {months[0]}  {months[-1]}  {len(months):<4} {s.decimals:<8} "
                     f"{s.last_update:<12} {s.title_fr}  [OBS_QUAL {','.join(quals)}]")
    return "\n".join(lines) + "\n"


# --- AFT long series -----------------------------------------------------------------------------

def _decimals_of(x: float) -> int:
    r = repr(float(x))
    if "e" in r or "E" in r:
        return 99
    return len(r.partition(".")[2].rstrip("0"))


@dataclass
class AftSeries:
    published: dict[str, dict[str, Decimal]] = field(default_factory=dict)  # base -> month -> value
    converted: dict[str, list[str]] = field(default_factory=dict)  # base -> months with an AFT conversion


AftRow = tuple[str, list[float | None]]  # (ref_month, numeric cells by column; None if empty)


def read_aft_xls(path: Path) -> tuple[list[str], list[AftRow]]:
    """Header (newlines removed) and rows of sheet Ind_FR, column A converted to YYYY-MM."""
    import xlrd  # ingest extra

    book = xlrd.open_workbook(str(path))
    sh = book.sheet_by_name(AFT_SHEET)
    header = [str(sh.cell_value(1, c)).replace("\n", "").strip() for c in range(sh.ncols)]
    rows: list[AftRow] = []
    for r in range(2, sh.nrows):
        if sh.cell_type(r, 0) != xlrd.XL_CELL_DATE:
            raise ValueError(f"{path}: row {r + 1}: column A is not a date")
        y, m, *_ = xlrd.xldate_as_tuple(sh.cell_value(r, 0), book.datemode)
        cells: list[float | None] = [None]
        for c in range(1, sh.ncols):
            t = sh.cell_type(r, c)
            if t == xlrd.XL_CELL_EMPTY or (t == xlrd.XL_CELL_TEXT and not str(sh.cell_value(r, c)).strip()):
                cells.append(None)
            elif t == xlrd.XL_CELL_NUMBER:
                cells.append(float(sh.cell_value(r, c)))
            else:
                raise ValueError(f"{path}: row {r + 1} col {c + 1}: not a number")
        rows.append((f"{y:04d}-{m:02d}", cells))
    return header, rows


def read_aft_csv(path: Path) -> tuple[list[str], list[AftRow]]:
    """Same content from a CSV extract (test fixtures): month in column A, cells as repr(float)."""
    import csv

    with open(path, newline="", encoding="utf-8") as f:
        it = csv.reader(f)
        header = next(it)
        rows = [(r[0], [None] + [float(x) if x else None for x in r[1:]]) for r in it]
    return header, rows


def parse_aft(header: list[str], rows: list[AftRow], where: str = "AFT") -> AftSeries:
    cols = {}
    for name, base in AFT_COLUMNS.items():
        if name not in header:
            raise ValueError(f"{where}: column {name!r} not in header {header}")
        cols[base] = header.index(name)
    if AFT_1990_COLUMN not in header:
        raise ValueError(f"{where}: column {AFT_1990_COLUMN!r} not in header {header}")
    c1990 = header.index(AFT_1990_COLUMN)
    out = AftSeries({b: {} for b in cols}, {b: [] for b in cols})
    for month, cells in rows:
        if not _MONTH.match(month):
            raise ValueError(f"{where}: bad month {month!r}")
        for base, c in cols.items():
            v = cells[c] if c < len(cells) else None
            if v is None:
                continue
            if month in out.published[base] or month in out.converted[base]:
                raise ValueError(f"{where}: duplicate month {month}")
            if base == "1998=100" and month < AFT_1998_FROM:
                b90 = cells[c1990] if c1990 < len(cells) else None
                conv = None if b90 is None else (Decimal(repr(b90)) * 100 / AFT_1998_KEY).quantize(
                    Decimal("1e-5"), ROUND_HALF_UP)
                if conv != Decimal(repr(v)):
                    raise ValueError(f"{where}: {month} base 1998 {v} is not base 1990 {b90} x 100/{AFT_1998_KEY}")
                out.converted[base].append(month)
            elif _decimals_of(v) <= AFT_MAX_PUBLISHED_DECIMALS:
                out.published[base][month] = Decimal(repr(v))
            else:
                out.converted[base].append(month)
    return out


def parse_aft_xls(path: Path) -> AftSeries:
    path = Path(path)
    header, rows = read_aft_csv(path) if path.suffix == ".csv" else read_aft_xls(path)
    return parse_aft(header, rows, str(path))


# --- series choice (ADR-0011) --------------------------------------------------------------------

@dataclass
class Choice:
    base: str
    equal: dict[str, int] = field(default_factory=dict)  # idbank -> months equal to the AFT
    compared: dict[str, int] = field(default_factory=dict)  # idbank -> AFT months the series covers
    mismatches: dict[str, list[tuple[str, str, str]]] = field(default_factory=dict)  # (month, aft, insee)
    discriminating: list[str] = field(default_factory=list)
    winner: str | None = None
    reason: str = ""


def choose(series: dict[str, Series], aft: AftSeries) -> dict[str, Choice]:
    out = {}
    for base, idbanks in CANDIDATES.items():
        ch = Choice(base)
        pub = aft.published.get(base, {})
        for i in idbanks:
            s = series[i]
            ch.compared[i] = sum(1 for m in pub if m in s.values)
            ch.mismatches[i] = [(m, str(v), s.values[m]) for m, v in sorted(pub.items())
                                if m in s.values and Decimal(s.values[m]) != v]
            ch.equal[i] = ch.compared[i] - len(ch.mismatches[i])
        for m in sorted(pub):
            vals = {Decimal(series[i].values[m]) for i in idbanks if m in series[i].values}
            if len(vals) > 1:
                ch.discriminating.append(m)
        good = [i for i in idbanks
                if all(m in series[i].values and Decimal(series[i].values[m]) == pub[m] for m in ch.discriminating)]
        if not ch.discriminating:
            ch.reason = "no discriminating month: the AFT figures do not settle the series"
        elif len(good) != 1:
            ch.reason = f"{len(good)} candidates equal to the AFT on every discriminating month"
        else:
            ch.winner = good[0]
            ch.reason = f"{good[0]} equals the AFT on all {len(ch.discriminating)} discriminating months"
        out[base] = ch
    return out


def choice_report(series: dict[str, Series], choices: dict[str, Choice]) -> str:
    lines = []
    for base, ch in choices.items():
        lines.append(f"{base}: {len(ch.discriminating)} discriminating months; {ch.reason}")
        lines.append("  idbank     area                     AFT months covered  equal  differ  equal on discr.")
        for i in CANDIDATES[base]:
            area = "France métropolitaine" if "métropolitaine" in series[i].title_fr else "France"
            bad = {mm[0] for mm in ch.mismatches[i]}
            ed = sum(1 for m in ch.discriminating if m in series[i].values and m not in bad)
            lines.append(f"  {i}  {area:<24} {ch.compared[i]:<19} {ch.equal[i]:<6} {len(ch.mismatches[i]):<7} "
                         f"{ed}/{len(ch.discriminating)}")
        for i in CANDIDATES[base]:
            for m, a, v in ch.mismatches[i]:
                tag = "discriminating" if m in ch.discriminating else "all candidates differ"
                lines.append(f"    {i} {m}: AFT {a}, INSEE {v} ({tag})")
    return "\n".join(lines) + "\n"


# --- fixings -------------------------------------------------------------------------------------

def aft_string(aft: Decimal, insee: str) -> str:
    """The AFT publication as a string: the INSEE string when both are the same number, else the
    shortest decimal form of the AFT cell (the form the BDM uses too: « 100.2 » for 100.20)."""
    return insee if Decimal(insee) == aft else str(aft)


@dataclass
class Attestation:
    rows: list[Fixing] = field(default_factory=list)
    attest_keys: set[tuple[str, str, str]] = field(default_factory=set)
    attested: dict[str, list[str]] = field(default_factory=dict)  # base -> months
    differs: list[tuple[str, str, str, str]] = field(default_factory=list)  # (base, month, aft, insee)
    not_attested: dict[str, list[str]] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def attest(series: dict[str, Series], aft: AftSeries, choices: dict[str, Choice], retrieved_on: str) -> Attestation:
    a = Attestation()
    for base, ch in choices.items():
        if ch.winner is None:
            a.errors.append(f"{base}: no series chosen ({ch.reason})")
            continue
        s = series[ch.winner]
        src = source_key(s.idbank)
        pub = aft.published.get(base, {})
        a.attested[base], a.not_attested[base] = [], []
        for m in sorted(set(pub) - set(s.values)):
            a.errors.append(f"{base} {m}: AFT publishes {pub[m]} but {s.idbank} has no value")
        for m in sorted(s.values):
            v = s.values[m]
            if m in pub:
                av = aft_string(pub[m], v)
                a.rows.append(Fixing(INDEX_ID, m, base, av, "final", 0, PUBLISHER, "", AFT_SOURCE, retrieved_on))
                a.attest_keys.add((m, base, AFT_SOURCE))
                a.attested[base].append(m)
                if Decimal(av) != Decimal(v):
                    a.differs.append((base, m, av, v))
            else:
                a.not_attested[base].append(m)
            a.rows.append(Fixing(INDEX_ID, m, base, v, "final", 0, PUBLISHER, "", src, retrieved_on))
    return a


def _month_add(month: str, n: int) -> str:
    y, m = divmod(int(month[:4]) * 12 + int(month[5:]) - 1 + n, 12)
    return f"{y:04d}-{m + 1:02d}"


def ranges(months: list[str]) -> str:
    if not months:
        return "none"
    out, start, prev = [], months[0], months[0]
    for m in months[1:] + [None]:
        if m is not None and m == _month_add(prev, 1):
            prev = m
            continue
        out.append(start if start == prev else f"{start}..{prev}")
        if m is not None:
            start = prev = m
    return ", ".join(out)


def attestation_report(choices: dict[str, Choice], aft: AftSeries, a: Attestation) -> str:
    lines = []
    for base, ch in choices.items():
        if ch.winner is None:
            continue
        lines.append(f"{base} ({ch.winner}): attested by {AFT_SOURCE} {len(a.attested[base])} months "
                     f"({ranges(a.attested[base])}); not attested {len(a.not_attested[base])} months "
                     f"({ranges(a.not_attested[base])}); AFT conversions ignored {len(aft.converted[base])} months "
                     f"({ranges(aft.converted[base])})")
    lines.append(f"AFT first publication differs from the current INSEE value: {len(a.differs)}")
    lines += [f"  {b} {m}: AFT {x}, INSEE now {y}" for b, m, x, y in a.differs]
    if a.errors:
        lines.append(f"ERRORS: {len(a.errors)}")
        lines += [f"  {e}" for e in a.errors]
    return "\n".join(lines) + "\n"


def load_all(raw_dir: Path) -> dict[str, Series]:
    return {i: load_series(raw_dir, i) for idbanks in CANDIDATES.values() for i in idbanks}


def update_fixings(out: Path, raw_dir: Path, aft_path: Path, retrieved_on: str | None = None) -> tuple[dict, str]:
    series = load_all(raw_dir)
    aft = parse_aft_xls(aft_path)
    choices = choose(series, aft)
    a = attest(series, aft, choices, retrieved_on or today())
    report = attestation_report(choices, aft, a)
    if a.errors:
        raise ValueError("attestation rejected:\n" + report)
    merged, stats = merge_fixings(read_fixings(Path(out)), a.rows, first_publication_keys=a.attest_keys)
    write_fixings(Path(out), merged)
    counts: dict[tuple[str, str], int] = {}
    for f in merged:
        if f.index_id == INDEX_ID:
            counts[(f.base, f.vintage)] = counts.get((f.base, f.vintage), 0) + 1
    stats.update(rows=len(merged), by_base_vintage=counts)
    return stats, report


def _write(path: str | None, text: str) -> None:
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("command", choices=["fetch", "choose", "build"])
    p.add_argument("--raw", default=str(root / "data" / "raw" / "insee"))
    p.add_argument("--aft", default=str(root / "data" / "raw" / "aft-oati" / "2026-11_IPC.xls"))
    p.add_argument("--out", default=str(root / "data" / "fixings" / f"{INDEX_ID}.csv"))
    p.add_argument("--report", default=None, help="also write the printed report to this file")
    p.add_argument("--retrieved-on", default=None)
    a = p.parse_args(argv)
    raw = Path(a.raw)
    if a.command == "fetch":
        text = series_report(fetch(raw))
        print(text, end="")
        _write(a.report, text)
        return 0
    if a.command == "choose":
        series = load_all(raw)
        choices = choose(series, parse_aft_xls(Path(a.aft)))
        text = choice_report(series, choices)
        print(text, end="")
        _write(a.report, text)
        return 0 if all(c.winner for c in choices.values()) else 1
    stats, report = update_fixings(Path(a.out), raw, Path(a.aft), retrieved_on=a.retrieved_on)
    text = (report + f"{INDEX_ID}: new={stats['new']} unchanged={stats['unchanged']} revised={stats['revised']} "
            f"total_rows={stats['rows']}\nrows by base and vintage: "
            + ", ".join(f"{b} {v}={n}" for (b, v), n in sorted(stats["by_base_vintage"].items())) + "\n")
    print(text, end="")
    _write(a.report, text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
