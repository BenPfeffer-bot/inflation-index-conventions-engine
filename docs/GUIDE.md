# Getting started with iice

In this tutorial you install iice, download the official data, and compute the index ratio of a
German inflation-linked Bund. You then read the audit trace line by line, look up the fixings
behind the value, handle the errors that iice raises, and replay the issuers' own published
figures.

The test suite runs the examples in this guide (`python/tests/test_guide.py`) against the
repository data and compares the output shown here, except for those that need the network. Some
values depend on the day you download the data, such as the latest published month. The examples
show `...` in their place. In a new data directory, a fetch can date at most the latest final HICPxT
release, so your trace in section 2 says `published unknown` where the example says
`published 2026-02-25`. The repository data holds the earlier dates.

## 1. Install iice and download the data

iice is not on PyPI yet, so you install it from a checkout. You need Python 3.11 or later, git and a C++20
compiler.

```console network-only
$ git clone https://github.com/BenPfeffer-bot/inflation-index-conventions-engine
$ cd inflation-index-conventions-engine
$ pip install .
```

Check the installed version.

```console
$ iice --version
iice 0.1.0
```

The package contains the definitions only: indices, conventions, instruments, calendars, and
sources. It contains no fixings and no golden files. Download them from the official sources.

```console network-only
$ iice fetch all
```

`iice fetch all` writes to your data directory. It copies the definitions from the package,
downloads the golden files of the Finanzagentur, MEF, Tesoro, MoF, and Fiscal Data, and then
downloads the fixings of the six indices from Eurostat, INSEE, BLS, ONS, and the Statistics
Bureau of Japan. A source that fails does not stop the others. The command then exits with a
non-zero code. Run it again later to retry.

The package does not ship the BTP€i instrument definitions, because they are MEF data whose reuse
is not verified. `iice fetch mef`, which `iice fetch all` runs, writes them from the MEF files.
Until it has run, a BTP€i query fails with `UnknownInstrument`.

The data directory is `IICE_DATA_DIR` if you set it. In an editable install it is the checkout's
`data/`. Otherwise it is a directory per operating system.

| System | Data directory |
|---|---|
| macOS | `~/Library/Application Support/iice` |
| Linux | `$XDG_DATA_HOME/iice`, or `~/.local/share/iice` |
| Windows | `%LOCALAPPDATA%\iice` |

Every command and `iice.Engine.from_data_dir()` read this directory. Section 5 shows how to use
another one.

## 2. Compute your first index ratio

Compute the index ratio of the Bund `DE0001030559` for settlement on 15 March 2026.

```console
$ iice explain DE0001030559 2026-03-15
index_ratio = 1.29637
index_ratio(DE0001030559, 2026-03-15)  convention DBR_EI
  convention  index = HICPXT_EA   [bund-ilb-2015, VERIFIED]
  convention  lag_months = 3   [bund-ilb-2015, VERIFIED]
  convention  interpolation = daily_linear   [bund-ilb-2015, VERIFIED]
  convention  anchor_day = 1   [bund-ilb-2015, VERIFIED]
  convention  interpolation_daycount = actual_days_between_anchors   [bund-ilb-2015, VERIFIED]
  convention  ref_index_rounding = [ { decimals = 6, mode = "Truncate" }, { decimals = 5, mode = "HalfUp" } ]   [bund-ilb-2015, VERIFIED]
  convention  fixing_policy = FirstPublication   [bund-ilb-2015, VERIFIED]
  convention  missing_fixing = error   [project-policy, VERIFIED]
  convention  rebasing_rule = published_base_index   [bund-ilb-page, VERIFIED]
  convention  ratio_inputs = rounded_ref   [bund-ilb-2015, VERIFIED]
  convention  index_ratio_rounding = [ { decimals = 6, mode = "Truncate" }, { decimals = 5, mode = "HalfUp" } ]   [bund-ilb-2015, VERIFIED]
  rebase      2015=100 -> 2025=100  rule published_base_index, effective 2026-03-02   [bund-ilb-page]
  fixing      HICPXT_EA 2025-12 (2025=100) = 100.61  (final rev 0, EUROSTAT, published unknown)   [eurostat-hicp-api]
  weight      14/31  (14 days from 2026-03-01 to 2026-03-15 / 31 days from 2026-03-01 to 2026-04-01)
  fixing      HICPXT_EA 2026-01 (2025=100) = 100.01  (final rev 0, EUROSTAT, published 2026-02-25)   [finanzagentur-archiv-bj2025]
  raw         100.61 + 14/31 x (100.01 - 100.61) = 311051/3100
  round       ref_index  311051/3100  6 dp Truncate -> 100.339032
  round       ref_index  12542379/125000  5 dp HalfUp -> 100.33903
  base index  DE0001030559 (2025=100) = 77.39993   [finanzagentur-archiv-bj2025]
  ratio       100.33903 / 77.39993 = 10033903/7739993
  round       index_ratio  10033903/7739993  6 dp Truncate -> 1.296371
  round       index_ratio  1296371/1000000  5 dp HalfUp -> 1.29637
```

