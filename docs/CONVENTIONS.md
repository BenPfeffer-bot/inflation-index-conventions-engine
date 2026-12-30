# Conventions table

Every value below is backed by a verbatim extract from an official document, or marked
`UNVERIFIED` with the reason. The project policies (`project-policy`, docs/DECISIONS.md) are
the exception. Sources were retrieved on 2026-11-30. "Formula read from image"
means the formula is printed as an image in the official PDF and was read visually or rebuilt
from the published variable definitions and worked examples. Each row says when this applies.

Status meanings:
- `VERIFIED`: extract read in an official document (issuer, debt agency, statistics office,
  central bank, ISDA).
- `UNVERIFIED`: not found, ambiguous, secondary source only, or the site blocks automated access.
  The engine refuses to compute with an `UNVERIFIED` field unless `allow_unverified=True`
  (ADR-0005).

In rounding notation, `T6→R5` means truncate to 6 decimals, then round to 5. "Round" breaks
ties half-up. The UK DMO and MoF Japan state it. For the other families the golden tests settle
it: with half-even, 12,396 golden rows differ (SPEC §13, Q5).

## Sources

The tables below also cite a few keys that this list leaves out. Their documents are in
`data/sources.toml` and in the files of `data/sources/`.

| Key | Document | URL |
|---|---|---|
| `cfr-356` | 31 CFR Part 356 (eCFR, as of 2026-11-25), §356.2, §356.30, App. B §I.B, App. D | https://www.ecfr.gov/current/title-31/subtitle-B/chapter-II/subchapter-A/part-356 |
| `jo-oati-2039` | Arrêté du 6 juin 2023 (OATi 0,55 % 1er mars 2039), JO n° 0134 du 11 juin 2023, authenticated PDF | https://www.legifrance.gouv.fr/jorf/id/JORFTEXT000047664410 |
| `aft-oati-page` | AFT, « OATis key figures » | https://www.aft.gouv.fr/en/oatis-key-figures |
| `aft-oati-coef` | AFT, OATi indexation coefficients up to 1 January 2027 | https://www.aft.gouv.fr/files/medias-aft/3_Dette/3.3_OATi/2026-11_coef_oati-janvier27.xls |
| `aft-oati-histo` | AFT, OATi base-1998 coefficients, 25 July 1998 to 1 March 2016 | https://www.aft.gouv.fr/files/medias-aft/3_Dette/3.3_OATi/coef_oati_histo_1998_2016.xls |
| `aft-oati-rebase-2026` | AFT press release, 18 February 2026, new reference year for the French CPI | https://www.aft.gouv.fr/en/publications/communiques-presse/18-february-2026-new-reference-year-french-consumer-price-index |
| `td-cpi-2601` | TreasuryDirect, Ref CPI and Index Ratios for January 2026 | https://www.treasurydirect.gov/instit/annceresult/tipscpi/2025/CPI_20251218.pdf |
| `treasury-tips-announcement-20261112` | Treasury Offering Announcement, 9-Year 8-Month TIPS (reopening), CUSIP 91282CRE3, 12 Nov 2026 | https://www.treasurydirect.gov/instit/annceresult/press/preanre/2026/A_20261112_4.pdf |
| `fiscaldata-tips-summary` | Fiscal Data, TIPS and CPI Data, table `tips_cpi_data_summary` (dated date, Ref CPI on dated date) | https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/tips_cpi_data_summary |
| `fiscaldata-tips-detail` | Fiscal Data, TIPS and CPI Data, table `tips_cpi_data_detail` (daily Ref CPI and index ratios) | https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/tips_cpi_data_detail |
| `bls-cpi-u-api` | BLS Public Data API v2, series CUUR0000SA0 (CPI-U NSA, U.S. city average, all items) | https://api.bls.gov/publicAPI/v2/timeseries/data/CUUR0000SA0 |
| `dmo-formulae` | UK DMO, Formulae for Calculating Gilt Prices from Yields, 4th ed., 18 Dec 2024 | https://www.dmo.gov.uk/media/334d05fo/yldeqns_v4.pdf |
| `dmo-im-2026` | UK DMO, Information Memorandum, 10 Mar 2026 | https://www.dmo.gov.uk/media/zj2p0lab/infmemadd100326.pdf |
| `dmo-prosp-2031` | UK DMO, prospectus 0⅛% IL Treasury Gilt 2031 (auction 1 Jul 2026) | https://www.dmo.gov.uk/media/qd2kimrk/prosp240626a.pdf |
| `hmt-rpi-2020` | HMT/UKSA response on RPI reform, 25 Nov 2020 | https://assets.publishing.service.gov.uk/government/uploads/system/uploads/attachment_data/file/938008/RPI_Response_FINAL_VERSION_.pdf |
| `dmo-d10c` | UK DMO, report D10C « Index Ratio Data for Index-linked Gilts with a 3-month Indexation Lag » (XML, data date 1 Dec 2026, saved by hand because the site refuses automated clients) | https://www.dmo.gov.uk/data/ExportReport?reportCode=D10C |
| `dmo-d4o` | UK DMO, report D4O « RPI Data » (XLS, January 2026, saved by hand) | https://www.dmo.gov.uk/data/ExportReport?reportCode=D4O |
| `ons-rpi-chaw` | ONS, time series CHAW « RPI All Items Index: Jan 1987=100 » (dataset MM23), CSV | https://www.ons.gov.uk/generator?format=csv&uri=/economy/inflationandpriceindices/timeseries/chaw/mm23 |
| `ons-rpi-revisions` | ONS, revisions and correction of errors policies for consumer price inflation statistics (December 2025) | https://www.ons.gov.uk/economy/inflationandpriceindices/articles/revisionsandcorrectionoferrorspoliciesforconsumerpriceinflationstatistics/december2025 |
| `mof-jgbi` | MoF Japan, 10-year JGBi product page | https://www.mof.go.jp/english/policy/jgbs/topics/bond/10year_inflation/index.htm |
| `mof-coef` | MoF Japan, Ref Index and Indexation Coefficient | https://www.mof.go.jp/english/policy/jgbs/topics/bond/10year_inflation/coefficient.htm |
| `mof-notice-77` | 財務省告示第七十七号 (as amended) | https://www.mof.go.jp/jgbs/reference/laws/KO-20040218-0077-14.pdf |
| `statjp-zmi2025` | Statistics Bureau of Japan, Consumer Price Index 2025-base, monthly national CSV (zmi2025aa.csv) | https://www.stat.go.jp/data/cpi/2025/csv/zmi2025aa.csv |
| `statjp-zmi2020` | Statistics Bureau of Japan, Consumer Price Index 2020-base, monthly national CSV (zmi2020aa.csv) | https://www.stat.go.jp/data/cpi/2020/csv/zmi2020aa.csv |
| `statjp-zmi2015` | Statistics Bureau of Japan, Consumer Price Index 2015-base, monthly national CSV (zmi2015aa.csv) | https://www.stat.go.jp/data/cpi/2015/csv/zmi2015aa.csv |
| `statjp-cpi-results` | Statistics Bureau of Japan, 消費者物価指数 集計結果 (CPI results page) | https://www.stat.go.jp/data/cpi/1.html |
| `mof-notice-22` | 平成29年財務省告示第140号 (2017-05-12): 国債の発行等に関する省令第五条第十一項の規定に基づき発行した利付国債の発行条件等 — 利付国庫債券（物価連動・10年）（第22回）, issued 2017-04-13 | https://www.mof.go.jp/about_mof/act/kokuji_tsuutatsu/kokuji/KO-20170512-0140-14.pdf |
| `mof-notice-23` | 平成30年財務省告示第157号 (2018-06-12): 国債の発行等に関する省令第五条第十一項の規定に基づき発行した利付国債の発行条件等 — 利付国庫債券（物価連動・10年）（第23回）, issued 2018-05-11 | https://www.mof.go.jp/about_mof/act/kokuji_tsuutatsu/kokuji/KO-20180612-0157-14.pdf |
| `mof-notice-24` | 令和元年財務省告示第31号 (2019-06-11): 国債の発行等に関する省令第五条第十一項の規定に基づき発行した利付国債の発行条件等 — 利付国庫債券（物価連動・10年）（第24回）, issued 2019-05-13 | https://www.mof.go.jp/about_mof/act/kokuji_tsuutatsu/kokuji/KO-20190611-0031-14.pdf |
| `mof-notice-25` | 令和2年財務省告示第214号 (2020-09-08): 国債の発行等に関する省令第五条第十一項の規定に基づき発行した利付国債の発行条件等 — 利付国庫債券（物価連動・10年）（第25回）, issued 2020-08-07 | https://www.mof.go.jp/about_mof/act/kokuji_tsuutatsu/kokuji/KO-20200908-214-14.pdf |
| `mof-notice-26` | 令和4年財務省告示第61号 (2022-03-09): 国債の発行等に関する省令第五条第十一項の規定に基づき発行した利付国債の発行条件等 — 利付国庫債券（物価連動・10年）（第26回）, issued 2022-02-09 | https://www.mof.go.jp/about_mof/act/kokuji_tsuutatsu/kokuji/KO-20220309-0061-14.pdf |
| `mof-auction-27` | Ministry of Finance Japan, Auction Result of 10-Year Inflation-Indexed JGBs on February 9, 2023 (issue No.27) | https://www.mof.go.jp/english/policy/jgbs/auction/calendar/eresul/eresul20230209.htm |
| `mof-auction-28` | Ministry of Finance Japan, Auction Result of 10-Year Inflation-Indexed JGBs on 20230523 (issue No.28) | https://www.mof.go.jp/english/policy/jgbs/auction/calendar/eresul/eresul20230523.htm |
| `mof-auction-29` | Ministry of Finance Japan, Auction Result of 10-Year Inflation-Indexed JGBs on 20240520 (issue No.29) | https://www.mof.go.jp/english/policy/jgbs/auction/calendar/eresul/eresul20240520.htm |
| `mof-auction-30` | Ministry of Finance Japan, Auction Result of 10-Year Inflation-Indexed JGBs on 20250522 (issue No.30) | https://www.mof.go.jp/english/policy/jgbs/auction/calendar/eresul/eresul20250522.htm |
| `mof-auction-31` | Ministry of Finance Japan, Auction Result of 10-Year Inflation-Indexed JGBs on 20260501 (issue No.31) | https://www.mof.go.jp/english/policy/jgbs/auction/calendar/eresul/eresul20260501.htm |
| `jo-oatei-2038` | Arrêté du 25 mai 2022, OAT€i 0,10 % 25 juillet 2038 | https://www.legifrance.gouv.fr/jorf/id/JORFTEXT000045836816 |
| `jo-oatei-2026` | Arrêté du 12 juin 2020, OAT€i 0,10 % 1er mars 2026 | https://www.legifrance.gouv.fr/jorf/id/JORFTEXT000041996348 |
| `jo-oatei-2015` | Arrêté du 29 octobre 2004, OAT€i 1,60 % 2015, art. 3 | https://www.legifrance.gouv.fr/jorf/article_jo/JORFARTI000002264600 |
| `aft-oatei-page` | AFT, OAT€is key figures page (opened in a browser because the site blocks automated clients) | https://www.aft.gouv.fr/en/oateuroi-key-figures |
| `aft-oatei-coef` | AFT, OAT€i indexation coefficients up to 1 Jan 2027 (XLSX, linked from `aft-oatei-page`) | https://www.aft.gouv.fr/en/oateuroi-key-figures |
| `aft-oatei-ipch` | AFT, long series of first-published HICP indices (XLSX, source Euroclear, linked from `aft-oatei-page`) | https://www.aft.gouv.fr/en/oateuroi-key-figures |
| `mef-decree-101633` | MEF, decree 101633 of 19 December 2022, art. 16, pp. 10–12 | https://www.dt.mef.gov.it/export/sites/sitodt/modules/documenti_it/debito_pubblico/normativa_spalla_destra/Decreto-di-massima-per-le-aste-dei-Titoli-di-Stato-del-19.12.2022-n.-0101633-e-s.m.i.pdf |
| `mef-btpei` | MEF Dipartimento del Tesoro, BTP€i page, §2.1–2.5 | https://www.dt.mef.gov.it/it/debito_pubblico/titoli_di_stato/quali_sono_titoli/btpei/ |
| `mef-rebase-2025` | MEF, Nota sul ribasamento dell'indice IAPC 2025=100 | https://www.dt.mef.gov.it/export/sites/sitodt/modules/documenti_it/debito_pubblico/coefficienti_indicizzazione/BTPi-Nota-sul-ribasamento-dellIndice-IAPC-2025100.pdf |
| `bund-ilb-2015` | Finanzagentur, Emissionsbedingungen ILB, 2 Jun 2015 | https://www.deutsche-finanzagentur.de/fileadmin/user_upload/Institutionelle-investoren/emissionsbedingungen/de/Emissionsbedingungen_ILB_2015_dt.pdf |
| `bund-ilb-page` | Finanzagentur, inflation-linked Bunds page | https://www.deutsche-finanzagentur.de/de/institutionelle-investoren/bundeswertpapiere/bundeswertpapierarten/inflationsindexierte-bundeswertpapiere/ |
| `boe-es-2036` | Orden ECM/1019/2024 (BOE-A-2024-19284), ES 1,15 % 2036 | https://boe.es/boe/dias/2024/09/25/pdfs/BOE-A-2024-19284.pdf |
| `bde-1432` | Banco de España, Comunicación 32/14 | https://www.bde.es/f/webbde/INF/MenuVertical/MercadoDeDeudaPublica/Comunicaciones/2014/comu1432.pdf |
| `tesoro-emisiones-indexadas` | Tesoro Público, page « Emisiones indexadas » (links to the coefficient files, the general characteristics and the rebasing note) | https://www.tesoro.es/deuda-publica/valores-del-tesoro/emisiones-indexadas |
| `tesoro-bonos-indexados` | Tesoro Público, Características Generales de los Bonos y Obligaciones del Estado indexados a la inflación europea (BonosIndexados.pdf, 2 pages) | https://www.tesoro.es/documents/d/tesoro/bonosindexados-pdf |
| `tesoro-rebase-2025` | Tesoro Público, Bonos y Obligaciones del Estado indexados a la inflación europea. Cambio de base en el IPCA (2025=100) (20260211_HIPC nota web.pdf, 1 page) | https://www.tesoro.es/documents/d/tesoro/20260211_hipc-nota-web-pdf |
| `tesoro-coef-b2025` | Tesoro Público, Coeficientes de Indexación (coef_index.xlsx), base 2025=100, daily 2014-11-30 to 2027-01-01, 8 bonds in life | https://www.tesoro.es/documents/d/tesoro/coef_index-xlsx |
| `tesoro-coef-b2015` | Tesoro Público, Serie Histórica Base 2015 (Serie_historica_B2015_coef_index.xlsx), daily 2014-05-01 to 2026-03-01, 12 bonds | https://www.tesoro.es/documents/d/tesoro/serie_historica_b2015_coef_index-xlsx |
| `tesoro-coef-b2005` | Tesoro Público, Serie Histórica Base 2005 (Serie_historica_B2005_coef_index.xlsx), until 2016-03-01, 3 bonds | https://www.tesoro.es/documents/d/tesoro/serie_historica_b2005_coef_index-xlsx |
| `ons-cpih-l522` | Office for National Statistics, time series L522 « CPIH INDEX 00: ALL ITEMS 2015=100 » (dataset MM23, unit « Index, base year = 100 »), CSV | https://www.ons.gov.uk/generator?format=csv&uri=/economy/inflationandpriceindices/timeseries/l522/mm23 |
| `ons-cpih-revisions` | Office for National Statistics, Revisions and correction of errors policies for consumer price inflation statistics (December 2025) | https://www.ons.gov.uk/economy/inflationandpriceindices/articles/revisionsandcorrectionoferrorspoliciesforconsumerpriceinflationstatistics/december2025 |
| `isda-rebase-2026` | ISDA MPN, inflation rebasing guidance, rev. 12 Mar 2026 | https://www.isda.org/a/pECgE/Inflation-Rebasing-Market-Guidance-022626.pdf |
| `isda-rescale-2016` | ISDA market guidance, rescaling FR CPIxT / EU HICPxT, 4 Mar 2016 | https://www.isda.org/a/XS7gE/ISDA-Market-Guidance-for-Rescaling-FR-CPIxT-EU-HICPxT-IT-CPI-UK-HICP-and-NLG-CPI-030416.pdf |
| `isda-cpiu-2023` | ISDA guidance, delayed publication of Sep 2023 CPI-U | https://www.isda.org/a/j07gE/ISDA-Guidance-for-Delayed-Publication-of-CPI-U-Published-Guidance.pdf |
| `isda-cpiu-2025` | ISDA MPN, initial reference index for new CPI-U trades, 25 Nov 2025 | https://www.isda.org/a/RARgE/CPI-U_Fixing_Market_Practice_Notice_25-11-2025.pdf |

