# SPEC: inflation-index-conventions-engine (v1)

Status: **validated 2026-11-30**, with the answers in §13. The scope of v0.1.0 was narrowed on
2026-12-03 by ADR-0017. §15 lists what v0.1.0 leaves out and why. Namespace and package name: `iice`.
It is the C++ namespace `iice` and the Python package `iice`, and the name was free on PyPI as of
2026-11-30.

## 1. Goal and non-goals

Given monthly CPI fixings and an instrument definition, return the **exact** reference CPI and
index ratio, matching official publications to the last published decimal, with an audit
trace of every fixing, weight and rounding step that was applied.

In scope for v0.1.0: index registry, fixing store with vintages, data-driven conventions engine
for inflation-linked bonds, business and publication calendars as data, trace mode, Python
bindings, a command line that downloads the data from official sources, golden tests against
official publications, and index levels projected from a zero-coupon swap curve that the user supplies
(§5.5, ADR-0023).

Out of scope for v0.1.0, by design: pricing, yields, cash-flow PV, building a curve, shipping market
quotes, network code in the core, proprietary or employer data of any kind, zero-coupon swap
conventions (ADR-0014), and the C ABI. The design keeps the C ABI possible (§9). iice reads the user's
swap curve, ships none, and prices nothing with it.

## 2. Principles

1. **Pure core.** The C++ core is deterministic. The same inputs give the same bytes out. It does
   no I/O except parsing data the caller hands it, as a stream or as a path to a normalized file.
   It has no clock. "Today" is always an argument.
2. **Exact arithmetic.** No binary floating point is used anywhere in the computation path. Index
   values are fixed-point decimals carried at their published precision. Interpolation is computed
   as an exact rational. The only loss of precision is an explicit rounding step taken from the
   convention (§5.3). ADR-0002. A projected level is the one exception: it is rounded to 6 decimals
   before it enters the core, and the result is marked (§5.5).
3. **Data, not code.** Indices, conventions, instruments, calendars and fixings are data files
   with a schema. Adding a bond means adding a row, not writing C++.
4. **Every convention is sourced.** Each convention field has a source reference: document,
   section/page, URL, retrieval date. If no official source has been found, the field is
   `UNVERIFIED`. By default the engine **refuses** to compute with an unverified convention
   unless the caller passes `allow_unverified=True`. The trace then records that it did.
5. **No silent fallback.** A missing fixing, a missing vintage, a date outside calendar coverage,
   a date outside the instrument life, or an ambiguous rebasing each raises a typed error that names exactly what is missing.
   A projected level is read only by an engine that was given a swap curve.
6. **Auditability.** Every public computation can return a trace (§7).

## 3. Repository layout

```
CMakeLists.txt                  top-level, C++20, options IICE_BUILD_TESTS / IICE_BUILD_PYTHON
pyproject.toml                  scikit-build-core, builds the pybind11 extension
cpp/
  include/iice/
    core/        checked.hpp  dates.hpp  decimal.hpp  error.hpp  expected.hpp  rational.hpp  rounding.hpp  units.hpp
    index/       index_definition.hpp
    fixings/     fixing_store.hpp
    conventions/ convention.hpp
    instruments/ instrument.hpp
    calendars/   business_calendar.hpp  publication_calendar.hpp
    trace/       trace.hpp
    io/          csv.hpp  toml_loaders.hpp  data_dir.hpp
    engine.hpp   single entry point that ties registries together
  src/           implementations, one .cpp per header where needed
  tests/         GoogleTest: unit/, conventions/, golden/, edge_cases/, loader/, calendars/, fixtures/
python/
  src/iice/
    __init__.py         re-exports Engine, Result, Fixing, Trace and the errors; values are decimal.Decimal
    _core.pyi           type stubs for the extension
    ingest/             eurostat.py  insee.py  bls.py  ons.py  statjp.py  common.py  validate.py
    golden/             issuer loaders: aft.py  aft_oati.py  dmo.py  treasury.py  mef.py  finanzagentur.py  tesoro.py  mof.py
    calendars/          generators that build holiday/publication CSVs from official sources
    swap_curve.py       reads a user's swap curve and projects index levels from it (§5.5)
    cli.py              `iice explain`, `iice verify-golden`, `iice fetch`, `iice status`
  tests/                pytest; ingestion tested against stored sample responses, no network
bindings/
  module.cpp            pybind11 module `iice._core`
data/
  indices/*.toml        index registry (one file per index)
  conventions/*.toml    bond-family conventions, each field with a source key
  instruments/*.toml    individual bonds (ISIN, family, base index value, dates)
  sources.toml          bibliography: every source key -> document, URL, section, retrieved_on
  sources/<family>.toml per-family bibliography files (keys unique across all files)
  fixings/<INDEX>.csv   normalized monthly fixings with vintages
  calendars/business/<CAL>.csv
  calendars/publication/<INDEX>.csv
  golden/<issuer>/*.csv normalized golden rows + manifest of the raw official files
examples/
  desk_curve.csv        a swap curve with invented figures, read by the README and the tests
docs/
  CONVENTIONS.md        convention table with sources
  DECISIONS.md          short ADRs
  DATA_LICENCES.md      reuse terms of each publisher whose data is in data/
.github/workflows/      ci.yml (Linux/macOS/Windows), release.yml (wheels), freshness.yml (scheduled, network)
```

