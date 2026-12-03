# Data licences

This page lists the reuse conditions of each publisher whose data is stored in `data/`, in the fixings and in the golden files. The pages were read on 2026-12-02, and the quotes are word for word. `data/sources/licences.toml` holds the full bibliography under the keys `licence-*`. The code is under Apache-2.0 (`LICENSE`). The data keeps the terms of its publisher. This page records what the publishers' pages say. It is not legal advice.

The `redistribution` column takes three values:

- `yes`: the page explicitly authorises reuse or redistribution, and the table lists its conditions.
- `no`: the page forbids it.
- `UNVERIFIED`: no explicit text was read, or the text does not clearly cover the files.

| Publisher | Data in the repo | Licence / conditions | Quote | URL (read 2026-12-02) | Attribution required | redistribution |
|---|---|---|---|---|---|---|
| Eurostat | `fixings/HICPXT_EA.csv` (646 rows from the HICP API; 51 more rows come from Finanzagentur files, see below) | Eurostat reuse policy (Commission Decision of 12 December 2011, cited by the page; decision text not read) | « Reuse of statistical data, metadata, publications, and other dissemination tools published on this website for commercial or non-commercial purposes is authorised provided the source is acknowledged. » | https://ec.europa.eu/eurostat/web/main/help/copyright-notice | « Source: [digital object identifier (DOI) number of the Eurostat dataset], [access date] »; changes must be indicated | yes |
| INSEE | `fixings/FRCPI_XT.csv` rows from BDM (778 rows) | Licence Ouverte / Open Licence 2.0 (Etalab), « Unless otherwise stated » | « This license allows free reuse, including for commercial purposes, provided that the source is mentioned in the form "Source: Insee," » | https://www.insee.fr/en/information/2409130 | « Source: Insee », date of last update when known; meaning not altered | yes |
| ONS | `fixings/UKRPI.csv`, `fixings/UKCPIH.csv` | Open Government Licence v3.0 | « Most content on this website is available under the Open Government Licence (OGL). » OGL: « You are free to: copy , publish, distribute and transmit the Information » | https://www.ons.gov.uk/help/termsandconditions ; https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/ | « Contains public sector information licensed under the Open Government Licence v3.0. » | yes |
| US Treasury (Fiscal Data) | `golden/treasury/` ; 222 rows of `fixings/USCPI_U_NSA.csv` (source `fiscaldata-tips-detail`) | Fiscal Data open data statement | « The data is offered free, without restriction, and available to copy, adapt, redistribute, or otherwise use for non-commercial or commercial purposes. » | https://fiscaldata.treasury.gov/api-documentation/ | none stated | yes |
| Deutsche Finanzagentur | `golden/finanzagentur/` ; 51 rows of `fixings/HICPXT_EA.csv` | Impressum, copyright notice | « Sie können unsere Informationen speichern, weitergeben und vervielfältigen » / « Die Informationen dürfen nicht verändert oder verfälscht werden. » | https://www.deutsche-finanzagentur.de/de/impressum | « Quellenangabe » requested; a specimen copy is requested for publications | yes, conditional: files unmodified, source named. The page speaks of the site's « Informationen », not of the XLSX files by name; the files in `golden/` are byte-identical to the downloads (sha256 in the manifest) |
| Tesoro Público (Spain) | `golden/tesoro/` | Legal notice, conditions for use | « shall be carried out faithfully, without any manipulation or alteration of the content, and the D.G.del Tesoro y Política Financiera shall always be cited as the source. » | https://www.tesoro.es/en/aviso-legal | « D.G.del Tesoro y Política Financiera » as source; buyers of sold material must be told the information is free on the site | yes, conditional: other use « is authorised only if the following terms and conditions are observed »; files unmodified. The page also says « does not grant any general licence » |
| Statistics Bureau of Japan | `fixings/JPCPI_XFF.csv` | Public Data License 1.0 (PDL 1.0, compatible with CC BY 4.0) | « Commercial use of Content is also permitted. » ; « The user must cite the source when using the Content. » | https://www.stat.go.jp/english/info/riyou.html ; https://www.digital.go.jp/en/resources/open_data/public_data_license_v1.0 | « Source: Statistics Bureau, Ministry of Internal Affairs and Communications website (URL of the relevant page) »; a statement that the content was edited if it was | yes |
| Ministry of Finance Japan | `golden/mof/` | Public Data License 1.0 | « Public Data License (Version 1.0; PDL 1.0) [Digital Agency website] applies unless any rights are indicated. » | https://www.mof.go.jp/english/about_mof/notice/index.html | source citation as PDL 1.0 requires (CC BY compatible); the MOF-specific citation examples were not read | yes |
| MEF Italy | `golden/mef/` (1052 files) | none found: the « Note legali » page returned no reuse text | page loads, heading « Note legali », no text on reuse | https://www.dt.mef.gov.it/it/note_legali.html | unknown | UNVERIFIED |
| BLS | `fixings/USCPI_U_NSA.csv` rows from the BLS API (1147 rows) | not read: bls.gov refuses automated clients | — | https://www.bls.gov/opub/copyright-information.htm (to be saved by hand) | unknown | UNVERIFIED |
| UK DMO | `golden/dmo/` (5 files) | not read: dmo.gov.uk refuses automated clients. ONS's OGL does not cover DMO files | — | https://www.dmo.gov.uk/ (terms page, to be saved by hand) | unknown | UNVERIFIED |
| AFT (France) | `golden/aft/`, `golden/aft-oati/` (3 files) ; 336 rows of `fixings/FRCPI_XT.csv` (source `aft-oati-ipc`, INSEE index copied from an AFT file) | not read: aft.gouv.fr refuses automated clients | — | https://www.aft.gouv.fr/ (legal notice, to be saved by hand) | unknown | UNVERIFIED |

One row in `fixings/USCPI_U_NSA.csv` comes from a TreasuryDirect PDF, with source `td-cpi-2601` and publisher `US_TREASURY`. No TreasuryDirect terms page was read, because the policies page returned 404. That row is therefore UNVERIFIED, like the BLS rows.

Our CSV files transcribe published values and change none of them. Eurostat and the Statistics Bureau of Japan require a statement when data was edited. The repository's files are extracts, so that statement goes with them, in `NOTICE`.

## Excluded from the PyPI package

These whole paths, relative to `data/`, have the verdict `UNVERIFIED`:

- `golden/aft/`, `golden/aft-oati/` (AFT)
- `golden/dmo/` (DMO)
- `golden/mef/` (MEF)
- `fixings/USCPI_U_NSA.csv` (BLS rows and one TreasuryDirect row. The 222 Fiscal Data rows are `yes`, but the file mixes both.)

A path list cannot split one mixed file. `fixings/FRCPI_XT.csv` holds 336 AFT rows with source `aft-oati-ipc`, which are UNVERIFIED, next to INSEE rows, which are `yes`. The packaging owner decides whether to exclude the file or to remove those rows from the packaged copy. This page changes nothing, because no value of `data/` may be changed. The 51 rows of `fixings/HICPXT_EA.csv` sourced from Finanzagentur are `yes`, under conditions..

This page does not cover `data/raw/`. It is git-ignored and must not ship.

When the BLS, DMO and AFT pages are saved and read, their verdicts get updated here, in `data/sources/licences.toml` and in the manifests.
