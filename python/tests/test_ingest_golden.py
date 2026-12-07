"""Finanzagentur archive parser, crosscheck and data validation (synthetic XLSX, no network)."""

import csv
import datetime as dt
import shutil
import sys
from pathlib import Path

try:
    import iice.golden.finanzagentur  # noqa: F401
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

openpyxl = pytest.importorskip("openpyxl")

from iice.golden import crosscheck, finanzagentur as fa  # noqa: E402
from iice.ingest import validate  # noqa: E402
from iice.ingest.common import read_fixings  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


def make_archive(path: Path, dates_values, isins=("DE0001030559", "DE0001030567"), fmt="0.00000"):
    """Same layout as the published archives: column A empty, header row 10, metadata rows 11-17."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Deutsch"
    ws["B4"] = "Archiv Täglicher Referenzindex und Indexverhältniszahlen"
    ws["B10"] = "Datum"
    ws["C10"] = "Täglicher Referenzindex"
    meta = [
        ("Fälligkeit: 15.04.2030", "Zinsen ab: 10.04.2014", "Kupon: 0,50%", "1. Kupon: 15.04.2015", "Basisindex: 99,15592"),
        ("Fälligkeit: 15.04.2026", "Zinsen ab: 12.03.2015", "Kupon: 0,10%", "1. Kupon: 15.04.2016", "Basisindex: 99,41903"),
    ]
    for j, isin in enumerate(isins):
        col = 4 + j
        ws.cell(10, col, f"Index-Verhältniszahl {isin}")
        for k, v in enumerate(meta[j]):
            ws.cell(11 + k, col, v)
        ws.cell(16, col, "zum Tabellenbeginn")
        ws.cell(17, col, "zum letzten Indexstand")
    for i, (d, ref, *ratios) in enumerate(dates_values):
        r = 18 + i
        ws.cell(r, 2, dt.datetime.combine(d, dt.time())).number_format = "mm-dd-yy"
        for c, v in enumerate([ref, *ratios], start=3):
            if v is not None:
                ws.cell(r, c, v).number_format = fmt
    wb.save(path)


ROWS = [
    (dt.date(2026, 2, 28), 128.8825, 1.2998, None),
    (dt.date(2026, 3, 1), 128.89, 1.29987, 1.29643),
    (dt.date(2026, 3, 2), 100, None, 1.0),
]


def test_parse_archive_formats_published_strings(tmp_path):
    p = tmp_path / "a.xlsx"
    make_archive(p, ROWS)
    a = fa.parse_archive(p, "2015=100", "finanzagentur-archiv-bj2015")
    assert [c.isin for c in a.columns] == ["DE0001030559", "DE0001030567"]
    assert a.columns[0].meta == {
        "maturity_date": "2030-04-15", "dated_date": "2014-04-10", "coupon": "0.50",
        "first_coupon_date": "2015-04-15", "base_index": "99.15592",
    }
    rows = fa.golden_rows(a)
    assert a.nonempty_cells == len(rows) == 7
    assert rows[0] == ["FINANZAGENTUR", "DE0001030559", "2026-02-28", "ref_index", "128.88250", "2015=100", "finanzagentur-archiv-bj2015"]
    assert ["FINANZAGENTUR", "DE0001030559", "2026-02-28", "index_ratio", "1.29980", "2015=100", "finanzagentur-archiv-bj2015"] in rows
    # ref_index attached to the first ISIN alive that day
    assert ["FINANZAGENTUR", "DE0001030567", "2026-03-02", "ref_index", "100.00000", "2015=100", "finanzagentur-archiv-bj2015"] in rows


def test_parse_archive_rejects_unexpected_format(tmp_path):
    p = tmp_path / "a.xlsx"
    make_archive(p, ROWS, fmt="0.000")
    with pytest.raises(ValueError, match="number format"):
        fa.parse_archive(p, "2015=100", "k")
    make_archive(p, [(dt.date(2026, 3, 1), 128.891234, 1.0, 1.0)])
    with pytest.raises(ValueError, match="decimals"):
        fa.parse_archive(p, "2015=100", "k")


def test_published_string_exact():
    assert fa.published_string(1.0351, "0.00000") == "1.03510"
    assert fa.published_string(104, "0.00000") == "104.00000"
    with pytest.raises(ValueError):
        fa.published_string("1,0", "0.00000")


def test_instrument_toml_lists_base_index_per_base(tmp_path):
    p15, p25 = tmp_path / "a15.xlsx", tmp_path / "a25.xlsx"
    make_archive(p15, ROWS)
    make_archive(p25, ROWS)
    a15 = fa.parse_archive(p15, "2015=100", "finanzagentur-archiv-bj2015")
    a25 = fa.parse_archive(p25, "2025=100", "finanzagentur-archiv-bj2025")
    text = fa.instrument_toml("DE0001030559", [(a15, a15.columns[0]), (a25, a25.columns[0])])
    d = validate.tomllib.loads(text)
    assert set(d) == {"id", "family", "dated_date", "maturity_date", "coupon_percent",
                      "first_coupon_date", "source", "base_reference_index"}
    assert (d["family"], d["dated_date"], d["maturity_date"]) == ("DBR_EI", "2014-04-10", "2030-04-15")
    assert (d["coupon_percent"], d["first_coupon_date"]) == ("0.50", "2015-04-15")
    assert d["source"] == "finanzagentur-archiv-bj2015"
    assert "issue_date" not in d
    assert validate.check_instrument_keys(d) == []
    assert d["base_reference_index"] == [
        {"base": "2015=100", "value": "99.15592", "source": "finanzagentur-archiv-bj2015"},
        {"base": "2025=100", "value": "99.15592", "source": "finanzagentur-archiv-bj2025"},
    ]


def test_month_minus_crosses_year():
    assert crosscheck.month_minus(dt.date(2026, 3, 1), 3) == "2025-12"
    assert crosscheck.month_minus(dt.date(2026, 1, 1), 3) == "2025-10"


def _mini_data(tmp_path: Path) -> Path:
    # Only the DBR€i family, so that other families being added to data/ cannot break these tests.
    data = tmp_path / "data"
    (data / "indices").mkdir(parents=True)
    shutil.copy(REPO / "data" / "indices" / "HICPXT_EA.toml", data / "indices" / "HICPXT_EA.toml")
    (data / "conventions").mkdir()
    shutil.copy(REPO / "data" / "conventions" / "DBR_EI.toml", data / "conventions" / "DBR_EI.toml")
    (data / "instruments").mkdir()
    for ins in sorted((REPO / "data" / "instruments").glob("DE*.toml")):
        shutil.copy(ins, data / "instruments" / ins.name)
    shutil.copy(REPO / "data" / "sources.toml", data / "sources.toml")
    (data / "fixings").mkdir()
    (data / "fixings" / "HICPXT_EA.csv").write_text(
        "index_id,ref_month,base,value,vintage,revision,publisher,published_on,source_key,retrieved_on\n"
        "HICPXT_EA,2025-12,2015=100,128.89,final,0,EUROSTAT,,eurostat-hicp-api,2026-11-30\n"
        "HICPXT_EA,2025-11,2015=100,128.68,final,0,EUROSTAT,,eurostat-hicp-api,2026-11-30\n",
        encoding="utf-8")
    g = data / "golden" / "finanzagentur"
    g.mkdir(parents=True)
    (g / "archiv_referenzindex_bj2015.csv").write_text(
        "issuer,instrument_id,date,quantity,expected,base,source_key\n"
        "FINANZAGENTUR,DE0001030559,2026-03-01,ref_index,128.89000,2015=100,finanzagentur-archiv-bj2015\n"
        "FINANZAGENTUR,DE0001030559,2026-02-01,ref_index,128.70000,2015=100,finanzagentur-archiv-bj2015\n"
        "FINANZAGENTUR,DE0001030559,2026-02-02,ref_index,128.70500,2015=100,finanzagentur-archiv-bj2015\n",
        encoding="utf-8")
    return data


def test_crosscheck_reports_gaps_without_correcting(tmp_path):
    data = _mini_data(tmp_path)
    results, counts = crosscheck.crosscheck(data)
    assert counts == {"checked": 2, "first_ok": 1, "first_gap": 1, "missing": 0, "current_differs": 1}
    bad = [r for r in results if r["status"] == "first_gap"][0]
    assert (bad["fixing_month"], bad["finanzagentur"], bad["first_publication"]) == ("2025-11", "128.70000", "128.68")


def test_attested_rule_applied_twice_gives_no_gap(tmp_path, monkeypatch):
    """ADR-0010: fixings derived from the golden files, then cross-checked against them: 0 gaps."""
    from iice.ingest import eurostat
    monkeypatch.setitem(eurostat.ARCHIVE_FIXINGS, "2015=100", ("2025-11", "2025-12"))  # the mini archive's range
    data = _mini_data(tmp_path)
    (data / "fixings" / "HICPXT_EA.csv").unlink()
    (data / "golden" / "finanzagentur" / "archiv_referenzindex_bj2025.csv").write_text(
        "issuer,instrument_id,date,quantity,expected,base,source_key\n"
        "FINANZAGENTUR,DE0001030559,2026-03-01,ref_index,100.61000,2025=100,finanzagentur-archiv-bj2025\n",
        encoding="utf-8")
    raw = tmp_path / "raw"
    raw.mkdir()
    hdr = "DATAFLOW,LAST UPDATE,freq,unit,coicop18,geo,TIME_PERIOD,OBS_VALUE,OBS_FLAG,CONF_STATUS\n"
    pre = "ESTAT:PRC_HICP_MINR(1.0),18/11/26 11:00:00,M,"
    (raw / eurostat.raw_filename("M.I15.TOT_X_TBC.EA")).write_text(
        hdr + pre + "I15,TOT_X_TBC,EA,2025-10,129.07,,\n" + pre + "I15,TOT_X_TBC,EA,2025-11,128.70,,\n"
        + pre + "I15,TOT_X_TBC,EA,2025-12,128.91,,\n", encoding="utf-8")
    (raw / eurostat.raw_filename("M.I25.TOT_X_TBC.EA")).write_text(
        hdr + pre + "I25,TOT_X_TBC,EA,2025-12,100.61,,\n", encoding="utf-8")
    stats = eurostat.update_fixings(data / "fixings", raw, offline=True, retrieved_on="2026-11-30",
                                    golden_dir=data / "golden" / "finanzagentur")
    assert stats["attested"] == 3 and stats["attested_differs"] == 1
    assert sorted(stats["not_attested"]) == [("2025-10", "2015=100")]
    rows = read_fixings(data / "fixings" / "HICPXT_EA.csv")
    dec = [(f.value, f.vintage, f.revision, f.source_key) for f in rows if (f.ref_month, f.base) == ("2025-12", "2015=100")]
    assert dec == [("128.89", "final", 0, "finanzagentur-archiv-bj2015"), ("128.91", "revised", 1, "eurostat-hicp-api")]
    nov = [(f.value, f.revision, f.source_key) for f in rows if (f.ref_month, f.base) == ("2025-11", "2015=100")]
    assert nov == [("128.70", 0, "eurostat-hicp-api")]  # equal to the API: one row, API source
    _, counts = crosscheck.crosscheck(data)
    assert counts["first_gap"] == 0 and counts["missing"] == 0 and counts["current_differs"] == 1
    again = eurostat.update_fixings(data / "fixings", raw, offline=True, retrieved_on="2026-12-01",
                                    golden_dir=data / "golden" / "finanzagentur")
    assert again["new"] == again["revised"] == 0


def test_failed_archive_download_leaves_the_previous_golden_set_whole(tmp_path, monkeypatch):
    """The 2015 archive downloads, the 2025 one is refused: no golden file changes, so eurostat never
    reads a fresh 2015 file next to a stale or missing 2025 one."""
    out, raw = tmp_path / "golden", tmp_path / "raw"
    for d in (out, raw):
        d.mkdir()
    for csv_name, _, _ in fa.ARCHIVES.values():
        (out / csv_name).write_text("previous run\n", encoding="utf-8")
    (out / "manifest.csv").write_text("previous run\n", encoding="utf-8")
    before = {p.name: p.read_bytes() for p in out.iterdir()}

    def download(url, dest, validate):
        if "bj2025" in url:
            raise ValueError(f"{url}: rejected, {dest} kept: HTTP 503")
        make_archive(dest, ROWS)
        return dest.read_bytes()

    monkeypatch.setattr(fa, "download", download)
    with pytest.raises(ValueError, match="bj2025"):
        fa.run(out, raw, False, "2026-12-03", None)
    assert {p.name: p.read_bytes() for p in out.iterdir()} == before


def test_attested_value_must_be_exact_at_two_decimals(tmp_path):
    from iice.ingest import eurostat
    g = tmp_path / "g"
    g.mkdir()
    for csv_name, _, base in eurostat.ARCHIVES.values():
        (g / csv_name).write_text(
            "issuer,instrument_id,date,quantity,expected,base,source_key\n"
            f"FINANZAGENTUR,DE0001030559,2026-03-01,ref_index,128.89100,{base},k\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not exact at 2 decimals"):
        eurostat.attested_first_publications(g, "2026-11-30")


def test_validate_repo_data_and_detects_errors(tmp_path):
    assert validate.validate(REPO / "data").errors == []
    data = _mini_data(tmp_path)
    assert validate.validate(data).errors == []
    conv = data / "conventions" / "DBR_EI.toml"
    conv.write_text(conv.read_text(encoding="utf-8").replace('source = "bund-ilb-page"', 'source = "nowhere"', 1)
                    .replace("[lag_months]", "[lag_monthz]")
                    .replace('"daily_linear"', '"linear"'), encoding="utf-8")
    errors = validate.validate(data).errors
    assert any("missing field lag_months" in e for e in errors)
    assert any("lag_monthz: unknown field" in e for e in errors)
    assert any("'linear' not in" in e for e in errors)
    assert any("'nowhere' not in the source bibliography" in e for e in errors)


def _conv_with(tmp_path: Path, old: str, new: str) -> list[str]:
    data = _mini_data(tmp_path)
    conv = data / "conventions" / "DBR_EI.toml"
    text = conv.read_text(encoding="utf-8")
    assert old in text
    conv.write_text(text.replace(old, new, 1), encoding="utf-8")
    return validate.validate(data).errors


def test_convention_fields_carry_extract_note_and_coupon_floor():
    d = validate.tomllib.loads((REPO / "data" / "conventions" / "DBR_EI.toml").read_text(encoding="utf-8"))
    for name in validate.CONVENTION_FIELDS:
        assert {"value", "source", "status"} <= set(d[name]) <= {"value", "source", "status", "extract",
                                                                "note", "switches"}
    assert d["coupon_floor"] == {
        "value": "none", "source": "bund-ilb-page", "status": "VERIFIED",
        "extract": "kann die Zinszahlung geringer ausfallen als das Produkt aus Kupon und Nennwert."}
    assert (d["ratio_inputs"]["value"], d["ratio_inputs"]["status"]) == ("rounded_ref", "VERIFIED")


def test_convention_rejects_unknown_key_in_field(tmp_path):
    errors = _conv_with(tmp_path, '[coupon_floor]\nvalue = "none"', '[coupon_floor]\ncomment = "x"\nvalue = "none"')
    assert any("coupon_floor" in e and "field needs" in e for e in errors)


def test_convention_coupon_floor_vocabulary(tmp_path):
    errors = _conv_with(tmp_path, '[coupon_floor]\nvalue = "none"', '[coupon_floor]\nvalue = "zero"')
    assert any("'zero' not in ['coupon_floor', 'none']" in e for e in errors)


def test_rebasing_rule_none_forbids_switches(tmp_path):
    old = '[rebasing_rule]\nvalue = "published_base_index"\nswitches'
    errors = _conv_with(tmp_path, old, '[rebasing_rule]\nvalue = "none"\nswitches')
    assert any("rebasing_rule" in e and "switches not allowed" in e for e in errors)
    assert not any("not in ['none', 'published_base_index']" in e for e in errors)


def test_rebasing_rule_published_base_index_needs_switches(tmp_path):
    old = 'switches = [{ from_base = "2005=100", to_base = "2015=100", effective_from = "2016-03-01" }, { from_base = "2015=100", to_base = "2025=100", effective_from = "2026-03-02" }]\n'
    errors = _conv_with(tmp_path, old, "")
    assert any("switches must be a non-empty list" in e for e in errors)


def test_instrument_keys_contract():
    base = {"id": "DE0001030559", "family": "DBR_EI", "dated_date": "2014-04-10",
            "maturity_date": "2030-04-15", "base_reference_index": []}
    assert validate.check_instrument_keys(base) == []
    assert validate.check_instrument_keys({**base, "issue_date": "2014-04-10", "name": "x",
                                           "coupon_percent": "0.50", "source": "k"}) == []
    no_dated = {k: v for k, v in base.items() if k != "dated_date"}
    assert validate.check_instrument_keys(no_dated) == ["missing dated_date"]
    assert validate.check_instrument_keys({**base, "base_date": "2014-04-10"}) == ["unknown key 'base_date'"]
    assert validate.check_instrument_keys({**base, "first_coupon_date": "15.04.2015"}) == [
        "first_coupon_date is not an ISO date"]


def test_rescale_variants_coincide_for_positive_values():
    # 99.15592 x 100.61/128.89 = 77.3999309...: both variants give the published 77.39993
    assert validate.rescale_variants("99.15592", "128.89", "100.61") == ("77.39993", "77.39993")
    # For x > 0, T6->R5 (truncate 6, HalfUp 5) equals HalfUp 5: both round up iff the remainder
    # below the 5th decimal is >= 0.000005. Boundary cases:
    for x in ("1.000005", "1.0000049999999", "1.00000500001", "77.399935", "77.3999349"):
        t6r5, r5 = validate.rescale_variants(x, "1", "1")
        assert t6r5 == r5


def test_ratio_inputs_t6r5_and_raw_ref():
    from fractions import Fraction
    from iice.golden import ratio_inputs as ri
    assert str(ri.t6r5(Fraction(1000005, 10**6))) == "1.00001"
    assert str(ri.t6r5(Fraction(10000049, 10**7))) == "1.00000"  # truncation first: 1.000004
    fix = {("2025-12", "2015=100"): "128.89", ("2026-01", "2015=100"): "128.15"}
    # 2026-03-16: 128.89 + 15/31 x (128.15 - 128.89)
    assert ri.raw_ref(dt.date(2026, 3, 16), fix, "2015=100") == Fraction(12889, 100) + Fraction(15, 31) * Fraction(-74, 100)
    assert ri.raw_ref(dt.date(2026, 4, 1), fix, "2015=100") is None


def test_validate_per_family_source_files_and_duplicates(tmp_path):
    data = _mini_data(tmp_path)
    main = (data / "sources.toml").read_text(encoding="utf-8")
    first = main.index("[")
    second = main.index("\n[", first + 1)
    (data / "sources").mkdir()
    # Moving one entry into data/sources/ keeps the data valid.
    (data / "sources" / "moved.toml").write_text(main[first:second], encoding="utf-8")
    (data / "sources.toml").write_text(main[:first] + main[second + 1:], encoding="utf-8")
    assert validate.validate(data).errors == []
    # Defining the same key in two files is an error.
    (data / "sources" / "dup.toml").write_text(main[first:second], encoding="utf-8")
    assert any("source key defined twice" in e for e in validate.validate(data).errors)
