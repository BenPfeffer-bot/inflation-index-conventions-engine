// Named edge cases of SPEC §10. TESTIDX is synthetic; expected values were
// computed by hand as exact fractions, truncated to 6 decimals, then rounded
// half-up to 5.

#include <gtest/gtest.h>

#include <string>

#include "iice/io/data_dir.hpp"
#include "support.hpp"

using namespace iice;
using namespace iice::testing;

namespace {

const std::string kMini = std::string(IICE_TEST_FIXTURES_DIR) + "/mini_data";

Engine series_engine(const ConvSpec& spec = ConvSpec{}) {
    return EngineBuilder()
        .index("TESTIDX", "B")
        .fixing("TESTIDX", "2022-11", "B", "110.00")
        .fixing("TESTIDX", "2022-12", "B", "111.00")
        .fixing("TESTIDX", "2023-09", "B", "118.50")
        .fixing("TESTIDX", "2023-10", "B", "119.00")
        .fixing("TESTIDX", "2023-11", "B", "120.00")
        .fixing("TESTIDX", "2023-12", "B", "121.00")
        .fixing("TESTIDX", "2024-01", "B", "100.00")
        .fixing("TESTIDX", "2024-02", "B", "103.00")
        .convention(spec)
        .instrument("TEST_BOND", spec.id, {{"B", "100.00000"}}, "2024-04-30")
        .instrument("TEST_BOND_RATIO", spec.id, {{"B", "50.01148"}}, "2024-02-29")
        .build();
}

struct RefCase {
    const char* date;
    const char* expected;
    const char* weight;  // "" when the date is on an anchor
};

std::string weight_of(const Trace& t) {
    for (const auto& s : t.steps()) {
        if (s.kind == "weight") return s.get("weight");
    }
    return "";
}

Engine mini_engine() {
    auto e = Engine::from_data_dir(kMini);
    EXPECT_TRUE(e.has_value()) << (e.has_value() ? "" : e.error().what());
    return std::move(e).value();
}

}  // namespace

class EdgeRefIndex : public ::testing::TestWithParam<RefCase> {};

TEST_P(EdgeRefIndex, MatchesHandComputation) {
    const RefCase c = GetParam();
    const Engine eng = series_engine();
    auto r = eng.reference_index(InstrumentId("TEST_BOND"), D(c.date), traced());
    ASSERT_TRUE(r.has_value()) << r.error().what();
    EXPECT_EQ(r->value.value.to_string(), c.expected) << c.date;
    EXPECT_EQ(weight_of(*r->trace), c.weight) << c.date;
}

INSTANTIATE_TEST_SUITE_P(
    Section10, EdgeRefIndex,
    ::testing::Values(
        // settlement on the 1st: weight 0, Ref = I0 exactly
        RefCase{"2024-04-01", "100.00000", "0/30"},
        // last day of a 31-day month (Oct -> Nov fixings, crossing the year for the lag)
        RefCase{"2024-01-31", "119.96774", "30/31"},
        // 29 February of a leap year
        RefCase{"2024-02-29", "120.96552", "28/29"},
        // 28 February in a leap year
        RefCase{"2024-02-28", "120.93103", "27/29"},
        // 28 February in a non-leap year; the truncated 110.964285 rounds half-up
        RefCase{"2023-02-28", "110.96429", "27/28"},
        // 31st when the next month has 30 days; Dec -> Jan fixings (year end), falling index
        RefCase{"2024-03-31", "100.67742", "30/31"},
        // last day of a 30-day month
        RefCase{"2024-04-30", "102.90000", "29/30"},
        // month boundary across a year end for the settlement date
        RefCase{"2024-01-15", "119.45161", "14/31"}));

