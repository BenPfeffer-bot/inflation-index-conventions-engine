// Worked examples printed in official documents (SPEC §10). Each convention is
// written in the test, with the source of every number next to it.

#include <gtest/gtest.h>

#include "support.hpp"

using namespace iice;
using namespace iice::testing;

namespace {

// 31 CFR 356, Appendix B, §I.B.3: Ref CPI and index ratio, truncated to six
// decimals then rounded to five; daily linear interpolation from the 1st, lag 3.
ConvSpec tips_convention() {
    ConvSpec c;
    c.id = "TIPS_TEST";
    c.index = "USCPI_U_NSA";
    return c;
}

// 31 CFR 356 App. B: « Ref CPI April 1, 1996 = 154.40 [...] Ref CPI May 1, 1996 = 154.90 »,
// i.e. CPI-U NSA for January and February 1996 (lag 3).
Engine tips_engine() {
    return EngineBuilder()
        .index("USCPI_U_NSA", "1982-84=100")
        .fixing("USCPI_U_NSA", "1996-01", "1982-84=100", "154.40")
        .fixing("USCPI_U_NSA", "1996-02", "1982-84=100", "154.90")
        .convention(tips_convention())
        // Hypothetical security whose base Ref CPI is the April 15, 1996 value, as
        // in the CFR index ratio example (154.65000 / 154.63333).
        .instrument("TIPS_EXAMPLE", "TIPS_TEST", {{"1982-84=100", "154.63333"}})
        .build();
}

}  // namespace

TEST(OfficialExamples, Tips_RefCpi_April15_1996) {
    const Engine eng = tips_engine();
    auto r = eng.reference_index(InstrumentId("TIPS_EXAMPLE"), D("1996-04-15"), traced());
    ASSERT_TRUE(r.has_value()) << r.error().what();
    // « This value truncated to six decimals is 154.633333; rounded to five decimals it is 154.63333. »
    EXPECT_EQ(r->value.value.to_string(), "154.63333");
    std::vector<std::string> rounds;
    for (const auto& s : r->trace->steps()) {
        if (s.kind == "round") rounds.push_back(s.get("result"));
        if (s.kind == "weight") EXPECT_EQ(s.get("weight"), "14/30");
    }
    ASSERT_EQ(rounds.size(), 2U);
    EXPECT_EQ(rounds[0], "154.633333");
    EXPECT_EQ(rounds[1], "154.63333");
}

TEST(OfficialExamples, Tips_IndexRatio_April16_1996) {
    const Engine eng = tips_engine();
    auto ref = eng.reference_index(InstrumentId("TIPS_EXAMPLE"), D("1996-04-16"));
    ASSERT_TRUE(ref.has_value()) << ref.error().what();
    EXPECT_EQ(ref->value.value.to_string(), "154.65000");
    // « Index Ratio April 16, 1996 = 154.65000/154.63333 = 1.000107803. This value truncated to
    //   six decimals is 1.000107; rounded to five decimals it is 1.00011. »
    auto ratio = eng.index_ratio(InstrumentId("TIPS_EXAMPLE"), D("1996-04-16"), traced());
    ASSERT_TRUE(ratio.has_value()) << ratio.error().what();
    EXPECT_EQ(ratio->value.value.to_string(), "1.00011");
    std::vector<std::string> rounds;
    for (const auto& s : ratio->trace->steps()) {
        if (s.kind == "round" && s.get("quantity") == "index_ratio") rounds.push_back(s.get("result"));
    }
    ASSERT_EQ(rounds.size(), 2U);
    EXPECT_EQ(rounds[0], "1.000107");
}

// UK DMO, "Formulae for calculating gilt prices from yields", Annex B p.25:
// « the reference RPI for 20 July 2001 [...] = 173.77419, when rounded to the nearest 5th
//   decimal place. » RPI April 2001 = 173.1 and May 2001 = 174.2; 19/31 of the way.
// "Nearest" is half-up per the DMO; a single rounding step to 5 decimals.
TEST(OfficialExamples, Dmo_RefRpi_20July2001) {
    ConvSpec c;
    c.id = "UKIL3M_TEST";
    c.index = "UKRPI";
    c.ref_rounding = R"([{ decimals = 5, mode = "HalfUp" }])";
    c.ratio_rounding = R"([{ decimals = 5, mode = "HalfUp" }])";
    c.floor = "none";
    const Engine eng = EngineBuilder()
                           .index("UKRPI", "1987=100")
                           .fixing("UKRPI", "2001-04", "1987=100", "173.1")
                           .fixing("UKRPI", "2001-05", "1987=100", "174.2")
                           .convention(c)
                           .build();
    auto r = eng.reference_index_for_convention(ConventionId("UKIL3M_TEST"), D("2001-07-20"), traced());
    ASSERT_TRUE(r.has_value()) << r.error().what();
    EXPECT_EQ(r->value.value.to_string(), "173.77419");
    for (const auto& s : r->trace->steps()) {
        if (s.kind == "weight") EXPECT_EQ(s.get("weight"), "19/31");
    }
}

// Finanzagentur, ILB page (bund-ilb-page): base indices rescaled by 100.61/128.89 on
// 2 March 2026. DE0001030559: Basisindex 99.15592 (2015=100) -> 77.39993 (2025=100).
// The rounding of the rescaled value is not stated by the issuer; 5 decimals half-up
// reproduces the published values (99.15592 x 100.61/128.89 = 77.399931...).
TEST(OfficialExamples, Finanzagentur_RescaledBasisindex) {
    const Rebasing rb{BaseId("2015=100"), BaseId("2025=100"), M("2025-12"), Dec("128.89"), Dec("100.61"),
                      SourceKey("bund-ilb-page")};
    auto v = rescale_base_reference(Dec("99.15592"), rb, {RoundingRule{5, RoundingMode::HalfUp}});
    ASSERT_TRUE(v.has_value()) << v.error().what();
    EXPECT_EQ(v->to_string(), "77.39993");
}