The first line is the value. The trace below it lists every input and every step.

- A `convention` line gives one field of the `DBR_EI` convention, its value, the key of its
  source, and its status. `docs/CONVENTIONS.md` gives the official extracts behind the convention, and
  `data/sources.toml` gives the document behind each source key of this trace. The exception is
  `missing_fixing = error`, marked `project-policy`. It is a rule of this project (ADR-0007), while
  the terms of the bond define a substitute index.
- The `rebase` line says that the index moved from base 2015=100 to base 2025=100 for
  settlements from 2 March 2026. This settlement uses base 2025=100.
- The two `fixing` lines give the index values for December 2025 and January 2026, with their
  vintage, revision, publisher, and source key.
- The `weight` and `raw` lines give the daily interpolation between the two fixings, as an
  exact fraction.
- Each `round` line applies one step of the convention's rounding: truncate to 6 decimals, then
  round half up to 5 decimals.
- The `base index` line gives the reference index of the bond in the same base.
- The `ratio` line divides the reference index by the base index. Two more `round` lines give
  the published value.

iice keeps every intermediate value as an exact fraction. It rounds only where the convention
says so.

Compute the same value in Python. The result is a `decimal.Decimal`, never a `float`.

```pycon
>>> import datetime as dt
>>> import iice
>>> eng = iice.Engine.from_data_dir()
>>> r = eng.index_ratio("DE0001030559", dt.date(2026, 3, 15), trace=True)
>>> r.value
Decimal('1.29637')
>>> print(r.explain().splitlines()[0])
index_ratio(DE0001030559, 2026-03-15)  convention DBR_EI
```

`r.explain()` returns the trace text that `iice explain` prints. `r.trace.to_dict()` returns the
same trace as a dictionary that `json.dumps` accepts.

```pycon
>>> steps = r.trace.to_dict()["steps"]
>>> steps[-1]
{'kind': 'round', 'fields': {'quantity': 'index_ratio', 'input': '1296371/1000000', 'rule': '5 dp HalfUp', 'result': '1.29637'}}
```

A date can also be a string in the form `YYYY-MM-DD`. The next sections use strings.

## 3. Look up the inputs

### Get the reference index

The reference index is the interpolated index value before the division by the base index.

```pycon
>>> eng.reference_index("DE0001030559", "2026-03-15").value
Decimal('100.33903')
```

On the command line, pass `--quantity ref_index`.

```console
$ iice explain DE0001030559 2026-03-15 --quantity ref_index | head -1
ref_index = 100.33903
```

### Get a fixing

Ask the fixing store for the euro area HICP ex tobacco of December 2025. Without `base`, you get
the value in the current base of the index.

```pycon
>>> eng.fixings.get("HICPXT_EA", "2025-12")
<iice.Fixing HICPXT_EA 2025-12 (2025=100) = 100.61 final rev 0>
```