// Anchor day with the next fixing not yet published: the weight is 0, so the
// engine must not read I1 (M-2). Seen in the Finanzagentur bj2025 archive, which
// publishes the Ref index for 2027-01-01 before November 2026 is released.
TEST(EdgeCases, AnchorDayWithNextFixingUnpublished) {
    ConvSpec spec;
    const Engine eng = EngineBuilder()
                           .index("TESTIDX", "B")
                           .fixing("TESTIDX", "2024-01", "B", "100.00")
                           .convention(spec)
                           .instrument("TEST_BOND", spec.id, {{"B", "100.00000"}})
                           .build();
    auto r = eng.reference_index(InstrumentId("TEST_BOND"), D("2024-04-01"), traced());
    ASSERT_TRUE(r.has_value()) << r.error().what();
    EXPECT_EQ(r->value.value.to_string(), "100.00000");
    int fixing_steps = 0;
    for (const auto& s : r->trace->steps()) fixing_steps += s.kind == "fixing" ? 1 : 0;
    EXPECT_EQ(fixing_steps, 1);
    auto ratio = eng.index_ratio(InstrumentId("TEST_BOND"), D("2024-04-01"));
    ASSERT_TRUE(ratio.has_value()) << ratio.error().what();
    EXPECT_EQ(ratio->value.value.to_string(), "1.00000");
    auto next = eng.reference_index(InstrumentId("TEST_BOND"), D("2024-04-02"));
    ASSERT_FALSE(next.has_value());
    EXPECT_EQ(next.error().code, ErrorCode::MissingFixing);
    EXPECT_EQ(next.error().get("month"), "2024-02");
}

Projection two_months_from(const char* first_month, const char* base = "B") {
    return Projection{IndexId("TESTIDX"), BaseId(base), M(first_month), {Dec("104.000000"), Dec("106.500000")}, "test curve"};
}

TEST(EdgeCases, ProjectionFillsTheMonthsTheStoreLacks) {
    const Engine eng = series_engine().with_projection(two_months_from("2024-03"));
    auto mixed = eng.reference_index_for_convention(ConventionId("TEST_EI"), D("2024-05-16"), traced());
    ASSERT_TRUE(mixed.has_value()) << mixed.error().what();
    EXPECT_EQ(mixed->value.value.to_string(), "103.48387");
    EXPECT_TRUE(mixed->projected);
    std::vector<std::string> vintages;
    for (const auto& s : mixed->trace->steps()) {
        if (s.kind == "fixing") vintages.push_back(s.get("vintage"));
    }
    EXPECT_EQ(vintages, (std::vector<std::string>{"final", "projected"}));
    const std::string line = "fixing      TESTIDX 2024-03 (B) = 104.000000  (projected, no published fixing in the data directory)   [test curve]";
    EXPECT_NE(mixed->trace->explain().find(line), std::string::npos) << mixed->trace->explain();
    EXPECT_EQ(str(eng.reference_index_for_convention(ConventionId("TEST_EI"), D("2024-07-01"))), "106.50000");
}

TEST(EdgeCases, PublishedFixingWinsOverTheProjection) {
    const Engine eng = series_engine().with_projection(two_months_from("2024-01"));
    auto r = eng.index_ratio(InstrumentId("TEST_BOND"), D("2024-04-30"), traced());
    ASSERT_TRUE(r.has_value()) << r.error().what();
    EXPECT_EQ(r->value.value.to_string(), "1.02900");
    EXPECT_FALSE(r->projected);
}

TEST(EdgeCases, ProjectionStopsAtItsEndsAndItsBase) {
    const auto missing = [](const Engine& eng, const char* date) {
        auto r = eng.reference_index_for_convention(ConventionId("TEST_EI"), D(date));
        EXPECT_FALSE(r.has_value());
        return r.has_value() ? std::string() : r.error().what();
    };
    const Engine plain = series_engine();
    const Engine eng = plain.with_projection(two_months_from("2024-03"));
    EXPECT_NE(missing(eng, "2024-08-01").find("2024-05 (B): no row in the fixing store, and the swap curve projects "
                                              "nothing after 2024-04"),
              std::string::npos);
    EXPECT_EQ(missing(eng, "2023-06-01"), missing(plain, "2023-06-01"));
    EXPECT_EQ(missing(plain.with_projection(two_months_from("2024-03", "OTHER")), "2024-06-01"), missing(plain, "2024-06-01"));
}

TEST(EdgeCases, ProjectionMarksTheFlatMonthlyResultToo) {
    ConvSpec spec;
    spec.interpolation = "flat_monthly";
    const Engine eng = series_engine(spec).with_projection(two_months_from("2024-03"));
    const auto at = [&](const char* date) { return eng.reference_index_for_convention(ConventionId("TEST_EI"), D(date)); };
    EXPECT_FALSE(at("2024-05-16")->projected);
    EXPECT_TRUE(at("2024-06-16")->projected);
}

