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

## ADR-0010 — First-publication fixings attested by issuer archives
Status: Accepted (2026-11-30).
Context: Eurostat's API serves current values only. For HICPxT, 51 of the 132 months checked
against the Finanzagentur archives differ from the first publication that the linkers use
contractually: 0.02–0.25 on 2015-12..2018-12, after the July 2026 revision of the sub-aggregates,
and 0.01 on 13 scattered months. One example is December 2025 (2015=100): 128.89 at first
publication, 128.91 today. The first publications cannot be rebuilt from the API.
Decision: when an issuer publishes the reference index for the 1st of a month, that value *is*
the first-published fixing for month m − lag (the interpolation weight is 0). The ingestion script
derives it, checks that it is exact at the publisher's precision, and writes it as
`vintage = final, revision = 0, publisher = EUROSTAT` with the issuer archive as `source_key`.
A differing current API value becomes `vintage = revised, revision = 1`. Months that no archive
covers keep the API value and are listed as not attested. Values are never entered by hand.
Consequences: golden tests that use issuer-derived fixings still test interpolation, rounding
chains, ratios and rebasing, but not the fixing values themselves. Cross-checking between issuers
(Finanzagentur against MEF, and later AFT) provides that independent check.

## ADR-0011 — An ambiguous convention can be settled by discriminating official figures
Status: Accepted (2026-11-30).
Context: the Bund ILB terms round "the value of the reference index" and divide "the value of
the reference index" by the Basisindex. The formula is printed as an image, so it is unclear
whether the rounded or the raw reference index is divided (`ratio_inputs`).
Decision: a field may be marked `VERIFIED` when (1) an official text supports the reading and
(2) the issuer's own published figures *discriminate* between the alternatives, meaning at least
one published row matches only one reading and no row contradicts it. The field's `note` names the
evidence, and the check is a reproducible script in the repository. If the figures don't
discriminate, the field stays `UNVERIFIED`.
Applied to DBR€i/OBL€i `ratio_inputs = rounded_ref`: out of 18,702 published index ratios, all
18,699 that can be computed match `rounded_ref`. On the 35 rows where the two readings differ,
`raw_ref` is wrong all 35 times (`python -m iice.golden.ratio_inputs`). The 3 rows dated
2027-01-01 were skipped because the November 2026 fixing is not yet published.

**ADR-0010 update (2026-12-01).** The AFT publishes the HICPxT series it uses for the OAT€i,
which is a second, independent record of first publications. On the 132 months both series
cover (2015=100 and 2025=100), the AFT series matches our revision-0 fixings 131 times. The
remaining month, 2026-04 (2025=100), shows 102.96 in the AFT's « base 2025 » column, whereas its
« indice » column, which the AFT uses in its reference series, shows 103.02, our revision-0 value.
The AFT also attests 81 months that the Finanzagentur archives don't cover, all equal to the
current API values. Adding the AFT as a second attestation source in the ingester is a follow-up.

## ADR-0012 — TIPS instruments are identified by ISIN, derived from the CUSIP
Status: Accepted (2026-12-01).
Context: every instrument file is named after its ISIN, and the data checks require it. The
Treasury publishes TIPS data by CUSIP only (Fiscal Data `tips_cpi_data_summary` and
`tips_cpi_data_detail`).
Decision: a TIPS instrument id is `US` + CUSIP + the ISO 6166 check digit, computed by the
Treasury ingester and tested against every ISIN already in `data/instruments`. The CUSIP is kept
in the instrument `name`, and the golden rows use the ISIN.

## ADR-0013 — An intermediate base may have no published base references
Status: Accepted (2026-12-01).
Context: the OATi went through two rebasings (1998→2015 on 2 March 2016, 2015→2025 on 2 March
2026). The AFT publishes base references in base 1998 (historical file) and in base 2025 (current
file), but not in base 2015. Rebuilding them from a key would be an engine-made figure, not a
published one.
Decision: an instrument stores only the base references its issuer published. The data checks
require a base reference in the latest base of the convention for every instrument alive after the
last switch, but not in intermediate bases. For a date in a base without a published base
reference, the engine returns `RebasingRuleMissing` (for the OATi: 2 March 2016 to 1 March 2026).

## ADR-0014 — Zero-coupon swap conventions are dropped from v1
Status: Accepted (2026-12-01).
Context: the lag, interpolation and fixing rules of zero-coupon inflation swaps are defined in the
2008 ISDA Inflation Derivatives Definitions, which are paywalled. The public ISDA notes give
rounding rules, rebasing keys and fallbacks, but not the lag or the interpolation. No convention can
be marked VERIFIED, and there is no public golden data.
Decision: v1 ships no swap convention file. `fixing_for_swap` stays in the API and works with any
convention of kind `swap` placed in `data/conventions/`. The ISDA research stays in
`docs/CONVENTIONS.md` for a later version.

## ADR-0015 — A base reference may be computed by chaining the index rebasings
Status: Accepted (2026-12-01).
Context: the MoF Japan publishes a single base reference (« Reference CPI ») per JGBi, in the base
of the CPI at issue: 2015=100 for issues 22 to 26, 2020=100 for issues 27 to 31. After a CPI
rebasing, the MoF does not publish new base references. Its coefficients use the old one multiplied
by the ratio of the reference indices of 10 September in both bases (the June CPI), with no
intermediate rounding. For issue 27 on 10 November 2026: 100.0 × 101.7 / 113.1, then 102.0 divided
by that = 1.13434, as published. Issues 22 to 26 chain 2015→2020→2025.
Decision: a new rebasing rule `rescale_by_link_month`. It has the same switches as
`published_base_index`. When the instrument has a published base reference in the base in effect,
that value is used. Otherwise the engine starts from a published base reference, follows the index
`[[rebasings]]` to the base in effect, and multiplies by new_value / old_value at each step. The
value stays an exact Rational until the index ratio is rounded. Each step is a
`base_index_rescaled` trace entry. If no chain reaches the base in effect, the engine returns
`RebasingRuleMissing`, as before. Issuers that publish rebased base references keep
`published_base_index` (ADR-0013).

## ADR-0016 — JGBi are identified by their MoF issue number
Status: Accepted (2026-12-01).
Context: everywhere else the instrument id is the ISIN, read from an official document (ADR-0012
for TIPS). The MoF Japan identifies JGBi by issue number only, in its coefficient files and auction
pages, in English and in Japanese. No free official source of JGBi ISINs was found; the JPX code
database is paid.
Decision: a JGBi instrument id is `JGBI-` followed by the three-digit MoF issue number (`JGBI-029`
for issue 29). validate.py accepts this form only for the `JGBI` family. If an official free ISIN
source appears, the ids move to ISINs in one change.
