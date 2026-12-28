#include <gtest/gtest.h>

#include <filesystem>
#include <fstream>
#include <string>

#include "iice/io/data_dir.hpp"
#include "iice/io/toml_loaders.hpp"
#include "support.hpp"

using namespace iice;
using namespace iice::io;
using iice::testing::ConvSpec;

namespace {

const std::string kMini = std::string(IICE_TEST_FIXTURES_DIR) + "/mini_data";

// Replace the first occurrence of `from` in `text`; fails the test if absent.
std::string replace(std::string text, const std::string& from, const std::string& to) {
    const auto pos = text.find(from);
    EXPECT_NE(pos, std::string::npos) << from;
    if (pos != std::string::npos) text.replace(pos, from.size(), to);
    return text;
}

template <class T>
void expect_data_error(const Expected<T>& r, const std::string& key, const std::string& message_part = "") {
    ASSERT_FALSE(r.has_value()) << "expected a DataFormat error on " << key;
    EXPECT_EQ(r.error().code, ErrorCode::DataFormat) << r.error().what();
    EXPECT_EQ(r.error().get("key"), key) << r.error().what();
    if (!message_part.empty()) {
        EXPECT_NE(r.error().what().find(message_part), std::string::npos) << r.error().what();
    }
}

const char* kInstrument = R"(id = "DE0000000001"
family = "TEST_EI"
dated_date = "2014-04-10"
maturity_date = "2030-04-15"
name = "Test linker"
coupon_percent = "0.50"
first_coupon_date = "2015-04-15"
source = "test-src"

[[base_reference_index]]
base = "2015=100"
value = "99.15592"
source = "test-src"

[[base_reference_index]]
base = "2025=100"
value = "77.39993"
source = "test-src"
)";

}  // namespace

// ---- data directory ---------------------------------------------------------

TEST(LoaderDataDir, LoadsMiniData) {
    auto data = load_data_dir(kMini);
    ASSERT_TRUE(data.has_value()) << data.error().what();
    EXPECT_NE(data->indices.find(IndexId("TESTIDX")), nullptr);
    EXPECT_NE(data->conventions.find(ConventionId("TEST_EI")), nullptr);
    const Instrument* ins = data->instruments.find(InstrumentId("TEST00000001"));
    ASSERT_NE(ins, nullptr);
    EXPECT_EQ(ins->dated_date.to_string(), "2020-04-15");
    EXPECT_EQ(ins->maturity_date.to_string(), "2030-04-15");
    EXPECT_FALSE(ins->issue_date.has_value());
    ASSERT_TRUE(ins->coupon_percent.has_value());
    EXPECT_EQ(ins->coupon_percent->to_string(), "0.10");
    EXPECT_EQ(data->fixings.size(), 8U);
    EXPECT_EQ(data->calendars.size(), 1U);
    EXPECT_TRUE(check_source_keys(*data).empty());
}

TEST(LoaderDataDir, MissingDirectoryIsIoError) {
    auto data = load_data_dir(kMini + "/does-not-exist");
    ASSERT_FALSE(data.has_value());
    EXPECT_EQ(data.error().code, ErrorCode::IoError);
}

TEST(LoaderDataDir, ReportsUnknownSourceKeys) {
    auto data = load_data_dir(kMini);
    ASSERT_TRUE(data.has_value());
    data->sources.erase("test-rebase");
    const auto problems = check_source_keys(*data);
    ASSERT_FALSE(problems.empty());
    EXPECT_NE(problems.front().find("test-rebase"), std::string::npos);
}

// Copies the mini data set to a fresh temporary directory the test can modify.
std::filesystem::path copy_mini(const std::string& name) {
    namespace fs = std::filesystem;
    const fs::path dst = fs::temp_directory_path() / ("iice-" + name);
    fs::remove_all(dst);
    fs::copy(kMini, dst, fs::copy_options::recursive);
    return dst;
}

void write_file(const std::filesystem::path& p, const std::string& text) {
    std::filesystem::create_directories(p.parent_path());
    std::ofstream(p, std::ios::binary) << text;
}

TEST(LoaderDataDir, SourcesMayBeSplitPerFamily) {
    const auto dir = copy_mini("sources-split");
    write_file(dir / "sources" / "family.toml",
               "[family-only]\ndocument = \"Family terms\"\nurl = \"https://example.invalid/f\"\n");
    auto data = load_data_dir(dir.string());
    ASSERT_TRUE(data.has_value()) << data.error().what();
    EXPECT_EQ(data->sources.count("family-only"), 1U);
    EXPECT_EQ(data->sources.count("test-terms"), 1U);
    std::filesystem::remove_all(dir);
}