## Summary

| Family | Index | Lag | Interpolation (anchor) | Ref index rounding | Ratio rounding | Principal floor | Revised fixing | Status |
|---|---|---|---|---|---|---|---|---|
| OAT€i | HICPxT EA | 3m (m-3 → m-2) | daily linear (1st), (nj-1)/NJm | T6→R5 | T6→R5 | yes (≥ 1 €) | first publication | VERIFIED; coupon floor UNVERIFIED (not used); index ratios computed from **2 Mar 2026** only (base references in 2025=100); reference indices computed from 2 Mar 2016; base-2005 period (before 2 Mar 2016) refused |
| OATi | FR CPI ex tobacco (France, final) | 3m | daily linear (1st), (nj-1)/NJm | T6→R5 | T6→R5 | yes (≥ 1 €) | final index | VERIFIED; coupon floor UNVERIFIED (not used); no base-2015 base references published, so index ratios from 2 Mar 2016 to 1 Mar 2026 are refused |
| BTP€i | HICPxT EA | 3m | daily linear (1st), (d-1)/gg | T6→R5 | T6→R5 | yes (CI < 1) | pre-revision index | VERIFIED; coupon floor UNVERIFIED (not used); switch to 2025=100 on **1 Mar 2026**; base-2005 period (before 1 Mar 2016) refused |
| DBR€i/OBL€i | HICPxT EA (unrevised) | 3m | daily linear (1st), (d-1)/D | T6→R5 | T6→R5 | yes | first publication | VERIFIED; base-2005 period (before 1 Mar 2016) refused |
| SPGB€i | HICPxT EA | 3m | daily linear (1st), (d-1)/dd | T6→R5 | T6→R5 | yes (CI < 1) | revisions ignored | VERIFIED; switch to 2025=100 on **2 Mar 2026**; base-2005 period (before 2 Mar 2016) refused |
| US TIPS | CPI-U NSA | 3m | daily linear (1st), (t-1)/D | T6→R5 | T6→R5 | yes (par) | first publication (unrevised CPI) | VERIFIED; Oct 2025 = Treasury substitute 325.604 (from Fiscal Data) |
| UK IL gilt, 3m | RPI | 3m | daily linear (1st), (t-1)/D | R5 half-up | R5 half-up | **no** | first publication (RPI never revised) | VERIFIED; ratio on the rounded reference (ADR-0011) |
| UK IL gilt, 8m | RPI | 8m | none, monthly | UNVERIFIED | UNVERIFIED | UNVERIFIED | first publication (cash flows) | partly UNVERIFIED; no instrument (no ISIN in the files received) |
| JGBi | JP CPI ex fresh food | 3m | daily linear (**10th**) | R3 | R5 | issued ≥ 2013 only | UNVERIFIED | VERIFIED except revised fixing; base references chained over CPI rebasings (ADR-0015); ids are MoF issue numbers (ADR-0016) |
| ZC swap EUR HICPxT | HICPxT EA | UNVERIFIED | UNVERIFIED | rebasing: 10 dp (ISDA example), 5 dp (LCH/Eurex) | UNVERIFIED | n/a | UNVERIFIED | 2008 ISDA Definitions are paywalled |
| ZC swap FRCPI | FR CPI ex tobacco | UNVERIFIED | UNVERIFIED | as above | UNVERIFIED | n/a | UNVERIFIED | same |
| ZC swap US CPI | CPI-U NSA | UNVERIFIED | UNVERIFIED | 5 dp half-up (§1.13(a)(ii), quoted by ISDA) | 10 dp (§1.13(a)(iii)) | n/a | non-revised index | lag/interpolation UNVERIFIED |
| ZC swap UK RPI | RPI | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | n/a | UNVERIFIED | all UNVERIFIED |