`CONVENTIONS.md`, `DECISIONS.md` and `DATA_LICENCES.md` sit in `docs/`. `CONVENTIONS.md` is written
by hand from `data/conventions/*.toml`. No test compares the two yet (§15).

## 4. Data model

### 4.1 Core value types (strong types, `std::chrono` based)

| Type | Representation | Notes |
|---|---|---|
| `Date` | wraps `std::chrono::year_month_day` | always `.ok()`-checked at construction |
| `Month` | wraps `std::chrono::year_month` | reference month of a fixing |
| `MonthLag` | `int` months, strong type | `Month - MonthLag -> Month` |
| `Decimal` | `int64_t mantissa`, `int8_t scale` | exact; constructed from strings, never from `double` |
| `IndexValue` | `Decimal` + `IndexId` + `BaseId` | an index level in a given base, at its published precision |
| `IndexRatio` | `Decimal` | dimensionless, carries its rounding provenance in the trace |
| `Rational` | `int64_t num, den` with checked ops | interpolation weights and unrounded intermediate results |
| `RoundingRule` | `{decimals, mode}` | mode ∈ `HalfUp`, `HalfEven`, `Truncate`, `Up`, `Down`; conventions use a chain `[RoundingRule]` (§5.3) |
| `IndexId`, `ConventionId`, `InstrumentId`, `CalendarId`, `SourceKey` | strong string ids | no implicit conversion between them |

All `Rational`/`Decimal` operations are checked for overflow, with `__builtin_*_overflow` on
GCC/Clang and a portable fallback on MSVC, since `__int128` is not available there. An overflow
raises an error. It never wraps. Index levels are about 10^2–10^3 with 2–6 decimals, so int64 leaves wide margin.
A MEF substitute is the exception: it may carry up to 15 decimals, and the validator caps its mantissa at
`2**63 // 31`, so that the mantissa times 31 days fits in int64. Bringing two levels to a common denominator can
still overflow, which raises the error above.

### 4.2 Index registry (`data/indices/*.toml`)

```toml
id = "HICPXT_EA"
name = "HICP all-items excluding tobacco, euro area (changing composition)"
publisher = "EUROSTAT"
series = { dataset = "prc_hicp_minr", key = "M.I25.TOT_X_TBC.EA" }   # SDMX 2.1, ECOICOP ver. 2
published_decimals = 2
current_base = "2025=100"
in_flash = true             # the calendar dates the euro-area flash release, which has no HICPxT figure (ADR-0020)
[[bases]]
id = "2015=100"; series_key = "M.I15.TOT_X_TBC.EA"   # still fed in prc_hicp_minr
[[bases]]
id = "2025=100"; valid_from_ref_month = "2026-01"
[[rebasings]]
from_base = "2015=100"; to_base = "2025=100"
link_month = "2025-12"; old_value = "128.89"; new_value = "100.61"
source = "isda-rebase-2026"
```

How each instrument reacts to a rebasing is part of its convention, not of the index (§4.4).

v1 indices: `HICPXT_EA`, `FRCPI_XT` (INSEE, ex tobacco), `USCPI_U_NSA`, `UKRPI`, `UKCPIH`,
`JPCPI_XFF` (ex fresh food).

**Rebasing, generically.** Fixings are stored in the base they were published in. An
instrument's convention says how it reacts to a rebasing (`rebasing_rule`): for example
"rescale the base reference index by the ratio of the two series at the link month, rounded to
N decimals", or "keep using the old-base series as long as it is published". The engine
applies only the rule the convention names. If a needed rebasing has no rule, it raises
`RebasingRuleMissing`. Chaining rules are data, cited like any convention.

### 4.3 Fixing store and vintages (`data/fixings/<INDEX>.csv`)

```
index_id,ref_month,base,value,vintage,revision,publisher,published_on,source_key,retrieved_on
HICPXT_EA,2026-01,2025=100,"101.23",final,0,EUROSTAT,2026-02-25,eurostat-hicp-api,2026-11-30
```

- `value` is the published string, stored as-is with no reformatting. Its precision is the
  published precision.
- `vintage` ∈ `flash`, `provisional`, `final`, `revised`, `substitute`. `revision` counts revisions to the
  same month, where 0 is the first publication of that vintage.
- Query API: `store.get(index, month, base, policy)` where `policy` ∈
  - `FirstPublication`: the first non-flash value ever published. It is the contractual default
    for most linkers, to verify per convention. A revised row cannot supply the original.
    Only revision 0 qualifies, including for accepted substitutes. A final numbered 1
    also qualifies when the same publisher supplied flash 0. A revision proves publication,
    so a missing original raises `MissingFixing` even with an accepted substitute or a curve.
  - `Final`: the first value tagged final, or an error if it is not yet final.
  - `LatestIncludingFlash`: the latest value, flash values included.
