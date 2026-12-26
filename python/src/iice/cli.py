"""Command line interface: ``iice explain | verify-golden | fetch | status``.

::

    iice explain DE0001030559 2026-03-15 [--quantity ref_index|index_ratio] [--data DIR] [--curve FILE]
    iice verify-golden [ISSUER] [--data DIR]
    iice fetch all|SOURCE [--data DIR]
    iice status [--data DIR] [--today YYYY-MM-DD] [--json]

Without --data, every command uses the same directory: IICE_DATA_DIR, else the
data/ of the source checkout (editable install), else the per-user data
directory that ``iice fetch`` fills.

``iice fetch`` copies the definitions shipped with the package (indices,
conventions, instruments, sources; calendars only on first copy or its resumption)
into that directory, deletes the unchanged definitions an earlier release shipped and
this one dropped, then runs the sources of ``iice.ingest.registry``: every one
in registry order, or the one named. A source whose dependency (``registry.NEEDS``)
failed in the same run is skipped and counted as failed.

Exit codes: 0 success, 1 error (typed engine error, golden mismatch, failed
update, incomplete calendars, an index late for ``status``), 2 usage error (unknown issuer or source,
bad arguments).
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import errno
import hashlib
import json
import os
import secrets
import shutil
import sys
from contextlib import contextmanager
from itertools import chain
from pathlib import Path
from typing import Iterable, Iterator, Optional, Sequence

import iice
from iice.ingest.common import redact

SHOWN_MISMATCHES = 3


# ---- shared ---------------------------------------------------------------------


def _error(message: str) -> None:
    """Print an error to stderr, with any BLS registration key hidden (the workflow copies stderr into an issue)."""
    print(redact(message), file=sys.stderr, flush=True)


def _engine(data: Optional[str]) -> iice.Engine:
    return iice.Engine.from_data_dir(data)


def _date(text: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid date {text!r}, expected YYYY-MM-DD") from None


def _data_root(data: Optional[str]) -> Path:
    return Path(data) if data else Path(iice._default_data_dir())


# ---- explain --------------------------------------------------------------------


def cmd_explain(args: argparse.Namespace) -> int:
    try:
        eng = iice.Engine.from_data_dir(args.data, swap_curve=args.curve)
        compute = eng.reference_index if args.quantity == "ref_index" else eng.index_ratio
        result = compute(args.instrument, args.date, trace=True, allow_unverified=args.allow_unverified)
    except iice.UnverifiedConvention as e:  # the core's hint names the API option, not this command's flag
        _error(f"error: UnverifiedConvention: convention {e.convention} has UNVERIFIED fields used by this "
               f"computation: {e.fields} (pass --allow-unverified to compute anyway)")
        return 1
    except iice.Error as e:
        _error(f"error: {e}")
        return 1
    print(f"{args.quantity} = {result.value}" + (" (projected)" if result.projected else ""))
    print(result.explain())
    return 0


# ---- verify-golden --------------------------------------------------------------


# Golden directories: those `iice fetch all` writes, and the snapshots of issuers that refuse
# automated clients, which only the source repository holds.
GOLDEN_FETCHED = ("finanzagentur", "mef", "tesoro", "mof", "treasury")
GOLDEN_FROZEN = ("aft", "aft-oati", "dmo")
GOLDEN_ISSUERS = GOLDEN_FETCHED + GOLDEN_FROZEN
FROZEN_NOTE = " (frozen snapshot of 2026-12-01, kept in the source repository: the issuer refuses automated downloads)"


def _golden_files(golden: Path, issuer: Optional[str]) -> list[Path]:
    files = sorted(p for p in golden.rglob("*.csv") if p.name != "manifest.csv")
    if issuer:
        files = [p for p in files if p.relative_to(golden).parts[0].lower() == issuer.lower()]
    return files


def _compute(eng: iice.Engine, row: dict[str, str], allow: bool, trace: bool = False) -> iice.Result:
    kwargs = dict(allow_unverified=allow, trace=trace, base=row["base"] or None)
    if row["quantity"] == "ref_index":
        return eng.reference_index(row["instrument_id"], row["date"], **kwargs)
    return eng.index_ratio(row["instrument_id"], row["date"], **kwargs)


def cmd_verify_golden(args: argparse.Namespace) -> int:
    """Replay data/golden/**/*.csv; same rules as cpp/tests/golden/test_golden.cpp.

    A row is compared as a string. allow_unverified is passed only for rows whose
    computation reads an UNVERIFIED convention field. Any difference, or no golden
    file at all, is a failure, and so is a root that is not a data directory. A known issuer whose
    directory is absent from a valid data directory (a user data directory holds no AFT or DMO
    snapshot) is reported on one line, not failed.
    """
    try:
        root = _data_root(args.data)
        eng = _engine(str(root))  # first: an absent issuer passes only inside a valid data directory
        golden = root / "golden"
        present = {p.name.lower() for p in golden.iterdir() if p.is_dir()} if golden.is_dir() else set()
        issuer = args.issuer.lower() if args.issuer else None
        for name in [issuer] if issuer else GOLDEN_ISSUERS:
            if name in GOLDEN_ISSUERS and name not in present:
                print(f"{name}: not in this data directory" + (FROZEN_NOTE if name in GOLDEN_FROZEN else ""))
        if issuer and issuer not in present:
            if issuer in GOLDEN_ISSUERS:
                return 0  # a known issuer this directory does not hold: nothing to replay, nothing differs
            _error(f"error: unknown issuer {args.issuer!r} (golden directories: {', '.join(sorted(present)) or 'none'})")
            return 2
        files = _golden_files(golden, issuer)
        if not files:
            _error(f"error: no golden CSV under {golden}" + (f" for issuer {args.issuer}" if args.issuer else ""))
            return 1
    except iice.Error as e:
        _error(f"error: {e}")
        return 1

    total = matched = 0
    unverified: set[str] = set()
    shown = 0
    for path in files:
        with path.open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        file_ok = 0
        for line, row in enumerate(rows, start=2):
            total += 1
            try:
                family = eng.instrument_family(row["instrument_id"])
                fields = eng.unverified_fields(family, row["quantity"])
            except iice.Error:
                family, fields = "", []
            unverified.update(f"{family}.{f}" for f in fields)
            allow = bool(fields)
            try:
                got = str(_compute(eng, row, allow).value)
            except iice.Error as e:
                got = f"<{e}>"
            if got == row["expected"]:
                matched += 1
                file_ok += 1
            elif shown < SHOWN_MISMATCHES:
                shown += 1
                try:
                    trace = _compute(eng, row, allow, trace=True).explain()
                except iice.Error as e:
                    trace = str(e)
                print(f"MISMATCH {path.name}:{line}  {row['instrument_id']} {row['date']} {row['quantity']}"
                      f" base {row['base'] or '-'}  expected {row['expected']}  got {got}\n{trace}\n")
        print(f"golden {path.name}: {file_ok}/{len(rows)} rows match")

    print("UNVERIFIED fields used (allow_unverified): " + (", ".join(sorted(unverified)) or "none"))
    print(f"golden total: {matched}/{total} rows match")
    if total == 0:
        _error("error: golden files contain no rows")
        return 1
    if matched != total:
        _error(f"error: {total - matched} golden rows differ")
        return 1
    return 0


# ---- fetch ----------------------------------------------------------------------


DEFINITIONS = ("indices", "conventions", "instruments", "calendars", "sources")
WRITTEN = ("raw", "fixings", "golden", "calendars")  # where the registry sources write (iice.ingest.registry)
# Definitions an earlier release shipped and this one no longer does: path -> sha256 of every shipped
# version. A fetch deletes such a file only when unchanged; add an entry whenever a release drops one.
RETIRED = {
    "conventions/GILT_8M.toml": {"216b6e85c330007c390398103e877831749efd5ffc2265a99b81699670a20dde"},
}


def _refuse_links(target: Path, paths: Iterable[Path], what: str) -> None:
    """Raises ValueError at the first path that is a symbolic link or resolves outside the target:
    a write through it could land anywhere. The target itself may be a link."""
    root = target.resolve()
    for p in paths:
        if p.is_symlink() or not p.resolve().is_relative_to(root):
            raise ValueError(f"refusing to {what}: {p} is a symbolic link or leaves {target}")


def _shipped_data() -> Path:
    """The definitions the package ships: iice/data in a wheel, the checkout data/ in an editable install."""
    pkg = Path(iice.__file__).resolve().parent
    return pkg.parents[2] / "data" if iice._is_checkout(pkg) else pkg / "data"


def _definition_paths(root: Path) -> Iterator[Path]:
    """Skip hidden files: recovery directories, and the temporary file a killed copy leaves behind."""
    for path in root.rglob("*"):
        if not any(part.startswith(".") for part in path.relative_to(root).parts):
            yield path


def _calendar_csvs(root: Path) -> set[Path]:
    """The calendars a data directory holds, hidden files excluded as in _definition_paths."""
    return {Path(kind, p.name) for kind in ("business", "publication")
            for p in (root / "calendars" / kind).glob("*.csv") if p.is_file() and not p.name.startswith(".")}


def _seed_calendar(src: Path, dst: Path) -> None:
    if dst.exists():
        return
    backup = next(dst.parent.glob(f".update-*/old/{dst.name}"), None)
    if backup is not None:
        raise ValueError(f"missing {dst}: check the recovery copy at {backup} before retrying")
    tmp = dst.parent / f".{secrets.token_hex(16)}.tmp"
    output = tmp.open("xb")
    try:
        with output, src.open("rb") as source:
            shutil.copyfileobj(source, output)
        shutil.copystat(src, tmp)
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


def _copy_definitions(target: Path) -> list[Path]:
    """Overwrite the target's definitions with the shipped ones: the package is authoritative.

    Seed calendars only if the target has none or an interrupted copy left its marker.
    A retry fills in missing files and leaves every existing calendar alone.
    Returns the shipped calendars missing next to the calendar CSVs a target already holds.
    A definition iice no longer ships (RETIRED) is deleted when its content is a shipped version,
    kept with a warning when edited; any other file of the target, the user's own, stays.
    Raises ValueError, before writing anything, when a destination is a symbolic link or resolves
    outside the target.
    """
    src = _shipped_data()
    root = target.resolve()
    if root == src.resolve():
        return []
    marker = target / ".calendar-copy"
    _refuse_links(target, [marker], "copy calendars")
    seed = marker.is_file() or not any(p.is_file() for p in _definition_paths(target / "calendars"))
    names = [n for n in DEFINITIONS if n != "calendars" or seed]
    shipped = [src / "sources.toml"]
    for name in names:
        shipped += [src / name, *_definition_paths(src / name)]
    # Sorted: every directory comes before its content, so checking each path checks every parent.
    pairs = [(s, target / s.relative_to(src)) for s in sorted(shipped)]
    retired = [p for p in RETIRED if (target / p).is_file() or (target / p).is_symlink()]
    _refuse_links(target, chain((dst for _, dst in pairs), (target / p for p in retired)), "copy the definitions")
    if seed and not marker.is_file():
        marker.touch(exist_ok=False)
    for s, dst in pairs:
        if s.is_dir():
            dst.mkdir(exist_ok=True)
        elif src / "calendars" in s.parents:
            _seed_calendar(s, dst)
        else:
            shutil.copy2(s, dst)
    if seed:
        marker.unlink()
    for p in retired:
        # LF bytes: a Windows git checkout (autocrlf) holds the shipped version with CRLF endings.
        if hashlib.sha256((target / p).read_bytes().replace(b"\r\n", b"\n")).hexdigest() in RETIRED[p]:
            (target / p).unlink()
        else:
            _error(f"warning: kept {p}: iice no longer ships it and this copy differs from every shipped"
                   " version; the engine still loads it, delete it unless it is yours")
    present = _calendar_csvs(target)
    return sorted(_calendar_csvs(src) - present) if present else []


class FetchRefused(RuntimeError):
    pass


class FetchRunning(FetchRefused):
    pass


@contextmanager
def fetch_lock(root: Path) -> Iterator[None]:
    """Hold `<root>/.fetch.lock` for one fetch, or raise FetchRunning if another fetch holds it.

    The sources write raw files, retrieval records and golden sets that two fetches would race on;
    one writer per data directory removes the race. The OS releases the lock when the process ends,
    so a fetch that was killed leaves no stale lock. Raises FetchRefused when the lock is a symbolic link:
    it is opened before the destinations are checked, so a write through it could land anywhere."""
    from iice.ingest.common import lock, open_lock, unlock

    root.mkdir(parents=True, exist_ok=True)
    try:
        fh = open_lock(root / ".fetch.lock")
    except OSError as e:
        raise FetchRefused(f"refusing to fetch: {e}") from None
    try:
        try:
            lock(fh, wait=False)
        except OSError:
            raise FetchRunning(f"another iice fetch is writing into {root}; wait for it to finish") from None
        try:
            yield
        finally:
            unlock(fh)
    finally:
        fh.close()


def cmd_fetch(args: argparse.Namespace) -> int:
    from iice.ingest import registry

    source = args.source.lower()
    if source != "all" and source not in registry.SOURCES:
        _error(f"error: no update function for source {args.source!r}; available: all, {', '.join(registry.SOURCES)}")
        return 2
    root = Path(args.data) if args.data else iice._data_dir()
    if {"site-packages", "dist-packages"} & set(root.resolve().parts):
        _error(f"error: refusing to write into an installed package ({root}); pass --data DIR or set IICE_DATA_DIR")
        return 2
    try:
        with fetch_lock(root):
            return _fetch(root, source)
    except FetchRefused as e:
        _error(f"error: {e}")
        return 2


def _fetch(root: Path, source: str) -> int:
    from iice.ingest import registry
    from iice.ingest.common import writer_lock

    try:
        with writer_lock(root):
            # A calendar build can roll back a first write by deleting the file.
            paths = (p for top in WRITTEN for p in chain([root / top], (root / top).rglob("*")))
            _refuse_links(root, paths, "fetch")
            missing = _copy_definitions(root)
    except (OSError, ValueError) as e:
        _error(f"error: {e}")
        return 2
    failed: set[str] = set()
    if missing:
        # A rebuild would fill the gap without the shipped history, and the next fetch could not tell.
        failed.add("calendars")
        _error(f"error: incomplete calendars in {root / 'calendars'}: missing {', '.join(p.as_posix() for p in missing)}."
               f" Create an empty file {root / '.calendar-copy'} and run the same command again to copy them from"
               " the package; existing calendars are kept. Calendars are not updated until then")
    # Registry order: a source runs after the sources it needs (registry.NEEDS).
    for name in registry.SOURCES if source == "all" else [source]:
        if name in failed:
            continue
        broken = [n for n in registry.NEEDS.get(name, ()) if n in failed]
        if broken:
            failed.add(name)  # failed too: its own dependents are skipped in turn
            _error(f"{name}: skipped: needs {', '.join(broken)}, which failed in this run")
            continue
        try:
            stats = registry.SOURCES[name](root)
        except (Exception, SystemExit) as e:  # CLI boundary: one failing source does not stop the others
            failed.add(name)
            _error(f"{name}: error: {type(e).__name__}: {e}")
            continue
        line = " ".join(f"{k}={len(v) if isinstance(v, list) else v}" for k, v in stats.items() if not isinstance(v, dict))
        print(f"{name}: {line}", flush=True)  # a list is counted (eurostat's not_attested months)
    return 1 if failed else 0


# ---- status ---------------------------------------------------------------------


def cmd_status(args: argparse.Namespace) -> int:
    """One line per index: last month, next month, its expected release date, state (iice.freshness)."""
    from iice import freshness

    try:
        root = _data_root(args.data)
    except iice.Error as e:
        _error(f"error: {e}")
        return 1
    rows = freshness.status(root, args.today or dt.date.today())
    if not rows:
        _error(f"error: no index definitions under {root / 'indices'}")
        return 1
    if args.json:
        print(json.dumps([{**vars(r), "due": r.due and r.due.isoformat()} for r in rows], indent=2))
    else:
        table = [("index", "last", "next", "due", "state")]
        table += [(r.index, r.last or "-", r.next or "-", r.due.isoformat() if r.due else "-", r.state) for r in rows]
        widths = [max(len(row[i]) for row in table) for i in range(4)]
        for row in table:
            print("  ".join(c.ljust(w) for c, w in zip(row, widths)) + "  " + row[4])
    return 1 if any(r.state == "late" for r in rows) else 0


# ---- entry point ----------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="iice", description="Inflation index conventions engine")
    p.add_argument("--version", action="version", version=f"iice {iice.__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    e = sub.add_parser("explain", help="print a value and its audit trace")
    e.add_argument("instrument", help="instrument id (ISIN), e.g. DE0001030559")
    e.add_argument("date", type=_date, help="date, YYYY-MM-DD")
    e.add_argument("--quantity", choices=["ref_index", "index_ratio"], default="index_ratio")
    e.add_argument("--allow-unverified", action="store_true", help="accept UNVERIFIED convention fields")
    e.add_argument("--data", default=None,
                   help="data directory (default: IICE_DATA_DIR, working copy, user data directory)")
    e.add_argument("--curve", default=None, metavar="FILE",
                   help="your own zero-coupon swap curve (CSV): projects the fixings missing from the data directory")
    e.set_defaults(func=cmd_explain)

    g = sub.add_parser("verify-golden", help="replay the golden rows and count exact matches per file")
    g.add_argument("issuer", nargs="?", default=None, help="golden sub-directory, e.g. dmo (default: all)")
    g.add_argument("--data", default=None, help="data directory")
    g.set_defaults(func=cmd_verify_golden)

    f = sub.add_parser("fetch", help="download the official sources into the data directory")
    f.add_argument("source", help="all, or one source of iice.ingest.registry (e.g. eurostat)")
    f.add_argument("--data", default=None, help="data directory to fill "
                   "(default: IICE_DATA_DIR, working copy, user data directory)")
    f.set_defaults(func=cmd_fetch)

    s = sub.add_parser("status", help="last published month of each index against its publication calendar")
    s.add_argument("--data", default=None, help="data directory")
    s.add_argument("--today", type=_date, default=None, help="date to judge lateness at, YYYY-MM-DD (default: today)")
    s.add_argument("--json", action="store_true", help="print a JSON list of {index, last, next, due, state}")
    s.set_defaults(func=cmd_status)
    return p


class _StdoutClosed(BaseException):
    """The reader closed stdout. Not an Exception, so the per-source `except Exception` of
    `cmd_fetch` does not report it as a failed source."""


class _GuardedStdout:
    """sys.stdout while a command runs. Only a failed write or flush of stdout itself counts as a
    closed reader: BrokenPipeError on POSIX, EINVAL on Windows. The same errors from a socket or a
    file inside the command are raised as they are."""

    def __init__(self, stream):
        self._stream = stream

    def __getattr__(self, name):
        return getattr(self._stream, name)

    def _call(self, op, *args):
        try:
            return op(*args)
        except OSError as e:
            if isinstance(e, BrokenPipeError) or (os.name == "nt" and e.errno == errno.EINVAL):
                raise _StdoutClosed from e
            raise

    def write(self, text):
        return self._call(self._stream.write, text)

    def flush(self):
        return self._call(self._stream.flush)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


def command() -> int:
    """The `iice` command. It runs once per process, so it alone may swap the process's stdout."""
    stdout = sys.stdout
    sys.stdout = _GuardedStdout(stdout)
    try:
        code = main()
        sys.stdout.flush()
        return code
    except _StdoutClosed:
        # `iice explain ... | head -1`: stop quietly, as Unix tools do. stdout goes to devnull so the
        # flush at exit does not raise again (Python docs, "Note on SIGPIPE").
        os.dup2(os.open(os.devnull, os.O_WRONLY), stdout.fileno())
        return 1
    finally:
        sys.stdout = stdout

if __name__ == "__main__":
    sys.exit(command())
