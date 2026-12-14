"""French CPI excluding tobacco (INSEE BDM, SDMX 2.1, no key).

One series per base, the France series (ADR-0011; data/indices/FRCPI_XT.toml `[[bases]]`), titles as
served by the BDM on 2026-12-01:

    base 2025  011814056  France
    base 2015  001763852  France (arrêtée, last month 2025-12)
    base 1998  000641194  France entière (arrêtée, last month 2015-12)

Endpoint: https://bdm.insee.fr/series/sdmx/data/SERIES_BDM/<idbank>. Response layout:

    <Series IDBANK="011814056" FREQ="M" TITLE_FR="Indice des prix à la consommation - Base 2025 - ...
            - France - Ensemble hors Tabac" ... LAST_UPDATE="2026-11-13" DECIMALS="2">
      <Obs TIME_PERIOD="2026-10" OBS_VALUE="103.46" OBS_STATUS="A" OBS_QUAL="DEF" OBS_TYPE="A"
           DATE_JO="2026-11-15"/> ...

`OBS_VALUE` is kept as the published string. Only definitive observations (`OBS_QUAL="DEF"`) are
stored; a provisional one (`PROV`) is left out and listed until a later run serves it as DEF. The
BDM serves current values only: each month is
stored as `vintage=final, revision=0, source_key=insee-bdm-<idbank>`, and a later change is appended
as a revision. No archive of first publications is read (the AFT file that attested them cannot be
fetched automatically).

Precision: the BDM drops a trailing zero (2026-02 is served as « 100.2 ») although the series says
DECIMALS="2"; base 1998 has 1 decimal up to 2005-12 and 2 from 2006-01. Strings are stored as
served, never padded; revisions compare the numbers, so « 100.2 » and « 100.20 » are one value.
`DATE_JO` (Journal officiel date) is not the publication date. `published_on` comes from the version
history (`?includeHistory=true`, raw file `<idbank>_history.xml`): one DataSet per version, stamped
`validFromDate` in Paris time. A first publication (final, revision 0) is dated by the 08:45 version
that appended its month with the same value (ADR-0021); the base 1998 series has no history.

Usage:
    python -m iice.ingest.insee fetch [--raw data/raw/insee] [--report PATH]
    python -m iice.ingest.insee build --out data/fixings/FRCPI_XT.csv [--raw ...] [--report PATH]
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path

from iice.calendars.publication import eu_summer_time
from iice.ingest.common import Fixing, download, merge_fixings, read_fixings, repo_root, today, write_fixings

INDEX_ID = "FRCPI_XT"
PUBLISHER = "INSEE"
BDM_API = "https://bdm.insee.fr/series/sdmx/data/SERIES_BDM/{idbank}"
BDM_HISTORY = BDM_API + "?includeHistory=true"
RELEASE_TIME = "08:45"  # INSEE releases the CPI « à 8h45 »; other stamps are BDM reloads
UNDATED = {"000641194"}  # the BDM keeps no version history of the base 1998 series
# shortcut: a new base whose history holds only its bulk load dates no month, so `download` refuses
# its history file (no record) and `fetch` stops; add its idbank to UNDATED until its first release.
LEGACY_KEY = "aft-oati-ipc"  # source key of the stores written before ADR-0017

# base id -> idbank of the France series (same as data/indices/FRCPI_XT.toml [[bases]] series_key)
SERIES: dict[str, str] = {
    "1998=100": "000641194",
    "2015=100": "001763852",
    "2025=100": "011814056",
}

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


def _root(text: str | bytes, idbank: str) -> ET.Element:
    root = ET.fromstring(text)
    if _local(root.tag) == "Error":
        msg = " ".join(t.text or "" for t in root.iter() if _local(t.tag) == "Text")
        raise ValueError(f"BDM error for {idbank}: {msg.strip()}")
    return root


def parse_sdmx(text: str | bytes, idbank: str) -> Series:
    """Parse one BDM SDMX 2.1 structure-specific response holding exactly one series `idbank`."""
    series = [e for e in _root(text, idbank).iter() if _local(e.tag) == "Series"]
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


def _next_month(month: str) -> str:
    y, m = int(month[:4]), int(month[5:])
    return f"{y + m // 12}-{m % 12 + 1:02d}"


def parse_history(text: str | bytes, idbank: str) -> dict[str, tuple[str, str]]:
    """Month -> (value, UTC instant) of the release that first published it, from an
    `includeHistory=true` response: a version dates a month when it is stamped 08:45 Paris time and
    appends that month only, right after the previous version's last month, as DEF (ADR-0021)."""
    versions = []
    for d in _root(text, idbank).iter():
        if _local(d.tag) != "DataSet":
            continue
        series = [s for s in d if _local(s.tag) == "Series"]
        if len(series) != 1 or series[0].get("IDBANK") != idbank:
            raise ValueError(f"BDM history: expected one series {idbank} per version")
        obs = {o.get("TIME_PERIOD", ""): (o.get("OBS_VALUE", ""), o.get("OBS_QUAL", ""))
               for o in series[0] if _local(o.tag) == "Obs"}
        versions.append((d.get("validFromDate", ""), obs))
    versions.sort(key=lambda v: v[0])
    out = {}
    for (_, prev), (stamp, obs) in zip(versions, versions[1:]):
        new = set(obs) - set(prev)
        if len(new) != 1 or stamp[11:16] != RELEASE_TIME or not prev:
            continue
        month = new.pop()
        if month == _next_month(max(prev)) and obs[month][1] == "DEF":
            paris = dt.datetime.fromisoformat(stamp)  # Paris time, no offset given
            utc = paris - dt.timedelta(hours=2 if eu_summer_time(paris.date()) else 1)
            out[month] = (obs[month][0], utc.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return out


def raw_path(raw_dir: Path, idbank: str) -> Path:
    return Path(raw_dir) / f"{idbank}.xml"


def history_path(raw_dir: Path, idbank: str) -> Path:
    return Path(raw_dir) / f"{idbank}_history.xml"


def load_history(raw_dir: Path, idbank: str) -> dict[str, tuple[str, str]]:
    p = history_path(raw_dir, idbank)
    if not p.exists():
        raise FileNotFoundError(f"{p} missing (run `fetch` first)")
    return parse_history(p.read_bytes(), idbank)


def load_series(raw_dir: Path, idbank: str) -> Series:
    p = raw_path(raw_dir, idbank)
    if not p.exists():
        raise FileNotFoundError(f"{p} missing (run `fetch` first)")
    return parse_sdmx(p.read_bytes(), idbank)


def _records(path: Path, idbank: str, base: str) -> dict[str, tuple[str, str]]:
    """Value and OBS_QUAL per month: a PROV to DEF change with the same value is a new record. A
    series whose title names another base is refused, so it never replaces the stored file."""
    s = parse_sdmx(path.read_bytes(), idbank)
    if s.base != base:
        raise ValueError(f"BDM {idbank}: title says base {s.base}, expected {base}")
    return {m: (v, s.qual[m]) for m, v in s.values.items()}


def fetch(raw_dir: Path) -> list[Series]:
    out = []
    for base, idbank in SERIES.items():
        download(BDM_API.format(idbank=idbank), raw_path(raw_dir, idbank),
                 lambda p, i=idbank, b=base: _records(p, i, b))
        out.append(load_series(raw_dir, idbank))
        if idbank not in UNDATED:
            download(BDM_HISTORY.format(idbank=idbank), history_path(raw_dir, idbank),
                     lambda p, i=idbank: parse_history(p.read_bytes(), i))
    return out


def series_report(series: list[Series]) -> str:
    lines = ["idbank     base      first    last     n    decimals last_update  title"]
    for s in series:
        months = sorted(s.values)
        quals = sorted(set(s.qual.values()))
        lines.append(f"{s.idbank}  {s.base:<8}  {months[0]}  {months[-1]}  {len(months):<4} {s.decimals:<8} "
                     f"{s.last_update:<12} {s.title_fr}  [OBS_QUAL {','.join(quals)}]")
    return "\n".join(lines) + "\n"


def build_snapshot(raw_dir: Path, retrieved_on: str) -> tuple[list[Fixing], list[tuple[str, str]]]:
    """Definitive observations (OBS_QUAL="DEF") as fixings, and the (month, base) left out because
    INSEE has not made them definitive yet (PROV or any other status): they arrive on a later run."""
    rows, pending = [], []
    for base, idbank in SERIES.items():
        s = load_series(raw_dir, idbank)
        if s.base != base:
            raise ValueError(f"BDM {idbank}: title says base {s.base}, expected {base}")
        for m, v in sorted(s.values.items()):
            if s.qual[m] == "DEF":
                rows.append(Fixing(INDEX_ID, m, base, v, "final", 0, PUBLISHER, "", source_key(idbank), retrieved_on))
            else:
                pending.append((m, base))
    return rows, pending


def migrate_legacy(rows: list[Fixing], raw_dir: Path) -> tuple[list[Fixing], int]:
    """A store written before ADR-0017 holds rows with source_key `aft-oati-ipc` (AFT first
    publications), a key sources/frcpi.toml no longer defines. Each such row whose value equals the
    BDM value of its month and base becomes `insee-bdm-<idbank>`, every other field kept; any other
    row is left as it is. A legacy row the BDM does not confirm stops the run."""
    def is_legacy(f: Fixing) -> bool:
        return f.index_id == INDEX_ID and f.source_key == LEGACY_KEY

    legacy = [f for f in rows if is_legacy(f)]
    if not legacy:
        return rows, 0
    served = {base: load_series(raw_dir, idbank).values for base, idbank in SERIES.items()}
    bad = [f"{f.ref_month} {f.base} {f.value} (BDM {served.get(f.base, {}).get(f.ref_month, 'absent')})"
           for f in legacy
           if f.ref_month not in served.get(f.base, {}) or Decimal(served[f.base][f.ref_month]) != Decimal(f.value)]
    if bad:
        raise ValueError(f"{INDEX_ID}: {len(bad)} {LEGACY_KEY} rows differ from the INSEE BDM, store left as it "
                         f"is; rebuild it from the BDM: " + ", ".join(bad))
    return [replace(f, source_key=source_key(SERIES[f.base])) if is_legacy(f) else f for f in rows], len(legacy)


def date_first_publications(rows: list[Fixing], raw_dir: Path) -> list[Fixing]:
    """Fill an empty published_on of a first publication (final, revision 0) with the instant of the
    release that published its value (ADR-0021); every other row is left as it is."""
    dates = {base: load_history(raw_dir, idbank) for base, idbank in SERIES.items() if idbank not in UNDATED}

    def dated(f: Fixing) -> Fixing:
        hit = dates.get(f.base, {}).get(f.ref_month)
        if (f.index_id == INDEX_ID and not f.published_on and f.vintage == "final" and f.revision == 0
                and hit and Decimal(hit[0]) == Decimal(f.value)):
            return replace(f, published_on=hit[1])
        return f

    return [dated(f) for f in rows]


def update_fixings(out: Path, raw_dir: Path, retrieved_on: str | None = None) -> dict:
    snapshot, pending = build_snapshot(raw_dir, retrieved_on or today())
    existing, migrated = migrate_legacy(read_fixings(Path(out)), raw_dir)
    merged, stats = merge_fixings(existing, snapshot)
    merged = date_first_publications(merged, raw_dir)
    write_fixings(Path(out), merged)
    counts: dict[tuple[str, str], int] = {}
    for f in merged:
        if f.index_id == INDEX_ID:
            counts[(f.base, f.vintage)] = counts.get((f.base, f.vintage), 0) + 1
    stats.update(rows=len(merged), by_base_vintage=counts, not_definitive=pending, migrated_from_aft=migrated)
    return stats


def _write(path: str | None, text: str) -> None:
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("command", choices=["fetch", "build"])
    p.add_argument("--raw", default=str(root / "data" / "raw" / "insee"))
    p.add_argument("--out", default=str(root / "data" / "fixings" / f"{INDEX_ID}.csv"))
    p.add_argument("--report", default=None, help="also write the printed report to this file")
    p.add_argument("--retrieved-on", default=None)
    a = p.parse_args(argv)
    raw = Path(a.raw)
    if a.command == "fetch":
        text = series_report(fetch(raw))
    else:
        stats = update_fixings(Path(a.out), raw, retrieved_on=a.retrieved_on)
        text = (f"{INDEX_ID}: new={stats['new']} unchanged={stats['unchanged']} revised={stats['revised']} "
                f"total_rows={stats['rows']}\nrows by base and vintage: "
                + ", ".join(f"{b} {v}={n}" for (b, v), n in sorted(stats["by_base_vintage"].items())) + "\n")
    print(text, end="")
    _write(a.report, text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
