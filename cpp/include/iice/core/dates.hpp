#pragma once

#include <chrono>
#include <compare>
#include <cstdint>
#include <string>
#include <string_view>

#include "iice/core/expected.hpp"

namespace iice {

// A calendar date. Wraps std::chrono::year_month_day and is always valid
// (checked with .ok() at construction). Day counts go through sys_days, which
// Apple clang 15's libc++ supports; no other calendar facility is required.
class Date {
public:
    // 1970-01-01, a valid date; real dates come from make() or parse().
    Date() : ymd_(std::chrono::year{1970}, std::chrono::month{1}, std::chrono::day{1}) {}
    static Expected<Date> make(int year, unsigned month, unsigned day);
    static Expected<Date> from_ymd(std::chrono::year_month_day ymd);
    // ISO 8601 "YYYY-MM-DD".
    static Expected<Date> parse(std::string_view text);

    [[nodiscard]] int year() const noexcept { return static_cast<int>(ymd_.year()); }
    [[nodiscard]] unsigned month() const noexcept { return static_cast<unsigned>(ymd_.month()); }
    [[nodiscard]] unsigned day() const noexcept { return static_cast<unsigned>(ymd_.day()); }
    [[nodiscard]] std::chrono::year_month_day ymd() const noexcept { return ymd_; }
    [[nodiscard]] std::chrono::sys_days sys_days() const noexcept { return std::chrono::sys_days{ymd_}; }

    [[nodiscard]] Date add_days(int n) const;
    // ISO weekday: 1 = Monday ... 7 = Sunday.
    [[nodiscard]] unsigned iso_weekday() const noexcept;

    [[nodiscard]] std::string to_string() const;

    friend bool operator==(const Date& a, const Date& b) noexcept { return a.ymd_ == b.ymd_; }
    friend std::strong_ordering operator<=>(const Date& a, const Date& b) noexcept {
        return a.sys_days() <=> b.sys_days();
    }

private:
    explicit Date(std::chrono::year_month_day ymd) : ymd_(ymd) {}
    std::chrono::year_month_day ymd_;
};

// Signed number of calendar days from `from` to `to`.
std::int64_t days_between(const Date& from, const Date& to) noexcept;

bool is_leap_year(int year) noexcept;
unsigned days_in_month(int year, unsigned month) noexcept;

// Strong type for a lag in months.
struct MonthLag {
    int value = 0;
    friend bool operator==(const MonthLag&, const MonthLag&) = default;
};

// A reference month (year and month).
class Month {
public:
    // 1970-01; real months come from make(), parse() or of().
    Month() : ym_(std::chrono::year{1970}, std::chrono::month{1}) {}
    static Expected<Month> make(int year, unsigned month);
    // "YYYY-MM".
    static Expected<Month> parse(std::string_view text);
    static Month of(const Date& d);

    [[nodiscard]] int year() const noexcept { return static_cast<int>(ym_.year()); }
    [[nodiscard]] unsigned month() const noexcept { return static_cast<unsigned>(ym_.month()); }
    [[nodiscard]] std::chrono::year_month ym() const noexcept { return ym_; }

    [[nodiscard]] Month plus_months(int n) const;
    [[nodiscard]] std::string to_string() const;

    // Date with this year and month and the given day; error if invalid.
    [[nodiscard]] Expected<Date> day(unsigned d) const;

    friend Month operator-(const Month& m, MonthLag lag) { return m.plus_months(-lag.value); }
    friend Month operator+(const Month& m, MonthLag lag) { return m.plus_months(lag.value); }
    friend bool operator==(const Month& a, const Month& b) noexcept { return a.ym_ == b.ym_; }
    friend std::strong_ordering operator<=>(const Month& a, const Month& b) noexcept {
        const int ka = a.year() * 12 + static_cast<int>(a.month());
        const int kb = b.year() * 12 + static_cast<int>(b.month());
        return ka <=> kb;
    }

private:
    explicit Month(std::chrono::year_month ym) : ym_(ym) {}
    std::chrono::year_month ym_;
};

}  // namespace iice