TEST(LoaderDataDir, SourceKeyDefinedTwiceIsDataFormat) {
    const auto dir = copy_mini("sources-dup");
    write_file(dir / "sources" / "dup.toml",
               "[test-terms]\ndocument = \"Duplicate\"\nurl = \"https://example.invalid/d\"\n");
    auto data = load_data_dir(dir.string());
    ASSERT_FALSE(data.has_value());
    EXPECT_EQ(data.error().code, ErrorCode::DataFormat);
    EXPECT_NE(std::string(data.error().what()).find("test-terms"), std::string::npos);
    std::filesystem::remove_all(dir);
}

TEST(LoaderDataDir, DirectoryWithoutDataStructureIsIoError) {
    auto data = load_data_dir("/usr");
    ASSERT_FALSE(data.has_value());
    EXPECT_EQ(data.error().code, ErrorCode::IoError) << data.error().what();
}

// Every base a data file names must be a base of its index.
TEST(LoaderDataDir, UnknownBaseIsDataFormat) {
    const struct {
        const char* file;
        const char* from;
        const char* to;
    } cases[] = {
        {"fixings/TESTIDX.csv", "TESTIDX,2026-02,B2,", "TESTIDX,2026-02,B9,"},
        {"instruments/TEST00000001.toml", "{ base = \"B2\"", "{ base = \"B9\""},
        {"conventions/TEST_EI.toml", "to_base = \"B2\"", "to_base = \"B9\""},
    };
    for (const auto& c : cases) {
        const auto dir = copy_mini("unknown-base");
        auto text = read_file(dir / c.file);
        ASSERT_TRUE(text.has_value());
        write_file(dir / c.file, replace(*text, c.from, c.to));
        auto data = load_data_dir(dir.string());
        ASSERT_FALSE(data.has_value()) << c.file;
        EXPECT_EQ(data.error().code, ErrorCode::DataFormat) << data.error().what();
        EXPECT_EQ(data.error().get("base"), "B9") << data.error().what();
        std::filesystem::remove_all(dir);
    }
}

// ---- conventions --------------------------------------------------------------

TEST(LoaderConvention, ParsesAllFields) {
    ConvSpec spec;
    spec.rebasing = "published_base_index";
    spec.switches = R"([{ from_base = "B1", to_base = "B2", effective_from = "2026-03-02" }])";
    const Convention c = spec.build();
    EXPECT_EQ(c.id.str(), "TEST_EI");
    EXPECT_EQ(c.lag_months.value, 3);
    EXPECT_EQ(c.interpolation.value, Interpolation::DailyLinear);
    EXPECT_EQ(c.ref_index_rounding.value.size(), 2U);
    EXPECT_EQ(c.ref_index_rounding.value[0], (RoundingRule{6, RoundingMode::Truncate}));
    EXPECT_EQ(c.ratio_inputs.value, RatioInputs::RoundedRef);
    EXPECT_EQ(c.fixing_policy.value, FixingPolicy::FirstPublication);
    ASSERT_EQ(c.rebasing_rule.value.switches.size(), 1U);
    EXPECT_EQ(c.rebasing_rule.value.switches[0].effective_from.to_string(), "2026-03-02");
    EXPECT_EQ(c.base_for(iice::testing::D("2026-03-01"))->str(), "B1");
    EXPECT_EQ(c.base_for(iice::testing::D("2026-03-02"))->str(), "B2");
    EXPECT_EQ(c.field_meta.at("lag_months").source.str(), "test-src");
    EXPECT_FALSE(c.coupon_floor.has_value());
}

TEST(LoaderConvention, ExtractAndNoteAreKeptAndTraced) {
    std::string toml = ConvSpec{}.to_toml();
    toml = replace(toml, R"(lag_months = { value = 3, source = "test-src", status = "VERIFIED" })",
                   R"(lag_months = { value = 3, source = "test-src", status = "VERIFIED", extract = "des dritten Monats", note = "M-3" })");
    auto c = parse_convention_toml(toml, "inline");
    ASSERT_TRUE(c.has_value()) << c.error().what();
    EXPECT_EQ(c->field_meta.at("lag_months").extract, "des dritten Monats");
    EXPECT_EQ(c->field_meta.at("lag_months").note, "M-3");

    ConventionRegistry reg;
    reg.add(*c);
    IndexRegistry idx;
    IndexDefinition def;
    def.id = IndexId("TESTIDX");
    def.current_base = BaseId("B");
    idx.add(def);
    FixingStore fx;
    for (const char* m : {"2026-01", "2026-02"}) {
        Fixing f;
        f.index = IndexId("TESTIDX");
        f.ref_month = iice::testing::M(m);
        f.base = BaseId("B");
        f.value = iice::testing::Dec("100.00");
        f.published = "100.00";
        f.publisher = "TEST";
        f.source = SourceKey("test-src");
        ASSERT_TRUE(fx.add(f).has_value());
    }
    Engine eng(idx, fx, reg, {});
    auto r = eng.reference_index_for_convention(ConventionId("TEST_EI"), iice::testing::D("2026-04-10"), iice::testing::traced());
    ASSERT_TRUE(r.has_value()) << r.error().what();
    bool found = false;
    for (const auto& step : r->trace->steps()) {
        if (step.kind == "convention" && step.get("field") == "lag_months") {
            EXPECT_EQ(step.get("extract"), "des dritten Monats");
            EXPECT_EQ(step.get("note"), "M-3");
            found = true;
        }
    }
    EXPECT_TRUE(found);
}