## OAT€i (France, AFT)

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index | HICPxT euro area, first Eurostat publication | `jo-oatei-2015` art. 3; `jo-oatei-2038` art. 3 | « l'indice harmonisé des prix à la consommation, hors tabac, de la zone euro du mois m - 3 » / « est le premier publié par EUROSTAT, quelles que soient les révisions ultérieures possibles. » | VERIFIED |
| Lag | ref on 1st of m = index of m-3 | `jo-oatei-2015` art. 3 | « la référence quotidienne d'inflation applicable au premier jour d'un mois m est l'indice harmonisé [...] du mois m - 3 » | VERIFIED |
| Interpolation | daily linear between m-3 and m-2 | `jo-oatei-2015` art. 3 | « calculée par interpolation linéaire entre l'indice [...] du mois m - 3 et l'indice [...] du mois m - 2 » | VERIFIED |
| Formula | Réf = IPCH(m-3) + (nj-1)/NJm × (IPCH(m-2) − IPCH(m-3)) | `jo-oatei-2038` art. 3, authenticated JO no. 0125 of 31 May 2022 (formula read from image) | « NJm : nombre de jours du mois m ; nj : numéro du jour du mois » | VERIFIED |
| Ratio inputs | rounded reference divided by the base reference | `jo-oatei-2038` art. 4; settled by AFT figures (ADR-0011), where the 17 discriminating rows all favour `rounded_ref` | « CI = Coefficient d'indexation_date de règlement = Référence d'inflation_date de règlement / Référence de base » | VERIFIED |
| Ref index rounding | T6→R5 | `jo-oatei-2038` art. 3 | « arrondie au plus près à cinq décimales, après avoir tronqué le résultat de la formule ci-dessus à la sixième décimale. » | VERIFIED |
| Index ratio | ref(settlement) / ref at first-issue dated date | `jo-oatei-2038` art. 4 | « la référence de base est la référence quotidienne d'inflation à la date de jouissance de l'OAT lors de sa première émission » | VERIFIED |
| Ratio rounding | T6→R5 | `jo-oatei-2038` art. 4 | « arrondi au plus près à cinq décimales [...] après avoir tronqué le résultat de la formule ci-dessus à la sixième décimale. » | VERIFIED |
| Principal floor | redemption ≥ 1 € per 1 € nominal | `jo-oatei-2038` art. 1 | « en tout état de cause, pour un montant au moins égal à 1 €. » | VERIFIED |
| Coupon floor | none stated | `jo-oatei-2038` art. 2 | — | UNVERIFIED (inferred from silence) |
| Missing fixing | substitute index if not published by the end of the following month. The formula is an image | `jo-oatei-2038`, `jo-oatei-2015` art. 3 | « Dans le cas où l'indice d'un mois n'est pas publié à la fin du mois suivant, il est retenu un indice de substitution » | trigger VERIFIED, formula UNVERIFIED |
| Rebasing rule | chain so the ratio's normal evolution is unchanged | `jo-oatei-2038` art. 6 | « s'effectue de manière à ne pas modifier l'évolution normale du coefficient d'indexation. » | VERIFIED |
| Switch 2005→2015 | base 2015 from 2 Mar 2016. The base-2005 coefficients run until 1 Mar 2016. Earlier dates need 2005=100 fixings, which the store does not hold, so the engine refuses them | `aft-oatei-coef-2005` | file title « Base 2005 indexation coefficients since 25 July 2001 to 1 March 2016 » | VERIFIED |
| Rebasing 2015→2025 | key 100.61/128.89; coefficients up to 1 Mar 2026 unchanged, new base from 2 Mar 2026; base reference published restated in 2025=100 | `aft-oatei-page` | « The new base only applies to the coefficients calculated from 2 March 2026 onwards. » | VERIFIED |
| First-publication fixings | the AFT publishes the HICPxT series it uses (first Eurostat publications) | `aft-oatei-page`, `aft-oatei-ipch` | « we use the first indices published by Eurostat to calculate the indexation coefficients, independently of subsequent statistical revisions » | VERIFIED; matches our revision-0 fixings on 131 of 132 months (see ADR-0010 note) |
| Golden coverage | 4,286 AFT values exact (13 bonds, 2026-03-01 to 2027-01-01). Left out of the current file: 8,985 reference values restated before 2026-03-01, 42,965 index ratios in base 2015 (no base-2015 base reference, so the engine refuses those dates) and 2,192 cells of the 0.10 % 2026-03-01, which matured before the ECB list date and has no ISIN | `aft-oatei-coef` | — | — |

