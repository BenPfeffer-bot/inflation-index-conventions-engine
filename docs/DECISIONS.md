# Decisions (ADRs)

These are short records of non-obvious choices. A record's status goes from Proposed to Accepted,
Rejected or Superseded.

## ADR-0001. C++20 core, Python as the main API
Status: Accepted (project brief).
The core is pure C++20 with no network code. Ingestion and the user-facing API are in Python,
built with pybind11 and scikit-build-core. A C ABI is planned but not built in v1.

## ADR-0002. Exact decimal arithmetic, no binary floating point
Status: Accepted (2026-11-30).
Context: with `double`, matching official publications "to the last published decimal" fails at
rounding ties, such as 0.000005 boundaries, and results depend on the platform.
Decision: index values are fixed-point decimals, an `int64` mantissa and a scale, parsed from the
published strings. Interpolation and ratios are exact rationals with checked int64 arithmetic.
The only precision loss is an explicit `RoundingRule` from the convention. Python receives
`decimal.Decimal`.
Consequences: the code does not use `__int128`, which MSVC lacks, so overflow checks use compiler
builtins with a portable fallback. Index values are around 10^2–10^3 with at most 6 decimals,
which leaves a wide margin in int64. A MEF substitute is the exception, with at most 15 decimals: the
validator caps its mantissa at `2**63 // 31`, so that the mantissa times 31 days fits in int64. Bringing two
levels to a common denominator can still overflow, which raises an error.

## ADR-0003. Errors as values (`Expected<T, Error>`) in the C++ API
Status: Accepted (2026-11-30).
Context: v1 targets C++20, which has no `std::expected`. A C ABI must not let exceptions cross it.
Decision: a small in-house `Expected` type and typed error codes with structured payloads. Python
bindings translate them into an exception hierarchy rooted at `iice.Error`.

## ADR-0004. Data formats: TOML for definitions, CSV for series
Status: Accepted (2026-11-30).
Decision: indices, conventions, instruments and the source bibliography are TOML. TOML is
readable, takes comments, and maps one field to one source key. Fixings, calendars and golden rows
are CSV, which can be diffed in PRs and keeps values as published strings. The core parses them
with toml++, a header-only MIT library, and a minimal CSV reader. Parquet appears only in the
Python layer, as an option.

## ADR-0005. Unverified conventions refuse to compute by default
Status: Accepted (2026-11-30).
Decision: every convention field has a `source` and a `status`. Computing with any `UNVERIFIED`
field raises `UnverifiedConvention` unless `allow_unverified=True`, in which case the trace
records it. This enforces "when in doubt, stop" in code, not only in docs.

## ADR-0006. Fixings stored as published, in their original base
Status: Accepted (2026-11-30).
Decision: fixings keep the published string, base and vintage. The instrument's cited
`rebasing_rule` applies rebasing at query time, and stored fixings are never rewritten. Revised
values never replace a first publication. They are new rows with `revision + 1`.

## ADR-0007. Issuer substitutes are data, and fallback formulas never run automatically
Status: Accepted (2026-11-30).
Context: issuers define a substitute when an index is not published. Treasury announced 325.604
for the missing October 2025 CPI-U, and Spain and Germany define 12-month-trend formulas. The
announced value is what is contractually paid. Different instruments may use different
substitutes for the same month.
Decision: announced substitutes are stored as fixings with `vintage = substitute` and a
`publisher`. A convention lists the publishers it accepts. No issuer fallback formula is
implemented today. If one is added, only an explicit call will run it, and `reference_index` will
never use its result unless that value is passed in. A missing fixing with no accepted substitute
is an error, unless a swap curve projects it (ADR-0023).

## ADR-0008. Two US calendars, chosen per convention
Status: Accepted (2026-11-30).
Context: Fedwire follows the Fed K.8 holidays and the bond market follows SIFMA recommendations.
They differ on some days, such as Good Friday. SIFMA is an industry association, not an official
issuer.
Decision: ship `US_FED` and `US_SIFMA` as separate data files. Each convention references one of
them with a source, or is `UNVERIFIED`. There is no implicit "US" calendar.

