# inflation-index-conventions-engine

iice computes the reference index and the index ratio of inflation-linked bonds, to the last decimal
that the issuer publishes. It shows every fixing, weight and rounding step behind the number, with the
official source of each rule.

It is for anyone who has to compute or check an indexation: a trading desk, an operations team, a
quant or a researcher.

```console
$ iice explain DE0001030559 2026-03-15 | grep -v '^  convention'
index_ratio = 1.29637
index_ratio(DE0001030559, 2026-03-15)  convention DBR_EI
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

- Values are exact decimals. The computation uses no floating point.
- Each convention field cites an official document, except the project's own rule that a missing fixing is an
  error. A field without an official source is marked `UNVERIFIED`, and iice refuses to compute with it unless
  you allow it.
- The tests replay 419,811 figures published by the issuers. Every one matches, digit for digit.
- If your desk has its own zero-coupon swap quotes, iice can
  [project future dates from them](#plug-in-your-desks-swap-curve).

Status: v0.1.0 is in preparation.

## Install

iice is not on PyPI yet, so you install it from a checkout. You need Python 3.11 or later, git and a C++20
compiler. The build downloads one library, toml++.

```console network-only
$ git clone https://github.com/BenPfeffer-bot/inflation-index-conventions-engine
$ cd inflation-index-conventions-engine
$ pip install .
$ iice fetch all
```

The package holds the definitions of the indices, conventions, bonds and calendars. It holds no index
values. `iice fetch all` downloads those from the statistics offices and the issuers into your
[data directory](#data-directory), with the BTP€i definitions, which the package leaves out. In a new data
directory, a fetch can date at most the latest final HICPxT release, so your trace says `published unknown`
where the one above says `published 2026-02-25`.

## Quick start

On the command line, ask for an index ratio, or for the reference index with `--quantity ref_index`.

```console
$ iice explain US912810FD55 2026-03-15 | head -1
index_ratio = 2.00689
$ iice explain US912810FD55 2026-03-15 --quantity ref_index | head -1
ref_index = 324.59503
```

In Python, the value is a `decimal.Decimal`.

```pycon
>>> import iice
>>> eng = iice.Engine.from_data_dir()
>>> r = eng.index_ratio("DE0001030559", "2026-03-15", trace=True)
>>> r.value
Decimal('1.29637')
>>> print(r.explain().splitlines()[0])
index_ratio(DE0001030559, 2026-03-15)  convention DBR_EI
>>> eng.fixings.get("HICPXT_EA", "2025-12").value
Decimal('100.61')
```

`iice status` tells you whether your data is up to date, and `iice verify-golden` replays the issuers'
figures that your data directory holds.

```console
$ iice status --today 2026-12-03
index        last     next     due         state
FRCPI_XT     2026-10  2026-11  2026-12-11  ok
HICPXT_EA    2026-10  2026-11  2026-12-17  ok
JPCPI_XFF    2026-10  2026-11  2026-12-18  ok
UKCPIH       2026-10  2026-11  2026-12-16  ok
UKRPI        2026-10  2026-11  2026-12-16  ok
USCPI_U_NSA  2026-10  2026-11  -           no_calendar
```

The [guide](https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/blob/main/docs/GUIDE.md)
reads a trace line by line, and covers errors, vintages and calendars.

## Bond families

| Family | Issuer | Index | Lag | Daily interpolation | Bonds | Issuer figures matched |
|---|---|---|---|---|---|---|
| DBR€i, OBL€i | Finanzagentur | `HICPXT_EA` | 3 months | from the 1st | 9 | 22,662 |
| OAT€i | AFT | `HICPXT_EA` | 3 months | from the 1st | 13 | 4,286 |
| OATi | AFT | `FRCPI_XT` | 3 months | from the 1st | 7 | 17,841 |
| BTP€i | MEF | `HICPXT_EA` | 3 months | from the 1st | 20 | 31,697 |
| SPGB€i | Tesoro Público | `HICPXT_EA` | 3 months | from the 1st | 10 | 25,985 |
| US TIPS | US Treasury | `USCPI_U_NSA` | 3 months | from the 1st | 53 | 145,904 |
| UK index-linked gilts, 3-month lag | DMO | `UKRPI` | 3 months | from the 1st | 37 | 158,901 |
| JGBi | MoF Japan | `JPCPI_XFF` | 3 months | from the 10th | 10 | 12,535 |

The counts are those of this repository on 2026-12-15. Interpolation is linear in calendar days between the
fixings of two consecutive months. Bonds are named by ISIN, except JGBi, which use the MoF issue number,
such as `JGBI-027`. JGBi need `--allow-unverified`, because no official text names the CPI vintage they use.

iice refuses a date when it lacks an input that the issuer uses. It computes OAT€i index ratios from 2 March
2026 only. It refuses OATi index ratios from 2 March 2016 to 1 March 2026, and every HICPxT bond before the
change of index base of March 2016.

[docs/CONVENTIONS.md](https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/blob/main/docs/CONVENTIONS.md)
gives the rounding, floor and rebasing rule of each family, with its source and its limits.

## Indices and sources

| Index | What it is | Downloaded from |
|---|---|---|
| `HICPXT_EA` | HICP excluding tobacco, euro area | Eurostat. First publications come from the Finanzagentur archives where they cover the month |
| `FRCPI_XT` | CPI excluding tobacco, France | INSEE |
| `USCPI_U_NSA` | CPI-U, not seasonally adjusted | BLS, and the US Treasury (Fiscal Data) for first publications |
| `UKRPI` | Retail Prices Index, United Kingdom | ONS |
| `UKCPIH` | CPIH, United Kingdom. No bond family uses it | ONS |
| `JPCPI_XFF` | CPI excluding fresh food, Japan | Statistics Bureau of Japan |

When a value is revised, iice keeps the earlier one and adds the revision beside it. iice also ships four
business calendars (`TARGET2`, `UK_EW`, `US_FED` and `US_SIFMA`) and the release calendar of every index but
`USCPI_U_NSA`.
[docs/DATA_LICENCES.md](https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/blob/main/docs/DATA_LICENCES.md)
lists the reuse terms of each publisher.

## Data directory

Every command and `Engine.from_data_dir()` use the first of these:

1. the path you pass, with `--data` or as the argument;
2. the `IICE_DATA_DIR` environment variable;
3. the `data/` directory of the checkout, in an editable install;
4. a directory per user, which the
   [guide](https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/blob/main/docs/GUIDE.md)
   gives for each operating system.

One `iice fetch` at a time writes into a data directory. A second one stops with an error. The AFT and the
DMO refuse automated downloads, so `iice fetch` cannot get their published figures. This repository keeps a
copy of 2026-12-01.

## Plug in your desk's swap curve

Without a curve, iice raises `MissingFixing` for a date that needs an unpublished fixing. If your desk has its
own zero-coupon inflation swap quotes, iice projects the missing index levels from them. iice ships no
quotes. You give yours in one CSV file.

### Fill the file

Two columns, one line per maturity. This is `examples/desk_curve.csv`:

```csv
# Invented round figures that show the format. These are not market quotes.
index_id,HICPXT_EA
curve_date,20261201
base_month,202609
maturity_years,zc_rate_percent
1,1.00
2,1.50
3,2.00
5,2.50
10,3.00
```

| Cell | What you write |
|---|---|
| `index_id` | The index of the swaps, as named in [Indices and sources](#indices-and-sources) |
| `curve_date` | The date of the quotes. It appears in the trace and changes no number |
| `base_month` | The reference month of the index at the start of the swaps. Its fixing must be published in the current base of the index |
| `maturity_years` | A whole number of years, from 1 to 100. You can skip maturities |
| `zc_rate_percent` | The zero-coupon rate in percent: `2.15` means 2.15%. It can be negative |

In Excel, write `20261201` and `202609` without dashes, because Excel turns `2026-09` into a date. In any other
editor, `2026-12-01` and `2026-09` work too. The file that a French Excel saves, with `;` and decimal commas,
needs no change.

### Update your data first

In this section, « published » means present in your [data directory](#data-directory). iice cannot tell a
fixing that is not out yet from one that your directory lacks. It projects both from the curve, so with old
data you get a projected value where the issuer already has an official one.

Run `iice fetch all` before you use a curve. `iice status` then shows `ok` beside the index of your curve. It
shows `late` only from the second weekday after the release date, so it does not replace the fetch.

### Run it

```console
$ iice explain DE0001030559 2029-03-15 --curve examples/desk_curve.csv | grep -v '^  convention'
index_ratio = 1.40003 (projected)
index_ratio(DE0001030559, 2029-03-15)  convention DBR_EI
  rebase      2015=100 -> 2025=100  rule published_base_index, effective 2026-03-02   [bund-ilb-page]
  fixing      HICPXT_EA 2028-12 (2025=100) = 108.241016  (projected, no published fixing in the data directory)   [swap curve of 2026-12-01, base month 2026-09, no seasonality]
  weight      14/31  (14 days from 2029-03-01 to 2029-03-15 / 31 days from 2029-03-01 to 2029-04-01)
  fixing      HICPXT_EA 2029-01 (2025=100) = 108.508617  (projected, no published fixing in the data directory)   [swap curve of 2026-12-01, base month 2026-09, no seasonality]
  raw         108.241016 + 14/31 x (108.508617 - 108.241016) = 335921791/3100000
  round       ref_index  335921791/3100000  6 dp Truncate -> 108.361868
  round       ref_index  27090467/250000  5 dp HalfUp -> 108.36187
  base index  DE0001030559 (2025=100) = 77.39993   [finanzagentur-archiv-bj2025]
  ratio       108.36187 / 77.39993 = 10836187/7739993
  round       index_ratio  10836187/7739993  6 dp Truncate -> 1.400025
  round       index_ratio  56001/40000  5 dp HalfUp -> 1.40003
