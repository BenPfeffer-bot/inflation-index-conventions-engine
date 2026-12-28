# Changelog

All notable changes to this project are listed here. Versions follow
[Semantic Versioning](https://semver.org/). While the version is 0.x, a minor
release may change the API.

## [0.1.0] - unreleased

First public release.

### Engine

- `FirstPublication` raises `MissingFixing` for a revision without its original, even when
  a swap curve covers the month.
- `Fixing.published_at` exposes the release instant in UTC when available. `published_on`
  keeps the date.

- BTP€i accepts a supplied MEF substitute when Eurostat is late (decree 101633, art. 16).
  A substitute bounds the projection period even for a convention that rejects its publisher.
  Shared swap curves cannot continue a bond series from an issuer-specific substitute.
- The C++20 core is pure and deterministic. It uses no network and ships no market data.
  Values are exact decimals, `decimal.Decimal` in Python and never `float`.
- Reference index and index ratio for each supported family. An optional audit trace,
  `Result.explain()`, shows every fixing, interpolation weight and rounding step.
- Typed errors carry the names of the core error codes, such as `MissingFixing`,
  `UnverifiedConvention`, `RebasingRuleMissing` and `OutsideInstrumentLife`. All are subclasses
  of `iice.Error`.
- The engine refuses to compute with a convention field marked `UNVERIFIED` unless the
  caller passes `allow_unverified=True`.
- Business calendars and publication calendars. The HICPxT calendar holds the flash and the
  final release of every month from 2016-01, in UTC, with the page that attests each row; the
  HICPxT fixings carry the UTC instant of their final release in `published_on` (ADR-0020,
  ADR-0022: from 2016-01, the first month published in base 2015).
  FRCPI_XT first publications from 2017-06 carry the UTC instant of the INSEE release that
  published them, read from the BDM version history (ADR-0021).
- Index levels projected from your own zero-coupon swap curve, a local CSV file:
  `iice explain ... --curve my_curve.csv` and `Engine.from_data_dir(swap_curve=...)`. A value that reads a
  projected level is marked in `Result.projected`, in the trace and in the command output. A published
  fixing always wins. iice ships no curve and only reads yours (ADR-0023).
- In C++, `Computed` goes from two fields to three: `projected` comes after `value` and `trace`. A structured
  binding on two names no longer compiles.
- Python bindings (pybind11) and the `iice` command line with four commands:
  - `explain`;
  - `verify-golden`;
  - `fetch`, which updates one official source, and `fetch all`, which updates every
    source that can be downloaded automatically;
  - `status`, which gives the last published month and the expected next publication
    of each index.
- Requires Python 3.11 or later. Wheels are built for CPython 3.11 to 3.15.
- Wheels ship the definitions only: indices, conventions, instruments, calendars and
  sources. They ship no fixings and no golden files. `iice fetch all` fills the user
  data directory with the definitions, the fixings and the golden files that the
  official sources serve to scripts, and `iice.Engine.from_data_dir()` reads it. The
  AFT and DMO golden files stay in the repository and the sdist only. The BTP€i instrument
  definitions are MEF data whose reuse is `UNVERIFIED`, so the wheel leaves them out and
  `iice fetch mef` (part of `iice fetch all`) writes them (ADR-0019).

### Families

Each family is checked against the issuer's own published figures (golden tests):

| Family | Issuer | Index | Golden rows |
|---|---|---|---|
| DBR€i / OBL€i | Finanzagentur | HICPxT euro area | 22,662 |
| OAT€i | AFT | HICPxT euro area | 4,286 |
| OATi | AFT | French CPI ex tobacco | 17,841 |
| BTP€i | MEF | HICPxT euro area | 31,697 |
| SPGB€i | Tesoro Público | HICPxT euro area | 25,985 |
| US TIPS | TreasuryDirect | CPI-U NSA | 145,904 |
| UK index-linked gilts, 3-month lag | DMO | RPI | 158,901 |
| JGBi | MoF Japan | Japan CPI ex fresh food | 12,535 |

In the repository, `iice verify-golden` reproduces 419,811 of 419,811 golden rows exactly.
The AFT and DMO rows are frozen snapshots of 2026-12-01, kept in the repository only,
because those sites refuse automated clients.

Every convention value is cited to an official document, except the project policies
(`project-policy`: a missing fixing is an error, ADR-0007). A value without a source is
marked `UNVERIFIED` with the reason. [docs/CONVENTIONS.md](docs/CONVENTIONS.md) lists
them, and [docs/DECISIONS.md](docs/DECISIONS.md) records the design decisions.
[docs/DATA_LICENCES.md](docs/DATA_LICENCES.md) lists the source and reuse terms of every
data file.

### Not in this release

ADR-0017 sets the scope of this release. Every item below is left out on purpose.

- `as_of` queries, the `LatestAsOf` fixing policy and the `FixingNotYetPublished` error.
  No automatic source gives the date on which a fixing was published.
- `fixing_for_swap` and zero-coupon inflation swap conventions. The 2008 ISDA Inflation
  Derivatives Definitions are paywalled, so lag and interpolation are `UNVERIFIED`
  (ADR-0014). With your own curve, you state the base month of the swaps.
- UK index-linked gilts with an 8-month lag, the 4⅛% IL 2030 and the 2% IL 2035. No
  automatic source gives their ISINs, and no golden data covers them.
- The AFT file as a source of `FRCPI_XT` fixings. INSEE BDM alone feeds `FRCPI_XT`, with
  the same values on the 336 months the AFT file used to attest.

### Known limitations

- "Round" breaks ties half-up. The UK DMO and MoF Japan state it. For the six other
  families the golden data settle it: with half-even, 12,396 golden rows differ.
- Coupon floors are `UNVERIFIED` for OAT€i, OATi and BTP€i. The engine does not use them.
- JGBi: the revised-fixing policy is `UNVERIFIED`. The rebasing chain does not reproduce
  issues 17 to 21, so the golden data leaves them out.
- DBR€i, BTP€i, SPGB€i and OAT€i: the engine refuses dates before the issuers' 2016 switch from
  HICPxT 2005=100 to 2015=100 (`MissingFixing`), because the store holds no 2005=100
  series. Two SPGB€i bonds have no ISIN in the available ECB lists, so the golden data
  leaves them out.
- OAT€i: the instruments carry base references in 2025=100 only, so the engine computes
  OAT€i index ratios from 2 March 2026 and refuses earlier dates (`RebasingRuleMissing`).
  OATi index ratios are refused in base 2015, from 2016-03-02 to 2026-03-01, for the same
  reason. Reference indices on those dates are computed (OAT€i from 2 March 2016).
- UK gilts: the golden data leaves out 43 index ratios of matured gilts, dated between
  the ex-dividend date and redemption.
- HICPxT release times are the euro indicators hour, 11:00 Luxembourg time; no row attests its
  own hour. Revised HICPxT rows, the 2025=100 back-cast and the base 2015 rows before 2016-01
  (a back-cast too) have no `published_on`, because no verified source dates them (ADR-0020,
  ADR-0022). FRCPI_XT rows before 2017-06,
  revisions and the 2025=100 back-cast have none either: the BDM history does not date them
  (ADR-0021).
- The AFT and DMO golden files are never refreshed. A change in those issuers' figures
  after 2026-12-01 would go unnoticed.
- The reuse terms of the AFT and DMO golden files are `UNVERIFIED`: both sites refuse automated
  reads of their legal pages. Those files, and the MEF golden files, are not in the wheel; they are in
  the sdist, which `release.yml` uploads to PyPI with the wheels ([docs/DATA_LICENCES.md](docs/DATA_LICENCES.md)).
- The BLS API without a key allows a small number of requests per day and per IP address.
  When `iice fetch bls` is refused, set `BLS_API_KEY` to a free BLS registration key.
- US CPI first publications are attested by Fiscal Data for CPI months from February 2008
  only (reference CPI dates from May 2008).
- A fixings store fetched before 7 December 2026 keeps source `td-cpi-2601` on the October
  2025 US CPI row, because stored rows are never rewritten. Change it only if that data
  directory's Fiscal Data cache confirms the value:
  `python -c "from iice.ingest import bls; print(bls.load_fiscal('<data>/raw/treasury-attest').get('2026-01-01'))"`
  must print `{'325.60400'}`. If it does, back up `fixings/USCPI_U_NSA.csv`, then change the
  `source_key` of that one row (`2025-10`, vintage `substitute`) to `fiscaldata-tips-detail`.
  Otherwise keep the row as it is: its value was not checked against Fiscal Data. Do not
  delete the file to rebuild it: a new fetch cannot restore the earlier `retrieved_on`
  dates or the BLS revisions observed in between.
- Levels projected from a swap curve have no seasonality, so a month that is not on a curve point is
  off by the seasonal pattern of the index. Swaps that start from an index interpolated between two
  months are not covered, and a US CPI curve is refused (ADR-0023).
- Out of scope: pricing, building a curve, shipping market quotes. iice reads the swap curve you supply.

[0.1.0]: https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/releases/tag/v0.1.0
