#include <gtest/gtest.h>

#include "iice/core/rounding.hpp"
#include "iice/trace/trace.hpp"

using iice::Decimal;
using iice::Rational;
using iice::RoundingMode;
using iice::RoundingRule;

namespace {

Rational R(std::int64_t n, std::int64_t d) { return *Rational::make(n, d); }

std::string rnd(const Rational& v, int decimals, RoundingMode mode) {
    auto d = iice::round(v, RoundingRule{decimals, mode});
    EXPECT_TRUE(d.has_value());
    return d.has_value() ? d->to_string() : std::string("<error>");
}

}  // namespace

// Positive and negative ties at the 6th decimal: x.xxxxx5 exactly.
TEST(Rounding, PositiveTies) {
    const Rational tie_odd = R(1234565, 1000000);   // 1.234565 -> 5 dp, preceding digit 6 (even)
    const Rational tie_even = R(1234575, 1000000);  // 1.234575 -> preceding digit 7 (odd)
    EXPECT_EQ(rnd(tie_odd, 5, RoundingMode::HalfUp), "1.23457");
    EXPECT_EQ(rnd(tie_odd, 5, RoundingMode::HalfEven), "1.23456");
    EXPECT_EQ(rnd(tie_even, 5, RoundingMode::HalfEven), "1.23458");
    EXPECT_EQ(rnd(tie_odd, 5, RoundingMode::Truncate), "1.23456");
    EXPECT_EQ(rnd(tie_odd, 5, RoundingMode::Up), "1.23457");
    EXPECT_EQ(rnd(tie_odd, 5, RoundingMode::Down), "1.23456");
}

TEST(Rounding, NegativeTies) {
    const Rational tie = R(-1234565, 1000000);  // -1.234565
    EXPECT_EQ(rnd(tie, 5, RoundingMode::HalfUp), "-1.23457");    // ties away from zero
    EXPECT_EQ(rnd(tie, 5, RoundingMode::HalfEven), "-1.23456");
    EXPECT_EQ(rnd(tie, 5, RoundingMode::Truncate), "-1.23456");  // toward zero
    EXPECT_EQ(rnd(tie, 5, RoundingMode::Up), "-1.23456");        // toward +inf
    EXPECT_EQ(rnd(tie, 5, RoundingMode::Down), "-1.23457");      // toward -inf
    EXPECT_EQ(rnd(R(-1234575, 1000000), 5, RoundingMode::HalfEven), "-1.23458");
}

TEST(Rounding, HalfTiesAtZeroDecimals) {
    EXPECT_EQ(rnd(R(5, 2), 0, RoundingMode::HalfUp), "3");
    EXPECT_EQ(rnd(R(5, 2), 0, RoundingMode::HalfEven), "2");
    EXPECT_EQ(rnd(R(-5, 2), 0, RoundingMode::HalfUp), "-3");
    EXPECT_EQ(rnd(R(-5, 2), 0, RoundingMode::HalfEven), "-2");
    EXPECT_EQ(rnd(R(1, 2), 0, RoundingMode::HalfEven), "0");
    EXPECT_EQ(rnd(R(-1, 2), 0, RoundingMode::HalfUp), "-1");
}

TEST(Rounding, NonTiesAndExactValues) {
    EXPECT_EQ(rnd(R(4639, 30), 6, RoundingMode::Truncate), "154.633333");
    EXPECT_EQ(rnd(R(4639, 30), 5, RoundingMode::HalfUp), "154.63333");
    EXPECT_EQ(rnd(R(2, 3), 5, RoundingMode::HalfEven), "0.66667");
    EXPECT_EQ(rnd(R(2, 3), 5, RoundingMode::Truncate), "0.66666");
    EXPECT_EQ(rnd(R(3, 2), 5, RoundingMode::HalfUp), "1.50000");  // scale is always `decimals`
    EXPECT_EQ(rnd(R(-1, 3), 2, RoundingMode::Up), "-0.33");
    EXPECT_EQ(rnd(R(-1, 3), 2, RoundingMode::Down), "-0.34");
    EXPECT_EQ(rnd(R(1, 1000000000), 5, RoundingMode::Up), "0.00001");
    EXPECT_EQ(rnd(R(0, 1), 3, RoundingMode::HalfUp), "0.000");
}

// A 1e-7 margin just below and above a tie must not be lost: exact arithmetic.
TEST(Rounding, NearTieIsNotATie) {
    EXPECT_EQ(rnd(R(12345649999, 10000000000), 5, RoundingMode::HalfUp), "1.23456");
    EXPECT_EQ(rnd(R(12345650001, 10000000000), 5, RoundingMode::HalfEven), "1.23457");
}

TEST(Rounding, ChainTruncateThenRound) {
    iice::Trace trace;
    const std::vector<RoundingRule> chain{{6, RoundingMode::Truncate}, {5, RoundingMode::HalfUp}};
    // 31 CFR 356 App. B: 154.65000 / 154.63333 = 1.000107803 -> T6 1.000107 -> R5 1.00011
    const Rational ratio = *R(15465000, 100000).div(R(15463333, 100000));
    auto d = iice::apply(ratio, chain, "index_ratio", &trace);
    ASSERT_TRUE(d.has_value());
    EXPECT_EQ(d->to_string(), "1.00011");
    ASSERT_EQ(trace.steps().size(), 2U);
    EXPECT_EQ(trace.steps()[0].get("result"), "1.000107");
    EXPECT_EQ(trace.steps()[0].get("rule"), "6 dp Truncate");
    EXPECT_EQ(trace.steps()[1].get("result"), "1.00011");
    EXPECT_EQ(trace.steps()[1].get("quantity"), "index_ratio");
}

TEST(Rounding, ChainCanDifferFromSingleStep) {
    // 0.1234549 rounds to 0.12345 directly; T6 then R5 also gives 0.12345,
    // but R6 then R5 (double rounding) gives 0.12346.
    const Rational v = R(1234549, 10000000);
    const std::vector<RoundingRule> t6r5{{6, RoundingMode::Truncate}, {5, RoundingMode::HalfUp}};
    const std::vector<RoundingRule> r6r5{{6, RoundingMode::HalfUp}, {5, RoundingMode::HalfUp}};
    EXPECT_EQ(iice::apply(v, t6r5, "x", nullptr)->to_string(), "0.12345");
    EXPECT_EQ(iice::apply(v, r6r5, "x", nullptr)->to_string(), "0.12346");
}

TEST(Rounding, EmptyChainRequiresExactValue) {
    EXPECT_EQ(iice::apply(R(1289, 10), {}, "x", nullptr)->to_string(), "128.9");
    auto third = iice::apply(R(1, 3), {}, "x", nullptr);
    ASSERT_FALSE(third.has_value());
    EXPECT_EQ(third.error().code, iice::ErrorCode::DataFormat);
}

TEST(Rounding, OverflowIsReported) {
    auto r = iice::round(R(INT64_MAX, 1), RoundingRule{2, RoundingMode::HalfUp});
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, iice::ErrorCode::Overflow);
}

TEST(Rounding, ModeNamesRoundTrip) {
    for (auto m : {RoundingMode::HalfUp, RoundingMode::HalfEven, RoundingMode::Truncate, RoundingMode::Up,
                   RoundingMode::Down}) {
        EXPECT_EQ(*iice::parse_rounding_mode(iice::to_string(m)), m);
    }
    EXPECT_FALSE(iice::parse_rounding_mode("Nearest").has_value());
}