## ADR-0009. Vertical slice on DBR€i instead of OAT€i
Status: Accepted (2026-11-30).
Context: aft.gouv.fr blocks automated downloads, and the OAT€i formula is an image in the JO, so
the (nj − 1) numerator is unconfirmed for France. The DBR€i conventions are fully verified and
the Finanzagentur golden files are downloadable.
Decision: build the end-to-end slice first, with HICPxT, DBR€i/OBL€i and golden tests. OAT€i
follows on the same code path once the AFT files are retrieved.

## ADR-0010. First-publication fixings attested by issuer archives
Status: Accepted (2026-11-30).
Context: Eurostat's API serves current values only. For HICPxT, 51 of the 132 months checked
against the Finanzagentur archives differ from the first publication that the linkers use
contractually. The gaps are 0.02–0.25 on 2015-12..2018-12, after the July 2026 revision of the
sub-aggregates, and 0.01 on 13 scattered months. One example is December 2025 (2015=100): 128.89
at first publication, 128.91 today. The first publications cannot be rebuilt from the API.
Decision: when an issuer publishes the reference index for the 1st of a month, that value *is*
the first-published fixing for month m − lag. On that date the interpolation weight is 0. The
ingestion script derives it, checks that it is exact at the publisher's precision, and writes it as
`vintage = final, revision = 0, publisher = EUROSTAT` with the issuer archive as `source_key`.
A differing current API value becomes `vintage = revised, revision = 1`. Months that no archive
covers keep the API value and are listed as not attested. Values are never entered by hand.
Consequences: golden tests that use issuer-derived fixings still test interpolation, rounding
chains, ratios and rebasing, but not the fixing values themselves. Cross-checking Finanzagentur
against MEF, and later against AFT, provides that independent check.

## ADR-0011. An ambiguous convention can be settled by discriminating official figures
Status: Accepted (2026-11-30).
Context: the Bund ILB terms round "the value of the reference index" and divide "the value of
the reference index" by the Basisindex. The formula is printed as an image, so it is unclear
whether the rounded or the raw reference index is divided. This is the `ratio_inputs` field.
Decision: a field may be marked `VERIFIED` when (1) an official text supports the reading and
(2) the issuer's own published figures *discriminate* between the alternatives. Discriminate
means that at least one published row matches only one reading and no row contradicts it. The
field's `note` names the evidence. The check is a reproducible script in the repository. If the
figures don't discriminate, the field stays `UNVERIFIED`.
For DBR€i/OBL€i, this rule gives `ratio_inputs = rounded_ref`. Out of 18,702 published index
ratios, all 18,699 that can be computed match `rounded_ref`. On the 35 rows where the two readings
differ, `raw_ref` is wrong all 35 times. `python -m iice.golden.ratio_inputs` reproduces the
check. The 3 rows dated 2027-01-01 were skipped because the November 2026 fixing is not yet
published.
For `FRCPI_XT`, the same rule chose the INSEE series. The OATi text names the France series
(métropole et DOM), and the BDM also serves a metropolitan France series in each base. On
2026-12-01 both were compared with the AFT long series of the CPI used for the OATi. In each base
the France series equalled every AFT figure and the metropolitan series differed on most months.
The series ids are now fixed in `iice.ingest.insee.SERIES`. The comparison was done once, on
2026-12-01. It is not repeated, because aft.gouv.fr refuses automated clients (ADR-0017).

**ADR-0010 update (2026-12-01).** The AFT publishes the HICPxT series it uses for the OAT€i,
which is a second, independent record of first publications. On the 132 months both series
cover (2015=100 and 2025=100), the AFT series matches our revision-0 fixings 131 times. The
remaining month is 2026-04 (2025=100). The AFT's « base 2025 » column shows 102.96 for it. Its
« indice » column, which the AFT uses in its reference series, shows 103.02, our revision-0 value.
The AFT also attests 81 months that the Finanzagentur archives don't cover. All of them equal the
current API values. The AFT is not added as a second attestation source in the ingester, because
aft.gouv.fr refuses automated clients (ADR-0017).