TEST(LoaderConvention, UnknownTopLevelKeyIsDataFormat) {
    const std::string toml =
        ConvSpec{}.to_toml() + "rebased_inputs = { value = \"unrounded_notional\", source = \"s\", status = \"UNVERIFIED\" }\n";
    expect_data_error(parse_convention_toml(toml, "inline"), "rebased_inputs", "unknown key");
}

TEST(LoaderConvention, UnknownKeyInsideFieldIsDataFormat) {
    std::string toml = ConvSpec{}.to_toml();
    toml = replace(toml, R"(lag_months = { value = 3, source = "test-src", status = "VERIFIED" })",
                   R"(lag_months = { value = 3, source = "test-src", status = "VERIFIED", page = "3" })");
    expect_data_error(parse_convention_toml(toml, "inline"), "lag_months.page", "unknown key");
}

TEST(LoaderConvention, SwitchesOnlyAllowedInRebasingRule) {
    std::string toml = ConvSpec{}.to_toml();
    toml = replace(toml, R"(lag_months = { value = 3, source = "test-src", status = "VERIFIED" })",
                   R"(lag_months = { value = 3, source = "test-src", status = "VERIFIED", switches = [] })");
    expect_data_error(parse_convention_toml(toml, "inline"), "lag_months.switches");
}

TEST(LoaderConvention, SwitchMayNameItsOwnSource) {
    ConvSpec spec;
    spec.rebasing = "published_base_index";
    spec.switches = R"([{ from_base = "B0", to_base = "B1", effective_from = "2016-03-01", source = "old-src" },
                        { from_base = "B1", to_base = "B2", effective_from = "2026-03-02" }])";
    const Convention c = spec.build();
    ASSERT_EQ(c.rebasing_rule.value.switches.size(), 2U);
    ASSERT_TRUE(c.rebasing_rule.value.switches[0].source.has_value());
    EXPECT_EQ(c.rebasing_rule.value.switches[0].source->str(), "old-src");
    EXPECT_FALSE(c.rebasing_rule.value.switches[1].source.has_value());
}

TEST(LoaderConvention, SwitchSourceThatIsNotAStringIsDataFormat) {
    ConvSpec spec;
    spec.rebasing = "published_base_index";
    spec.switches = R"([{ from_base = "B1", to_base = "B2", effective_from = "2026-03-02", source = 123 }])";
    expect_data_error(parse_convention_toml(spec.to_toml(), "inline"), "rebasing_rule.switches[0].source");
}

TEST(LoaderConvention, EmptySwitchSourceIsDataFormat) {
    ConvSpec spec;
    spec.rebasing = "published_base_index";
    spec.switches = R"([{ from_base = "B1", to_base = "B2", effective_from = "2026-03-02", source = "" }])";
    expect_data_error(parse_convention_toml(spec.to_toml(), "inline"), "rebasing_rule.switches[0].source");
}

TEST(LoaderConvention, UnknownKeyInsideSwitchIsDataFormat) {
    ConvSpec spec;
    spec.rebasing = "published_base_index";
    spec.switches = R"([{ from_base = "B1", to_base = "B2", effective_from = "2026-03-02", rounding = 5 }])";
    expect_data_error(parse_convention_toml(spec.to_toml(), "inline"), "rebasing_rule.switches[0].rounding");
}

TEST(LoaderConvention, RebasingNoneWithSwitchesIsDataFormat) {
    ConvSpec spec;
    spec.rebasing = "none";
    spec.switches = R"([{ from_base = "B1", to_base = "B2", effective_from = "2026-03-02" }])";
    expect_data_error(parse_convention_toml(spec.to_toml(), "inline"), "rebasing_rule.switches", "not allowed");
}

