"""Read a desk's own zero-coupon inflation swap curve and project the fixings it implies (ADR-0023).

The file has two columns, separated by « , » or « ; »::

    index_id,HICPXT_EA
    curve_date,20261201
    base_month,202609
    maturity_years,zc_rate_percent
    1,1.00
    2,1.50

I(base_month + 12n) = I(base_month) x (1 + rate_n)^n. From the last available first publication
to the first later point, and between points, the index is log-linear in months (ADR-0026). There is no seasonality and
no extrapolation.

The file is confidential: nothing here writes, logs or sends it, and an error names the file, the line
and the column, never what a cell holds.
"""

from __future__ import annotations

import csv
import datetime as dt
import os
import re
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple, Union

from ._core import DataFormat, Engine, Error, IoError, MissingFixing, UnknownIndex

FIELDS = ("index_id", "curve_date", "base_month", "maturity_years")
RATE = "zc_rate_percent"
MAX_YEARS = 100
QUANTUM = Decimal("0.000001")  # the 6 decimals ADR-0002 plans for; 2 would move a 1-year rate by up to 0.5 bp
MAX_LEVEL = 10**9  # an index level far above it overflows the int64 decimals of the core


class Row(NamedTuple):
    line: int
    key: str
    value: str


class Projection(NamedTuple):
    index: str
    base: str
    first_month: str
    levels: list[str]
    source: str


def _error(cls: type[Error], why: str, **payload: object) -> Error:
    fields = {k: str(v) for k, v in payload.items()}
    err = cls(f"{cls.__name__}: {why} ({', '.join(f'{k}={v}' for k, v in fields.items())})")
    err.code, err.message, err.payload = cls.__name__, why, fields
    vars(err).update(fields)
    return err


def _rows(file: str) -> list[Row]:
    try:
        raw = Path(file).read_bytes()
    except OSError as e:
        raise _error(IoError, f"cannot read the swap curve: {e.strerror}", file=file) from None
    if b"\0" in raw:
        raise _error(DataFormat, "the swap curve is not a text file: save the sheet as CSV", file=file)
    text = raw.decode("utf-8-sig", errors="replace")  # Excel may save accents in Windows-1252: only comments hold any
    lines = [(n, line) for n, line in enumerate(text.splitlines(), 1)
             if line.strip(' \t",;') and not line.lstrip(' "').startswith("#")]
    separator = ";" if lines and ";" in lines[0][1] else ","
    rows = []
    for n, line in lines:
        try:
            cells = [c.strip() for c in next(csv.reader([line], delimiter=separator))]
        except csv.Error:  # a cell over the size limit of the csv module
            cells = []
        if len(cells) != 2:
            raise _error(DataFormat, "expected two short cells; a decimal comma needs « ; » between the cells",
                         file=file, line=n, column=FIELDS[len(rows)] if len(rows) < len(FIELDS) else RATE)
        rows.append(Row(n, *cells))
    return rows


def _add(month: str, n: int) -> str:
    years, m = divmod(int(month[:4]) * 12 + int(month[5:]) - 1 + n, 12)
    return f"{years:04d}-{m + 1:02d}"


def project(engine: Engine, path: Union[str, os.PathLike[str]]) -> Projection:
    file = os.fspath(path)

    def bad(line: int, column: str, why: str) -> Error:
        return _error(DataFormat, why, file=file, line=line, column=column)

    rows = _rows(file)
    for i, name in enumerate(FIELDS):
        if i >= len(rows) or rows[i].key != name:
            line = rows[i].line if i < len(rows) else rows[-1].line + 1 if rows else 1
            raise bad(line, name, f"expected {name} in the first cell: a swap curve starts with {', '.join(FIELDS)}")
    index, curve_date, base_month, table, *points = rows

    if index.value == "USCPI_U_NSA":
        raise bad(index.line, "index_id", "a US CPI curve is not covered: those swaps usually start from an index"
                                          " interpolated between two months, which a base month cannot state")
    refused = None  # raised outside the except blocks: the exception caught there repeats the cell
    try:
        day = dt.date.fromisoformat(curve_date.value)
    except ValueError:
        refused = bad(curve_date.line, "curve_date", "expected a date as YYYYMMDD, such as 20261201")
    if refused:
        raise refused
    parts = re.fullmatch(r"([0-9]{4})-?([0-9]{2})", base_month.value)
    if not parts:
        raise bad(base_month.line, "base_month", "expected one month as YYYYMM, such as 202609; a swap that starts from"
                                                 " an index interpolated between two months is not covered")
    month = "-".join(parts.groups())
    try:
        start = engine.fixings.get(index.value, month)
    except UnknownIndex:
        refused = bad(index.line, "index_id", "unknown index")
    except Error:
        refused = bad(base_month.line, "base_month", "the data directory has no first publication for this month in the"
                                                     " current base of the index")
    if refused:
        raise refused

    levels: dict[int, Decimal] = {}
    with localcontext(Context(prec=40)):
        for line, years, rate in points:
            if not re.fullmatch(r"[0-9]{1,3}", years) or not 1 <= int(years) <= MAX_YEARS:
                raise bad(line, "maturity_years", f"expected a whole number of years from 1 to {MAX_YEARS}")
            if 12 * int(years) in levels:
                raise bad(line, "maturity_years", "this maturity is already on a line above")
            if not re.fullmatch(r"[+-]?[0-9]{1,2}([.,][0-9]+)?", rate):
                raise bad(line, RATE, "expected a rate in percent between -100 and 100, such as 2.15, without the % sign")
            level = start.value * (1 + Decimal(rate.replace(",", ".")) / 100) ** int(years)
            if not QUANTUM <= level <= MAX_LEVEL:
                raise bad(line, RATE, "this rate gives an index level too small or too large to compute at this maturity")
            levels[12 * int(years)] = level
        if not levels:
            raise bad(table.line + 1, "maturity_years", "the swap curve has no maturity")

        # A revision without its original blocks projection for that month but cannot anchor the curve.
        last, fixing, first = 0, start, 1
        for n in range(max(levels), 0, -1):
            ref = _add(month, n)
            if not any(row.vintage != "flash" for row in engine.fixings.rows(index.value, ref)):
                continue
            first = max(first, n + 1)
            try:
                fixing = engine.fixings.get(index.value, ref)
            except MissingFixing:
                continue
            last = n
            break
        curve = [(last, fixing.value), *((n, level) for n, level in sorted(levels.items()) if n > last)]
        projected = []
        for (m0, v0), (m1, v1) in pairwise(curve):
            growth = (v1 / v0).ln() / (m1 - m0)
            projected += [format((v0 * (growth * k).exp()).quantize(QUANTUM, ROUND_HALF_EVEN), "f")
                          for k in range(max(1, first - m0), m1 - m0 + 1)]
    source = f"swap curve of {day.isoformat()}, base month {month}, no seasonality"
    return Projection(index.value, start.base, _add(month, first), projected, source)
