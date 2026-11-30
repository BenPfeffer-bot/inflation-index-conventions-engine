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
from pathlib import Path

from ._core import (
    CalendarCoverageError,
    DataFormat,
    DivisionByZero,
    Engine,
    Error,
    Fixing,
    FixingNotYetPublished,
    FixingStore,
    InvalidArgument,
    IoError,
    MissingFixing,
    Overflow,
    RebasingRuleMissing,
    Result,
    Trace,
    UnknownCalendar,
    UnknownConvention,
    UnknownIndex,
    UnknownInstrument,
    UnverifiedConvention,
)

__version__ = "0.1.0"

__all__ = [
    "CalendarCoverageError",
    "DataFormat",
    "DivisionByZero",
    "Engine",
    "Error",
    "Fixing",
    "FixingNotYetPublished",
    "FixingStore",
    "InvalidArgument",
    "IoError",
    "MissingFixing",
    "Overflow",
    "RebasingRuleMissing",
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


def _default_data_dir() -> str:
    """Data directory used by ``Engine.from_data_dir()`` without a path.

    Order: the ``IICE_DATA_DIR`` environment variable, the data bundled in the
    installed package, then the ``data/`` directory of a source checkout.
    """
    env = os.environ.get("IICE_DATA_DIR")
    if env:
        return env
    here = Path(__file__).resolve().parent
    candidates = [here / "data"]
    try:
        from importlib.resources import files

        candidates.append(Path(str(files(__name__) / "data")))
    except (ImportError, TypeError):  # pragma: no cover - exotic loaders
        pass
    candidates.append(here.parents[2] / "data")  # python/src/iice -> repository root
    for c in candidates:
        if _is_data_dir(c):
            return str(c)
    message = "no iice data directory found: set IICE_DATA_DIR or pass a path to Engine.from_data_dir()"
    err = IoError(message)
    err.code, err.message, err.payload = "IoError", message, {}
    raise err