## ADR-0012. TIPS instruments are identified by ISIN, derived from the CUSIP
Status: Accepted (2026-12-01).
Context: every instrument file is named after its ISIN, and the data checks require it. The
Treasury publishes TIPS data by CUSIP only, in Fiscal Data `tips_cpi_data_summary` and
`tips_cpi_data_detail`.
Decision: a TIPS instrument id is `US` followed by the CUSIP and the ISO 6166 check digit. The
Treasury ingester computes it, and it is tested against every ISIN already in `data/instruments`.
The CUSIP is kept in the instrument `name`, and the golden rows use the ISIN.

## ADR-0013. An intermediate base may have no published base references
Status: Accepted (2026-12-01).
Context: the OATi went through two rebasings, from 1998 to 2015 on 2 March 2016 and from 2015 to
2025 on 2 March 2026. The AFT publishes base references in base 1998 in its historical file and
in base 2025 in its current file, but not in base 2015. Base references rebuilt from a key would
be engine-made figures, not published ones.
Decision: an instrument stores only the base references its issuer published. The data checks
require a base reference in the latest base of the convention for every instrument alive after the
last switch, but not in intermediate bases. For a date in a base without a published base
reference, the engine returns `RebasingRuleMissing`. For the OATi, that covers 2 March 2016 to
1 March 2026.

## ADR-0014. Zero-coupon swap conventions are dropped from v1
Status: Accepted (2026-12-01).
Context: the lag, interpolation and fixing rules of zero-coupon inflation swaps are defined in the
2008 ISDA Inflation Derivatives Definitions, which are paywalled. The public ISDA notes give
rounding rules, rebasing keys and fallbacks, but not the lag or the interpolation. No convention can
be marked VERIFIED, and there is no public golden data.
Decision: v1 ships no swap convention file. `fixing_for_swap` stays in the API and works with any
convention of kind `swap` placed in `data/conventions/`. The ISDA research stays in
`docs/CONVENTIONS.md` for a later version.
Amended on 2026-12-03 by ADR-0017, which removes `fixing_for_swap` from the API.

## ADR-0015. A base reference may be computed by chaining the index rebasings
Status: Accepted (2026-12-01).
Context: the MoF Japan publishes a single base reference per JGBi, called « Reference CPI », in
the base of the CPI at issue: 2015=100 for issues 22 to 26, 2020=100 for issues 27 to 31. After a
CPI rebasing, the MoF does not publish new base references. Its coefficients use the old one
multiplied by the ratio of the 10 September reference indices in both bases, with no intermediate
rounding. Those reference indices are the June CPI. For issue 27 on 10 November 2026:
100.0 × 101.7 / 113.1, then 102.0 divided by that gives 1.13434, as published. Issues 22 to 26
chain from 2015 to 2020 to 2025.
Decision: a new rebasing rule, `rescale_by_link_month`. It has the same switches as
`published_base_index`. When the instrument has a published base reference in the base in effect,
that value is used. Otherwise the engine starts from a published base reference, follows the index
`[[rebasings]]` to the base in effect, and multiplies by new_value / old_value at each step. The
value stays an exact Rational until the index ratio is rounded. Each step is a
`base_index_rescaled` trace entry. If no chain reaches the base in effect, the engine returns
`RebasingRuleMissing`, as before. Issuers that publish rebased base references keep
`published_base_index` (ADR-0013).

## ADR-0016. JGBi are identified by their MoF issue number
Status: Accepted (2026-12-01).
Context: everywhere else the instrument id is the ISIN, read from an official document (ADR-0012
for TIPS). The MoF Japan identifies JGBi by issue number only, in its coefficient files and auction
pages, in English and in Japanese. No free official source of JGBi ISINs was found. The JPX code
database is paid.
Decision: a JGBi instrument id is `JGBI-` followed by the three-digit MoF issue number, for
example `JGBI-029` for issue 29. validate.py accepts this form only for the `JGBI` family. If an
official free ISIN source appears, the ids move to ISINs in one change.

## ADR-0017. Scope of v0.1.0
Status: Accepted (2026-12-03, project owner).
Context: v0.1.0 must promise only what the code proves. Its data must come from official sources
that a program can download, so that a user never fetches a file by hand. AFT and the UK DMO refuse
automated clients. No automatic source gives the date on which a fixing was first published. No
shipped convention is of kind swap.
Decision: data collection is automatic only. The following leave v0.1.0.
- `as_of` queries, the `LatestAsOf` policy and the `FixingNotYetPublished` error leave the API,
  because no automatic source gives publication dates. The `FirstPublication` policy stays. It is
  attested by archives that download automatically, from the Finanzagentur and Fiscal Data.
