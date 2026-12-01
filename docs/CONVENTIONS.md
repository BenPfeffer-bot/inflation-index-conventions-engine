# Conventions table

Every value below is backed by a verbatim extract from an official document, or marked
`UNVERIFIED` with the reason. Sources were retrieved on 2026-11-30. "Formula read from image"
means the formula is printed as an image in the official PDF and was read visually or rebuilt
from the published variable definitions and worked examples; this is stated row by row.

Status meanings:
- `VERIFIED`: extract read in an official document (issuer, debt agency, statistics office,
  central bank, ISDA).
- `UNVERIFIED`: not found, ambiguous, secondary source only, or the site blocks automated access.
  The engine refuses to compute with an `UNVERIFIED` field unless `allow_unverified=True`
  (ADR-0005).

Rounding notation: `T6→R5` = truncate to 6 decimals, then round to 5. The tie-breaking mode of
"round" (half-up vs half-even) is only defined explicitly by the UK DMO (half-up). Elsewhere the
mode is half-up but `UNVERIFIED` until the golden tests settle it (SPEC §13, Q5).

## Sources

| Key | Document | URL |
|---|---|---|
| `cfr-356` | 31 CFR Part 356 (eCFR, as of 2026-11-25), §356.2, §356.30, App. B §I.B, App. D | https://www.ecfr.gov/current/title-31/subtitle-B/chapter-II/subchapter-A/part-356 |
| `jo-oati-2039` | Arrêté du 6 juin 2023 (OATi 0,55 % 1er mars 2039), JO n° 0134 du 11 juin 2023, authenticated PDF | https://www.legifrance.gouv.fr/jorf/id/JORFTEXT000047664410 |
| `aft-oati-page` | AFT, « OATis key figures » | https://www.aft.gouv.fr/en/oatis-key-figures |
| `aft-oati-coef` | AFT, OATi indexation coefficients up to 1 January 2027 | https://www.aft.gouv.fr/files/medias-aft/3_Dette/3.3_OATi/2026-11_coef_oati-janvier27.xls |
| `aft-oati-histo` | AFT, OATi base-1998 coefficients, 25 July 1998 to 1 March 2016 | https://www.aft.gouv.fr/files/medias-aft/3_Dette/3.3_OATi/coef_oati_histo_1998_2016.xls |
| `aft-oati-ipc` | AFT, long series of the CPI ex tobacco used for OATi | https://www.aft.gouv.fr/files/medias-aft/3_Dette/3.3_OATi/2026-11_IPC.xls |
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
| `dmo-d10c` | UK DMO, report D10C « Index Ratio Data for Index-linked Gilts with a 3-month Indexation Lag » (XML, data date 1 Dec 2026, saved by hand: the site refuses automated clients) | https://www.dmo.gov.uk/data/ExportReport?reportCode=D10C |
| `dmo-d4o` | UK DMO, report D4O « RPI Data » (XLS, January 2026, saved by hand) | https://www.dmo.gov.uk/data/ExportReport?reportCode=D4O |
| `ons-rpi-chaw` | ONS, time series CHAW « RPI All Items Index: Jan 1987=100 » (dataset MM23), CSV | https://www.ons.gov.uk/generator?format=csv&uri=/economy/inflationandpriceindices/timeseries/chaw/mm23 |
| `ons-rpi-revisions` | ONS, revisions and correction of errors policies for consumer price inflation statistics (December 2025) | https://www.ons.gov.uk/economy/inflationandpriceindices/articles/revisionsandcorrectionoferrorspoliciesforconsumerpriceinflationstatistics/december2025 |
| `mof-jgbi` | MoF Japan, 10-year JGBi product page | https://www.mof.go.jp/english/policy/jgbs/topics/bond/10year_inflation/index.htm |
| `mof-coef` | MoF Japan, Ref Index and Indexation Coefficient | https://www.mof.go.jp/english/policy/jgbs/topics/bond/10year_inflation/coefficient.htm |
| `mof-notice-77` | 財務省告示第七十七号 (as amended) | https://www.mof.go.jp/jgbs/reference/laws/KO-20040218-0077-14.pdf |
| `jo-oatei-2038` | Arrêté du 25 mai 2022, OAT€i 0,10 % 25 juillet 2038 | https://www.legifrance.gouv.fr/jorf/id/JORFTEXT000045836816 |
| `jo-oatei-2026` | Arrêté du 12 juin 2020, OAT€i 0,10 % 1er mars 2026 | https://www.legifrance.gouv.fr/jorf/id/JORFTEXT000041996348 |
| `jo-oatei-2015` | Arrêté du 29 octobre 2004, OAT€i 1,60 % 2015, art. 3 | https://www.legifrance.gouv.fr/jorf/article_jo/JORFARTI000002264600 |
| `aft-oatei-page` | AFT, OAT€is key figures page (opened in a browser; the site blocks automated clients) | https://www.aft.gouv.fr/en/oateuroi-key-figures |
| `aft-oatei-coef` | AFT, OAT€i indexation coefficients up to 1 Jan 2027 (XLSX, linked from `aft-oatei-page`) | https://www.aft.gouv.fr/en/oateuroi-key-figures |
| `aft-oatei-ipch` | AFT, long series of first-published HICP indices (XLSX, source Euroclear, linked from `aft-oatei-page`) | https://www.aft.gouv.fr/en/oateuroi-key-figures |
| `mef-btpei` | MEF Dipartimento del Tesoro, BTP€i page, §2.1–2.5 | https://www.dt.mef.gov.it/it/debito_pubblico/titoli_di_stato/quali_sono_titoli/btpei/ |
| `mef-rebase-2025` | MEF, Nota sul ribasamento dell'indice IAPC 2025=100 | https://www.dt.mef.gov.it/export/sites/sitodt/modules/documenti_it/debito_pubblico/coefficienti_indicizzazione/BTPi-Nota-sul-ribasamento-dellIndice-IAPC-2025100.pdf |
| `bund-ilb-2015` | Finanzagentur, Emissionsbedingungen ILB, 2 Jun 2015 | https://www.deutsche-finanzagentur.de/fileadmin/user_upload/Institutionelle-investoren/emissionsbedingungen/de/Emissionsbedingungen_ILB_2015_dt.pdf |
| `bund-ilb-page` | Finanzagentur, inflation-linked Bunds page | https://www.deutsche-finanzagentur.de/de/institutionelle-investoren/bundeswertpapiere/bundeswertpapierarten/inflationsindexierte-bundeswertpapiere/ |
| `boe-es-2036` | Orden ECM/1019/2024 (BOE-A-2024-19284), ES 1,15 % 2036 | https://boe.es/boe/dias/2024/09/25/pdfs/BOE-A-2024-19284.pdf |
| `bde-1432` | Banco de España, Comunicación 32/14 | https://www.bde.es/f/webbde/INF/MenuVertical/MercadoDeDeudaPublica/Comunicaciones/2014/comu1432.pdf |
| `isda-rebase-2026` | ISDA MPN, inflation rebasing guidance, rev. 12 Mar 2026 | https://www.isda.org/a/pECgE/Inflation-Rebasing-Market-Guidance-022626.pdf |
| `isda-rescale-2016` | ISDA market guidance, rescaling FR CPIxT / EU HICPxT, 4 Mar 2016 | https://www.isda.org/a/XS7gE/ISDA-Market-Guidance-for-Rescaling-FR-CPIxT-EU-HICPxT-IT-CPI-UK-HICP-and-NLG-CPI-030416.pdf |
| `isda-cpiu-2023` | ISDA guidance, delayed publication of Sep 2023 CPI-U | https://www.isda.org/a/j07gE/ISDA-Guidance-for-Delayed-Publication-of-CPI-U-Published-Guidance.pdf |
| `isda-cpiu-2025` | ISDA MPN, initial reference index for new CPI-U trades, 25 Nov 2025 | https://www.isda.org/a/RARgE/CPI-U_Fixing_Market_Practice_Notice_25-11-2025.pdf |