- Flash values are never returned unless the policy names them explicitly.
- The store holds published values only. A level projected from a swap curve never enters it (§5.5).
- **Issuer substitutes are data, never computed silently.** When an index is not published,
  issuers announce a contractual substitute. For example, US CPI-U was not published for October
  2025, and TreasuryDirect published 325.604, final, not replaced later. It is stored as a row with
  `vintage = substitute` and a `publisher` column (`US_TREASURY`, `ISDA`, `UK_DMO`, …), because
  different instruments use different substitutes for the same month. A convention names which
  publisher's substitutes it accepts (`accepts_substitutes = ["US_TREASURY"]`). Fallback formulas never run
  automatically (ADR-0007).
- If nothing matches, the error is `MissingFixing{index, base, month, policy}`.
- The store has no cut by publication date. `published_on` is kept as data only (§15). It is a date
  or a UTC instant `YYYY-MM-DDTHH:MM:SSZ`. The core keeps the date in `Fixing.published_on`
  and the full instant, when supplied, in `Fixing.published_at` (ADR-0026).

### 4.4 Conventions (`data/conventions/*.toml`)

A convention is a set of fields, and **each field carries its own source key and status**:

```toml
id = "OAT_EI"
kind = "bond"
index = { value = "HICPXT_EA", source = "aft-oatei-terms", status = "UNVERIFIED" }
lag_months = { value = 3, source = "...", status = "UNVERIFIED" }
interpolation = { value = "daily_linear", source = "...", status = "UNVERIFIED" }   # daily_linear | flat_monthly
anchor_day = { value = 1, source = "...", status = "UNVERIFIED" }                    # 1st of month, 10th for JGBi
interpolation_daycount = { value = "actual_days_between_anchors", source = "...", status = "UNVERIFIED" }
ref_index_rounding = { value = [{ decimals = 5, mode = "HalfUp" }], source = "...", status = "UNVERIFIED" }   # chain
index_ratio_rounding = { value = [{ decimals = 5, mode = "HalfUp" }], source = "...", status = "UNVERIFIED" }
ratio_inputs = { value = "rounded_ref", source = "...", status = "UNVERIFIED" }   # rounded_ref | raw_ref
deflation_floor = { value = "principal_at_maturity", source = "...", status = "UNVERIFIED" }  # none | principal_at_maturity
coupon_floor = { value = "none", source = "...", status = "UNVERIFIED" }          # optional; none | coupon_floor
fixing_policy = { value = "FirstPublication", source = "...", status = "UNVERIFIED" }  # FirstPublication | Final
rebasing_rule = { value = "published_base_index", source = "...", status = "UNVERIFIED" }  # none | published_base_index | rescale_by_link_month
missing_fixing = { value = "error", source = "project-policy", status = "VERIFIED" }
accepts_substitutes = { value = ["US_TREASURY"], source = "...", status = "UNVERIFIED" }  # optional
```

The values above are **placeholders showing the schema**, not claims. The real values are in
`data/conventions/*.toml`, and `docs/CONVENTIONS.md` lists them with their sources (§8). A field
may also carry `extract`, a verbatim quote from its source, and `note`. Both go into the trace.

### 4.5 Instruments (`data/instruments/*.toml`)

```toml
id = "DE0001030559"                 # ISIN; JGBi use JGBI-<MoF issue number> (ADR-0016)
family = "DBR_EI"                   # convention id
dated_date = "2014-04-10"
maturity_date = "2030-04-15"
coupon_percent = "0.50"             # optional, like name, issue_date, first_coupon_date and source
source = "finanzagentur-archiv-bj2015"

[[base_reference_index]]            # one entry per index base the issuer published
base = "2015=100"
value = "99.15592"
source = "finanzagentur-archiv-bj2015"
```

The base reference index is stored **as published by the issuer**, which is the contractual
value. When an issuer publishes none in a later base, the convention's rebasing rule computes it
(ADR-0013, ADR-0015). A test checks that base references published in two bases agree with the
index rebasing key. The golden tests check every ratio that divides by a base reference. No test
recomputes the base references from the fixings (§15).

### 4.6 Official data sources (ingestion layer)

All endpoints were opened on 2026-11-30. "Key needed" means an API key, not a paid licence.

| Index | Publisher | Series | Endpoint | Decimals | Notes |
|---|---|---|---|---|---|
| `HICPXT_EA` | Eurostat | `prc_hicp_minr` / `M.I25.TOT_X_TBC.EA` (and `I15`) | SDMX 2.1 REST, no key | 2 | base 2025=100 since Jan 2026 data; old `prc_hicp_midx` archived at 2025-12, 0 differences with `I15` over 2000-12..2025-12 |
| `FRCPI_XT` | INSEE | idbank `011814056` (France, base 2025); `001763852` (base 2015, discontinued, Dec 2025 = 119.76) | BDM SDMX, no key | 2 | provisional "should not be used for contractual revaluations"; final around the 13th; the metropolitan series `011814062` is not the one OATi use (ADR-0011) |
| `USCPI_U_NSA` | BLS | `CUUR0000SA0` | API v2, works without key | 3 | Oct 2025 = "-" (lapse in appropriations); bls.gov pages return 403 to automated clients |
| `UKRPI` | ONS | `CHAW` / `MM23` | CSV/JSON generator, no key | 1 | Jan 1987=100; never revised |
| `UKCPIH` | ONS | `L522` / `MM23` | CSV/JSON generator, no key | 1 | 2015=100 |
| `JPCPI_XFF` | Statistics Bureau | all items less fresh food, national | free CSV `zmi2025aa.csv`, with `zmi2020aa.csv` and `zmi2015aa.csv` for the older bases | **1 official**, 3 "reference values" | base 2025 since Aug 2026, 2020-base published in parallel until Dec 2026 |

