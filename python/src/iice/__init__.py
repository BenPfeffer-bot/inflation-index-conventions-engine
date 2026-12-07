"""iice: exact reference index and index ratio computations for inflation-linked bonds.

The computations run in the C++ core (``iice._core``). Values are ``decimal.Decimal``,
never ``float``. Errors are exceptions named after the core error codes, all
subclasses of :class:`iice.Error`, with the structured payload as attributes::

    import datetime as dt
    import iice

    eng = iice.Engine.from_data_dir()
    r = eng.index_ratio("DE0001030559", dt.date(2026, 3, 15), trace=True)
    r.value          # Decimal('...')
    print(r.explain())
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from ._core import (
    BusinessCalendar,
    CalendarCoverageError,
    DataFormat,
    DivisionByZero,
    Engine,
    Error,
    Fixing,
    FixingStore,
    InvalidArgument,
    IoError,
    MissingFixing,
    OutsideInstrumentLife,
    Overflow,
    PublicationCalendar,
    RebasingRuleMissing,
    Release,
    Result,
    Trace,
    UnknownCalendar,
    UnknownConvention,
    UnknownIndex,
    UnknownInstrument,
    UnverifiedConvention,
)

try:
    from importlib.metadata import PackageNotFoundError, version as _dist_version

    __version__ = _dist_version("iice")
except PackageNotFoundError:
    __version__ = "0+unknown"

__all__ = [
    "BusinessCalendar",
    "CalendarCoverageError",
    "DataFormat",
    "DivisionByZero",
    "Engine",
    "Error",
    "Fixing",
    "FixingStore",
    "InvalidArgument",
    "IoError",
    "MissingFixing",
    "OutsideInstrumentLife",
    "Overflow",
    "PublicationCalendar",
    "RebasingRuleMissing",
    "Release",
    "Result",
    "Trace",
    "UnknownCalendar",
    "UnknownConvention",
    "UnknownIndex",
    "UnknownInstrument",
    "UnverifiedConvention",
    "__version__",
]


def _is_data_dir(path: Path) -> bool:
    return (path / "conventions").is_dir() and (path / "instruments").is_dir()


def _is_checkout(package_dir: Path) -> bool:
    """True when the package is imported from a source checkout (editable install)."""
    root = package_dir.parents[2]
    return package_dir.parent.name == "src" and (root / "pyproject.toml").is_file() and _is_data_dir(root / "data")


def _user_data_dir() -> Path:
    """Per-user data directory: where ``iice fetch`` writes and the engine reads in a wheel install."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "iice"
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "iice"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "iice"


def _data_dir(package_dir: Path | None = None) -> Path:
    """Data directory used without an explicit path, by the engine and by ``iice fetch``.

    Order:

    1. the ``IICE_DATA_DIR`` environment variable;
    2. editable install (the package is imported from a source checkout): the
       ``data/`` directory of the working copy, so edits to the data are seen
       without reinstalling;
    3. otherwise the per-user data directory (``_user_data_dir``).
    """
    env = os.environ.get("IICE_DATA_DIR")
    if env:
        return Path(env)
    here = package_dir.resolve() if package_dir else Path(__file__).resolve().parent
    if _is_checkout(here):
        return here.parents[2] / "data"
    return _user_data_dir()


def _default_data_dir(package_dir: Path | None = None) -> str:
    """``_data_dir()``, or IoError telling the user to fetch the data when it holds none."""
    path = _data_dir(package_dir)
    if _is_data_dir(path):
        return str(path)
    message = (f"no iice data in {path}: run `iice fetch all` to download it from the official sources, "
               "set IICE_DATA_DIR, or pass a path to Engine.from_data_dir()")
    err = IoError(message)
    err.code, err.message, err.payload = "IoError", message, {}
    raise err