Pass `base` to get the value in an older base.

```pycon
>>> eng.fixings.get("HICPXT_EA", "2025-12", base="2015=100")
<iice.Fixing HICPXT_EA 2025-12 (2015=100) = 128.89 final rev 0>
```

Eurostat later revised this value to 128.91. `rows` lists every published vintage of the month.

```pycon
>>> eng.fixings.rows("HICPXT_EA", "2025-12", base="2015=100")
[<iice.Fixing HICPXT_EA 2025-12 (2015=100) = 128.89 final rev 0>, <iice.Fixing HICPXT_EA 2025-12 (2015=100) = 128.91 revised rev 1>]
```

`get` returns the first publication by default (`policy="first_publication"`). The
`fixing_policy` field of each convention says which vintage its bonds use, and the engine applies
it for you. `docs/DECISIONS.md` (ADR-0010) explains how iice stores vintages.

If only a revision is available, the default policy raises `MissingFixing`. Use
`policy="latest_including_flash"` to inspect the latest value.

A `Fixing` carries its source and publication date (`published_on`). When the source supplies
a UTC instant, `published_at` is a timezone-aware UTC `datetime`. A date alone or an empty
field gives `published_at = None`.

```pycon
>>> f = eng.fixings.get("HICPXT_EA", "2025-12")
>>> f.value, f.publisher, f.source_key
(Decimal('100.61'), 'EUROSTAT', 'eurostat-hicp-api')
```

### Check business days and publication dates

The engine loads business calendars and index publication calendars.

```pycon
>>> eng.calendars
['TARGET2', 'UK_EW', 'US_FED', 'US_SIFMA']
>>> target = eng.calendar("TARGET2")
>>> target.is_business_day(dt.date(2026, 12, 25))
False
>>> target.coverage
(datetime.date(2023, 1, 1), datetime.date(2040, 12, 31))
>>> eng.publications("HICPXT_EA").release("2026-10", "final").release_date
datetime.date(2026, 11, 18)
```

A date outside `coverage` raises `iice.CalendarCoverageError`.

### Review a missing holiday

`iice fetch calendars` and `iice fetch all` keep holidays before the start of each new schedule.
If a known holiday disappears within the schedule, the calendar update stops and lists the
file and dates. The previous calendar CSVs and raw calendar files stay in place.

Check each date against the publisher's notice. A missing date can mean the page layout changed.
If the publisher cancelled or moved a holiday, work on a copy of your data directory, called
`DIR` below.

1. Run `python -m iice.calendars fetch --data DIR` to save the new raw pages in the copy.
2. Run `python -m iice.calendars build --data DIR` and compare the reported dates with the notice.
3. Repeat the build with one `--confirm-removal CALENDAR:YYYY-MM-DD` per missing date.
   Use the CSV stem (for example, `UK_EW`) and the **old** date for a move.
4. Run `python -m iice.ingest.validate DIR` and review the CSV changes before using the copy.

Omit the flags on the next build. An unused or repeated confirmation fails the build.
Confirmations cannot override an incomplete SIFMA schedule.

Calendar commands and the initial copy of definitions share a writer lock at
`DIR/.writer.lock`, so `DIR` must be writable. The initial copy releases this lock
before downloads start. Calendar downloads lock `DIR/raw/calendars` and take the
shared lock only after downloading, through installation or rollback.
A build can read a read-only `DIR/raw/calendars`. Each output directory holds its own
temporary files, so the raw files and CSVs can live on different filesystems.
If a restore fails or you interrupt it, check the recovery directories printed on stderr.
Their `old` subdirectories hold the remaining originals. A hard process kill can leave
a partial update without printing the paths.

On the first `iice fetch`, an existing calendar prevents the package from installing
its calendars. If the initial copy starts and stops halfway, `DIR/.calendar-copy`
tells the next fetch to copy only missing calendars. It leaves existing files alone.
If a missing file has a recovery copy, check the reported path before retrying.

