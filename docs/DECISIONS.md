# Decisions (ADRs)

Short records of non-obvious choices. Status: Proposed → Accepted / Rejected / Superseded.

## ADR-0001 — C++20 core, Python as the main API
Status: Accepted (project brief).
The core is pure C++20 with no network code; ingestion and the user-facing API live in Python
(pybind11 + scikit-build-core). A C ABI is planned but not built in v1.

## ADR-0002 — Exact decimal arithmetic, no binary floating point
Status: Accepted (2026-11-30).
Context: matching official publications "to the last published decimal" fails with `double`
at rounding ties (e.g. 0.000005 boundaries) and makes results platform-dependent.
Decision: index values are fixed-point decimals (`int64` mantissa + scale) parsed from the
published strings; interpolation and ratios are exact rationals with checked int64 arithmetic;
the only precision loss is an explicit `RoundingRule` from the convention. Python receives
`decimal.Decimal`.
Consequences: no `__int128` (unavailable on MSVC), so overflow checks use compiler builtins with a
portable fallback. Magnitudes (index ~10^2–10^3, ≤ 6 decimals) leave a wide margin in int64.

## ADR-0003 — Errors as values (`Expected<T, Error>`) in the C++ API
Status: Accepted (2026-11-30).
Context: v1 targets C++20 (no `std::expected`), and a C ABI must not let exceptions cross it.
Decision: a small in-house `Expected` type; typed error codes with structured payloads; Python
bindings translate them into an exception hierarchy rooted at `iice.Error`.

## ADR-0004 — Data formats: TOML for definitions, CSV for series
Status: Accepted (2026-11-30).
Decision: indices, conventions, instruments and the source bibliography are TOML (readable,
commentable, one field = one source key); fixings, calendars and golden rows are CSV (diffable
in PRs, values kept as published strings). The core parses them with toml++ (header-only, MIT)
and a minimal CSV reader. Parquet only in the Python layer, optional.

## ADR-0005 — Unverified conventions refuse to compute by default
Status: Accepted (2026-11-30).
Decision: every convention field carries `source` and `status`. Computing with any `UNVERIFIED`
field raises `UnverifiedConvention` unless `allow_unverified=True`, in which case the trace
records it. This enforces "when in doubt, stop" in code, not only in docs.

## ADR-0006 — Fixings stored as published, in their original base
Status: Accepted (2026-11-30).
Decision: fixings keep the published string, base and vintage; rebasing is applied at query time
by the instrument's cited `rebasing_rule`, never by rewriting history. Revised values never
replace a first publication; they are new rows with `revision + 1`.

## ADR-0007 — Issuer substitutes are data; fallback formulas never run automatically
Status: Accepted (2026-11-30).
Context: issuers define a substitute when an index is not published (Treasury announced 325.604
for the missing October 2025 CPI-U; Spain and Germany define 12-month-trend formulas). The
announced value is what is contractually paid, and different instruments may use different
substitutes for the same month.
Decision: announced substitutes are stored as fixings with `vintage = substitute` and a
`publisher`; a convention lists the publishers it accepts. Issuer formulas, where implemented,
live behind an explicit call (`estimate_substitute(...)`) that returns a value tagged
`estimated`, which `reference_index` never uses unless that tagged value is passed in. A missing
fixing with no accepted substitute is always an error.

## ADR-0008 — Two US calendars, chosen per convention
Status: Accepted (2026-11-30).
Context: Fedwire (Fed K.8 holidays) and the bond market (SIFMA recommendations) differ, e.g. on
Good Friday, and SIFMA is an industry association rather than an official issuer.
Decision: ship `US_FED` and `US_SIFMA` as separate data files; each convention references one
with a source, or is `UNVERIFIED`. No implicit "US" calendar.

## ADR-0009 — Vertical slice on DBR€i instead of OAT€i
Status: Accepted (2026-11-30).
Context: aft.gouv.fr blocks automated downloads and the OAT€i formula is an image in the JO, so
the (nj − 1) numerator is unconfirmed for France. The DBR€i conventions are fully verified and
the Finanzagentur golden files are downloadable.
Decision: build the end-to-end slice (HICPxT + DBR€i/OBL€i + golden tests) first; OAT€i follows
on the same code path once the AFT files are retrieved.