TEST(EdgeCases, RatioInputsRawVersusRounded) {
    ConvSpec rounded;
    ConvSpec raw;
    raw.ratio_inputs = "raw_ref";
    // Ref raw = 120 + 28/29 = 120.9655172..., rounded 120.96552; base 50.01148.
    auto a = series_engine(rounded).index_ratio(InstrumentId("TEST_BOND_RATIO"), D("2024-02-29"));
    auto b = series_engine(raw).index_ratio(InstrumentId("TEST_BOND_RATIO"), D("2024-02-29"), traced());
    ASSERT_TRUE(a.has_value()) << a.error().what();
    ASSERT_TRUE(b.has_value()) << b.error().what();
    EXPECT_EQ(a->value.value.to_string(), "2.41876");
    EXPECT_EQ(b->value.value.to_string(), "2.41875");
    bool saw = false;
    for (const auto& s : b->trace->steps()) {
        if (s.kind == "ratio") {
            EXPECT_EQ(s.get("inputs"), "raw_ref");
            EXPECT_EQ(s.get("numerator"), "3508/29");
            saw = true;
        }
    }
    EXPECT_TRUE(saw);
}

TEST(EdgeCases, RevisedFixingFirstPublicationKeepsFirstValue) {
    auto build = [](const char* policy) {
        ConvSpec spec;
        spec.policy = policy;
        return EngineBuilder()
            .index("TESTIDX", "B")
            .fixing("TESTIDX", "2023-11", "B", "120.00", Vintage::Final, 0, "2023-12-15")
            .fixing("TESTIDX", "2023-12", "B", "121.00", Vintage::Final, 0, "2024-01-16")
            .fixing("TESTIDX", "2023-12", "B", "122.00", Vintage::Revised, 1, "2024-06-03")
            .convention(spec)
            .instrument("TEST_BOND", spec.id, {{"B", "100.00000"}})
            .build();
    };
    const InstrumentId id("TEST_BOND");
    const Date d = D("2024-02-29");
    auto first = build("FirstPublication").reference_index(id, d);
    ASSERT_TRUE(first.has_value()) << first.error().what();
    EXPECT_EQ(first->value.value.to_string(), "120.96552");
}

TEST(EdgeCases, FlashPresentFinalAbsent) {
    ConvSpec spec;
    const Engine eng = EngineBuilder()
                           .index("TESTIDX", "B")
                           .fixing("TESTIDX", "2023-11", "B", "120.00")
                           .fixing("TESTIDX", "2023-12", "B", "121.00", Vintage::Flash, 0, "2024-01-05")
                           .convention(spec)
                           .instrument("TEST_BOND", spec.id, {{"B", "100.00000"}})
                           .build();
    auto r = eng.reference_index(InstrumentId("TEST_BOND"), D("2024-02-15"));
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::MissingFixing);
    EXPECT_EQ(r.error().get("month"), "2023-12");
}

// mini_data: switch B1 -> B2 effective 2026-03-02; Basisindex 110.00000 (B1) and 91.66667 (B2).
TEST(EdgeCases, RebasingBetweenBaseDateAndSettlement) {
    const Engine eng = mini_engine();
    const InstrumentId id("TEST00000001");
    QueryOptions opts = traced();

    auto before = eng.index_ratio(id, D("2026-03-01"), opts);
    ASSERT_TRUE(before.has_value()) << before.error().what();
    EXPECT_EQ(before->value.value.to_string(), "1.09091");  // 120.00000 / 110.00000

    auto ref_after = eng.reference_index(id, D("2026-03-02"), opts);
    ASSERT_TRUE(ref_after.has_value()) << ref_after.error().what();
    EXPECT_EQ(ref_after->value.base.str(), "B2");
    EXPECT_EQ(ref_after->value.value.to_string(), "99.98387");

    auto after = eng.index_ratio(id, D("2026-03-02"), opts);
    ASSERT_TRUE(after.has_value()) << after.error().what();
    EXPECT_EQ(after->value.value.to_string(), "1.09073");  // 99.98387 / 91.66667
    bool rebase_step = false;
    bool base_index_b2 = false;
    for (const auto& s : after->trace->steps()) {
        if (s.kind == "rebase") {
            rebase_step = true;
            EXPECT_EQ(s.get("to_base"), "B2");
            EXPECT_EQ(s.get("effective_from"), "2026-03-02");
        }
        if (s.kind == "base_index" && s.get("value") == "91.66667") base_index_b2 = true;
        if (s.kind == "fixing") EXPECT_EQ(s.get("base"), "B2");
    }
    EXPECT_TRUE(rebase_step);
    EXPECT_TRUE(base_index_b2);

    // The same date computed in the old base gives the same ratio here.
    QueryOptions forced = opts;
    forced.base = BaseId("B1");
    auto old_base = eng.index_ratio(id, D("2026-03-02"), forced);
    ASSERT_TRUE(old_base.has_value()) << old_base.error().what();
    EXPECT_EQ(old_base->value.value.to_string(), "1.09073");  // 119.98065 / 110.00000
}