A first `build` killed by `SIGKILL` can leave a partial set without this marker.
`iice fetch` then lists the missing calendars, leaves the calendars as they are, updates
the other sources you asked for and exits with code 1. The same report appears after an
upgrade to a release that ships a new calendar, or if you deleted a shipped one.

Create an empty `DIR/.calendar-copy` and repeat the same command, with its source and its
`--data` option if you used one (for example `iice fetch all --data DIR`). It copies the
missing calendars from the package and leaves the others alone. A calendar that a killed
build did write holds only the dates of its source files. To get the shipped history as well,
move that file elsewhere before you repeat the command.

### Check that your data is up to date

`iice status` prints, for each index, the last month in your data, the next month expected, its
release date in the publication calendar, and a state. Pass `--today` to judge at a fixed date.

```console
$ iice status --today 2026-12-03
index        last     next     due         state
FRCPI_XT     ...  ok
HICPXT_EA    ...  ok
JPCPI_XFF    ...  ok
UKCPIH       ...  ok
UKRPI        ...  ok
USCPI_U_NSA  ...  -           no_calendar
```

The state is `ok`, `late` when the due date has passed by more than one weekday without a new
fixing, or `no_calendar` when iice has no publication calendar for the index or the calendar
does not list the next release. The command exits with 1 when an index is
late. Run `iice fetch all` to get the missing months.

## 4. Handle errors

Every error is a subclass of `iice.Error`. It has a `code`, a `message`, and a `payload`
dictionary. Each payload key is also an attribute.

### A fixing is missing

iice never extrapolates an index. A settlement in December 2029 needs the fixing of September
2029, which Eurostat has not published.

```pycon
>>> try:
...     eng.index_ratio("DE0001030559", "2029-12-01")
... except iice.MissingFixing as e:
...     print(e.index, e.month, e.base)
HICPXT_EA 2029-09 2025=100
```

If you have your own zero-coupon inflation swap quotes, iice can project the missing fixings from them.
The README section « Plug in your desk's swap curve » gives the file format and the limits.

BLS never published the US CPI for October 2025. The US Treasury announced a substitute value,
which iice stores as a fixing with vintage `substitute`. The fixing store returns it only when you
accept its publisher.

```pycon
>>> try:
...     eng.fixings.get("USCPI_U_NSA", "2025-10")
... except iice.MissingFixing as e:
...     print(e.message)
no USCPI_U_NSA fixing for 2025-10 (1982-84=100): no non-flash value and no accepted substitute
>>> eng.fixings.get("USCPI_U_NSA", "2025-10", accepted_substitutes=["US_TREASURY"])
<iice.Fixing USCPI_U_NSA 2025-10 (1982-84=100) = 325.604 substitute rev 0>
```

For BTP€i the accepted publisher is `MEF`. Article 16 of MEF decree no. 101633 of 19 December 2022
(`mef-decree-101633` in `docs/CONVENTIONS.md`) assigns disclosure of the calculation inputs to the
ministry. Use a `substitute` row only for a level attributable to the ministry. Preserve
its precision. The decree gives no rounding rule for this level. The validator
limits it to 15 decimal places, and its digits without the decimal point to `2**63 // 31`,
to leave room for interpolation. A shared swap curve
cannot continue from a BTP€i substitute, so projected BTP€i queries raise `MissingFixing`
until a regular fixing supplies the anchor.

The TIPS convention accepts `US_TREASURY`, so a TIPS index ratio uses this value without the
argument.

### The date is outside the life of the bond

iice computes only between the dated date and the maturity date of the instrument. On the
command line, an error prints one line on stderr and exits with 1.

```console
$ iice explain US91282CDC29 2000-01-03; echo "exit $?"
error: OutsideInstrumentLife: 2000-01-03 is outside the life of US91282CDC29 (2021-10-15 to 2026-10-15) (instrument=US91282CDC29, date=2000-01-03, dated_date=2021-10-15, maturity_date=2026-10-15)
exit 1
```