## Summary

| Family | Index | Lag | Interpolation (anchor) | Ref index rounding | Ratio rounding | Principal floor | Revised fixing | Status |
|---|---|---|---|---|---|---|---|---|
| OAT€i | HICPxT EA | 3m (m-3 → m-2) | daily linear (1st), (nj-1)/NJm | T6→R5 | T6→R5 | yes (≥ 1 €) | first publication | VERIFIED; coupon floor UNVERIFIED (not used) |
| OATi | FR CPI ex tobacco (France, final) | 3m | daily linear (1st), (nj-1)/NJm | T6→R5 | T6→R5 | yes (≥ 1 €) | final index | VERIFIED; coupon floor UNVERIFIED (not used); no base-2015 base references published |
| BTP€i | HICPxT EA | 3m | daily linear (1st), (d-1)/gg | T6→R5 | T6→R5 | yes (CI < 1) | pre-revision index | VERIFIED; coupon floor UNVERIFIED (not used); switch to 2025=100 on **1 Mar 2026** |
| DBR€i/OBL€i | HICPxT EA (unrevised) | 3m | daily linear (1st), (d-1)/D | T6→R5 | T6→R5 | yes | first publication | VERIFIED |
| SPGB€i | HICPxT EA | 3m | daily linear (1st), (d-1)/dd | T6→R5 | T6→R5 | yes (CI < 1) | revisions ignored | VERIFIED; 2025 rebasing method UNVERIFIED |
| US TIPS | CPI-U NSA | 3m | daily linear (1st), (t-1)/D | T6→R5 | T6→R5 | yes (par) | first publication (unrevised CPI) | VERIFIED; Oct 2025 = Treasury substitute 325.604 |
| UK IL gilt, 3m | RPI | 3m | daily linear (1st), (t-1)/D | R5 half-up | R5 half-up | **no** | first publication (RPI never revised) | VERIFIED; ratio on the rounded reference (ADR-0011) |
| UK IL gilt, 8m | RPI | 8m | none, monthly | UNVERIFIED | UNVERIFIED | UNVERIFIED | first publication (cash flows) | partly UNVERIFIED; no instrument (no ISIN in the files received) |
| JGBi | JP CPI ex fresh food | 3m | daily linear (**10th**) | R3 | R5 | issued ≥ 2013 only | UNVERIFIED | mostly VERIFIED |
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
| Ratio inputs | rounded reference divided by the base reference | `jo-oatei-2038` art. 4; settled by AFT figures (ADR-0011): 17 discriminating rows, all for `rounded_ref` | « CI = Coefficient d'indexation_date de règlement = Référence d'inflation_date de règlement / Référence de base » | VERIFIED |
| Ref index rounding | T6→R5 | `jo-oatei-2038` art. 3 | « arrondie au plus près à cinq décimales, après avoir tronqué le résultat de la formule ci-dessus à la sixième décimale. » | VERIFIED |
| Index ratio | ref(settlement) / ref at first-issue dated date | `jo-oatei-2038` art. 4 | « la référence de base est la référence quotidienne d'inflation à la date de jouissance de l'OAT lors de sa première émission » | VERIFIED |
| Ratio rounding | T6→R5 | `jo-oatei-2038` art. 4 | « arrondi au plus près à cinq décimales [...] après avoir tronqué le résultat de la formule ci-dessus à la sixième décimale. » | VERIFIED |
| Principal floor | redemption ≥ 1 € per 1 € nominal | `jo-oatei-2038` art. 1 | « en tout état de cause, pour un montant au moins égal à 1 €. » | VERIFIED |
| Coupon floor | none stated | `jo-oatei-2038` art. 2 | — | UNVERIFIED (inferred from silence) |
| Missing fixing | substitute index if not published by end of following month; formula is an image | `jo-oatei-2038`, `jo-oatei-2015` art. 3 | « Dans le cas où l'indice d'un mois n'est pas publié à la fin du mois suivant, il est retenu un indice de substitution » | trigger VERIFIED, formula UNVERIFIED |
| Rebasing rule | chain so the ratio's normal evolution is unchanged | `jo-oatei-2038` art. 6 | « s'effectue de manière à ne pas modifier l'évolution normale du coefficient d'indexation. » | VERIFIED |
| Rebasing 2015→2025 | key 100.61/128.89; coefficients up to 1 Mar 2026 unchanged, new base from 2 Mar 2026; base reference published restated in 2025=100 | `aft-oatei-page` | « The new base only applies to the coefficients calculated from 2 March 2026 onwards. » | VERIFIED |
| First-publication fixings | the AFT publishes the HICPxT series it uses (first Eurostat publications) | `aft-oatei-page`, `aft-oatei-ipch` | « we use the first indices published by Eurostat to calculate the indexation coefficients, independently of subsequent statistical revisions » | VERIFIED; matches our revision-0 fixings on 131 of 132 months (see ADR-0010 note) |