TEST(LoaderConvention, TwoSwitchesOnOneDateIsDataFormat) {
    ConvSpec spec;
    spec.rebasing = "published_base_index";
    spec.switches = R"([{ from_base = "B1", to_base = "B2", effective_from = "2026-03-02" },
                        { from_base = "B2", to_base = "B3", effective_from = "2026-03-02" }])";
    expect_data_error(parse_convention_toml(spec.to_toml(), "inline"), "rebasing_rule.switches[1].effective_from");
}

TEST(LoaderConvention, EmptyRoundingChainIsDataFormat) {
    ConvSpec spec;
    spec.ref_rounding = "[]";
    expect_data_error(parse_convention_toml(spec.to_toml(), "inline"), "ref_index_rounding.value", "empty");
}

TEST(LoaderConvention, RebasingNoneWithoutSwitchesLoads) {
    ConvSpec spec;
    spec.rebasing = "none";
    const auto c = io::parse_convention_toml(spec.to_toml(), "inline");
    ASSERT_TRUE(c.has_value()) << c.error().what();
    EXPECT_EQ(c->rebasing_rule.value.method, "none");
    EXPECT_TRUE(c->rebasing_rule.value.switches.empty());
}

TEST(LoaderConvention, NonStringExtractIsDataFormat) {
    std::string toml = ConvSpec{}.to_toml();
    toml = replace(toml, R"(lag_months = { value = 3, source = "test-src", status = "VERIFIED" })",
                   R"(lag_months = { value = 3, source = "test-src", status = "VERIFIED", extract = 3 })");
    expect_data_error(parse_convention_toml(toml, "inline"), "lag_months.extract");
}

struct VocabCase {
    const char* field;
    const char* bad_value;
};

class LoaderConventionVocab : public ::testing::TestWithParam<VocabCase> {};

// Closed vocabularies: any other value, including look-alike aliases, fails
// with DataFormat and the message names the value.
TEST_P(LoaderConventionVocab, RejectsValueOutsideVocabulary) {
    const VocabCase vc = GetParam();
    ConvSpec spec;
    const std::string bad = vc.bad_value;
    const std::string f = vc.field;
    if (f == "interpolation") spec.interpolation = bad;
    if (f == "interpolation_daycount") spec.daycount = bad;
    if (f == "fixing_policy") spec.policy = bad;
    if (f == "ratio_inputs") spec.ratio_inputs = bad;
    if (f == "deflation_floor") spec.floor = bad;
    if (f == "rebasing_rule") spec.rebasing = bad;
    std::string toml = spec.to_toml();
    if (f == "missing_fixing") {
        toml = replace(toml, R"(missing_fixing = { value = "error")", "missing_fixing = { value = \"" + bad + "\"");
    }
    auto r = parse_convention_toml(toml, "inline");
    expect_data_error(r, f + ".value", bad);
}

INSTANTIATE_TEST_SUITE_P(
    Closed, LoaderConventionVocab,
    ::testing::Values(VocabCase{"interpolation", "linear"}, VocabCase{"interpolation", "DailyLinear"},
                      VocabCase{"interpolation_daycount", "actual_days_in_month"},
                      VocabCase{"interpolation_daycount", "act/act"},
                      VocabCase{"fixing_policy", "first_publication"},
                      VocabCase{"fixing_policy", "LatestIncludingFlash"}, VocabCase{"ratio_inputs", "rounded"},
                      VocabCase{"deflation_floor", "par"}, VocabCase{"missing_fixing", "skip"},
                      VocabCase{"rebasing_rule", "rescale"}));

TEST(LoaderConvention, CouponFloorVocabulary) {
    for (const char* ok : {"none", "coupon_floor"}) {
        const std::string toml =
            ConvSpec{}.to_toml() + "coupon_floor = { value = \"" + ok + "\", source = \"s\", status = \"VERIFIED\" }\n";
        auto c = parse_convention_toml(toml, "inline");
        ASSERT_TRUE(c.has_value()) << c.error().what();
        ASSERT_TRUE(c->coupon_floor.has_value());
        EXPECT_EQ(to_string(c->coupon_floor->value), ok);
    }
    const std::string toml = ConvSpec{}.to_toml() + "coupon_floor = { value = \"floor\", source = \"s\", status = \"VERIFIED\" }\n";
    expect_data_error(parse_convention_toml(toml, "inline"), "coupon_floor.value", "floor");
}

TEST(LoaderConvention, RoundingModeMustBeExplicit) {
    ConvSpec spec;
    spec.ref_rounding = R"([{ decimals = 5, mode = "Nearest" }])";
    expect_data_error(parse_convention_toml(spec.to_toml(), "inline"), "ref_index_rounding.value[0].mode");
}