- `fixing_for_swap` leaves the API, because no convention feeds it (ADR-0014).
- Old-style gilts with an 8-month lag are deferred. Their convention file is removed. No
  automatic source gives their ISINs, no golden data covers them, and their index rounding, ratio
  rounding and floor are `UNVERIFIED`.
- The AFT golden files for OAT€i and OATi and the DMO golden files for gilts stay in the repository
  as frozen snapshots of 2026-12-01. They are never refreshed and never shipped in the wheel.
  A change in those issuers' figures after that date would go unnoticed.
- INSEE BDM alone feeds `FRCPI_XT`. The 336 rows once taken from an AFT file now carry
  `source_key = insee-bdm-<idbank>`. On each of those months the BDM served the same value on
  2026-12-01, so values, vintages and revisions are unchanged.
- The wheel ships definitions only. These are indices, conventions, instruments, calendars and
  sources. `iice fetch all` downloads the fixings and the golden files that can be fetched
  automatically into a user data directory.
Consequences: the API loses three names and one function in 0.1.0, before any release depends on
them. A later version can bring `as_of` back if an automatic source of publication dates appears,
and the 8-month gilts if an official list of their ISINs can be downloaded.

## ADR-0018. The base-2005 era of the HICPxT bonds is refused
Status: Accepted (2026-12-07, project owner).
Context: the store holds HICPxT in 2015=100 and 2025=100 only, from the Eurostat API. DBR€i, BTP€i,
SPGB€i and OAT€i computed on 2005=100 until their 2016 switch. The conventions named no
earlier switch, so the engine computed those dates in base 2015 and returned a figure that is not
the issuer's: ES00000126A4 on 2015-06-15 gave 1.00163, and the Tesoro publishes 1.00213.
Decision: `HICPXT_EA` names the base 2005=100, with no series, and each convention switches from
it on the issuer's date (SPGB and OAT€i 2016-03-02, DBR and BTP 2016-03-01). Earlier dates need 2005=100
fixings, so the engine raises `MissingFixing` instead of guessing. A switch may cite its own source,
because the note of one rebasing does not document another.
Consequences: a user gets an error, not a wrong figure, before 2016. Computing that era would need
2005=100 fixings with first publications and the issuers' base-2005 base references; it is left to a
later version.

## ADR-0019. The wheel does not ship the BTP€i instrument definitions
Status: Accepted (2026-12-09, project owner).
Context: the 20 `instruments/IT*.toml` hold base references that `iice.golden.mef` transcribes
from the MEF coefficient CSV files. The MEF page grants no reuse explicitly and asks for written
permission for profit use, so their reuse is UNVERIFIED (docs/DATA_LICENCES.md). ADR-0017 keeps
every other file of UNVERIFIED reuse out of the wheel.
Decision: the wheel leaves out `instruments/IT*.toml`. `iice fetch mef` writes them into the data
directory from the same CSV files as the MEF golden data, as the user's own download. The
repository and the sdist keep them, like the AFT and DMO golden files.
Consequences: after `pip install`, BTP€i queries fail with `UnknownInstrument` until `iice fetch mef`
(or `fetch all`) has run. A new BTP€i reaches users with the next fetch, without a release. If the
Dipartimento del Tesoro grants written permission, the definitions can ship again.


## ADR-0020. The HICPxT release calendar and fixing publication times live in iice
Status: Accepted (2026-12-10, project owner).
Context: inflation-trading-model (itm) and hicp-swap-commodities each keep their own HICPxT release
calendar. itm's `data/release_calendar.csv` holds verified euro-area flash and final dates for
2017-08..2025-11, by day only, with the Eurostat release page of each row; itm adds 11:00 Paris time
in code. Here, `calendars/publication/HICPXT_EA.csv` holds finals only, 2024-12..2027-11, with no
time, and `published_on` is empty in every fixings file (ADR-0017). Where both calendars date a
final (2024-12..2025-11), they agree.
Decision:
- `calendars/publication/HICPXT_EA.csv` is the HICPxT release calendar for every consumer. It has
  one row per (ref_month, release), release `flash` or `final`, from 2017-08. Rows 2017-08..2024-11
  come from itm's verified EA rows; rows from 2024-12 come from the Eurostat events feed, which
  also dates the 2025-12 flash that itm lacks.