## OATi (France, INSEE CPI ex tobacco)

Read in the authenticated JO PDF of the arrêté of 6 June 2023 creating the OATi 0.55% 1 March 2039
(`jo-oati-2039`, JORFTEXT000047664410, art. 1 and 3 to 5); dated dates from 8 other creation
arrêtés (`jo-oati-creations`). Formulas are images in the JO and were read visually.

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index | CPI ex tobacco, all households, France including overseas departments, final index | `jo-oati-2039` art. 3 | « l'IPC est l'indice définitif des prix à la consommation, hors tabac, pour l'ensemble des ménages, France entière (métropole et DOM) » | VERIFIED. INSEE series 011814056 (base 2025), 001763852 (2015), 000641194 (1998); the metropolitan series differs from the AFT figures on every discriminating month |
| Lag | Ref on 1st of M = CPI of M-3 | `jo-oati-2039` art. 3 | « la référence quotidienne d'inflation applicable au premier jour d'un mois m est l'indice des prix à la consommation du mois m-3 » | VERIFIED |
| Formula | IPC_m-3 + (nj−1)/NJ_m × (IPC_m-2 − IPC_m-3) | `jo-oati-2039` art. 3 | « NJm : nombre de jours du mois m ; nj : numéro du jour du mois » | VERIFIED (formula read from image) |
| Ref index rounding | T6→R5 | `jo-oati-2039` art. 3 | « arrondie au plus près à cinq décimales, après avoir tronqué le résultat de la formule ci-dessus à la sixième décimale » | VERIFIED |
| Ratio rounding | T6→R5 | `jo-oati-2039` art. 4 | « arrondi à cinq décimales après avoir tronqué le résultat de la formule ci-dessus à la sixième décimale » | VERIFIED |
| Ratio inputs | rounded reference / base reference | `jo-oati-2039` art. 4 | « Référence d'inflation_date de règlement / Référence de base » | VERIFIED (ADR-0011: 24 discriminating rows out of 11,462, all rounded_ref) |
| Principal floor | at least 1 € per 1 € of nominal at maturity | `jo-oati-2039` art. 1 | « et en tout état de cause, pour un montant au moins égal à 1 euro. » | VERIFIED |
| Coupon floor | none stated | `jo-oati-2039` art. 1 | coupon « appliqué au nominal multiplié par le coefficient d'indexation » | UNVERIFIED (silence of the text; not used in computations) |
| Fixing | final index; provisional index or 12-month trend as substitute | `jo-oati-2039` art. 3 | « indice définitif » | VERIFIED (`fixing_policy = Final`; substitutes are not computed, ADR-0007) |
| Rebasing rule | key = December CPI new base / December CPI old base | `jo-oati-2039` art. 5 | « la transition entre 2 mois dont les indices sont calculés sur des bases différentes s'effectue sur l'indice des prix à la consommation du mois de décembre de la dernière année commune de publication calculé selon les deux bases » | VERIFIED |
| Switch 2015→2025 | 2 Mar 2026, key 99.95/119.76 | `aft-oati-rebase-2026` | « Price references on base 2025 are used from the coefficients of 2 March 2026 onwards. » | VERIFIED |
| Switch 1998→2015 | 2 Mar 2016, key 100.04/126.03 (December 2015 in both bases, `aft-oati-ipc`) | `jo-oati-2039` art. 5; `aft-oati-histo` | historical file « since 25 July 1998 to 01 March 2016 » | VERIFIED rule; the AFT notice of 2016 is no longer online, the date comes from the AFT files |
| Base references | published in base 1998 (historical file) and base 2025 (current file); **not in base 2015** | `aft-oati-histo`, `aft-oati-coef` | — | the engine refuses to compute OATi in base 2015 (2016-03-02 to 2026-03-01) |

