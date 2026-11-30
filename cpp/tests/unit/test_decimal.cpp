#include <gtest/gtest.h>

#include "iice/core/decimal.hpp"
#include "iice/core/rational.hpp"

using iice::Decimal;
using iice::ErrorCode;

namespace {

Decimal D(const char* s) {
    auto d = Decimal::parse(s);
    EXPECT_TRUE(d.has_value()) << s;
    return *d;
}

}  // namespace

TEST(Decimal, ParseFormatRoundTripKeepsPublishedPrecision) {
    for (const char* s : {"128.89", "100.61", "1.00000", "0.5", "-0.5", "100", "0", "77.39993", "0.000005",
                          "-12.340", "9223372036854775807"}) {
        EXPECT_EQ(D(s).to_string(), s);
    }
}

TEST(Decimal, ParseCarriesMantissaAndScale) {
    const Decimal d = D("128.89");
    EXPECT_EQ(d.mantissa(), 12889);
    EXPECT_EQ(d.scale(), 2);
    EXPECT_EQ(D("-0.05").mantissa(), -5);
    EXPECT_EQ(D("-0.05").scale(), 2);
}

TEST(Decimal, PlusSignIsAcceptedAndNormalized) { EXPECT_EQ(D("+1.50").to_string(), "1.50"); }

TEST(Decimal, StructuralEqualityDistinguishesScale) {
    EXPECT_NE(D("1.0"), D("1.00"));
    EXPECT_EQ(*D("1.0").compare(D("1.00")), 0);
    EXPECT_EQ(*D("1.01").compare(D("1.009")), 1);
    EXPECT_EQ(*D("-1").compare(D("0")), -1);
}

TEST(Decimal, RejectsMalformedText) {
    for (const char* s : {"", "-", ".", "1.", ".5", "1,5", "1.2.3", "1e5", " 1", "1 ", "abc", "--1", "0x10"}) {
        auto d = Decimal::parse(s);
        ASSERT_FALSE(d.has_value()) << s;
        EXPECT_EQ(d.error().code, ErrorCode::DataFormat) << s;
    }
}

TEST(Decimal, RejectsOverflowAndExcessScale) {
    auto big = Decimal::parse("9223372036854775808");
    ASSERT_FALSE(big.has_value());
    EXPECT_EQ(big.error().code, ErrorCode::Overflow);
    auto scale = Decimal::parse("0.1234567890123456789");  // 19 digits after the point
    ASSERT_FALSE(scale.has_value());
    EXPECT_EQ(scale.error().code, ErrorCode::DataFormat);
}

TEST(Decimal, ToRationalIsExact) {
    auto r = D("128.89").to_rational();
    ASSERT_TRUE(r.has_value());
    EXPECT_EQ(r->num(), 12889);
    EXPECT_EQ(r->den(), 100);
    auto half = D("0.50").to_rational();
    EXPECT_EQ(half->num(), 1);
    EXPECT_EQ(half->den(), 2);
}

TEST(Decimal, MakeChecksScale) {
    EXPECT_FALSE(Decimal::make(1, -1).has_value());
    EXPECT_FALSE(Decimal::make(1, 19).has_value());
    EXPECT_EQ(Decimal::make(100000, 5)->to_string(), "1.00000");
    EXPECT_EQ(Decimal::make(-7, 3)->to_string(), "-0.007");
}

TEST(Decimal, FormatsInt64Min) {
    auto d = Decimal::make(INT64_MIN, 2);
    ASSERT_TRUE(d.has_value());
    EXPECT_EQ(d->to_string(), "-92233720368547758.08");
}