## OATi (France, INSEE CPI ex tobacco)

The values below were read in the authenticated JO PDF of the arrêté of 6 June 2023 that creates
the OATi 0.55% 1 March 2039 (`jo-oati-2039`, JORFTEXT000047664410, art. 1 and 3 to 5). The dated
dates come from 8 other creation arrêtés (`jo-oati-creations`). The formulas are images in the JO
and were read visually.

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index | CPI ex tobacco, all households, France including overseas departments, final index | `jo-oati-2039` art. 3 | « l'IPC est l'indice définitif des prix à la consommation, hors tabac, pour l'ensemble des ménages, France entière (métropole et DOM) » | VERIFIED. INSEE series 011814056 (base 2025), 001763852 (2015), 000641194 (1998). On 2026-12-01 the metropolitan series differed from the AFT figures on every discriminating month (ADR-0011) |
| Lag | Ref on 1st of M = CPI of M-3 | `jo-oati-2039` art. 3 | « la référence quotidienne d'inflation applicable au premier jour d'un mois m est l'indice des prix à la consommation du mois m-3 » | VERIFIED |
| Formula | IPC_m-3 + (nj−1)/NJ_m × (IPC_m-2 − IPC_m-3) | `jo-oati-2039` art. 3 | « NJm : nombre de jours du mois m ; nj : numéro du jour du mois » | VERIFIED (formula read from image) |
| Ref index rounding | T6→R5 | `jo-oati-2039` art. 3 | « arrondie au plus près à cinq décimales, après avoir tronqué le résultat de la formule ci-dessus à la sixième décimale » | VERIFIED |
| Ratio rounding | T6→R5 | `jo-oati-2039` art. 4 | « arrondi à cinq décimales après avoir tronqué le résultat de la formule ci-dessus à la sixième décimale » | VERIFIED |
| Ratio inputs | rounded reference / base reference | `jo-oati-2039` art. 4 | « Référence d'inflation_date de règlement / Référence de base » | VERIFIED (ADR-0011, 24 discriminating rows out of 11,462, all favour rounded_ref) |
| Principal floor | at least 1 € per 1 € of nominal at maturity | `jo-oati-2039` art. 1 | « et en tout état de cause, pour un montant au moins égal à 1 euro. » | VERIFIED |
| Coupon floor | none stated | `jo-oati-2039` art. 1 | coupon « appliqué au nominal multiplié par le coefficient d'indexation » | UNVERIFIED (silence of the text; not used in computations) |
| Fixing | final index; provisional index or 12-month trend as substitute | `jo-oati-2039` art. 3 | « indice définitif » | VERIFIED (`fixing_policy = Final`; substitutes are not computed, ADR-0007) |
| Rebasing rule | key = December CPI new base / December CPI old base | `jo-oati-2039` art. 5 | « la transition entre 2 mois dont les indices sont calculés sur des bases différentes s'effectue sur l'indice des prix à la consommation du mois de décembre de la dernière année commune de publication calculé selon les deux bases » | VERIFIED |
| Switch 2015→2025 | 2 Mar 2026, key 99.95/119.76 | `aft-oati-rebase-2026` | « Price references on base 2025 are used from the coefficients of 2 March 2026 onwards. » | VERIFIED |
| Switch 1998→2015 | 2 Mar 2016, key 100.04/126.03 (December 2015 in both bases, INSEE BDM) | `jo-oati-2039` art. 5; `aft-oati-histo` | historical file « since 25 July 1998 to 01 March 2016 » | VERIFIED rule. The AFT notice of 2016 is no longer online, so the date comes from the AFT files |
| Base references | published in base 1998 (historical file) and base 2025 (current file); **not in base 2015** | `aft-oati-histo`, `aft-oati-coef` | — | the engine refuses to compute OATi in base 2015 (2016-03-02 to 2026-03-01) |
| Golden coverage | 17,841 AFT values exact: 16,005 from the base-1998 file (1999-07-25 to 2016-03-01) and 1,836 from the current file (2026-03-02 to 2027-01-01). Left out: 10,082 reference values and 18,486 index ratios in base 2015 (2016-03-02 to 2026-03-01, refused by the engine), 365 reference values on days with no live bond with an ISIN, and 9,648 index ratios of bonds without an ISIN | `aft-oati-histo`; `aft-oati-coef` | — | — |