TEST(LoaderConvention, RoundingDecimalsRange) {
    ConvSpec spec;
    spec.ref_rounding = R"([{ decimals = 19, mode = "HalfUp" }])";
    expect_data_error(parse_convention_toml(spec.to_toml(), "inline"), "ref_index_rounding.value[0].decimals");
}

TEST(LoaderConvention, StatusMustBeVerifiedOrUnverified) {
    const std::string toml = replace(ConvSpec{}.to_toml(), R"(index = { value = "TESTIDX", source = "test-src", status = "VERIFIED" })",
                                     R"(index = { value = "TESTIDX", source = "test-src", status = "PROBABLY" })");
    expect_data_error(parse_convention_toml(toml, "inline"), "index.status", "PROBABLY");
}

TEST(LoaderConvention, MissingRequiredField) {
    std::string toml = ConvSpec{}.to_toml();
    toml = replace(toml, "lag_months = { value = 3, source = \"test-src\", status = \"VERIFIED\" }\n", "");
    expect_data_error(parse_convention_toml(toml, "inline"), "lag_months");
}

TEST(LoaderConvention, FieldMustBeATable) {
    std::string toml = ConvSpec{}.to_toml();
    toml = replace(toml, "lag_months = { value = 3, source = \"test-src\", status = \"VERIFIED\" }", "lag_months = 3");
    expect_data_error(parse_convention_toml(toml, "inline"), "lag_months");
}

TEST(LoaderConvention, TomlSyntaxError) {
    auto r = parse_convention_toml("id = \"X\"\nindex = { value = ", "inline");
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::DataFormat);
    EXPECT_FALSE(r.error().get("position").empty());
}

// ---- instruments ----------------------------------------------------------------

TEST(LoaderInstrument, ParsesContractFields) {
    auto ins = parse_instrument_toml(kInstrument, "inline");
    ASSERT_TRUE(ins.has_value()) << ins.error().what();
    EXPECT_EQ(ins->id.str(), "DE0000000001");
    EXPECT_EQ(ins->dated_date.to_string(), "2014-04-10");
    EXPECT_EQ(ins->maturity_date.to_string(), "2030-04-15");
    EXPECT_EQ(ins->first_coupon_date->to_string(), "2015-04-15");
    EXPECT_FALSE(ins->issue_date.has_value());
    EXPECT_EQ(ins->coupon_percent->to_string(), "0.50");
    ASSERT_EQ(ins->base_reference_index.size(), 2U);
    EXPECT_EQ(ins->base_reference(BaseId("2025=100"))->value.to_string(), "77.39993");
    EXPECT_EQ(ins->base_reference(BaseId("1996=100")), nullptr);
}

TEST(LoaderInstrument, IssueDateIsOptionalAndParsed) {
    auto ins = parse_instrument_toml(replace(kInstrument, "name = ", "issue_date = 2014-04-15\nname = "), "inline");
    ASSERT_TRUE(ins.has_value()) << ins.error().what();
    EXPECT_EQ(ins->issue_date->to_string(), "2014-04-15");
}

TEST(LoaderInstrument, DatedDateIsRequired) {
    expect_data_error(parse_instrument_toml(replace(kInstrument, "dated_date = \"2014-04-10\"\n", ""), "inline"),
                      "dated_date", "missing");
}

TEST(LoaderInstrument, MaturityDateIsRequired) {
    expect_data_error(parse_instrument_toml(replace(kInstrument, "maturity_date = \"2030-04-15\"\n", ""), "inline"),
                      "maturity_date", "missing");
}

TEST(LoaderInstrument, UnknownKeyIsDataFormat) {
    expect_data_error(parse_instrument_toml(replace(kInstrument, "name = ", "base_date = \"2014-04-10\"\nname = "), "inline"),
                      "base_date", "unknown key");
}

TEST(LoaderInstrument, UnknownKeyInBaseReferenceEntry) {
    expect_data_error(
        parse_instrument_toml(replace(kInstrument, "value = \"77.39993\"\n", "value = \"77.39993\"\nrounding = 5\n"), "inline"),
        "base_reference_index[1].rounding", "unknown key");
}

TEST(LoaderInstrument, BaseReferenceValueMustBeAString) {
    expect_data_error(parse_instrument_toml(replace(kInstrument, "value = \"99.15592\"", "value = 99.15592"), "inline"),
                      "base_reference_index[0].value", "ADR-0002");
}

TEST(LoaderInstrument, CouponMustBeAString) {
    expect_data_error(parse_instrument_toml(replace(kInstrument, "coupon_percent = \"0.50\"", "coupon_percent = 0.5"), "inline"),
                      "coupon_percent", "ADR-0002");
}

