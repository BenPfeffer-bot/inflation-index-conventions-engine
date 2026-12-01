# inflation-index-conventions-engine

Open-source plumbing for inflation markets: reference index computation, index ratios,
lag and interpolation conventions, and business and publication calendars for
inflation-linked bonds.

- C++20 core, pure and deterministic (no network, no market data).
- Python bindings (pybind11, scikit-build-core) as the main user-facing API.
- Every convention is cited to an official source; anything unverified is marked `UNVERIFIED`.
- Golden tests against officially published reference indices and index ratios.

Out of scope: pricing, curve building, market quotes.

Status: v1 in progress, see `SPEC.md`. Families with golden tests against the issuers' own
figures: DBR€i/OBL€i, OAT€i, OATi, BTP€i, SPGB€i, US TIPS, UK index-linked gilts (3-month lag) and
JGBi. UK gilts with an 8-month lag have a convention but no golden data. Zero-coupon swap conventions
are not shipped (ADR-0014). Conventions, sources and limits: `docs/CONVENTIONS.md`; decisions:
`docs/DECISIONS.md`.

```
pip install ".[ingest]"
iice explain DE0001030559 2026-03-15          # value and audit trace
iice verify-golden                            # replay every golden row
iice fetch eurostat                           # update fixings from an official source
```

```python
import datetime as dt
import iice

eng = iice.Engine.from_data_dir()
r = eng.index_ratio("DE0001030559", dt.date(2026, 3, 15), trace=True)
r.value            # Decimal, never a float
print(r.explain())
eng.calendar("TARGET2").is_business_day(dt.date(2026, 12, 25))
```

License: Apache-2.0.