## BTP€i (Italy, MEF)

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index | HICPxT euro area (Eurostat) | `mef-btpei` §2.1 | « Indice Armonizzato dei Prezzi al Consumo dell'Area euro – con esclusione del tabacco » | VERIFIED |
| Lag | m-3 and m-2 | `mef-btpei` §2.2 | « IE m-3 è l'Indice Eurostat che precede di 3 mesi [...] IE m-2 [...] di 2 mesi » | VERIFIED |
| Formula | IR(d,m) = IE(m-3) + (d-1)/gg × (IE(m-2) − IE(m-3)) | `mef-btpei` §2.2 | « IR d,m = IE m-3 + d - 1 / gg * (IE m-2 - IE m-3 ) » (the HTML lost the parentheses; the reading is consistent with the constant daily step in the MEF CSV) | VERIFIED |
| Day count | gg = actual days of month m | `mef-btpei` §2.2 | « gg è il numero di giorni effettivi del mese m. » | VERIFIED |
| Ref index rounding | T6→R5 | `mef-btpei` §2.2 | « troncato alla sesta cifra decimale e arrotondato alla quinta. » | VERIFIED |
| Index ratio | IR / IR at dated date (godimento) | `mef-btpei` §2.1 | « per inflazione base si intende il valore dell'inflazione di riferimento alla data di godimento del titolo. » | VERIFIED |
| Ratio rounding | T6→R5 | `mef-btpei` §2.1 | « troncato alla sesta cifra decimale e arrotondato alla quinta. » | VERIFIED |
| Principal floor | par if CI < 1 at maturity (early redemption: ≤ 1) | `mef-btpei` §2.5 | « Qualora il valore del coefficiente [...] sia minore dell'unità, l'importo del capitale da rimborsare sarà pari al valore nominale » | VERIFIED |
| Coupon floor | none stated | `mef-btpei` | — | UNVERIFIED |
| Missing fixing | If Eurostat is late, IS(n) = IE(n−1) × (IE(n−1) / IE(n−13))^(1/12). Only supplied `substitute` rows from `MEF` are eligible. | `mef-decree-101633` art. 16, pp. 11–12 | « Il Ministero dell’Economia e delle Finanze provvede a rendere noti, [...] gli elementi necessari per il calcolo degli importi dovuti. » | VERIFIED. No rounding specified for IS. The engine never computes it (ADR-0007). |
| Revised fixing | pre-revision index kept | `mef-btpei` §2.3 | « si continuerà ad utilizzare l'indice pubblicato prima della revisione. » | VERIFIED |
| Rebasing 2015→2025 | CRB = IE Dec 2025 (2025=100) / IE Dec 2025 (2015=100, 128.89), unrounded; base IR × CRB then T6→R5; new CIs from 1 Mar 2026 | `mef-rebase-2025` §1–3 | « CRB è la chiave di ribasamento [...] presa senza arrotondamenti » / « ottenuto troncando il risultato alla sesta cifra decimale e arrotondando alla quinta cifra. » | VERIFIED |
| Switch date | new coefficients from 1 March 2026 (one day before the AFT and the Finanzagentur) | `mef-rebase-2025` §3 | « dal 1° marzo 2026 in poi, sono ottenuti troncando alla sesta cifra decimale e arrotondando alla quinta » | VERIFIED |
| Switch 2005→2015 | new coefficients from 1 Mar 2016, base IR × CRB with HICPxT December 2015 in base 2005 = 117.21. Earlier dates need 2005=100 fixings, which the store does not hold, so the engine refuses them | `mef-rebase-2015` point 3 | « dal 1° Marzo 2016 in poi » | VERIFIED |
| Golden coverage | 31,697 MEF coefficients exact (20 bonds, 1,052 monthly CSV files, 2020-01-01 to 2026-12-31). Nothing is left out of those files. The MEF pages publish CSV files from 2020 only, so 2016-03-01 to 2019-12-31 has no golden row | `mef-coefficienti-b2015`; `mef-coefficienti-b2025` | — | — |

Article 16 applies the substitute to interest and principal paid before Eurostat publishes the
definitive index. Later payments use that index. Earlier payments stand. The engine selects from
the supplied rows without a publication cutoff. To replay an earlier payment, supply the data
available at that payment, since a regular fixing takes precedence over a substitute.