TEST(LoaderInstrument, BaseReferenceMustBeAList) {
    const char* text = R"(id = "X"
family = "F"
dated_date = "2014-04-10"
maturity_date = "2030-04-15"
base_reference_index = { base = "2015=100", value = "99.1", source = "s" }
)";
    expect_data_error(parse_instrument_toml(text, "inline"), "base_reference_index");
}

TEST(LoaderInstrument, DuplicateBaseIsRejected) {
    expect_data_error(parse_instrument_toml(replace(kInstrument, "base = \"2025=100\"", "base = \"2015=100\""), "inline"),
                      "base_reference_index[1].base", "duplicate");
}

TEST(LoaderInstrument, MaturityAfterDatedDate) {
    expect_data_error(parse_instrument_toml(replace(kInstrument, "maturity_date = \"2030-04-15\"", "maturity_date = \"2010-04-15\""),
                                            "inline"),
                      "maturity_date");
}

TEST(LoaderInstrument, InvalidDate) {
    expect_data_error(parse_instrument_toml(replace(kInstrument, "\"2014-04-10\"", "\"2014-02-30\""), "inline"), "dated_date");
}

TEST(LoaderDataDir, InstrumentWithUnknownConvention) {
    // Exercise the cross-check through the parsers with an inline registry.
    auto ins = parse_instrument_toml(replace(kInstrument, "family = \"TEST_EI\"", "family = \"NOPE\""), "inline");
    ASSERT_TRUE(ins.has_value());
    InstrumentRegistry reg;
    reg.add(*ins);
    Engine eng({}, {}, {}, reg);
    auto r = eng.index_ratio(InstrumentId("DE0000000001"), iice::testing::D("2026-01-01"));
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::UnknownConvention);
}

// ---- indices ----------------------------------------------------------------------

TEST(LoaderIndex, ParsesBasesAndRebasings) {
    auto text = read_file(kMini + "/indices/TESTIDX.toml");
    ASSERT_TRUE(text.has_value());
    auto def = parse_index_toml(*text, "TESTIDX.toml");
    ASSERT_TRUE(def.has_value()) << def.error().what();
    EXPECT_EQ(def->current_base.str(), "B2");
    ASSERT_EQ(def->bases.size(), 2U);
    EXPECT_EQ(def->bases[1].valid_from_ref_month->to_string(), "2026-01");
    const Rebasing* rb = def->find_rebasing(BaseId("B1"), BaseId("B2"));
    ASSERT_NE(rb, nullptr);
    EXPECT_EQ(rb->old_value.to_string(), "120.00");
    EXPECT_EQ(rb->link_month.to_string(), "2025-12");
}

TEST(LoaderIndex, UnknownKeyIsDataFormat) {
    expect_data_error(parse_index_toml("id = \"X\"\ncurrent_base = \"B\"\nfrequency = \"M\"\n", "inline"), "frequency");
}

TEST(LoaderIndex, CurrentBaseMustBeABaseOfTheIndex) {
    const char* text = R"(id = "X"
current_base = "B3"
[[bases]]
id = "B1"
[[bases]]
id = "B2"
[[rebasings]]
from_base = "B1"
to_base = "B2"
link_month = "2025-12"
old_value = "128.89"
new_value = "100.61"
source = "s"
)";
    expect_data_error(parse_index_toml(text, "inline"), "current_base", "B3");
}

TEST(LoaderIndex, IndexWithoutBasesIsDataFormat) {
    expect_data_error(parse_index_toml("id = \"X\"\ncurrent_base = \"B\"\n", "inline"), "bases");
}

TEST(LoaderIndex, RebasingValuesMustBeStrings) {
    const char* text = R"(id = "X"
current_base = "B2"
[[bases]]
id = "B1"
[[bases]]
id = "B2"
[[rebasings]]
from_base = "B1"
to_base = "B2"
link_month = "2025-12"
old_value = 128.89
new_value = "100.61"
source = "s"
)";
    expect_data_error(parse_index_toml(text, "inline"), "rebasings[0].old_value");
}

TEST(LoaderIndex, RebasingBaseMustBeABaseOfTheIndex) {
    const char* text = R"(id = "X"
current_base = "B2"
[[bases]]
id = "B2"
[[rebasings]]
from_base = "B1"
to_base = "B2"
link_month = "2025-12"
old_value = "128.89"
new_value = "100.61"
source = "s"
)";
    expect_data_error(parse_index_toml(text, "inline"), "rebasings[0]", "B1");
}

