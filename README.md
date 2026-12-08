# inflation-index-conventions-engine

Open-source library for inflation markets: reference index computation, index ratios,
lag and interpolation conventions, and business and publication calendars for
inflation-linked bonds.

- C++20 core, pure and deterministic. It uses no network and no market data.
- Python bindings, built with pybind11 and scikit-build-core, are the main user-facing API.
- Every convention cites an official source. Anything unverified is marked `UNVERIFIED`.
- Golden tests against officially published reference indices and index ratios.

Out of scope: pricing, curve building, market quotes.

Status: v0.1.0 is in preparation. See `SPEC.md`, whose §15 lists what v0.1.0 leaves out. Families
with golden tests against the issuers' own figures: DBR€i/OBL€i, OAT€i, OATi, BTP€i, SPGB€i, US TIPS,
UK index-linked gilts (3-month lag) and JGBi. UK gilts with an 8-month lag and zero-coupon swap
conventions are not shipped (ADR-0014, ADR-0017). `docs/CONVENTIONS.md` lists the conventions,
sources and limits, and `docs/DECISIONS.md` records the decisions.

The package ships definitions only. These are the indices, conventions, instruments, calendars and
sources, except the BTP€i instruments, which `iice fetch mef` writes from the MEF files (ADR-0019).
`iice fetch all` downloads the fixings and golden files from the official sources into a
user data directory. That directory is `IICE_DATA_DIR` if set; otherwise the `data/` of the source
checkout in an editable install; otherwise a per-user directory for the operating system. One
`iice fetch` at a time writes into a data directory: a second one stops with an error until the
first ends. The AFT and DMO golden files are frozen snapshots of 2026-12-01 kept in this repository,
because those sites refuse automated clients.

```
pip install .
iice fetch all                                # download fixings and golden files
iice explain DE0001030559 2026-03-15          # value and audit trace
iice verify-golden                            # replay every golden row
iice status                                   # last published month and next release of each index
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

`docs/GUIDE.md` takes you from install to an audited index ratio, and every example in it runs in the tests, except the three that need the network.

License: Apache-2.0.