TEST(EdgeCases, RebasingWithoutBaseReferenceInNewBase) {
    auto data = io::load_data_dir(kMini);
    ASSERT_TRUE(data.has_value());
    Instrument ins = *data->instruments.find(InstrumentId("TEST00000001"));
    ins.id = InstrumentId("TEST_OLD_ONLY");
    ins.base_reference_index.pop_back();  // keep B1 only
    data->instruments.add(ins);
    const Engine eng(data->indices, data->fixings, data->conventions, data->instruments);
    auto r = eng.index_ratio(InstrumentId("TEST_OLD_ONLY"), D("2026-03-02"));
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::RebasingRuleMissing);
    EXPECT_EQ(r.error().get("base"), "B2");
    EXPECT_EQ(r.error().get("available_bases"), "B1");
}

// ADR-0015: same instrument as above (B1 only), convention switched to rescale_by_link_month.
// Base reference in B2 = 110 x 100.00 / 120.00 = 275/3, unrounded; 99.98387 / (275/3) = 1.090733...
TEST(EdgeCases, RescaleByLinkMonthComputesMissingBaseReference) {
    auto data = io::load_data_dir(kMini);
    ASSERT_TRUE(data.has_value());
    Instrument ins = *data->instruments.find(InstrumentId("TEST00000001"));
    Convention conv = *data->conventions.find(ins.family);
    conv.id = ConventionId("TEST_RESCALE");
    conv.rebasing_rule.value.method = "rescale_by_link_month";
    data->conventions.add(conv);
    ins.id = InstrumentId("TEST_RESCALE_BOND");
    ins.family = conv.id;
    ins.base_reference_index.pop_back();  // keep B1 only
    data->instruments.add(ins);
    const Engine eng(data->indices, data->fixings, data->conventions, data->instruments);

    auto r = eng.index_ratio(InstrumentId("TEST_RESCALE_BOND"), D("2026-03-02"), traced());
    ASSERT_TRUE(r.has_value()) << r.error().what();
    EXPECT_EQ(r->value.value.to_string(), "1.09073");
    bool rescaled = false;
    for (const auto& s : r->trace->steps()) {
        if (s.kind == "base_index_rescaled") {
            rescaled = true;
            EXPECT_EQ(s.get("from_base"), "B1");
            EXPECT_EQ(s.get("to_base"), "B2");
            EXPECT_EQ(s.get("result"), "275/3");
        }
    }
    EXPECT_TRUE(rescaled);

    // Before the switch the published B1 reference is used as is.
    auto before = eng.index_ratio(InstrumentId("TEST_RESCALE_BOND"), D("2026-03-01"));
    ASSERT_TRUE(before.has_value()) << before.error().what();
    EXPECT_EQ(before->value.value.to_string(), "1.09091");
}

TEST(EdgeCases, SeveralBasesWithoutSwitchIsRebasingRuleMissing) {
    ConvSpec spec;  // rebasing_rule = none, no switches
    const Engine eng = EngineBuilder()
                           .index("TESTIDX", "B2")
                           .fixing("TESTIDX", "2023-11", "B2", "120.00")
                           .convention(spec)
                           .instrument("TEST_BOND", spec.id, {{"B1", "110.00000"}, {"B2", "91.66667"}})
                           .build();
    auto r = eng.index_ratio(InstrumentId("TEST_BOND"), D("2024-02-01"));
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::RebasingRuleMissing);
}