TEST(LoaderIndex, TwoRebasingsFromOneBaseIsDataFormat) {
    const char* text = R"(id = "X"
[[bases]]
id = "B1"
[[bases]]
id = "B2"
[[bases]]
id = "B3"
[[rebasings]]
from_base = "B1"
to_base = "B2"
link_month = "2015-12"
old_value = "120.00"
new_value = "100.00"
source = "s"
[[rebasings]]
from_base = "B1"
to_base = "B3"
link_month = "2025-12"
old_value = "130.00"
new_value = "100.00"
source = "s"
)";
    expect_data_error(parse_index_toml(text, "inline"), "rebasings[1].from_base");
}

// ---- fixings CSV --------------------------------------------------------------------

namespace {
const char* kFixHeader = "index_id,ref_month,base,value,vintage,revision,publisher,published_on,source_key,retrieved_on\n";
}

TEST(LoaderFixings, ParsesRowsAndKeepsPublishedString) {
    const std::string text = std::string(kFixHeader) +
                             "HICPXT_EA,2025-12,2015=100,128.89,final,0,EUROSTAT,,fa-archive,2026-11-30\n"
                             "HICPXT_EA,2025-12,2015=100,\"128.91\",revised,1,EUROSTAT,2026-07-17,eurostat-api,2026-11-30\n"
                             "HICPXT_EA,2026-01,2025=100,100.10,final,0,EUROSTAT,2026-02-25T10:00:00Z,eurostat-api,\n";
    auto rows = parse_fixings_csv(text, "inline.csv");
    ASSERT_TRUE(rows.has_value()) << rows.error().what();
    ASSERT_EQ(rows->size(), 3U);
    EXPECT_EQ((*rows)[0].published, "128.89");
    EXPECT_FALSE((*rows)[0].published_on.has_value());
    EXPECT_EQ((*rows)[1].vintage, Vintage::Revised);
    EXPECT_EQ((*rows)[1].revision, 1);
    EXPECT_EQ((*rows)[1].published_on->to_string(), "2026-07-17");
    EXPECT_EQ((*rows)[2].value.to_string(), "100.10");
    EXPECT_EQ((*rows)[2].published_on->to_string(), "2026-02-25");  // a UTC instant keeps its date (ADR-0020)
    EXPECT_FALSE((*rows)[2].retrieved_on.has_value());
}

TEST(LoaderFixings, RejectsMalformedRows) {
    struct Case {
        const char* row;
        const char* key;
    };
    const Case cases[] = {
        {"X,2025-13,B,1.0,final,0,P,,s,", "ref_month"},
        {"X,2025-12,B,1.0e2,final,0,P,,s,", "value"},
        {"X,2025-12,B,1.0,prelim,0,P,,s,", "vintage"},
        {"X,2025-12,B,1.0,projected,0,P,,s,", "vintage"},  // a projection is never published (ADR-0023)
        {"X,2025-12,B,1.0,final,-1,P,,s,", "revision"},
        {"X,2025-12,B,1.0,final,0,P,2025/12/01,s,", "published_on"},
        {"X,2025-12,B,1.0,final,0,P,2025-12-01T10:00:00+01:00,s,", "published_on"},
        {"X,2025-12,B,1.0,final,0,P,2025-12-01T25:00:00Z,s,", "published_on"},
        {"X,2025-12,B,1.0,final,0,P,,,", "source_key"},
        {"X,2025-12,,1.0,final,0,P,,s,", "base"},
        {"X,2025-12,B,1.0,final,0,,,s,", "publisher"},
    };
    for (const auto& c : cases) {
        auto r = parse_fixings_csv(std::string(kFixHeader) + c.row + "\n", "inline.csv");
        expect_data_error(r, c.key);
        if (!r.has_value()) EXPECT_EQ(r.error().get("line"), "2");
    }
}

TEST(LoaderFixings, RejectsWrongFieldCount) {
    auto r = parse_fixings_csv(std::string(kFixHeader) + "X,2025-12,B,1.0,final,0,P,,s\n", "inline.csv");
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::DataFormat);
}

TEST(LoaderFixings, RejectsMissingAndUnknownColumns) {
    expect_data_error(parse_fixings_csv("index_id,ref_month,base,value\n", "inline.csv"), "vintage");
    expect_data_error(parse_fixings_csv("index_id,ref_month,base,value,vintage,revision,publisher,published_on,"
                                        "source_key,retrieved_on,comment\n",
                                        "inline.csv"),
                      "comment", "unknown");
}

TEST(LoaderFixings, DuplicateRowRejectedByStore) {
    const std::string text = std::string(kFixHeader) + "X,2025-12,B,1.0,final,0,P,,s,\nX,2025-12,B,1.1,final,0,P,,s,\n";
    auto rows = parse_fixings_csv(text, "inline.csv");
    ASSERT_TRUE(rows.has_value());
    FixingStore store;
    ASSERT_TRUE(store.add((*rows)[0]).has_value());
    auto dup = store.add((*rows)[1]);
    ASSERT_FALSE(dup.has_value());
    EXPECT_EQ(dup.error().code, ErrorCode::DataFormat);
}