## DBR€i / OBL€i (Germany, Finanzagentur)

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index | unrevised HICP euro area ex tobacco | `bund-ilb-2015` §2(3) | « der unrevidierte Harmonisierte Verbraucherpreisindex (HVPI) in der Euro-Zone – Gesamtindex ohne Tabak » | VERIFIED |
| Lag | M-3 and M-2 of the payment month | `bund-ilb-2015` p.3 | « der Wert des Referenzindexes des dritten Monats vor dem Monat [...] in den der Zinszahlungstag fällt. » | VERIFIED |
| Formula | HVPI(M-3) + (d−1)/D × (HVPI(M-2) − HVPI(M-3)) | `bund-ilb-2015` p.3 (formula read from image) | « HVPIM-3 + (dtM −1)/DM (HVPIM-2 − HVPIM-3) » | VERIFIED |
| Day count | D = actual days of the month | `bund-ilb-2015` p.3 | « DM: die tatsächliche Anzahl der Tage des Monats, in den der Zinszahlungstag fällt » | VERIFIED |
| Ref index and ratio rounding | T6→R5 | `bund-ilb-2015` p.3 | « bis auf die sechste Dezimalstelle gekürzt und auf die nächstliegende fünfte Dezimalstelle gerundet. » | VERIFIED |
| Index ratio | Referenzindex(t) / Basisindex | `bund-ilb-2015` p.2 (image) | « Wert des Referenzindexes am Zinszahlungstag_t / Basisindex » | VERIFIED |
| Principal floor | redemption ≥ nominal | `bund-ilb-2015` §3(2) | « dann entspricht der Rückzahlungsbetrag dem Gesamtnennbetrag. » | VERIFIED |
| Coupon floor | none | `bund-ilb-page` | « kann die Zinszahlung geringer ausfallen als das Produkt aus Kupon und Nennwert. » | VERIFIED |
| Missing fixing | substitute eHVPI from HVPI(P-1), HVPI(P-13). The formula is an image | `bund-ilb-2015` §2(4) | « berechnet die Berechnungsstelle einen Ersatzreferenzindex („eHVPIp“) » | trigger VERIFIED, formula UNVERIFIED |
| Revised fixing | first publication, revisions ignored | `bund-ilb-2015` p.3–4 | « Eine Überarbeitung [...] nach seiner Erstveröffentlichung bleibt ohne Auswirkungen » | VERIFIED |
| Rebasing 2015→2025 | base indices rescaled on 2 Mar 2026 by 100.61/128.89; index ratios unchanged | `bund-ilb-page` | « Der Wert des HVPI für Dezember 2025 auf Basis 2015 = 100 wurde mit 128,89 bekanntgegeben. [...] 100,61. » | VERIFIED. Check: 99.15592 × 100.61/128.89 = 77.399931, which rounds to the published Basisindex 77.39993 (DE0001030559) |
| Switch 2005→2015 | base 2015 from 1 Mar 2016, the first day of the base-2015 archive. Earlier dates need 2005=100 fixings, which the store does not hold, so the engine refuses them | `finanzagentur-archiv-bj2015` | — | date from the archive; no Finanzagentur text on the 2016 rebasing was read |
| Golden coverage | 22,662 Finanzagentur values exact (3,960 reference values, 18,702 index ratios, 8 bonds, 2016-03-01 to 2027-01-01): every cell of the two archives. The archives start on 2016-03-01 | `finanzagentur-archiv-bj2015`; `finanzagentur-archiv-bj2025` | — | — |

## SPGB€i (Spain, Tesoro Público)

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index | HICPxT euro area | `boe-es-2036` 3.g | « Índice de Precios de Consumo armonizado ex-tabaco para la zona euro » | VERIFIED |
| Lag | m-3 and m-2 | `boe-es-2036` 3.g | « IPCm-3 es el Índice [...] del tercer mes anterior a la fecha de cálculo » | VERIFIED |
| Formula | IR = IPC(m-3) + (IPC(m-2) − IPC(m-3)) × (d-1)/dd | `boe-es-2036` 3.g | « IRd,m = IPCm-3 + (IPCm-2 – IPCm-3)*(d-1)/dd » | VERIFIED |
| Day count | dd = days of the month | `boe-es-2036` 3.g | « dd es el número de días del mes de la fecha de cálculo. » | VERIFIED |
| Ref index and ratio rounding | T6→R5 | `boe-es-2036` 3.g | « se truncarán al sexto decimal y se redondearán al quinto decimal. » | VERIFIED |
| Index ratio | IR / Índice Base (IR at first coupon accrual start) | `boe-es-2036` 3.g | « El Índice Base es el Índice de Referencia en la fecha de inicio de devengo del primer cupón. » | VERIFIED |
| Principal floor | par if CI < 1 at maturity | `boe-es-2036` 3.e | « sea inferior a uno, las Obligaciones se amortizarán a la par. » | VERIFIED (the 2014 wording tests IR < base, which may differ at a rounding tie) |
| Coupon floor | none | `bde-1432` §2.3 | « El valor del cupón pagadero podrá ser menor, igual o superior al cupón real » | VERIFIED |
| Missing fixing | IS = IPC(t-1) × (IPC(t-1)/IPC(t-13))^(1/12), if not published 15 days before payment | `boe-es-2036` 3.j | « ISt = IPCt-1*(IPCt-1/IPCt-13)1/12 » | VERIFIED |
| Revised fixing | revisions ignored | `boe-es-2036` 3.h | « no podrán dar lugar a revisiones en los Índices de Referencia publicados » | VERIFIED |
| Rebasing rule | transition without altering the ratio's evolution | `boe-es-2036` 3.k | « se efectuará de modo que no se altere la evolución normal del Coeficiente de Indexación. » | VERIFIED |
| Rebasing 2015→2025 method | key = HICPxT Dec 2025 base 2025 / Dec 2025 base 2015; new Índice Base T6→R5, published per bond; coefficients up to 1 Mar 2026 unchanged, new base from 2 Mar 2026 | `tesoro-rebase-2025`; `tesoro-coef-b2025` | « El nuevo Índice Base [...] se truncará al sexto decimal y se redondeará al quinto decimal y se aplicará a los Coeficientes de Indexación que se calculen para el 2 de marzo de 2026 y fechas posteriores. » | VERIFIED; check: 124.04667 × 100.61 / 128.89 = 96.82935, the published Índice Base of the 1.15 % 2036 |
| Ratio inputs | ratio of the T6→R5 reference index | `boe-es-2036` 3.g; `tesoro-coef-*` | « CId,m = Índice de Referencia d,m / Índice Base » | VERIFIED by the issuer's figures (ADR-0011). On 25,977 computable rows, the rounded reference reproduces all of them and the unrounded one fails 49 |
| Golden coverage | 25,985 Tesoro coefficients exact (10 bonds; ISINs from the ECB eligible assets lists, matched on coupon and maturity). Left out: 0.55 % 2019 and 0.30 % 2021 (no ISIN in the available ECB lists, 4,410 cells) and the base-2005 period (2,016 cells; HICPxT has no 2005=100 series here) | `tesoro-coef-*`; `ecb-eligible-assets` | — | — |
| Switch 2005→2015 | base 2015 from 2 Mar 2016. The base-2005 file runs until 1 Mar 2016. Earlier dates need 2005=100 fixings, which the store does not hold, so the engine refuses them | `tesoro-coef-b2005`; `tesoro-coef-b2015` | — | date from the Tesoro files; no Tesoro text on the 2016 rebasing was read |