TEST(EdgeCases, DeflationFloorActiveAndInactive) {
    ConvSpec spec;
    auto build = [&](const ConvSpec& s) {
        return EngineBuilder()
            .index("TESTIDX", "B")
            .fixing("TESTIDX", "2024-01", "B", "100.00")
            .fixing("TESTIDX", "2024-02", "B", "103.00")
            .convention(s)
            .instrument("BELOW_PAR", s.id, {{"B", "104.00000"}}, "2024-04-01")
            .instrument("ABOVE_PAR", s.id, {{"B", "95.00000"}}, "2024-04-01")
            .build();
    };
    const Engine floored = build(spec);
    auto plain = floored.index_ratio(InstrumentId("BELOW_PAR"), D("2024-04-01"));
    ASSERT_TRUE(plain.has_value());
    EXPECT_EQ(plain->value.value.to_string(), "0.96154");  // 100 / 104 = 0.9615384...
    auto active = floored.redemption_ratio(InstrumentId("BELOW_PAR"), traced());
    ASSERT_TRUE(active.has_value()) << active.error().what();
    EXPECT_EQ(active->value.value.to_string(), "1.00000");
    bool floor_step = false;
    for (const auto& s : active->trace->steps()) {
        if (s.kind == "floor") {
            floor_step = true;
            EXPECT_EQ(s.get("before"), "0.96154");
            EXPECT_EQ(s.get("after"), "1.00000");
        }
    }
    EXPECT_TRUE(floor_step);
    auto inactive = floored.redemption_ratio(InstrumentId("ABOVE_PAR"));
    ASSERT_TRUE(inactive.has_value());
    EXPECT_EQ(inactive->value.value.to_string(), "1.05263");  // 100 / 95 = 1.052631...

    ConvSpec no_floor = spec;
    no_floor.floor = "none";
    auto unfloored = build(no_floor).redemption_ratio(InstrumentId("BELOW_PAR"));
    ASSERT_TRUE(unfloored.has_value());
    EXPECT_EQ(unfloored->value.value.to_string(), "0.96154");
}

// Old-style gilts: monthly RPI with an 8-month lag, no interpolation. Same value for every
// day of a month, a jump on the 1st of the next one.
TEST(EdgeCases, EightMonthLagFlatMonthly) {
    ConvSpec spec;
    spec.id = "UKIL8M_TEST";
    spec.lag = 8;
    spec.interpolation = "flat_monthly";
    spec.ref_rounding = R"([{ decimals = 1, mode = "HalfUp" }])";
    spec.floor = "none";
    const Engine eng = EngineBuilder()
                           .index("TESTIDX", "B")
                           .fixing("TESTIDX", "2023-12", "B", "121.0")
                           .fixing("TESTIDX", "2024-01", "B", "100.0")
                           .convention(spec)
                           .build();
    const ConventionId id("UKIL8M_TEST");
    for (const char* d : {"2024-08-01", "2024-08-22", "2024-08-31"}) {
        auto r = eng.reference_index_for_convention(id, D(d));
        ASSERT_TRUE(r.has_value()) << d << r.error().what();
        EXPECT_EQ(r->value.value.to_string(), "121.0") << d;
    }
    auto sep = eng.reference_index_for_convention(id, D("2024-09-01"));
    ASSERT_TRUE(sep.has_value());
    EXPECT_EQ(sep->value.value.to_string(), "100.0");
    auto oct = eng.reference_index_for_convention(id, D("2024-10-01"));
    ASSERT_FALSE(oct.has_value());
    EXPECT_EQ(oct.error().get("month"), "2024-02");
}

TEST(EdgeCases, MissingFixingNamesExactMonth) {
    const Engine eng = mini_engine();
    auto r = eng.reference_index(InstrumentId("TEST00000001"), D("2026-06-10"));
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::MissingFixing);
    EXPECT_EQ(r.error().get("index"), "TESTIDX");
    EXPECT_EQ(r.error().get("base"), "B2");
    EXPECT_EQ(r.error().get("month"), "2026-03");
}

TEST(EdgeCases, CalendarQueryOutsideCoverage) {
    const Engine eng = mini_engine();
    auto cal = eng.calendar(CalendarId("TESTCAL"));
    ASSERT_TRUE(cal.has_value());
    auto r = (*cal)->is_business_day(D("2024-12-31"));
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::CalendarCoverageError);
    auto unknown = eng.calendar(CalendarId("NOPE"));
    ASSERT_FALSE(unknown.has_value());
    EXPECT_EQ(unknown.error().code, ErrorCode::UnknownCalendar);
}