## BTP€i (Italy, MEF)

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index | HICPxT euro area (Eurostat) | `mef-btpei` §2.1 | « Indice Armonizzato dei Prezzi al Consumo dell'Area euro – con esclusione del tabacco » | VERIFIED |
| Lag | m-3 and m-2 | `mef-btpei` §2.2 | « IE m-3 è l'Indice Eurostat che precede di 3 mesi [...] IE m-2 [...] di 2 mesi » | VERIFIED |
| Formula | IR(d,m) = IE(m-3) + (d-1)/gg × (IE(m-2) − IE(m-3)) | `mef-btpei` §2.2 | « IR d,m = IE m-3 + d - 1 / gg * (IE m-2 - IE m-3 ) » (HTML lost the parentheses; consistent with the constant daily step in the MEF CSV) | VERIFIED |
| Day count | gg = actual days of month m | `mef-btpei` §2.2 | « gg è il numero di giorni effettivi del mese m. » | VERIFIED |
| Ref index rounding | T6→R5 | `mef-btpei` §2.2 | « troncato alla sesta cifra decimale e arrotondato alla quinta. » | VERIFIED |
| Index ratio | IR / IR at dated date (godimento) | `mef-btpei` §2.1 | « per inflazione base si intende il valore dell'inflazione di riferimento alla data di godimento del titolo. » | VERIFIED |
| Ratio rounding | T6→R5 | `mef-btpei` §2.1 | « troncato alla sesta cifra decimale e arrotondato alla quinta. » | VERIFIED |
| Principal floor | CI < 1 at maturity → par (early redemption: ≤ 1) | `mef-btpei` §2.5 | « Qualora il valore del coefficiente [...] sia minore dell'unità, l'importo del capitale da rimborsare sarà pari al valore nominale » | VERIFIED |
| Coupon floor | none stated | `mef-btpei` | — | UNVERIFIED |
| Missing fixing | substitute index (Is), not adjusted later; formula not extracted | `mef-btpei` §2.4 | « si utilizzerà l'Indice Sostitutivo (Is) [...] non sono rettificati. » | trigger VERIFIED, formula UNVERIFIED |
| Revised fixing | pre-revision index kept | `mef-btpei` §2.3 | « si continuerà ad utilizzare l'indice pubblicato prima della revisione. » | VERIFIED |
| Rebasing 2015→2025 | CRB = IE Dec 2025 (2025=100) / IE Dec 2025 (2015=100, 128.89), unrounded; base IR × CRB then T6→R5; new CIs from 1 Mar 2026 | `mef-rebase-2025` §1–3 | « CRB è la chiave di ribasamento [...] presa senza arrotondamenti » / « ottenuto troncando il risultato alla sesta cifra decimale e arrotondando alla quinta cifra. » | VERIFIED |
| Switch date | new coefficients from 1 March 2026 (one day before the AFT and the Finanzagentur) | `mef-rebase-2025` §3 | « dal 1° marzo 2026 in poi, sono ottenuti troncando alla sesta cifra decimale e arrotondando alla quinta » | VERIFIED |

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
| Missing fixing | substitute eHVPI from HVPI(P-1), HVPI(P-13); formula is an image | `bund-ilb-2015` §2(4) | « berechnet die Berechnungsstelle einen Ersatzreferenzindex („eHVPIp“) » | trigger VERIFIED, formula UNVERIFIED |
| Revised fixing | first publication, revisions ignored | `bund-ilb-2015` p.3–4 | « Eine Überarbeitung [...] nach seiner Erstveröffentlichung bleibt ohne Auswirkungen » | VERIFIED |
| Rebasing 2015→2025 | base indices rescaled on 2 Mar 2026 by 100.61/128.89; index ratios unchanged | `bund-ilb-page` | « Der Wert des HVPI für Dezember 2025 auf Basis 2015 = 100 wurde mit 128,89 bekanntgegeben. [...] 100,61. » | VERIFIED. Check: 99.15592 × 100.61/128.89 = 77.399931 → published Basisindex 77.39993 (DE0001030559) |