`iice fetch <source>` runs one ingester, and `iice fetch all` runs every automatic source (§4.8).

**Vintage history is a real limit (ADR-0010).** These APIs serve current values only. For HICPxT,
51 of 132 months checked differ from the first publication the linkers use. For example, December
2025 in base 2015=100 was first published as 128.89 and is 128.91 now. The ingester therefore:

1. derives first publications from issuer archives, checked for exactness and written as revision 0
   with the archive as source. The reference index for the 1st of a month is the fixing for m − lag.
2. records differing current values as `revised` rows.
3. snapshots on every run. A changed value becomes a new row, never an overwrite.

`FRCPI_XT` has no archive that downloads automatically. INSEE BDM alone feeds it (ADR-0017).

### 4.7 Calendars

- `data/calendars/business/<CAL>.csv`: `date,name,source_key`, one row per holiday, plus a
  header comment line `# coverage: YYYY-MM-DD..YYYY-MM-DD`. Weekends are a calendar attribute.
  A query outside coverage raises `CalendarCoverageError`. Shipped in v1, with coverage as
  published by each source: `TARGET2` (ECB T2 closing days, 2023–2040 from the published rules), `US_FED`
  (Fed K.8, 2026–2030), `US_SIFMA` (ADR-0008, 2026 and 1 January 2027) and `UK_EW` (gov.uk bank holidays,
  England and Wales, 2021–2029). No convention references a calendar yet.
  A rebuild keeps earlier holidays and rejects gaps or a shorter coverage end. Removing a known
  holiday within the new window requires one explicit confirmation per calendar and date
  (ADR-0025). The weekly fetch never confirms removals, so they trigger a fetch failure (§10).
- `data/calendars/publication/<INDEX>.csv`: `index_id,ref_month,release,release_date,release_time,tz,status,source_key,source_url`
  with `release` ∈ `flash|provisional|final` and `status` ∈ `scheduled|published`. `source_url` is the
  page that attests the row, empty when `source_key` alone does. A rebuild keeps the rows its sources no
  longer serve. Shipped: `HICPXT_EA` (flash and final from 2016-01, times in UTC, ADR-0020, ADR-0022: Eurostat
  release pages before 2024-12, the Eurostat release calendar after), `FRCPI_XT` (two reference months only, because the full INSEE agenda is served through
  an internal API), `UKRPI` and `UKCPIH` (ONS iCal, scheduled releases), `JPCPI_XFF` (Statistics
  Bureau). There is none for `USCPI_U_NSA`, because bls.gov refuses automated clients. A `flash` row is refused for an index
  whose `in_flash` is not true.
- Files are generated by Python scripts from the official sources (`python -m iice.calendars`),
  then reviewed and committed.
  The core only reads them.

### 4.8 Data distribution

The wheel ships definitions only. These are `indices/`, `conventions/`, `instruments/`,
`calendars/` and `sources/`. It ships no fixings and no golden files (ADR-0017), and no BTP€i
instruments: `iice fetch mef` writes them from the MEF files, whose reuse is UNVERIFIED (ADR-0019). `iice fetch all`
downloads the fixings of the six indices and the golden files of the Finanzagentur, MEF, Tesoro,
MoF and Fiscal Data into a user data directory. That directory is `IICE_DATA_DIR` if set, the checkout's `data/` for an editable
install, and a directory per operating system otherwise. A source that fails does not stop the others, and the
exit code reports it. `Engine.from_data_dir()` with no path reads that directory.

The AFT and DMO golden files stay in the repository as frozen snapshots of 2026-12-01, because
those sites refuse automated clients. They are never refreshed and never shipped in the wheel.

## 5. Computation rules

### 5.1 Reference index for a settlement date (daily-linear family)

One formula covers every daily-interpolated family found so far, through an **anchor day** `a`.
The anchor day is 1 for TIPS and new-style gilts and 10 for JGBi. It is set per convention, with a
source. The formula is:

```
anchor(m)     = date (year(m), month(m), a)
Ref@anchor(m) = fixing(m - L)                           # value at the anchor date of month m
For a date D, find consecutive anchors A_k <= D < A_{k+1}:
  w      = Rational(days(A_k, D), days(A_k, A_{k+1}))   # actual calendar days
  RefRaw = Ref@A_k + w * (Ref@A_{k+1} - Ref@A_k)        # exact Rational
  Ref    = apply(RefRaw, convention.ref_index_rounding) # rounding chain, §5.3
```

With `a = 1` this reduces to `(t-1)/D`, where `D` is the number of days in the month (31 CFR 356
App. B; DMO formulae, Annex B). With `a = 10` it reproduces the MoF JGBi rules, including the `n < 10` case
that interpolates from the 10th of the previous month. The reconstructed formulas match the
issuers' worked examples, TIPS 154.63333 and DMO 173.77419, which become unit tests.

