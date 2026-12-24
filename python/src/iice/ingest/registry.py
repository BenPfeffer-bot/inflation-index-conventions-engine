"""Every source that can be collected without a human, as one function per source.

Contract of `SOURCES[name](data_dir) -> dict`:
  - `data_dir` is a data directory (the layout of data/). Raw downloads go under
    `<data_dir>/raw/<name>` (bls also keeps its Fiscal Data attestation under raw/treasury-attest);
    fixings go to `<data_dir>/fixings/<INDEX>.csv`, golden files to `<data_dir>/golden/<name>/`,
    calendars to `<data_dir>/calendars/`.
  - It downloads from the official source, then builds; it returns counts for a report (fixings:
    new, unchanged, revised, rows; golden: rows written). treasury and mof also return
    `unknown_instruments`, the issues left out of the golden files for want of an instrument definition.
  - It raises on any failure. A raw file is never replaced by content that fails validation
    (`iice.ingest.common.download`), so a failed run leaves the previous raw files and outputs usable.
  - Run twice on the same day, the second run reports new=0 and leaves the raw files byte-identical
    (unless the source published in between).
  - Entries run in dict order, and the order matters: eurostat reads the Finanzagentur golden files
    (first publications, ADR-0010), so finanzagentur runs first and eurostat refuses to run without
    them. `NEEDS[name]` lists the sources an entry reads, each earlier in the order: when one of
    them fails in a run, the caller skips the entry (stale archives would let eurostat store an
    unattested API value as revision 0). One failing entry does not prevent running the
    independent ones.
  - `calendars` also reads `<data_dir>/indices/HICPXT_EA.toml` (whether the flash estimate covers the
    index).

Not here: AFT (OAT€i, OATi golden) and DMO (gilt golden) refuse automated clients. Their golden files
are frozen snapshots kept in the repository, never refreshed by a fetch. The instrument definitions
ship with the package, except the BTP€i ones (MEF data whose reuse is UNVERIFIED): mef writes them
to `<data_dir>/instruments/` from the same CSV files as its golden data. No other fetch writes
instruments.
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import tempfile
from pathlib import Path
from typing import Callable

from iice.ingest.common import today


def _check(code: int, what: str) -> None:
    if code != 0:
        raise RuntimeError(f"{what} exited with {code}")


def finanzagentur(d: Path) -> dict:
    from iice.golden import finanzagentur as m

    stats = m.run(d / "golden" / "finanzagentur", d / "raw" / "finanzagentur", False, None, None)
    bad = [f for f in m.ARCHIVES if stats[f] != stats[m.ARCHIVES[f][0]] or stats[f] == 0]
    if bad:
        raise RuntimeError(f"finanzagentur: data cells and golden rows differ, or are empty, for {bad}")
    return {"rows": sum(stats[c] for c, _, _ in m.ARCHIVES.values())}


def eurostat(d: Path) -> dict:
    from iice.ingest import eurostat as m

    return m.update_fixings(d / "fixings", d / "raw" / "eurostat", golden_dir=d / "golden" / "finanzagentur")


def insee(d: Path) -> dict:
    from iice.ingest import insee as m

    m.fetch(d / "raw" / "insee")
    return m.update_fixings(d / "fixings" / f"{m.INDEX_ID}.csv", d / "raw" / "insee")


def bls(d: Path) -> dict:
    from iice.ingest import bls as m

    m.fetch_bls(d / "raw" / "bls")
    return m.update_fixings(d / "fixings" / f"{m.INDEX_ID}.csv", d / "raw" / "bls", d / "raw" / "treasury-attest",
                            offline=False)


def ons(d: Path) -> dict:
    from iice.ingest import ons as m

    out = {}
    for key, spec in m.SERIES.items():
        m.fetch_ons(d / "raw" / "ons", spec)
        out[key] = m.update_fixings(d / "fixings" / f"{spec.index_id}.csv", d / "raw" / "ons", spec=spec)
    return {k: sum(s[k] for s in out.values()) for k in ("new", "unchanged", "revised")} | {"series": out}


def statjp(d: Path) -> dict:
    from iice.ingest import statjp as m

    m.fetch(d / "raw" / "statjp")
    return m.update_fixings(d)[0]


def mef(d: Path) -> dict:
    from iice.golden import mef as m

    values, rows = m.run(d / "golden" / "mef", d / "raw" / "mef", False, None, d / "instruments")
    if values != rows:
        raise RuntimeError(f"mef: {values} published values, {rows} golden rows")
    return {"rows": rows}


def tesoro(d: Path) -> dict:
    from iice.golden import tesoro as m

    m.fetch(d / "raw" / "tesoro", d / "golden" / "tesoro" / "manifest.csv")
    _check(m.run_golden(d / "golden" / "tesoro", d / "raw" / "tesoro"), "tesoro golden")
    return {"files": len(m.FILES)}


def mof(d: Path) -> dict:
    from iice.golden import mof as m

    raw = d / "raw" / "mof"
    m.fetch(raw, d / "golden" / "mof" / "manifest.csv")
    _check(m.run_golden(d / "golden" / "mof", raw), "mof golden")
    periods = m.load_periods(raw)
    return {"files": len(periods), "unknown_instruments": m.unknown_issues(periods, m.load_isins(raw))}


def treasury(d: Path) -> dict:
    from iice.golden import treasury as m

    raw = d / "raw" / "treasury"
    _check(m.cmd_fetch(raw), "treasury fetch")
    _check(m.cmd_golden(raw, d / "golden" / "treasury", d / "instruments"), "treasury golden")
    tips = m.summary_instruments(m.load_rows(raw, m.SUMMARY))
    return {"datasets": len(m.DATASETS), "unknown_instruments": m.unknown_instruments(tips, d / "instruments")}


def calendars(d: Path) -> dict:
    from iice.calendars import __main__ as m

    # A well-formed page can still remove a holiday. Keep the last accepted raw files until build succeeds.
    raw = d / "raw" / "calendars"
    raw.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=raw) as tmp:
        staged = Path(tmp) / "raw" / "calendars"
        staged.mkdir(parents=True)
        for name in m.RAW_FILES:
            if (raw / name).is_file():
                shutil.copy2(raw / name, staged / name)
        _check(m.fetch(Path(tmp)), "calendars fetch")
        _check(m.build(d, dt.date.today(), raw=staged), "calendars build")
        for name in (*m.RAW_FILES, "SHA256SUMS"):
            os.replace(staged / name, raw / name)
    return {"files": len(m.RAW_FILES)}


SOURCES: dict[str, Callable[[Path], dict]] = {
    "finanzagentur": finanzagentur,
    "eurostat": eurostat,
    "insee": insee,
    "bls": bls,
    "ons": ons,
    "statjp": statjp,
    "mef": mef,
    "tesoro": tesoro,
    "mof": mof,
    "treasury": treasury,
    "calendars": calendars,
}

NEEDS: dict[str, tuple[str, ...]] = {
    "eurostat": ("finanzagentur",),
}