## SPGB€i (Spain, Tesoro Público)

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index | HICPxT euro area | `boe-es-2036` 3.g | « Índice de Precios de Consumo armonizado ex-tabaco para la zona euro » | VERIFIED |
| Lag | m-3 and m-2 | `boe-es-2036` 3.g | « IPCm-3 es el Índice [...] del tercer mes anterior a la fecha de cálculo » | VERIFIED |
| Formula | IR = IPC(m-3) + (IPC(m-2) − IPC(m-3)) × (d-1)/dd | `boe-es-2036` 3.g | « IRd,m = IPCm-3 + (IPCm-2 – IPCm-3)*(d-1)/dd » | VERIFIED |
| Day count | dd = days of the month | `boe-es-2036` 3.g | « dd es el número de días del mes de la fecha de cálculo. » | VERIFIED |
| Ref index and ratio rounding | T6→R5 | `boe-es-2036` 3.g | « se truncarán al sexto decimal y se redondearán al quinto decimal. » | VERIFIED |
| Index ratio | IR / Índice Base (IR at first coupon accrual start) | `boe-es-2036` 3.g | « El Índice Base es el Índice de Referencia en la fecha de inicio de devengo del primer cupón. » | VERIFIED |
| Principal floor | CI < 1 at maturity → par | `boe-es-2036` 3.e | « sea inferior a uno, las Obligaciones se amortizarán a la par. » | VERIFIED (2014 wording is on IR < base: may differ at a rounding tie) |
| Coupon floor | none | `bde-1432` §2.3 | « El valor del cupón pagadero podrá ser menor, igual o superior al cupón real » | VERIFIED |
| Missing fixing | IS = IPC(t-1) × (IPC(t-1)/IPC(t-13))^(1/12), if not published 15 days before payment | `boe-es-2036` 3.j | « ISt = IPCt-1*(IPCt-1/IPCt-13)1/12 » | VERIFIED |
| Revised fixing | revisions ignored | `boe-es-2036` 3.h | « no podrán dar lugar a revisiones en los Índices de Referencia publicados » | VERIFIED |
| Rebasing rule | transition without altering the ratio's evolution | `boe-es-2036` 3.k | « se efectuará de modo que no se altere la evolución normal del Coeficiente de Indexación. » | VERIFIED |
| Rebasing 2015→2025 method | not found | tesoro.es | — | UNVERIFIED |

