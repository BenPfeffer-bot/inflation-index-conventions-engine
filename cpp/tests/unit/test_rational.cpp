#include <gtest/gtest.h>

#include <limits>

#include "iice/core/checked.hpp"
#include "iice/core/rational.hpp"

using iice::ErrorCode;
using iice::Rational;

namespace {

Rational R(std::int64_t n, std::int64_t d) { return *Rational::make(n, d); }
constexpr auto kMax = std::numeric_limits<std::int64_t>::max();
constexpr auto kMin = std::numeric_limits<std::int64_t>::min();

}  // namespace

TEST(Rational, NormalizesSignAndGcd) {
    const Rational r = R(6, -4);
    EXPECT_EQ(r.num(), -3);
    EXPECT_EQ(r.den(), 2);
    EXPECT_EQ(R(0, -5), R(0, 1));
    EXPECT_EQ(R(7, 7), R(1, 1));
}

TEST(Rational, ZeroDenominatorIsAnError) {
    auto r = Rational::make(1, 0);
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::DivisionByZero);
    auto q = R(1, 2).div(R(0, 1));
    ASSERT_FALSE(q.has_value());
    EXPECT_EQ(q.error().code, ErrorCode::DivisionByZero);
}

TEST(Rational, Arithmetic) {
    EXPECT_EQ(*R(1, 2).add(R(1, 3)), R(5, 6));
    EXPECT_EQ(*R(1, 2).sub(R(1, 3)), R(1, 6));
    EXPECT_EQ(*R(2, 3).mul(R(9, 4)), R(3, 2));
    EXPECT_EQ(*R(2, 3).div(R(4, 9)), R(3, 2));
    EXPECT_EQ(*R(-1, 2).add(R(1, 2)), R(0, 1));
    EXPECT_EQ(*R(1, 3).compare(R(1, 2)), -1);
    EXPECT_EQ(*R(1, 2).compare(R(2, 4)), 0);
}

TEST(Rational, InterpolationIsExact) {
    // 154.4 + 14/30 * (154.9 - 154.4) = 4639/30 = 154.6333...
    const Rational i0 = R(1544, 10);
    const Rational i1 = R(1549, 10);
    const Rational w = R(14, 30);
    const Rational raw = *i0.add(*w.mul(*i1.sub(i0)));
    EXPECT_EQ(raw, R(4639, 30));
}

TEST(Rational, OverflowIsDetectedNotWrapped) {
    auto add = R(kMax, 1).add(R(1, 1));
    ASSERT_FALSE(add.has_value());
    EXPECT_EQ(add.error().code, ErrorCode::Overflow);
    auto sub = R(kMin + 1, 1).sub(R(2, 1));
    ASSERT_FALSE(sub.has_value());
    EXPECT_EQ(sub.error().code, ErrorCode::Overflow);
    auto mul = R(kMax / 2 + 1, 1).mul(R(2, 1));
    ASSERT_FALSE(mul.has_value());
    EXPECT_EQ(mul.error().code, ErrorCode::Overflow);
    // Denominator overflow: coprime large denominators.
    auto dadd = R(1, 3037000499).add(R(1, 3037000501));
    ASSERT_FALSE(dadd.has_value());
    EXPECT_EQ(dadd.error().code, ErrorCode::Overflow);
}

TEST(Rational, CrossReductionAvoidsSpuriousOverflow) {
    // (big/3) * (3/big) = 1 without forming big*3.
    const std::int64_t big = 3037000493LL * 1000LL;
    auto r = R(big, 3).mul(R(3, big));
    ASSERT_TRUE(r.has_value());
    EXPECT_EQ(*r, R(1, 1));
}

TEST(Rational, Int64MinHandling) {
    auto r = Rational::make(kMin, 2);
    ASSERT_TRUE(r.has_value());
    EXPECT_EQ(r->num(), kMin / 2);
    auto bad = Rational::make(kMin, 1);
    ASSERT_FALSE(bad.has_value());
    EXPECT_EQ(bad.error().code, ErrorCode::Overflow);
}

#if defined(__GNUC__) || defined(__clang__)
// The portable fallback (used on MSVC) must agree with the builtins.
TEST(Checked, PortableFallbackMatchesBuiltins) {
    const std::int64_t values[] = {0, 1, -1, 2, -2, 3037000499LL, -3037000499LL, 3037000500LL, kMax, kMin,
                                   kMax / 2, kMin / 2, kMax / 2 + 1, 123456789LL, -987654321LL};
    for (auto a : values) {
        for (auto b : values) {
            std::int64_t r1 = 0, r2 = 0;
            const bool o1 = iice::checked::portable::mul_overflow(a, b, &r1);
            const bool o2 = __builtin_mul_overflow(a, b, &r2);
            EXPECT_EQ(o1, o2) << a << " * " << b;
            if (!o1 && !o2) EXPECT_EQ(r1, r2);
            const bool a1 = iice::checked::portable::add_overflow(a, b, &r1);
            const bool a2 = __builtin_add_overflow(a, b, &r2);
            EXPECT_EQ(a1, a2) << a << " + " << b;
            if (!a1 && !a2) EXPECT_EQ(r1, r2);
            const bool s1 = iice::checked::portable::sub_overflow(a, b, &r1);
            const bool s2 = __builtin_sub_overflow(a, b, &r2);
            EXPECT_EQ(s1, s2) << a << " - " << b;
            if (!s1 && !s2) EXPECT_EQ(r1, r2);
        }
    }
}
#endif

TEST(Checked, PortableFallbackKnownCases) {
    std::int64_t r = 0;
    EXPECT_TRUE(iice::checked::portable::mul_overflow(kMin, -1, &r));
    EXPECT_TRUE(iice::checked::portable::mul_overflow(-1, kMin, &r));
    EXPECT_TRUE(iice::checked::portable::mul_overflow(3037000500LL, 3037000500LL, &r));
    EXPECT_FALSE(iice::checked::portable::mul_overflow(3037000499LL, 3037000499LL, &r));
    EXPECT_EQ(r, 9223372030926249001LL);
    EXPECT_FALSE(iice::checked::portable::mul_overflow(kMin, 1, &r));
    EXPECT_EQ(r, kMin);
    EXPECT_TRUE(iice::checked::portable::add_overflow(kMax, 1, &r));
    EXPECT_TRUE(iice::checked::portable::sub_overflow(kMin, 1, &r));
    EXPECT_TRUE(iice::checked::portable::sub_overflow(0, kMin, &r));
    EXPECT_FALSE(iice::checked::portable::sub_overflow(-1, kMin, &r));
    EXPECT_EQ(r, kMax);
}