TEST(EdgeCases, UnverifiedConventionRefusedUnlessAllowed) {
    ConvSpec spec;
    spec.unverified_fields = {"ratio_inputs"};
    const Engine eng = series_engine(spec);
    const InstrumentId id("TEST_BOND");
    // reference_index does not read ratio_inputs.
    EXPECT_TRUE(eng.reference_index(id, D("2024-02-29")).has_value());
    auto refused = eng.index_ratio(id, D("2024-02-29"));
    ASSERT_FALSE(refused.has_value());
    EXPECT_EQ(refused.error().code, ErrorCode::UnverifiedConvention);
    EXPECT_EQ(refused.error().get("fields"), "ratio_inputs");
    QueryOptions allow = traced();
    allow.allow_unverified = true;
    auto ok = eng.index_ratio(id, D("2024-02-29"), allow);
    ASSERT_TRUE(ok.has_value()) << ok.error().what();
    bool recorded = false;
    for (const auto& s : ok->trace->steps()) {
        if (s.kind == "unverified") {
            recorded = true;
            EXPECT_EQ(s.get("fields"), "ratio_inputs");
        }
    }
    EXPECT_TRUE(recorded);
}

TEST(EdgeCases, UnknownInstrument) {
    const Engine eng = series_engine();
    auto r = eng.index_ratio(InstrumentId("XX0000000000"), D("2024-02-29"));
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::UnknownInstrument);
    EXPECT_EQ(r.error().get("instrument"), "XX0000000000");
}

// TEST_BOND lives from 1990-01-01 to 2024-04-30; both ends are inside.
TEST(EdgeCases, DateOutsideInstrumentLife) {
    const Engine eng = series_engine();
    const InstrumentId id("TEST_BOND");
    EXPECT_TRUE(eng.reference_index(id, D("2024-04-30")).has_value());
    for (const char* d : {"1989-12-31", "2024-05-01"}) {
        auto ref = eng.reference_index(id, D(d));
        ASSERT_FALSE(ref.has_value()) << d;
        EXPECT_EQ(ref.error().code, ErrorCode::OutsideInstrumentLife) << d;
        EXPECT_EQ(ref.error().get("date"), d);
        EXPECT_EQ(ref.error().get("maturity_date"), "2024-04-30");
        auto ratio = eng.index_ratio(id, D(d));
        ASSERT_FALSE(ratio.has_value()) << d;
        EXPECT_EQ(ratio.error().code, ErrorCode::OutsideInstrumentLife) << d;
    }
}

TEST(EdgeCases, TraceExplainAndJson) {
    const Engine eng = series_engine();
    auto r = eng.index_ratio(InstrumentId("TEST_BOND"), D("2024-02-29"), traced());
    ASSERT_TRUE(r.has_value());
    const std::string text = r->trace->explain();
    EXPECT_NE(text.find("index_ratio(TEST_BOND, 2024-02-29)"), std::string::npos) << text;
    EXPECT_NE(text.find("28/29"), std::string::npos) << text;
    const std::string json = r->trace->to_json();
    EXPECT_EQ(json, r->trace->to_json());
    EXPECT_NE(json.find("\"kind\": \"fixing\""), std::string::npos) << json;
}

TEST(EdgeCases, ProjectionCannotReplaceAMissingFirstPublication) {
    const auto eng = EngineBuilder()
                         .index("TESTIDX", "B")
                         .fixing("TESTIDX", "2024-01", "B", "100.02", Vintage::Revised, 1)
                         .convention(ConvSpec{})
                         .build()
                         .with_projection(two_months_from("2024-01"));
    auto result = eng.reference_index_for_convention(ConventionId("TEST_EI"), D("2024-04-01"));
    ASSERT_FALSE(result.has_value());
    EXPECT_EQ(result.error().code, ErrorCode::MissingFixing);
}

TEST(EdgeCases, AcceptedSubstituteCannotReplaceAMissingOriginalAfterPublication) {
    ConvSpec spec;
    spec.accepts_substitutes = R"(["MEF"])";
    const auto eng = EngineBuilder()
                         .index("TESTIDX", "B")
                         .fixing("TESTIDX", "2024-01", "B", "100.02", Vintage::Revised, 1)
                         .fixing("TESTIDX", "2024-01", "B", "100.00", Vintage::Substitute, 0, "", "MEF")
                         .convention(spec)
                         .build();
    const auto projected = eng.with_projection(two_months_from("2024-01"));
    for (const auto* engine : {&eng, &projected}) {
        auto result = engine->reference_index_for_convention(ConventionId("TEST_EI"), D("2024-04-01"));
        ASSERT_FALSE(result.has_value());
        EXPECT_EQ(result.error().code, ErrorCode::MissingFixing);
    }
}