- `in_flash = true` on HICPXT_EA. The flag now means that the calendar records Eurostat's
  euro-area flash release for the month. That release publishes no HICPxT figure, but HICPxT
  products trade on it.
- Times are UTC: `release_time` is HH:MM in UTC and `tz` is `UTC`. Eurostat releases euro
  indicators at 11:00 Luxembourg time, which is 10:00 UTC in winter and 09:00 UTC in summer. The
  rule is itm's. The Eurostat API confirms it on one release day (`LAST UPDATE` 18/11/26 11:00:00,
  `iice.ingest.eurostat`). No row attests its own time.
- Every publication calendar gets a last column, `source_url`, for the page that attests the
  row. It may be empty when the feed in `source_key` is the only source.
- `write_publication` merges with the file it replaces. A (ref_month, release) that the build does
  not produce keeps its row, so the weekly rebuild from the feed window never drops history.
- `published_on` in a fixings file is a date or a UTC instant `YYYY-MM-DDTHH:MM:SSZ`. On a
  HICPXT_EA row from 2017-08, it is the instant of the month's final release, when the row holds
  the value that release published: vintage `final`, revision 0, in the base in force at the
  release. Revised rows and the 2025=100 back-cast of 2017-08..2025-12 stay empty: no verified
  source gives their publication date, and the final's instant would date them too early. For a
  backtest, a wrong date is worse than an empty one. The back-cast may get its own date in
  February 2026 once a verifiable source states it. The engine keeps the date part.
  Amended on 2026-12-28 by ADR-0026: it also keeps the UTC instant.
Consequences: other repositories read one versioned file, with no calendar of their own. The time
is a rule, not a per-row fact. A release Eurostat moves to another hour would be wrong until a
source per row exists.

## ADR-0021. FRCPI_XT fixings carry the instant of the INSEE release that first published them
Status: Proposed (2026-12-14).
Context: OATi are indexed on FRCPI_XT (ADR-0017), and a French linker curve or backtest needs to
know when each value became public. `published_on` was empty on every FRCPI_XT row: `DATE_JO` is the
Journal officiel date, two days or so after the INSEE release. The INSEE BDM SDMX service, read with
`?includeHistory=true`, returns one DataSet per version of a series, stamped `validFromDate` in
Paris time with no offset: « 2026-11-13T08:45:00 » for October 2026, which bulletin IR n° 271 says
« Paru le 13/11/2026 », and INSEE announces its CPI releases « à 8h45 ».
Decision:
- `iice.ingest.insee` also fetches `<idbank>_history.xml` (the same URL with `includeHistory=true`)
  for the base 2015 and base 2025 series. The base 1998 series has no version history.
- A month is dated by the version that appended it, when that version is stamped 08:45, adds that
  month only, as the month after the previous version's last, with OBS_QUAL DEF. `published_on` is
  that instant in UTC, `YYYY-MM-DDTHH:MM:SSZ` (ADR-0020), on the row that holds the value the
  version served: vintage `final`, revision 0, equal value. Any other row stays empty.
- So every first publication from 2017-06 is dated. Base 2015 history starts with a bulk load on
  2017-05-16 and May 2017 loaded on 2017-06-19 at 14:27, which is not a release time. The 2025=100
  back-cast came in one bulk version on 2026-02-03 and stays empty, like the HICPxT back-cast.
- The build fills an empty `published_on` of a stored row; it never changes a value or a filled
  date.
Consequences: each FRCPI_XT date has its own official source, unlike the HICPxT rule of ADR-0020.
Months before 2017-06 stay empty until another verifiable source dates them (plan item K2).