## US TIPS (TreasuryDirect)

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index | CPI-U NSA, US City Average, All Items | `cfr-356` §356.2 | « the monthly non-seasonally adjusted U.S. City Average All Items Consumer Price Index for All Urban Consumers » | VERIFIED |
| Lag | Ref CPI on 1st of M = CPI of M-3 | `cfr-356` App. B §I.B.3 | « The Ref CPI for the first day of any calendar month is the CPI for the third preceding calendar month. » | VERIFIED |
| Formula | RefCPI_M + (t−1)/D × (RefCPI_{M+1} − RefCPI_M); formula image rebuilt from definitions and the published example | `cfr-356` App. B §I.B.3 | « This value truncated to six decimals is 154.633333; rounded to five decimals it is 154.63333. » | VERIFIED |
| Day count | D = days in month, t = calendar day | `cfr-356` App. B §I.B.3(i) | « D = the number of days in the month in which Date falls / t = the calendar day corresponding to Date » | VERIFIED |
| Ref CPI and ratio rounding | T6→R5 | `cfr-356` App. B §I.B.3 | « we truncate calculations with regard to the Ref CPI and the Index Ratio for a specific date to six decimal places, and round to five decimal places » | VERIFIED |
| Index ratio | RefCPI(date) / RefCPI(original dated date) | `cfr-356` §356.2 | « the Reference CPI of a particular date divided by the Reference CPI of the original dated date. » | VERIFIED |
| Principal floor | par guaranteed at maturity | `cfr-356` §356.30(b)(1)(ii) | « we will pay an additional amount so that the additional amount plus the inflation-adjusted principal equals the par amount. » | VERIFIED |
| Coupon floor | none | `cfr-356` §356.30(b)(2) | « we will base the final interest payment on the inflation-adjusted principal at maturity. » | VERIFIED |
| Revised fixing | unrevised CPI kept | `cfr-356` App. B §I.B.4(i) | « we will continue to use the previously reported (unrevised) CPI » | VERIFIED |
| Missing fixing | Treasury announces a substitute from the last 12-month change; final | `cfr-356` App. B §I.B.4(iv); `isda-cpiu-2025` | « we will announce an index number based on the last available twelve-month change in the CPI [...] We will not replace it with the actual CPI when it is reported » | VERIFIED. Real case: Oct 2025 = 325.604 (`td-cpi-2601`) |
| Substitute rounding | 3 dp observed in `td-cpi-2601`, recommended by ISDA; no written Treasury rule | `isda-cpiu-2025` p.3 | « Although the TIPS Fallback Methodology does not specify a rounding convention » | UNVERIFIED |
| Rebasing | keep the base in effect at first issue while published | `cfr-356` App. B §I.B.4(i) | « we will continue to use the CPI based on the base reference period in effect when the security was first issued » | VERIFIED |
| Base reference period | 1982-1984 | `treasury-tips-announcement-20261112` | « CPI Base Reference Period ..... 1982-1984 » | VERIFIED (the CFR gives 1982-84 only as an example and points to the auction announcement, App. D) |
| First publications | Ref CPI of the 1st of M = CPI of M−3 in Fiscal Data, 2008-02..2026-08: 218 of 222 months equal the current BLS value; 2016-05..2016-08 differ and the Treasury values are confirmed in its PDFs of July and October 2016 | `fiscaldata-tips-detail` | « we will continue to use the previously reported (unrevised) CPI » (`cfr-356`) | VERIFIED |