TEST(EdgeCases, ProjectionCannotReplaceTheOriginalSubstitute) {
    ConvSpec spec;
    spec.accepts_substitutes = R"(["MEF"])";
    const auto eng = EngineBuilder()
                         .index("TESTIDX", "B")
                         .fixing("TESTIDX", "2024-01", "B", "100.02", Vintage::Substitute, 1, "", "MEF")
                         .convention(spec)
                         .build()
                         .with_projection(two_months_from("2024-01"));
    auto result = eng.reference_index_for_convention(ConventionId("TEST_EI"), D("2024-04-01"));
    ASSERT_FALSE(result.has_value());
    EXPECT_EQ(result.error().code, ErrorCode::MissingFixing);
}

TEST(EdgeCases, UnacceptedSubstituteBlocksProjectionForItsMonth) {
    const auto eng = EngineBuilder()
                         .index("TESTIDX", "B")
                         .fixing("TESTIDX", "2024-01", "B", "100.02", Vintage::Substitute, 0, "", "MEF")
                         .convention(ConvSpec{})
                         .build()
                         .with_projection(two_months_from("2024-01"));
    auto result = eng.reference_index_for_convention(ConventionId("TEST_EI"), D("2024-04-01"));
    ASSERT_FALSE(result.has_value());
    EXPECT_EQ(result.error().code, ErrorCode::MissingFixing);
}

TEST(EdgeCases, OverlappingProjectionUsesTheLatestEligibleAnchor) {
    ConvSpec spec;
    spec.accepts_substitutes = R"(["MEF"])";
    for (bool final : {false, true}) {
        EngineBuilder builder;
        builder.index("TESTIDX", "B")
            .fixing("TESTIDX", "2024-01", "B", "105.12", Vintage::Substitute, 0, "", "MEF")
            .convention(spec);
        if (final) builder.fixing("TESTIDX", "2024-02", "B", "105.43");
        const auto eng = builder.build().with_projection(two_months_from(final ? "2024-02" : "2024-01"));
        const auto result = eng.reference_index_for_convention(ConventionId("TEST_EI"), D(final ? "2024-06-01" : "2024-05-01"));
        EXPECT_EQ(result.has_value(), final);
        if (result) {
            EXPECT_TRUE(result->projected);
            EXPECT_EQ(result->value.value.to_string(), "106.50000");
        } else {
            EXPECT_EQ(result.error().code, ErrorCode::MissingFixing);
        }
    }
}

TEST(EdgeCases, ExplicitProjectionCannotFillAGapBeforeALaterRelease) {
    const auto eng = EngineBuilder()
                         .index("TESTIDX", "B")
                         .fixing("TESTIDX", "2024-03", "B", "105.12", Vintage::Substitute, 0, "", "MEF")
                         .convention(ConvSpec{})
                         .build()
                         .with_projection(two_months_from("2024-01"));
    auto result = eng.reference_index_for_convention(ConventionId("TEST_EI"), D("2024-04-01"));
    ASSERT_FALSE(result.has_value());
    EXPECT_EQ(result.error().code, ErrorCode::MissingFixing);
}

TEST(EdgeCases, BoundedProjectionNamesTheMonthThatBoundsIt) {
    const auto eng = EngineBuilder()
                         .index("TESTIDX", "B")
                         .fixing("TESTIDX", "2024-03", "B", "105.12", Vintage::Substitute, 0, "", "MEF")
                         .convention(ConvSpec{})
                         .build()
                         .with_projection(two_months_from("2024-01"));
    const auto result = eng.reference_index_for_convention(ConventionId("TEST_EI"), D("2024-04-01"));
    ASSERT_FALSE(result.has_value());
    EXPECT_NE(result.error().what().find("2024-01 (B): no row in the fixing store, and the swap curve projects only "
                                         "after 2024-03, the last month with a non-flash value"),
              std::string::npos)
        << result.error().what();
}