`flat_monthly` computes `Ref = apply(fixing(month(D) - L), rule)`, one value per month. No
shipped convention uses it in v0.1.0. A test covers it on synthetic data.

### 5.2 Index ratio

```
RatioRaw = Ref(settlement) / BaseRef               # exact Rational
Ratio    = round(RatioRaw, convention.index_ratio_rounding)
```

Some issuers round `Ref` before dividing, and others divide unrounded values. The convention says
which, in the sourced field `ratio_inputs = rounded_ref | raw_ref`.

### 5.3 Rounding

A convention's rounding is a **chain** of steps, not a single rule. TIPS truncate to 6 decimals
and then round to 5, for both Ref CPI and index ratio (31 CFR 356 App. B). Gilts round half-up to 5
directly. JGBi round the Ref Index to 3 and the coefficient to 5. `apply(Rational, [RoundingRule])
-> Decimal` is the only function that loses precision. Each step writes a trace entry
`{quantity, input, rule, result}`. "Nearest" is defined per source, and the DMO defines it as
half-up. The mode names in the data are explicit (`HalfUp`, `HalfEven`, `Truncate`, …), never
"nearest".

### 5.4 Deflation floor

`redemption_ratio(instrument) = max(Ratio(maturity), 1)` if `deflation_floor =
principal_at_maturity`. Otherwise it is the plain ratio. Coupon floors, where an issuer has them, are a
separate convention value.

### 5.5 Index levels projected from a user's swap curve

A user who has zero-coupon inflation swap quotes may give them as one CSV file (ADR-0023). The file has two
columns, separated by `,` or `;`:

```
index_id,HICPXT_EA
curve_date,20261201
base_month,202609
maturity_years,zc_rate_percent
1,1.00
2,1.50
```

- `base_month` is the reference month of the index at the start of the swaps. The user declares it, because
  iice states no swap convention (ADR-0014). `I(base_month)` is the first publication of that month in the
  current base of the index. Without one, the file is refused.
- `maturity_years` is a whole number of years, from 1 to 100, once per file. `zc_rate_percent` is a percent
  rate between -100 and 100, with a decimal point or a decimal comma. Dates and months are written with or
  without dashes. Empty lines and lines that start with `#` are skipped.
- `I(base_month + 12n) = I(base_month) x (1 + rate_n)^n`. The projected months start after the last month
  with a non-flash row. The last available first publication anchors the curve. From that value
  to the first later point, and between points, the index is log-linear in the number of months.
  Levels are computed in `Decimal` and rounded to 6 decimals, half-even. They are in the current base of the index. A level under 10^-6 or
  above 10^9 is refused.
- There is no seasonality and no extrapolation. A month after the last maturity raises `MissingFixing`.
- The engine reads a projected level only after the last non-flash month in the requested
  index and base, including substitutes from publishers the bond rejects. When that month keeps the
  curve from filling a missing month, the error names it. A lone revision
  raises `MissingFixing` even with a curve. If the bond's latest eligible fixing is a substitute,
  projected levels raise `MissingFixing` until a regular fixing can anchor the curve again.
  For a projected month the trace says « no published fixing in the data directory », even
  if the fixing is already out but missing from the directory.
- `Result.projected` carries the mark. `str(result)` and `result.value` are the number alone.
- Swaps that start from an index interpolated between two months are not covered. A full date in
  `base_month` and a `USCPI_U_NSA` curve are refused.
- A file that breaks a rule raises `DataFormat` with `file`, `line` and `column`. The message never repeats
  the content of a cell. iice only reads the file: it writes, logs and sends nothing from it.

## 6. Public API

### 6.1 C++

```cpp
namespace iice {

struct QueryOptions {
    bool allow_unverified = false;
    bool with_trace = false;
    std::optional<BaseId> base;         // forces the index base, to reproduce a publication made in it
};

template <class T> struct Computed { T value; std::optional<Trace> trace; bool projected; };

struct Projection { IndexId index; BaseId base; Month first_month; std::vector<Decimal> levels; std::string source; };  // §5.5

class Engine {
public:
    static Expected<Engine> from_data_dir(const std::filesystem::path&);
    Engine(IndexRegistry, FixingStore, ConventionRegistry, InstrumentRegistry, CalendarSet = {}, PublicationSet = {});
    Engine with_projection(Projection) const;

    Expected<Computed<IndexValue>> reference_index(const InstrumentId&, const Date&, const QueryOptions& = {}) const;
    Expected<Computed<IndexRatio>> index_ratio(const InstrumentId&, const Date& settlement, const QueryOptions& = {}) const;
    Expected<Computed<IndexRatio>> redemption_ratio(const InstrumentId&, const QueryOptions& = {}) const;
    Expected<Computed<IndexValue>> reference_index_for_convention(const ConventionId&, const Date&, const QueryOptions& = {}) const;

    const FixingStore& fixings() const;
    Expected<const BusinessCalendar*> calendar(const CalendarId&) const;
    Expected<const PublicationCalendar*> publications(const IndexId&) const;
};

}  // namespace iice
```