## US TIPS (TreasuryDirect)

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index | CPI-U NSA, US City Average, All Items | `cfr-356` §356.2 | « the monthly non-seasonally adjusted U.S. City Average All Items Consumer Price Index for All Urban Consumers » | VERIFIED |
| Lag | Ref CPI on 1st of M = CPI of M-3 | `cfr-356` App. B §I.B.3 | « The Ref CPI for the first day of any calendar month is the CPI for the third preceding calendar month. » | VERIFIED |
| Formula | RefCPI_M + (t−1)/D × (RefCPI_{M+1} − RefCPI_M). The formula image was rebuilt from the definitions and the published example | `cfr-356` App. B §I.B.3 | « This value truncated to six decimals is 154.633333; rounded to five decimals it is 154.63333. » | VERIFIED |
| Day count | D = days in month, t = calendar day | `cfr-356` App. B §I.B.3(i) | « D = the number of days in the month in which Date falls / t = the calendar day corresponding to Date » | VERIFIED |
| Ref CPI and ratio rounding | T6→R5 | `cfr-356` App. B §I.B.3 | « we truncate calculations with regard to the Ref CPI and the Index Ratio for a specific date to six decimal places, and round to five decimal places » | VERIFIED |
| Index ratio | RefCPI(date) / RefCPI(original dated date) | `cfr-356` §356.2 | « the Reference CPI of a particular date divided by the Reference CPI of the original dated date. » | VERIFIED |
| Principal floor | par guaranteed at maturity | `cfr-356` §356.30(b)(1)(ii) | « we will pay an additional amount so that the additional amount plus the inflation-adjusted principal equals the par amount. » | VERIFIED |
| Coupon floor | none | `cfr-356` §356.30(b)(2) | « we will base the final interest payment on the inflation-adjusted principal at maturity. » | VERIFIED |
| Revised fixing | unrevised CPI kept | `cfr-356` App. B §I.B.4(i) | « we will continue to use the previously reported (unrevised) CPI » | VERIFIED |
| Missing fixing | Treasury announces a substitute from the last 12-month change, and the substitute is final | `cfr-356` App. B §I.B.4(iv); `isda-cpiu-2025` | « we will announce an index number based on the last available twelve-month change in the CPI [...] We will not replace it with the actual CPI when it is reported » | VERIFIED. Real case: Oct 2025 = 325.604 (`td-cpi-2601`) |
| Substitute rounding | 3 dp observed in `td-cpi-2601` and recommended by ISDA. No written Treasury rule | `isda-cpiu-2025` p.3 | « Although the TIPS Fallback Methodology does not specify a rounding convention » | UNVERIFIED |
| Rebasing | keep the base in effect at first issue while published | `cfr-356` App. B §I.B.4(i) | « we will continue to use the CPI based on the base reference period in effect when the security was first issued » | VERIFIED |
| Base reference period | 1982-1984 | `treasury-tips-announcement-20261112` | « CPI Base Reference Period ..... 1982-1984 » | VERIFIED (the CFR gives 1982-84 only as an example and points to the auction announcement, App. D) |
| First publications | Ref CPI of the 1st of M = CPI of M−3 in Fiscal Data, 2008-02..2026-08. 218 of 222 months equal the current BLS value. 2016-05..2016-08 differ, and the Treasury PDFs of July and October 2016 confirm the Treasury values | `fiscaldata-tips-detail` | « we will continue to use the previously reported (unrevised) CPI » (`cfr-356`) | VERIFIED |
| Golden coverage | 145,904 Fiscal Data values exact (6,788 Ref CPI dates, 139,116 index ratios, 52 TIPS, 2008-05-01 to 2026-11-30): every row of `tips_cpi_data_detail`, which starts on 2008-05-01. No TIPS is left out | `fiscaldata-tips-detail` | — | — |

## UK index-linked gilts, 3-month lag (DMO)

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index | RPI | `dmo-im-2026` §27 | « The “Index” means the United Kingdom General Index of Retail Prices (RPI) » | VERIFIED |
| Lag | Ref on 1st of M = RPI of M-3 | `dmo-im-2026` §29 | « The Reference Index for the first calendar day of any calendar month shall be the Index figure for the calendar month falling three calendar months earlier. » | VERIFIED |
| Formula | Ref_M + (t−1)/D × (Ref_{M+1} − Ref_M). The equation was rebuilt from the DMO example | `dmo-formulae` Annex B p.25 | « the reference RPI for 20 July 2001 [...] = 173.77419, when rounded to the nearest 5th decimal place. » | VERIFIED |
| Ref index rounding | nearest 5 dp, half-up | `dmo-im-2026` §29; `dmo-formulae` p.3 | « round the sixth decimal place up by one if the seventh decimal place is five or above, and then truncate » | VERIFIED |
| Ratio | Ref(date) / Ref(first issue date), nearest 5 dp | `dmo-im-2026` §28 | « divided by the Reference Index applicable to the first issue date of the Gilt [...] rounded to the nearest 5th decimal place. » | VERIFIED |
| Floor | none, on principal or coupons | `dmo-im-2026` §34 | « No deflation floor will be applied when calculating the redemption payment of the Gilt » | VERIFIED |
| Missing fixing | ONS substitute, else the DMO nominates one; no later adjustment | `dmo-im-2026` §36 | « [the DMO] shall nominate in good faith a substitute Index figure [...] No subsequent adjustment » | VERIFIED |
| Revised fixing | first publication | `dmo-formulae` note 3 p.28 | « Dividends Use first publication [...] Accrued Interest Use first publication » | VERIFIED |
| Rebasing | notional index = index × old base / new base; the unrounded notional figures are used | `dmo-im-2026` §35 | « The un-rounded notional Index figures will then be used » | VERIFIED |
| RPI reform 2030 | CPIH methods in RPI from Feb 2030; no compensation | `hmt-rpi-2020` §12, §16 | « The government will not offer compensation to the holders of index-linked gilts. » | VERIFIED (as of 2020) |
| Ratio inputs | ratio of the rounded (5 dp) reference index | `dmo-im-2026` §28–29; `dmo-d10c` | « Interpolated values for Ref Index Date should be rounded to the nearest 5th decimal place. » | VERIFIED by the issuer's figures (ADR-0011). On the 130 D10C rows where the two readings differ, the rounded reference is right 130 times and the unrounded one never |
| First publications | the ONS never revises the RPI. The D10C reference RPI on the 1st of M equals the ONS RPI of M−3 on all 256 months 2005-07..2026-10. D4O gives 406.4 for January 2026, the same as the ONS | `ons-rpi-revisions`; `dmo-d10c`; `dmo-d4o` | « Once published, the Retail Prices Index (RPI) is never revised because of user expectations and because it is widely used for indexation. » | VERIFIED |
| Golden coverage | 151,129 of 151,172 D10C index ratios, 7,771 reference values and the index ratio of the prospectus example. 43 D10C ratios are left out, on the last days of the 5 matured gilts (from the day after the ex-dividend date to the day before redemption). On those days D10C repeats the redemption ratio while the reference keeps moving | `dmo-d10c`; `dmo-prosp-2031` | — | reason for the frozen ratio UNVERIFIED (no DMO text read on it) |