## UK index-linked gilts, 3-month lag (DMO)

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index | RPI | `dmo-im-2026` §27 | « The “Index” means the United Kingdom General Index of Retail Prices (RPI) » | VERIFIED |
| Lag | Ref on 1st of M = RPI of M-3 | `dmo-im-2026` §29 | « The Reference Index for the first calendar day of any calendar month shall be the Index figure for the calendar month falling three calendar months earlier. » | VERIFIED |
| Formula | Ref_M + (t−1)/D × (Ref_{M+1} − Ref_M); equation rebuilt from the DMO example | `dmo-formulae` Annex B p.25 | « the reference RPI for 20 July 2001 [...] = 173.77419, when rounded to the nearest 5th decimal place. » | VERIFIED |
| Ref index rounding | nearest 5 dp, half-up | `dmo-im-2026` §29; `dmo-formulae` p.3 | « round the sixth decimal place up by one if the seventh decimal place is five or above, and then truncate » | VERIFIED |
| Ratio | Ref(date) / Ref(first issue date), nearest 5 dp | `dmo-im-2026` §28 | « divided by the Reference Index applicable to the first issue date of the Gilt [...] rounded to the nearest 5th decimal place. » | VERIFIED |
| Floor | none, principal or coupons | `dmo-im-2026` §34 | « No deflation floor will be applied when calculating the redemption payment of the Gilt » | VERIFIED |
| Missing fixing | ONS substitute, else DMO nominates; no later adjustment | `dmo-im-2026` §36 | « [the DMO] shall nominate in good faith a substitute Index figure [...] No subsequent adjustment » | VERIFIED |
| Revised fixing | first publication | `dmo-formulae` note 3 p.28 | « Dividends Use first publication [...] Accrued Interest Use first publication » | VERIFIED |
| Rebasing | notional index = index × old base / new base; unrounded notional figures used | `dmo-im-2026` §35 | « The un-rounded notional Index figures will then be used » | VERIFIED |
| RPI reform 2030 | CPIH methods in RPI from Feb 2030; no compensation | `hmt-rpi-2020` §12, §16 | « The government will not offer compensation to the holders of index-linked gilts. » | VERIFIED (as of 2020) |
| Ratio inputs | ratio of the rounded (5 dp) reference index | `dmo-im-2026` §28–29; `dmo-d10c` | « Interpolated values for Ref Index Date should be rounded to the nearest 5th decimal place. » | VERIFIED by the issuer's figures (ADR-0011): on the 130 D10C rows where the two readings differ, the rounded reference is right 130 times and the unrounded one never |
| First publications | the ONS never revises the RPI; the D10C reference RPI on the 1st of M equals the ONS RPI of M−3 on all 256 months 2005-07..2026-10, and D4O gives 406.4 for January 2026 like the ONS | `ons-rpi-revisions`; `dmo-d10c`; `dmo-d4o` | « Once published, the Retail Prices Index (RPI) is never revised because of user expectations and because it is widely used for indexation. » | VERIFIED |
| Golden coverage | 151,129 of 151,172 D10C index ratios and 7,771 reference values; 43 ratios left out: the last days of the 5 matured gilts (day after the ex-dividend date to the day before redemption), where D10C repeats the redemption ratio while the reference keeps moving | `dmo-d10c` | — | reason for the frozen ratio UNVERIFIED (no DMO text read on it) |