Errors are values, not exceptions. The value type is `Expected<T, Error>`, a small in-house type
until C++23 `std::expected`. This maps one-to-one onto C error codes later. `Error` has a `code` enum
(`MissingFixing`, `UnverifiedConvention`, `RebasingRuleMissing`, `CalendarCoverageError`,
`UnknownInstrument`, `OutsideInstrumentLife`, `Overflow`, `DataFormat`, …) and a structured payload. The full list is
`iice::ErrorCode` in `core/error.hpp`. ADR-0003.

### 6.2 Python (main user-facing API)

```python
import datetime as dt
import iice

eng = iice.Engine.from_data_dir()                 # user data directory (§4.8), or a path
r = eng.reference_index("FR00XXXXXXXX", dt.date(2026, 3, 15), trace=True)
r.value            # decimal.Decimal("…") — never a float
print(r.explain()) # human-readable trace
r.trace.to_dict()  # machine-readable trace (JSON-serializable)

eng.index_ratio("FR00XXXXXXXX", dt.date(2026, 3, 17))
eng.redemption_ratio("FR00XXXXXXXX")
eng.fixings.get("HICPXT_EA", "2026-01", policy="first_publication")

eng = iice.Engine.from_data_dir(swap_curve="my_curve.csv")   # the user's own curve (§5.5)
eng.index_ratio("FR00XXXXXXXX", dt.date(2029, 3, 15)).projected   # True when a projected level was read

# ingestion (network lives here only)
iice.ingest.eurostat.update_fixings("data/fixings")   # writes normalized CSV, never overwrites a published vintage
```

C++ errors become Python exceptions with the same names (`iice.MissingFixing`, …), subclasses of
`iice.Error`, carrying the structured payload as attributes.

CLI:

- `iice explain FR00XXXXXXXX 2026-03-15` prints a value and its trace. `--curve my_curve.csv` reads the user's
  swap curve (§5.5), and the first line then ends with `(projected)` when a projected level was read.
- `iice verify-golden finanzagentur` replays the golden rows of one issuer, or of all of them.
- `iice fetch eurostat` updates one source, and `iice fetch all` updates every automatic source (§4.8).
- `iice status` prints, for each index, the last published month, the next publication expected
  from its publication calendar and a state, `ok`, `late` or `no_calendar`. It exits with 1 when an
  index is late.

## 7. Trace mode

A `Trace` is an ordered list of steps. Each step has a kind and data:

| Step | Content |
|---|---|
| `convention` | convention id, each field used with its value, source key and status |
| `fixing` | index, ref month, base, value, vintage, revision, published_on, source key. For a projected level (§5.5): index, ref month, base, value, vintage `projected`, and a source that names the curve date, the base month and the absence of seasonality |
| `weight` | numerator/denominator and the day count that produced them |
| `interpolate` | raw rational result |
| `round` | quantity, raw value, rule, result |
| `rebase` | from/to base, rule, coefficient |
| `base` | index base used and why |
| `base_index` | base reference index of the instrument, with its source |
| `base_index_rescaled` | one rebasing step of a computed base reference (ADR-0015) |
| `ratio` | numerator, denominator and raw ratio |
| `floor` | value before/after |
| `unverified` | `UNVERIFIED` fields read under `allow_unverified` |

`explain()` renders it as text, for example:

```
reference_index(FR00XXXXXXXX, 2026-03-15)  convention OAT_EI
  fixing  HICPXT_EA 2025-12 = 100.12 (final, published 2026-01-xx)   [eurostat-hicp-api]
  fixing  HICPXT_EA 2026-01 = 99.87  (final, published 2026-02-xx)
  weight  14/31  (day_minus_one / actual_days_in_month)              [aft-…, p.x]
  raw     100.12 + 14/31 × (99.87 − 100.12) = …
  round   5 dp HalfUp -> …                                           [aft-…, p.x]
```

The numbers above are illustrative, not data.

## 8. Conventions table (skeleton)

The full table is in `docs/CONVENTIONS.md`, filled from the source research. It has these columns:
`Family | Field | Value | Source (doc, section/page, URL) | Verbatim extract | Status`.
The families are OATi, OAT€i, BTP€i, DBR€i/OBL€i, SPGB€i, US TIPS, UK IL gilts (3m lag) and JGBi.
UK IL gilts with an 8-month lag are deferred (ADR-0017). Swap conventions (EUR HICPxT, FRCPI, US
CPI, UK RPI) are dropped from v1 (ADR-0014).
Fields per family are those in §4.4.

## 9. Keeping a C ABI possible (not built in v1)

- Public value types are trivially copyable: `Decimal` is `{int64, int8}`, `Date` maps to
  `{int32 y, uint8 m, uint8 d}`, ids are interned to integer handles at the boundary.
- No exceptions cross the API, because errors are values (§6.1).
- `Engine` is the only stateful object, so it becomes an opaque handle (`iice_engine*`).
- Traces have a stable JSON serialization. The C ABI can return a JSON string rather than a struct tree.

## 10. Test plan

**Layers**

1. *Unit (GoogleTest)*: `Decimal` parsing/formatting round-trip; each rounding mode on positive and
   negative ties; `Rational` overflow detection; `Month` arithmetic across year ends; days in month
   including leap Februaries (2024, 2100 non-leap, 2000 leap).