## ADR-0022. HICPxT release calendar and publication times from 2016-01
Status: Accepted (2026-12-14).
Context: ADR-0020 dated HICPxT first publications from 2017-08 only, the months itm's verified
calendar covers, which leaves hsc's long backtests without point-in-time dates. Eurostat published
HICP in base 2015=100 from the January 2016 data on (link month 2015-12, `mef-rebase-2015`); the
store has no 2005=100 series. So the rows of 1999-12..2015-12 are a base-2015 back-cast, released in
February 2016, and their `eurostat-hicp-api` values are today's vintage, not the 2016 one.
Decision:
- `calendars/publication/HICPXT_EA.csv` starts at 2016-01. Each flash and final of 2016-01..2017-07
  cites its Eurostat release page, found with itm's method (`scripts/build_release_calendar.py`,
  `find_release`): the page `2-DDMMYYYY-xx` exists and its title is an HICP release title. In 2016
  Eurostat titled the final « Annual inflation ... in both euro area and EU » (2-14042016-ap), which
  itm's pattern « Annual inflation ... in the euro area » misses, so that title counts as a final
  too. The time is ADR-0020's rule, 11:00 Luxembourg time written in UTC.
- `published_on` of the base 2015 first publications of 2016-01..2017-07 (vintage `final`,
  revision 0, `finanzagentur-archiv-bj2015`) is the instant of the month's final, as in ADR-0020.
- The base in force before 2016-01 is 2005=100, so no stored row before 2016-01 is a first
  publication: they all stay empty, as do revisions and the 2025=100 back-cast.
- The one row before 2016-01 that could be dated is 2015-12 in base 2015, `finanzagentur-archiv-bj2015`:
  100.16, the first base-2015 value of the rebasing link month (Eurostat serves 100.01 today). It
  would carry 2016-02-25T10:00:00Z if a Eurostat page attested that the back-cast came out with the
  January 2016 final. No such page has been found, so it stays empty.
Consequences: every first publication the store holds is dated. Older months need a 2005=100
series, or a dated vintage of the back-cast, before they can carry a date.

## ADR-0023. A desk's own swap curve projects index levels, and a projected level is not a fixing
Status: Accepted (2026-12-16).
Context: the engine stops at the last published fixing and raises `MissingFixing` after it. A desk that
owns zero-coupon inflation swap quotes wants the same computation on later dates. Its quotes are
confidential and this repository holds none. The 2008 ISDA definitions are still paywalled, so iice still
states no swap lag or interpolation (ADR-0014). The projection needs powers, ln and exp, and the core has
exact rationals only (ADR-0002).
Two shapes were compared for the place where a projected level lives.
- A. A row with a new vintage `projected` in the `FixingStore`, which Python injects, and a flag in
  `FixingQuery` to ask for it. It changes the vintages, the query, every policy of `get`, `rows` and the
  size of the store. One reader that forgets the flag returns a projection as a first publication.
- B. A `Projection` beside the store: index, base, first month, one decimal per month, and a text for the
  trace. Only `Engine::fixing` reads it, after the store has answered `MissingFixing`.

Writing the rows into a temporary data directory was rejected at once. It copies the desk's data to disk,
and the rows would need a published vintage.
Decision: B, the smaller one. The store, its policies and the fixings schema do not change.
- `Engine.from_data_dir(swap_curve=...)` and `iice explain --curve` read one local CSV. `verify-golden`,
  `fetch` and `status` take no curve.
- `iice.swap_curve` computes in `Decimal` and hands the core one value per month, rounded to 6 decimals.
  I(base + 12n) = I(base) x (1 + s_n)^n, where I(base) is the first publication in the current base of the
  index. The index is log-linear in months between points. The first segment starts at the last available
  first publication (ADR-0026).
- A published fixing always wins. Published means held by the store: with old data the curve also replaces
  a fixing that is already out, and iice cannot see it. The trace therefore says « no published fixing in
  the data directory », and the README asks the desk to fetch first. A month after the last maturity is a
  `MissingFixing` that names the last projected month. There is no seasonality, so a month that is not on
  a curve point is off by the seasonal pattern of the index. The trace says so on each projected line.
- `Result.projected`, the vintage `projected` in the trace and « (projected) » on the first line of
  `iice explain` mark a value that reads at least one projected level.
- The desk declares its base month. A start that is interpolated between two months cannot be written as a
  base month, so a full date there is refused. A `USCPI_U_NSA` curve is refused too, because US CPI swaps
  usually have such a start. That refusal is a precaution of the project owner, not a sourced convention. For
  any other index iice cannot check the terms of the swaps, and the README asks the desk to.
