"""MEF coefficient CSV parser (stored MEF files, no network)."""

import csv
import json
import shutil
import sys
from pathlib import Path

try:
    import iice.golden.mef  # noqa: F401
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from iice.golden import mef, retrieval  # noqa: E402
from iice.ingest.common import sha256_file  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "mef"
F2026 = FIX / "Coefficienti-di-indicizzazione-BTPEi-10-anni-marzo-2026-base-15.11.2023.csv"
F2020 = FIX / "Coefficienti_di_indicizzazione_BTPEi_5_anni_luglio_2020_xbase_29.06.2020x.csv"


def test_parse_2026_layout_utf8_base_2025():
    cf = mef.parse_csv(F2026.read_bytes(), F2026.name)
    assert (cf.isin, cf.dated_date, cf.maturity_date, cf.coupon) == ("IT0005588881", "2023-11-15", "2036-05-15", "1.80")
    assert (cf.base, cf.base_date, cf.base_ir) == ("2025=100", "2023-11-15", "96.67324")
    assert len(cf.rows) == cf.nonempty_values == 31
    assert cf.rows[0] == ("2026-03-01", "1.04072")
    assert cf.rows[-1] == ("2026-03-31", "1.03472")


def test_parse_2020_layout_cp1252_base_2015_and_short_values():
    data = F2020.read_bytes()
    assert b"\x80" in data  # euro sign in cp1252: not valid UTF-8
    cf = mef.parse_csv(data, F2020.name)
    assert (cf.isin, cf.dated_date, cf.maturity_date, cf.coupon) == ("IT0005415416", "2020-06-29", "2026-05-15", "0.65")
    assert (cf.base, cf.base_ir) == ("2015=100", "105.04067")
    assert len(cf.rows) == cf.nonempty_values == 31
    assert cf.rows[0] == ("2020-07-01", "1.00018")
    # published as « 1 » (trailing zeros dropped by the export): padded, value unchanged
    assert dict(cf.rows)["2020-07-06"] == "1.00000"
    assert dict(cf.rows)["2020-07-07"] == "0.99996"


def test_five_decimals():
    assert mef.five_decimals("1") == "1.00000"
    assert mef.five_decimals("1,0001") == "1.00010"
    assert mef.five_decimals("1,24731") == "1.24731"
    with pytest.raises(ValueError):
        mef.five_decimals("1,000001")


def test_parse_rejects_missing_footer_and_bad_value():
    text = F2026.read_bytes().decode("utf-8-sig")
    no_footer = text.replace("era pari a", "valeva").encode("utf-8")
    with pytest.raises(ValueError, match="footer"):
        mef.parse_csv(no_footer, "x.csv")
    bad = text.replace(";01-mar-26;1,04072", ";01-mar-26;n.d.").encode("utf-8")
    with pytest.raises(ValueError, match="bad value"):
        mef.parse_csv(bad, "x.csv")
    wrong_base_date = text.replace("al tempo base 15/11/2023", "al tempo base 16/11/2023").encode("utf-8")
    with pytest.raises(ValueError, match="godimento"):
        mef.parse_csv(wrong_base_date, "x.csv")


def test_html_link_extraction():
    page = ('<a href="/it/debito_pubblico/dati_statistici/coefficienti_di_indicizzazione_btpei/'
            'coefficienti_indicizzazione_15_11_23_10anni/index.html">x</a>'
            '<a href="/export/sites/sitodt/a/b.csv">c</a><a href="/export/sites/sitodt/a/b.pdf">p</a>'
            '<option value="2026">2026</option><option value="2025">2025</option>')
    assert mef.bond_pages(page) == [mef.SITE + "/it/debito_pubblico/dati_statistici/coefficienti_di_indicizzazione_btpei/"
                                    "coefficienti_indicizzazione_15_11_23_10anni/"]
    assert mef.csv_links(page) == [mef.SITE + "/export/sites/sitodt/a/b.csv"]


def test_run_offline_writes_golden_manifest_and_instrument(tmp_path):
    raw = tmp_path / "raw"
    urls = []
    for i, f in enumerate((F2026, F2020)):
        url = f"{mef.SITE}/export/sites/sitodt/series_{i}/{f.name}"
        dest = mef.raw_path(raw, url)
        dest.parent.mkdir(parents=True)
        shutil.copy(f, dest)
        retrieval.record(raw, mef.manifest_file(dest), sha256_file(dest), "2026-11-30")  # an earlier fetch
        urls.append(url)
    inv = [mef.BondPage("https://example.invalid/", "Coefficienti di indicizzazione", "outstanding", [2020, 2026], urls)]
    raw.mkdir(exist_ok=True)
    (raw / "inventory.json").write_text(json.dumps([vars(b) for b in inv]), encoding="utf-8")
    out, ins = tmp_path / "golden", tmp_path / "instruments"
    values, rows = mef.run(out, raw, offline=True, retrieved_on="2026-12-01", instruments_dir=ins)
    assert values == rows == 62
    with open(out / "IT0005588881.csv", newline="") as fh:
        g = list(csv.DictReader(fh))
    assert list(g[0]) == mef.GOLDEN_HEADER
    assert g[0] == {"issuer": "MEF", "instrument_id": "IT0005588881", "date": "2026-03-01", "quantity": "index_ratio",
                    "expected": "1.04072", "base": "2025=100", "source_key": "mef-coefficienti-b2025"}
    with open(out / "manifest.csv", newline="") as fh:
        m = list(csv.DictReader(fh))
    assert len(m) == 2 and all(len(r["sha256"]) == 64 for r in m)
    assert {r["retrieved_on"] for r in m} == {"2026-11-30"}  # offline: nothing retrieved on 2026-12-01
    toml = (ins / "IT0005415416.toml").read_text(encoding="utf-8")
    assert 'dated_date = "2020-06-29"' in toml and 'value = "105.04067"' in toml and 'family = "BTP_EI"' in toml