2. *Convention tests*: one per family, built from worked examples in the official documents
   (prospectus or issuer formula sheets) where they exist.
3. *Golden tests*: for each issuer, every row in `data/golden/<issuer>/*.csv` must match exactly,
   as strings, at the published precision. A failing row reports instrument, date, expected,
   got, and the trace. The target is 100 % of the rows stored. Rows an issuer published but the
   golden files leave out are counted, with the reason, in the "Golden coverage" row of each
   family in `docs/CONVENTIONS.md`.
4. *Python (pytest)*: binding parity with C++ on the same cases, `Decimal` types, exception
   mapping, ingestion parsers tested against stored sample responses, with no network in CI.
5. *Data integrity*: schema checks for every data file; every `source` key exists in
   `sources.toml`; no fixing value reformatted; no instrument references an unknown convention.
   `python -m iice.ingest.validate data` runs the schema checks.

**Explicit edge cases.** Each one is a named test.

- settlement on the 1st of a month (weight 0: `Ref = I0` exactly);
- last day of 28/29/30/31-day months; 31st when the next month has 30 days;
- 29 February of a leap year, and 28 February in a leap and a non-leap year;
- month boundary across a year end (December to January fixings);
- revised fixing: an instrument with `FirstPublication` keeps the first value while the store holds a revision;
- flash value present and final absent: error unless the policy names flash;
- index rebasing between base date and settlement date;
- deflation floor active (ratio < 1 at maturity) and inactive;
- `flat_monthly` interpolation: one value for every day of a month, a jump on the 1st;
- missing fixing: typed error with the exact month;
- calendar query outside coverage;
- date before the dated date or after the maturity date: `OutsideInstrumentLife`;
- unverified convention without `allow_unverified`: error;
- projected levels (§5.5): one published and one projected fixing, a published fixing that the curve also
  covers, a month after the last maturity, a curve in another base.

**Golden sources.** Automated downloads were tested on 2026-11-30 and again on 2026-12-03. The
blocked sites are listed in §14.

| Issuer | File | Auto download | Content |
|---|---|---|---|
| Finanzagentur | `archiv_referenzindex_bj2015_dt.xlsx`, `archiv_referenzindex_bj2025_dt.xlsx` | yes | daily ref index + index ratio, all ILB since 2006; rebased Basisindex |
| MEF | monthly CSV per BTP€i (`Coefficienti-di-indicizzazione-…csv`) + archive | yes | daily coefficients, rebased base IR |
| US Treasury Fiscal Data | API `tips_cpi_data_detail` / `tips_cpi_data_summary` | yes | `ref_cpi` and `index_ratio` (5 dp) since May 2008 |
| MoF Japan | `Ekeisuu{YYYYMMDD}.xls` (May 2023 onwards) | yes | Ref Index + coefficients (MoF says "for your information only") |
| Tesoro Público | indexed issues page, `emisiones-indexadas` | yes | daily coefficients of the SPGB€i |
| AFT | OAT€i and OATi coefficient files | **no (403)** | daily coefficients; frozen snapshot of 2026-12-01, repository and sdist only |
| UK DMO | D10C (index ratios), D4O (RPI) | **no (anti-bot)** | daily ratios; the DMO says they are "not definitive"; frozen snapshot of 2026-12-01, repository and sdist only |

Worked examples printed in the official texts become unit tests: TIPS 154.63333 and 1.00011
(31 CFR 356), DMO 173.77419, TreasuryDirect CPI-U substitute 325.604, Finanzagentur rebased
Basisindex 77.39993, DMO 0⅛% 2031 prospectus index ratio 1.41153.

Each golden file has a manifest row: `issuer, file, url, retrieved_on, sha256, licence`.

**CI.** A GitHub Actions matrix runs ubuntu-latest / macos-latest / windows-latest with CMake and
GoogleTest, then `pip install .` and pytest on Python 3.11 and 3.15. A separate scheduled workflow,
`freshness.yml`, has network access. It runs `iice fetch all`, the tests and `iice status`. It
opens a pull request when a run only adds new rows or changes calendar files. It opens an issue, and
the run fails, when a source fails, when a value is revised or removed, when a test fails, when an
index is late or when its calendar gives no next release. It never runs on PRs.

## 11. Delivery plan

1. **Vertical slice.** `HICPXT_EA`, DBR€i/OBL€i and golden tests against the Finanzagentur archives,
   end to end: C++ core, data files, pybind11, `pip install .`, pytest, CI on three OSes.
2. Then family by family, each merged only with its golden tests passing, in this order: OAT€i,
   BTP€i, SPGB€i, OATi (FRCPI), TIPS, UK gilts 3m, JGBi. Swap fixing conventions are dropped
   (ADR-0014). UK gilts 8m are deferred (ADR-0017).
3. Commits stay small, and every non-obvious choice gets an ADR in `docs/DECISIONS.md`.

## 12. Dependencies

CMake ≥ 3.24 (FetchContent), GoogleTest, pybind11, scikit-build-core, toml++ (header-only, MIT)
for the data loaders. The core uses no Boost and no Arrow. ADR-0004.

## 13. Review decisions (2026-11-30)

