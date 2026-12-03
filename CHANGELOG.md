# Changelog

All notable changes to this project are listed here. Versions follow
[Semantic Versioning](https://semver.org/). While the version is 0.x, a minor
release may change the API.

## [0.1.0] - unreleased

First public release.

### Engine

- The C++20 core is pure and deterministic. It uses no network and no market data.
  Values are exact decimals, `decimal.Decimal` in Python and never `float`.
- Reference index and index ratio for each supported family. An optional audit trace,
  `Result.explain()`, shows every fixing, interpolation weight and rounding step.
- Typed errors carry the names of the core error codes, such as `MissingFixing`,
  `FixingNotYetPublished` and `UnverifiedConvention`. All are subclasses of `iice.Error`.
- The engine refuses to compute with a convention field marked `UNVERIFIED` unless the
  caller passes `allow_unverified=True`.
- Business calendars and publication calendars.
- Python bindings (pybind11) and the `iice` command line with four commands:
  - `explain`;
  - `verify-golden`;
  - `fetch`, for Eurostat, INSEE, BLS and ONS;
  - `status`, which gives the last published month and the expected next publication
    of each index.
- Wheels bundle the conventions, instruments, fixings, calendars and golden files.
  `iice.Engine.from_data_dir()` therefore works without a path.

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

`iice verify-golden` reproduces 419,811 of 419,811 golden rows exactly.

Every convention value is cited to an official document. A value without a source is
marked `UNVERIFIED` with the reason. [docs/CONVENTIONS.md](docs/CONVENTIONS.md) lists
them, and [docs/DECISIONS.md](docs/DECISIONS.md) records the design decisions. The user
guide is [docs/GUIDE.md](docs/GUIDE.md). [docs/DATA_LICENCES.md](docs/DATA_LICENCES.md)
lists the source and reuse terms of every data file.

### Known limitations

- UK index-linked gilts with an 8-month lag (4⅛% IL 2030, 2% IL 2035) have a convention
  but no instrument and no golden data. Their index rounding, ratio rounding and floor
  are `UNVERIFIED`.
- Zero-coupon inflation swap conventions are not shipped. The 2008 ISDA Inflation
  Derivatives Definitions are paywalled, so lag and interpolation are `UNVERIFIED`
  (ADR-0014).
- Only the UK DMO defines the tie-breaking mode of "round" explicitly, as half-up. The
  other families also use half-up, marked `UNVERIFIED` until a text or the golden data
  settle it.
- Coupon floors are `UNVERIFIED` for OAT€i, OATi and BTP€i. The engine does not use them.
- JGBi: the revised-fixing policy is `UNVERIFIED`. The rebasing chain does not reproduce
  issues 17 to 21, so the golden data leaves them out.
- SPGB€i: the engine does not compute the base-2005 period. Two bonds have no ISIN in the
  available ECB lists, so the golden data leaves them out.
- UK gilts: the golden data leaves out 43 index ratios of matured gilts, dated between
  the ex-dividend date and redemption.
- AFT, DMO, MEF, Finanzagentur, Tesoro, MoF and TreasuryDirect files come from manual
  downloads. `iice fetch` covers Eurostat, INSEE, BLS and ONS only.
- Out of scope: pricing, curve building, market quotes.

[0.1.0]: https://github.com/BenPfeffer-bot/inflation-index-conventions-engine/releases/tag/v0.1.0