### A convention field is UNVERIFIED

A convention field without a verbatim official source has the status `UNVERIFIED`. iice refuses
to use it unless you pass `allow_unverified=True`. For JGBi, no official text names the CPI
vintage, so `fixing_policy` is `UNVERIFIED`. JGBi instrument ids are MoF issue numbers, such as
`JGBI-027`.

```pycon
>>> eng.unverified_fields("JGBI", "index_ratio")
['fixing_policy']
>>> try:
...     eng.index_ratio("JGBI-027", "2026-11-10")
... except iice.UnverifiedConvention as e:
...     print(e.fields)
fixing_policy
>>> eng.index_ratio("JGBI-027", "2026-11-10", allow_unverified=True).value
Decimal('1.13434')
```

On the command line, pass `--allow-unverified`. The trace names every `UNVERIFIED` field that the
computation used.

```console
$ iice explain JGBI-027 2026-11-10 --allow-unverified | grep -i unverified
  convention  fixing_policy = Final   [project-policy, UNVERIFIED]
  unverified  computed with allow_unverified: fixing_policy
```

Read the reason for each `UNVERIFIED` field in `docs/CONVENTIONS.md` before you accept it.

## 5. Use another data directory

iice looks for the data directory in this order:

1. The path that you pass, with `--data` or `Engine.from_data_dir(path)`.
2. The `IICE_DATA_DIR` environment variable.
3. In an editable install, the `data/` directory of the source checkout.
4. The per-user directory of section 1.

Download the data into a directory of your choice.

```console network-only
$ iice fetch all --data iice-data
```

Pass the directory to each command, or set `IICE_DATA_DIR` once.

```console
$ iice explain DE0001030559 2026-03-15 --data iice-data | head -1
index_ratio = 1.29637
$ IICE_DATA_DIR=iice-data iice explain DE0001030559 2026-03-15 | head -1
index_ratio = 1.29637
```

In Python, pass the path to `Engine.from_data_dir`.

```pycon
>>> iice.Engine.from_data_dir("iice-data").index_ratio("DE0001030559", "2026-03-15").value
Decimal('1.29637')
```

A directory without iice data raises `iice.IoError`. When `IICE_DATA_DIR` or the per-user
directory holds no data, the message tells you to run `iice fetch all`.

```console
$ mkdir -p empty
$ iice explain DE0001030559 2026-03-15 --data empty
error: IoError: not an iice data directory: no indices/ (path=empty)
$ IICE_DATA_DIR=nothing iice explain DE0001030559 2026-03-15
error: no iice data in nothing: run `iice fetch all` to download it from the official sources, set IICE_DATA_DIR, or pass a path to Engine.from_data_dir()
```

## 6. Replay the issuers' published figures

A golden file holds values that an issuer published, such as the MoF indexation coefficients of
each JGBi. `iice verify-golden` recomputes every row and compares it, as a string, with the
published value.

```console
$ iice verify-golden mof; echo "exit $?"
golden ...: .../... rows match
UNVERIFIED fields used (allow_unverified): JGBI.fixing_policy
golden total: .../... rows match
exit 0
```

The command passes `allow_unverified` only to the rows whose computation reads an `UNVERIFIED`
field, and lists those fields. A row that differs prints a `MISMATCH` line with its trace, and the
command exits with 1. Without an issuer, `iice verify-golden` replays every golden file in the
data directory.

`iice fetch all` does not download the AFT and DMO golden files, because those sites refuse
automated clients. The repository keeps them as snapshots of 2026-12-01. To replay them, run
`iice verify-golden --data data` in a source checkout.

## Next steps

- `docs/CONVENTIONS.md` lists every convention, its source, and its limits.
- `SPEC.md` describes the data model, the computation rules, and the API. Its §15 lists what
  v0.1.0 leaves out.
- `docs/DECISIONS.md` records the design decisions.