| # | Question | Decision |
|---|---|---|
| Q1 | Name | `iice` |
| Q2 | Vertical slice | **DBR€i/OBL€i** (fully verified, Finanzagentur golden files downloadable); OAT€i follows once the AFT files are retrieved |
| Q3 | ZC swap lag/interpolation (2008 ISDA Definitions paywalled) | deferred, then dropped from v1 on 2026-12-01 (ADR-0014) |
| Q4 | Issuer fallback formulas | ADR-0007: announced substitutes are data; formulas only behind an explicit, separately named call, never automatic |
| Q5 | "Round to nearest" tie mode | half-up: stated by the DMO and the MoF, settled by the golden tests elsewhere (with half-even, 12,396 rows differ) |
| Q6 | Golden data in the repo | normalized rows + manifest (URL, sha256, retrieved_on); no raw files until licences are checked |
| Q7 | US business calendar | ADR-0008: ship both `US_SIFMA` and `US_FED`; each convention names one, with a source |
| Q8 | Python | 3.11–3.15; cibuildwheel wheels from 0.1.0 (`release.yml`) |
| Q9 | Visibility | public from the start |
| Q10 | Blocked downloads | downloaded manually by the maintainer (browser) if they stay blocked. Superseded on 2026-12-03 by ADR-0017, and the release uses automatic sources only |

## 14. Manual downloads needed (sites that block automated clients)

Since ADR-0017, nothing in the wheel or in `iice fetch all` depends on these downloads. The AFT and
DMO files below are kept in the repository as frozen snapshots of 2026-12-01.

1. ~~AFT OAT€i and OATi coefficients~~: done on 2026-12-01 from a regular browser, with the OATi
   rebasing notice of 18 February 2026. The pages showed no challenge. The AFT notice of the 2016
   rebasing, from base 1998 to 2015, is no longer online.
2. ~~Légifrance~~: the OAT€i 2038 and OATi 2039 decrees were read in their authenticated JO PDFs
   (`/download/file/<id>/JOE_TEXTE`).
3. ~~UK DMO D10C and D4O~~: saved by hand on 2026-12-01, with the three DMO PDFs. D10C covers all
   37 three-month-lag gilts since 2005, and D4O covers January 2026 only. No DMO file gives the
   ISINs of the two 8-month-lag gilts (4⅛% IL 2030, 2% IL 2035), which are deferred (ADR-0017).
4. ~~TreasuryDirect index page~~: not needed. The TIPS golden data come from the Fiscal Data API,
   and the monthly PDFs under /instit/annceresult/tipscpi/<YYYY>/ download without a challenge.
5. BLS: https://www.bls.gov/cpi/questions-and-answers.htm (NSA revision policy) and
   https://www.bls.gov/schedule/news_release/cpi.htm (release calendar, needed for the
   `USCPI_U_NSA` publication calendar). The CPI-U base is now sourced from a Treasury auction
   announcement; these pages are still unread.
6. ~~Tesoro Público~~: found on 2026-12-01 at
   https://www.tesoro.es/deuda-publica/valores-del-tesoro/emisiones-indexadas (served to plain clients).
7. INSEE release agenda for the CPI (https://www.insee.fr/fr/information/1405540): the full agenda is
   loaded through an internal API. A saved copy would complete the `FRCPI_XT` publication calendar.
8. JSDA reference statistics (market.jsda.or.jp) answered HTTP 429. JGBi are identified by MoF issue
   number instead (ADR-0016).

## 15. Not in v0.1.0

Each item below was promised by an earlier version of this SPEC. v0.1.0 leaves it out for the
reason given.

| Item | Reason |
|---|---|
| `as_of` queries, the `LatestAsOf` policy and the `FixingNotYetPublished` error | No automatic source gives the date on which a fixing was published. `FirstPublication` stays, attested by the Finanzagentur and Fiscal Data archives (ADR-0017). |
| `fixing_for_swap` and swap conventions | No shipped convention feeds it. Swap lag and interpolation are defined only in the paywalled 2008 ISDA Inflation Derivatives Definitions (ADR-0014, ADR-0017). |
| UK index-linked gilts with an 8-month lag, 4⅛% IL 2030 and 2% IL 2035 | No automatic source gives their ISINs. No golden data covers them. Their index rounding, ratio rounding and floor are `UNVERIFIED` (ADR-0017). |
| A test that `docs/CONVENTIONS.md` matches `data/conventions/*.toml` | Not written. The table is kept by hand. |
| A test that recomputes every `base_reference_index` from the fixings | Not written. Base references are stored as published. The golden tests check every ratio that uses them. |
| The convention fields `rebased_inputs` and `index_reference` | Not in the schema. No shipped convention needs them. The only family with a rebasing clause on unrounded notional figures is GILT_3M, and the RPI has a single base. |
| Refreshed AFT and DMO golden files | Those sites refuse automated clients. Their files are frozen snapshots of 2026-12-01 in the repository and the sdist, and are not shipped in the wheel (ADR-0017). |
| `FRCPI_XT` first publications attested by AFT | INSEE BDM alone feeds `FRCPI_XT`. The 336 rows once taken from an AFT file now carry an INSEE BDM source key, with the same values (ADR-0017). |