## JGBi (MoF Japan)

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index | Japan CPI, all items less fresh food | `mof-coef` note [1] | « the general consumer price index excluding fresh food. » | VERIFIED |
| Lag | Ref on the **10th** of m = CPI of m-3 | `mof-coef` | « (1) If n=10, CPI [1] for the (m-3) th month » | VERIFIED |
| Interpolation | daily linear between consecutive 10ths, actual days (for n<10, from the 10th of m-1 to the 10th of m) | `mof-coef` | « the number of days from the 11 th day of the (m−1) th month to the n th day of the m th month » | VERIFIED |
| Ref index rounding | 3 dp (四捨五入, half-up) | `mof-coef`; `mof-notice-77` art. 3 | « 小数点以下第三位未満の端数があるときは、これを四捨五入する » | VERIFIED |
| Coefficient rounding | 5 dp (四捨五入, half-up) | `mof-coef`; `mof-notice-77` art. 2 | « 小数点以下第五位未満の端数があるときは、これを四捨五入するものとする » | VERIFIED |
| Coefficient | Ref(n) / Ref(10th of issue month; original issue for reopenings) | `mof-coef` note [2] | « calculated by dividing Ref index for the day by Ref index at the time of issuance (specifically, the 10th day of the issue month). » | VERIFIED |
| Principal floor | issues from 2013 only | `mof-jgbi` | « The principal amount of JGBi issued in and after 2013 will be guaranteed at maturity (deflation floor). » | VERIFIED |
| Coupon floor | none | `mof-jgbi` | « Deflation Floor has no effect on interests » | VERIFIED |
| Pre-2016 coefficient rounding | 3 dp (seen only in a search summary) | — | — | UNVERIFIED |
| Missing / revised fixing | not found | — | — | UNVERIFIED |
| Rebasing 2015→2020 and 2020→2025 | denominator = issue-month Ref in the old base × Ref of 10 Sep (June CPI) in the new base / in the old base, no intermediate rounding; new base from 11 Sep 2021 and 11 Sep 2026; values already computed unchanged | `mof-notice-77` art. 2; `mof-coef` | « Ref Index and Indexation Coefficient before 10 th September 2026 which was already calculated based on old base CPI will not be modified » | VERIFIED; rule `rescale_by_link_month` (ADR-0015). The art. 2 fraction is read from its layout and checked against all 11,192 coefficients of issues 22–31 |
| Ratio inputs | ratio of the 3-dp reference index | `mof-coef`; MoF Ekeisuu files | « Ref Index for the n th day of the m th month / Ref Index for the 10 th day of the issue month » | VERIFIED by the issuer's figures (ADR-0011). The rounded reference reproduces 11,192 of 11,192, the unrounded one 9,352 |
| Fixings | 1-decimal official index; stored as the 3-decimal reference CSV value rounded half up | `statjp-cpi-results`; `statjp-zmi*` | « 公式の数値については、従来と同様、指数と変化率は小数第1位までの表章とします。 » | VERIFIED on the 45 months the MoF files cover (2023-05 to 2026-12). Earlier months are a rounding of the reference series, not a read of the 1-decimal publication |
| Golden coverage | 12,535 MoF values exact (1,343 Ref, 11,192 coefficients, issues 22–31, 2023-05-10 to 2027-01-10). Left out: issues 17–21 (2,627 cells), which the art. 2 chain does not reproduce (cause not established) | MoF Ekeisuu files | — | issue 26 (issued 9 Feb 2022) carries a base-2015 Reference CPI (101.1), whereas art. 2 puts issues after 11 Sep 2021 in base 2020. The published coefficients follow the 2015 reading |
| Official status of MoF files | indicative only | `mof-coef` | « These figures are offered for your information only. » | VERIFIED |

## Zero-coupon inflation swaps (not shipped in v1, ADR-0014)

The 2008 ISDA Inflation Derivatives Definitions are paywalled, so **lag and interpolation are
`UNVERIFIED` for all four swap conventions**. The v1 release ships no swap convention file. The public
ISDA notes below are kept as research for a later version:

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index names (EUR, FR) | « EUR-Excluding Tobacco-Non-revised Consumer Price Index »; « FRC - Excluding Tobacco-Non-Revised Consumer Price Index » | `isda-rebase-2026` p.1 | « as defined in Annex A to the 2008 ISDA Inflation Derivatives Definitions » | VERIFIED |
| Daily / interpolated index rounding | nearest 5 dp | §1.13(a)(ii) quoted in `isda-cpiu-2023` note 4 | « such indices shall be rounded, if necessary, to the nearest one hundred-thousandth » | VERIFIED (as quoted by ISDA) |
| Index quotient rounding | nearest 10 dp | §1.13(a)(iii) quoted in `isda-cpiu-2023` | « rounded, if necessary, to the nearest one hundred-millionth of a percentage point » | VERIFIED (as quoted) |
| Rebased index rounding | 10 dp (ISDA); LCH and Eurex round to 5 dp | §1.13(a)(i) quoted in `isda-cpiu-2023`; `isda-rebase-2026` note 1 | « Note that LCH and Eurex have communicated that they will round to 5dp » | VERIFIED |
| Rebasing 2015→2025 keys | EUR HICPxT 100.61/128.89 = 0.780588098378462; FR CPIxT 99.95/119.76 = 0.834585838343353 | `isda-rebase-2026` Annex I | « Eurostat 100.61 128.89 0.780588098378462 » | VERIFIED (non-binding MPN) |
| Missing fixing (US CPI) | Related Bond / Fallback Bond first, else Base × Latest/Reference | `isda-cpiu-2023` §3 | « Substitute Index Level = Base Level x (Latest Level/Reference Level) » | VERIFIED (ISDA summary of §2.1) |
| Cleared vs bilateral | cleared trades follow the CCP's rules | `isda-rebase-2026` p.2 | « market participants should refer to the contractual terms of the applicable clearing house » | VERIFIED |
| Lag, interpolation, formula (all four) | — | 2008 Definitions | — | UNVERIFIED (paywalled) |