```

In Python, `projected` tells you whether a value used the curve.

```pycon
>>> eng = iice.Engine.from_data_dir(swap_curve="examples/desk_curve.csv")
>>> r = eng.index_ratio("DE0001030559", "2029-03-15")
>>> r.value, r.projected
(Decimal('1.40003'), True)
>>> eng.index_ratio("DE0001030559", "2026-03-15").projected
False
```

The number alone does not carry the mark: neither `str(r)` nor the `Decimal` in `r.value` says that it is
projected. Keep `r.projected` beside the value when you store it or pass it on.

### How the levels are projected

- At a maturity of n years, the index is `I(base_month) x (1 + rate)^n`.
- Between two maturities, the index grows at a constant monthly rate. The first stretch starts at the last
  available first publication of the index (ADR-0026). If a bond last used an issuer substitute,
  the engine refuses to continue that series from the shared curve.
- A published fixing always wins. The curve changes nothing on a date that published fixings cover.

### Limits

- **No seasonality.** A month that does not fall on a maturity is off by the seasonal pattern of the index. On
  a maturity, the level is the one your quote implies.
- **No extrapolation.** A month after the last maturity raises `MissingFixing`.
- **Monthly starts only.** The swaps must start from the fixing of one month. If yours start from an index
  interpolated between two months, this file cannot describe them. A `USCPI_U_NSA` curve is refused for that
  reason. For the other indices, iice cannot tell, so check the terms of your swaps.
- **One index per file.** Create one engine per curve.
- `iice verify-golden`, `iice fetch` and `iice status` take no curve.

### Keep it confidential

iice only reads the file. It does not copy it into the data directory, cache it, log it or send it. An error
names the file, the line and the column, and never repeats what a cell holds. In a checkout, keep your file
in `desk/`, which git ignores.

The trace prints the projected levels, and your rates can be computed back from them. Treat a projected
result as you treat the quotes.

## What iice does not do

- It prices nothing. It has no yields, no discounting and no present values.
- It ships no market quotes and builds no curve. It also states no swap convention, because the ISDA
  definitions are paywalled.
- It does not guess a missing fixing. You get a typed error that names the month.
- It does not cover UK gilts with an 8-month lag.
- It has no query for what was published on a past date, because no automatic source dates every publication.

[SPEC.md](https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/blob/main/SPEC.md) §15 and the
[changelog](https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/blob/main/CHANGELOG.md) give
the complete list.

## How it is built

- `cpp/` is the C++20 core. It holds the fixing store, the conventions engine, the calendars and the trace. It
  is deterministic, and it has no clock and no network code.
- `bindings/` exposes the core to Python with pybind11.
- `python/src/iice/` holds the command line, the download of each official source, the golden files and the
  swap curve reader.
- `data/` holds the definitions in TOML and the series in CSV. To add a bond, you add a file.

## Development

```console network-only
$ pip install -e ".[dev,ingest]"
$ python -m pytest -q
$ cmake -S . -B build -DIICE_BUILD_TESTS=ON
$ cmake --build build --config Release --parallel
$ ctest --test-dir build -C Release --output-on-failure
$ iice verify-golden
```

`verify-golden` recomputes every figure that the issuers published and compares it as a string. CI runs the
Python and C++ tests on Linux, macOS and Windows. The tests also run the examples of this page and of the
guide, except those that need the network.

## Documentation

- [docs/GUIDE.md](https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/blob/main/docs/GUIDE.md):
  a tutorial, from the install to an audited index ratio.
- [docs/CONVENTIONS.md](https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/blob/main/docs/CONVENTIONS.md):
  every convention, its source and its limits.
- [docs/DECISIONS.md](https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/blob/main/docs/DECISIONS.md):
  the design decisions.
- [SPEC.md](https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/blob/main/SPEC.md): the data
  model, the computation rules and the API.
- [CHANGELOG.md](https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/blob/main/CHANGELOG.md):
  the content and the known limits of each release.

## License

The code is under the
[Apache License 2.0](https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/blob/main/LICENSE).
The data files keep the terms of their publishers, which
[NOTICE](https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/blob/main/NOTICE) credits.