## UK index-linked gilts, 8-month lag (DMO): 4⅛% IL 2030, 2% IL 2035

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Lag | index for a month = RPI of 8 months earlier | `dmo-im-2026` §15, §22 | « the Index figure issued seven months prior to the relevant month and relating to the month before that prior month » | VERIFIED |
| Interpolation | none, one ratio per month | `dmo-im-2026` §15 | « the Index ratio applicable to any month will be equal to the Index figure applicable to that month divided by the Base Index figure » | VERIFIED |
| Base RPI | RPI 8 months before the month of first issue | `dmo-formulae` p.14–15 | « if the gilt is first issued in November then its Base RPI is the RPI for March » | VERIFIED |
| Index / ratio rounding | no clause found; only cash flows are rounded | `dmo-im-2026` §14, §21 | — | UNVERIFIED |
| Cash-flow rounding | 2030: 4 dp rounded down; 2035: nearest 6 dp | `dmo-im-2026` §14, §21 | « (a) 4⅛% IL 2030: rounded down to 4 decimal places » | VERIFIED |
| Floor | no clause found (absence is not proof) | `dmo-im-2026` §13–25 | — | UNVERIFIED |
| Revised fixing | first publication for cash flows | `dmo-formulae` note 3 | — | VERIFIED |
| Rebasing | notional index = index × old base / new base | `dmo-im-2026` §17, §24 | « by multiplying the actual Index figure [...] by the Index figure on the old base [...] and dividing the product by the new base figure » | VERIFIED |

## JGBi (MoF Japan)

| Field | Value | Source | Extract | Status |
|---|---|---|---|---|
| Index | Japan CPI, all items less fresh food | `mof-coef` note [1] | « the general consumer price index excluding fresh food. » | VERIFIED |
| Lag | Ref on the **10th** of m = CPI of m-3 | `mof-coef` | « (1) If n=10, CPI [1] for the (m-3) th month » | VERIFIED |
| Interpolation | daily linear between consecutive 10ths, actual days (n<10 uses the 10th of m-1 → 10th of m) | `mof-coef` | « the number of days from the 11 th day of the (m−1) th month to the n th day of the m th month » | VERIFIED |
| Ref index rounding | 3 dp (四捨五入, half-up) | `mof-coef`; `mof-notice-77` art. 2 | « 小数点以下第三位未満の端数があるときは、これを四捨五入する » | VERIFIED |
| Coefficient rounding | 5 dp (四捨五入, half-up) | `mof-coef`; `mof-notice-77` art. 1 | « 小数点以下第五位未満の端数があるときは、これを四捨五入するものとする » | VERIFIED |
| Coefficient | Ref(n) / Ref(10th of issue month; original issue for reopenings) | `mof-coef` note [2] | « calculated by dividing Ref index for the day by Ref index at the time of issuance (specifically, the 10th day of the issue month). » | VERIFIED |
| Principal floor | issues from 2013 only | `mof-jgbi` | « The principal amount of JGBi issued in and after 2013 will be guaranteed at maturity (deflation floor). » | VERIFIED |
| Coupon floor | none | `mof-jgbi` | « Deflation Floor has no effect on interests » | VERIFIED |
| Pre-2016 coefficient rounding | 3 dp (seen only in a search summary) | — | — | UNVERIFIED |
| Missing / revised fixing | not found | — | — | UNVERIFIED |
| Rebasing 2020→2025 | chained by ratio of Ref Index on 10 Sep 2026; values already computed unchanged | `mof-coef`; `mof-notice-77` | « Ref Index and Indexation Coefficient before 10 th September 2026 which was already calculated based on old base CPI will not be modified » | VERIFIED |
| Official status of MoF files | indicative only | `mof-coef` | « These figures are offered for your information only. » | VERIFIED |

## Zero-coupon inflation swaps

The 2008 ISDA Inflation Derivatives Definitions are paywalled, so **lag and interpolation are
`UNVERIFIED` for all four swap conventions**. Public ISDA notes give only the following:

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