// ---- golden CSV ----------------------------------------------------------------------

TEST(LoaderGolden, ParsesBaseColumn) {
    const char* text =
        "issuer,instrument_id,date,quantity,expected,base,source_key\n"
        "FINANZAGENTUR,DE0001030559,2026-03-01,index_ratio,1.29987,2025=100,fa-2025\n"
        "FINANZAGENTUR,DE0001030559,2016-03-01,ref_index,100.16000,,fa-2015\n";
    auto rows = parse_golden_csv(text, "inline.csv");
    ASSERT_TRUE(rows.has_value()) << rows.error().what();
    ASSERT_EQ(rows->size(), 2U);
    EXPECT_EQ((*rows)[0].base->str(), "2025=100");
    EXPECT_EQ((*rows)[0].expected, "1.29987");
    EXPECT_FALSE((*rows)[1].base.has_value());
    EXPECT_EQ((*rows)[1].quantity, "ref_index");
    EXPECT_EQ((*rows)[1].line, 3);
}

TEST(LoaderGolden, RejectsMalformed) {
    expect_data_error(parse_golden_csv("issuer,instrument_id,date,quantity,expected,source_key\n", "g.csv"), "base");
    expect_data_error(parse_golden_csv("issuer,instrument_id,date,quantity,expected,base,source_key\n"
                                       "F,X,2026-03-01,coefficient,1.0,,s\n",
                                       "g.csv"),
                      "quantity");
    expect_data_error(parse_golden_csv("issuer,instrument_id,date,quantity,expected,base,source_key\n"
                                       "F,X,2026-02-30,index_ratio,1.0,,s\n",
                                       "g.csv"),
                      "date");
    expect_data_error(parse_golden_csv("issuer,instrument_id,date,quantity,expected,base,source_key\n"
                                       "F,X,2026-03-01,index_ratio,,,s\n",
                                       "g.csv"),
                      "expected");
}

// ---- calendars -------------------------------------------------------------------------

TEST(LoaderCalendar, CoverageIsEnforced) {
    auto data = load_data_dir(kMini);
    ASSERT_TRUE(data.has_value());
    const BusinessCalendar* cal = data->calendars.find(CalendarId("TESTCAL"));
    ASSERT_NE(cal, nullptr);
    EXPECT_FALSE(*cal->is_business_day(iice::testing::D("2025-12-25")));
    EXPECT_TRUE(*cal->is_business_day(iice::testing::D("2025-12-24")));
    EXPECT_FALSE(*cal->is_business_day(iice::testing::D("2025-12-27")));  // Saturday
    auto out = cal->is_business_day(iice::testing::D("2027-01-04"));
    ASSERT_FALSE(out.has_value());
    EXPECT_EQ(out.error().code, ErrorCode::CalendarCoverageError);
}

TEST(LoaderCalendar, WeekendHeader) {
    const std::string body = "date,name,source_key\n";
    auto ok = parse_business_calendar_csv("# coverage: 2026-01-01..2026-12-31\n# weekend: 5, 6\n" + body, CalendarId("X"), "x.csv");
    ASSERT_TRUE(ok.has_value()) << ok.error().what();
    EXPECT_EQ(ok->weekend(), (std::vector<unsigned>{5, 6}));
    for (const char* bad : {" ", "6,", "1 2", "8", "0", "x", "67", "6,,7"}) {
        const std::string text = "# coverage: 2026-01-01..2026-12-31\n# weekend: " + std::string(bad) + "\n" + body;
        expect_data_error(parse_business_calendar_csv(text, CalendarId("X"), "x.csv"), "weekend");
    }
}

TEST(LoaderCalendar, MissingCoverageHeader) {
    auto r = parse_business_calendar_csv("date,name,source_key\n2026-01-01,NY,s\n", CalendarId("X"), "x.csv");
    expect_data_error(r, "coverage");
}

TEST(LoaderFixings, OnlyAnExplicitTimeSetsThePublicationInstant) {
    const auto rows = parse_fixings_csv(std::string(kFixHeader) +
        "X,2026-01,B,100.00,final,0,P,2026-02-25T10:01:02Z,s,\n"
        "X,2026-02,B,101.00,final,0,P,2026-03-18,s,\n", "inline.csv");
    ASSERT_TRUE(rows.has_value()) << rows.error().what();
    ASSERT_EQ(rows->size(), 2U);
    EXPECT_EQ((*rows)[0].published_at, "2026-02-25T10:01:02Z");
    EXPECT_FALSE((*rows)[1].published_at.has_value());
}