- The file is only read. An error names the file, the line and the column, and never repeats a cell.
Consequences: `eng.fixings` never returns a projection, and no data directory can hold one, because the CSV
loader refuses the vintage `projected`. hicp-swap-commodities, which copies the fixings file and keeps its
`final` rows, can never read one. One engine holds one curve, so one index. Seasonality, several curves and
interpolated starts need a new decision.

## ADR-0024. An online fetch dates the HICPxT final just released, and nothing else does
Status: Accepted (2026-12-22).
Context: ADR-0020 says what `published_on` means on a HICPXT_EA row, but the ingestion never filled it,
so each new final entered undated. A stored date is never corrected, and Eurostat may move a release:
a planned date read from a file on disk can be wrong.
Decision:
- `iice.ingest.eurostat` dates a row only during an online fetch, from the two series and the events
  feed that this fetch received. `--offline` neither writes nor changes a date.
- The proof is `LAST UPDATE`: both series must have been last updated at the exact release of the
  month's final in the feed (17/12/26 11:00:00 for November 2026). The values served are then those the
  release published. The row must hold that value, in the base in force, with no revision stored since.
  `LAST UPDATE` names no month, so only the newest month can be dated, when it is the same in both
  series and the feed has exactly one final for it, alone on its day, in the following month.
- A value flagged estimated, forecast, imputed or provisional is not stored as a final.
Consequences: only the newest final can be dated, until Eurostat next updates the dataset. A final first
fetched later stays empty, and the publication time test reports it. A store built from nothing has at
most its newest final dated; the dates of 2016-01..2026-10 are in the repository's file,
which the wheel does not ship (ADR-0017).

## ADR-0025. Confirm each holiday removal before rebuilding business calendars
Status: Accepted (2026-12-24).

A publisher can drop older years or change the page layout. In either case a parser can return
a plausible list that silently turns a holiday into a business day.

Keep dates before the new window. Within it, accept additions and updated names or citations.
If a saved date disappears, past or future, check all removals before writing any calendar.
Only `python -m iice.calendars build` accepts `--confirm-removal CALENDAR:YYYY-MM-DD`, once
per missing date. A move requires confirmation of the original date. Unused confirmations fail.
The weekly fetch keeps the previous calendar files and reports a failure for review.

For a new year there may be no saved dates to compare. Require each regular U.S. SIFMA holiday
by name, including Juneteenth from 2022. Check New Year's Day separately. When November 11
falls on Saturday, Veterans Day may have a blank date. When Juneteenth, Independence Day
or Christmas falls on Saturday, SIFMA supplies the observed Friday. For these closures,
the parser checks only that a date is present, falls on a weekday and matches the written
day of the week. It does not verify that SIFMA listed the correct Friday.
Good Friday may have a blank date only if the “Early Close” notice names that year's Good
Friday, two days before Easter. A Thursday early close does not cover Friday.
A change to this list or to a required name calls for a review of the source and parser.

## ADR-0026. Preserve publication times and require the original fixing
Status: Accepted (2026-12-28).

A date alone cannot tell a caller whether a release preceded a trade on the same day.
Keep the validated UTC string from the fixing file in an optional C++ `Fixing::published_at`
and expose it as an aware Python `datetime`. This extends ADR-0020 without changing the CSV.
A missing time stays unknown, even when the publication date is known. The store still selects
by vintage, revision, date and publisher. The trace and `published_on` still use dates.

Under `FirstPublication`, take revision 0 of a provisional or final value. A final numbered 1
can follow flash 0 from the same publisher. A revised value proves publication but cannot
supply the original. Neither a substitute nor a projection can fill that gap. If there are
no regular rows, a substitute from an accepted publisher must itself have revision 0.
A curve may fill empty or flash-only months after the last non-flash row. This boundary
includes substitutes even when the convention rejects the publisher. Both the engine and the
curve builder use the store's full history for the index and base, including releases that
overlap a projection or fall beyond the last maturity. A shared curve uses
the last available first publication of the index as its anchor. If a bond's latest eligible
fixing is an issuer substitute, refuse projected levels for that bond until a regular fixing
can anchor the curve again.
