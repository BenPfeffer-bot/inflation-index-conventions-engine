#include <gtest/gtest.h>

#include "iice/core/dates.hpp"

using iice::Date;
using iice::Month;
using iice::MonthLag;

namespace {

Date D(const char* s) { return *Date::parse(s); }
Month M(const char* s) { return *Month::parse(s); }

}  // namespace

TEST(Dates, LeapYears) {
    EXPECT_TRUE(iice::is_leap_year(2000));   // divisible by 400
    EXPECT_TRUE(iice::is_leap_year(2024));
    EXPECT_FALSE(iice::is_leap_year(2100));  // divisible by 100, not 400
    EXPECT_FALSE(iice::is_leap_year(2026));
    EXPECT_EQ(iice::days_in_month(2000, 2), 29U);
    EXPECT_EQ(iice::days_in_month(2024, 2), 29U);
    EXPECT_EQ(iice::days_in_month(2100, 2), 28U);
    EXPECT_EQ(iice::days_in_month(2026, 2), 28U);
    EXPECT_EQ(iice::days_in_month(2026, 4), 30U);
    EXPECT_EQ(iice::days_in_month(2026, 12), 31U);
}

TEST(Dates, ValidationRejectsImpossibleDates) {
    EXPECT_FALSE(Date::make(2100, 2, 29).has_value());
    EXPECT_TRUE(Date::make(2000, 2, 29).has_value());
    EXPECT_TRUE(Date::make(2024, 2, 29).has_value());
    EXPECT_FALSE(Date::make(2026, 4, 31).has_value());
    EXPECT_FALSE(Date::make(2026, 13, 1).has_value());
    EXPECT_FALSE(Date::make(2026, 1, 0).has_value());
    for (const char* bad : {"2026-1-01", "2026/01/01", "26-01-01", "2026-02-30", "2026-01-01T00", ""}) {
        EXPECT_FALSE(Date::parse(bad).has_value()) << bad;
    }
}

TEST(Dates, DayCountsAcrossLeapFebruaries) {
    EXPECT_EQ(iice::days_between(D("2024-02-01"), D("2024-03-01")), 29);
    EXPECT_EQ(iice::days_between(D("2100-02-01"), D("2100-03-01")), 28);
    EXPECT_EQ(iice::days_between(D("2000-02-01"), D("2000-03-01")), 29);
    EXPECT_EQ(iice::days_between(D("2025-12-31"), D("2026-01-01")), 1);
    EXPECT_EQ(iice::days_between(D("2026-03-01"), D("2025-03-01")), -365);
    EXPECT_EQ(D("2024-02-28").add_days(1), D("2024-02-29"));
    EXPECT_EQ(D("2100-02-28").add_days(1), D("2100-03-01"));
    EXPECT_EQ(D("2025-12-31").add_days(1), D("2026-01-01"));
}

TEST(Dates, FormatAndOrdering) {
    EXPECT_EQ(D("2026-03-02").to_string(), "2026-03-02");
    EXPECT_LT(D("2026-03-01"), D("2026-03-02"));
    EXPECT_EQ(D("2026-11-30").iso_weekday(), 1U);  // Monday
    EXPECT_EQ(D("2026-11-29").iso_weekday(), 7U);  // Sunday
}

TEST(Months, ArithmeticAcrossYearEnds) {
    EXPECT_EQ((M("2026-01") - MonthLag{1}).to_string(), "2025-12");
    EXPECT_EQ((M("2026-03") - MonthLag{3}).to_string(), "2025-12");
    EXPECT_EQ((M("2026-02") - MonthLag{3}).to_string(), "2025-11");
    EXPECT_EQ((M("2025-12") + MonthLag{1}).to_string(), "2026-01");
    EXPECT_EQ((M("2025-11") + MonthLag{14}).to_string(), "2027-01");
    EXPECT_EQ((M("2026-08") - MonthLag{8}).to_string(), "2025-12");
    EXPECT_EQ(Month::of(D("2026-03-15")).to_string(), "2026-03");
    EXPECT_LT(M("2025-12"), M("2026-01"));
}

TEST(Months, ParseAndDay) {
    EXPECT_FALSE(Month::parse("2026-13").has_value());
    EXPECT_FALSE(Month::parse("2026-1").has_value());
    EXPECT_FALSE(Month::parse("2026-01-01").has_value());
    EXPECT_EQ(M("2024-02").day(29)->to_string(), "2024-02-29");
    EXPECT_FALSE(M("2026-02").day(29).has_value());
}
