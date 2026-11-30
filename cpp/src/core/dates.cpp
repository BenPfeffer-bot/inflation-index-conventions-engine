#include "iice/core/dates.hpp"

#include <charconv>
#include <cstdio>

namespace iice {

namespace chr = std::chrono;

namespace {

bool parse_int(std::string_view s, int& out) {
    if (s.empty()) return false;
    for (char c : s) {
        if (c < '0' || c > '9') return false;
    }
    const auto [ptr, ec] = std::from_chars(s.data(), s.data() + s.size(), out);
    return ec == std::errc{} && ptr == s.data() + s.size();
}

std::string pad(int v, int width) {
    std::string s = std::to_string(v < 0 ? -v : v);
    if (static_cast<int>(s.size()) < width) s.insert(0, static_cast<std::size_t>(width) - s.size(), '0');
    if (v < 0) s.insert(0, 1, '-');
    return s;
}

}  // namespace

Expected<Date> Date::make(int year, unsigned month, unsigned day) {
    const chr::year_month_day ymd{chr::year{year}, chr::month{month}, chr::day{day}};
    if (!ymd.ok() || year < 1 || year > 9999) {
        return make_error(Error(ErrorCode::InvalidArgument, "invalid calendar date")
                              .with("date", pad(year, 4) + "-" + pad(static_cast<int>(month), 2) + "-" +
                                                pad(static_cast<int>(day), 2)));
    }
    return Date(ymd);
}

Expected<Date> Date::from_ymd(chr::year_month_day ymd) {
    return make(static_cast<int>(ymd.year()), static_cast<unsigned>(ymd.month()), static_cast<unsigned>(ymd.day()));
}

Expected<Date> Date::parse(std::string_view text) {
    int y = 0, m = 0, d = 0;
    if (text.size() != 10 || text[4] != '-' || text[7] != '-' || !parse_int(text.substr(0, 4), y) ||
        !parse_int(text.substr(5, 2), m) || !parse_int(text.substr(8, 2), d)) {
        return make_error(Error(ErrorCode::DataFormat, "invalid date, expected YYYY-MM-DD")
                              .with("text", std::string(text)));
    }
    auto r = make(y, static_cast<unsigned>(m), static_cast<unsigned>(d));
    if (!r) {
        return make_error(Error(ErrorCode::DataFormat, "invalid calendar date").with("text", std::string(text)));
    }
    return r;
}

Date Date::add_days(int n) const { return Date(chr::year_month_day{sys_days() + chr::days{n}}); }

unsigned Date::iso_weekday() const noexcept { return chr::weekday{sys_days()}.iso_encoding(); }

std::string Date::to_string() const {
    return pad(year(), 4) + "-" + pad(static_cast<int>(month()), 2) + "-" + pad(static_cast<int>(day()), 2);
}

std::int64_t days_between(const Date& from, const Date& to) noexcept {
    return static_cast<std::int64_t>((to.sys_days() - from.sys_days()).count());
}

bool is_leap_year(int year) noexcept { return chr::year{year}.is_leap(); }

unsigned days_in_month(int year, unsigned month) noexcept {
    const chr::year_month_day_last last{chr::year{year} / chr::month{month} / chr::last};
    return static_cast<unsigned>(last.day());
}

Expected<Month> Month::make(int year, unsigned month) {
    const chr::year_month ym{chr::year{year}, chr::month{month}};
    if (!ym.ok() || year < 1 || year > 9999) {
        return make_error(Error(ErrorCode::InvalidArgument, "invalid month")
                              .with("month", pad(year, 4) + "-" + pad(static_cast<int>(month), 2)));
    }
    return Month(ym);
}

Expected<Month> Month::parse(std::string_view text) {
    int y = 0, m = 0;
    if (text.size() != 7 || text[4] != '-' || !parse_int(text.substr(0, 4), y) || !parse_int(text.substr(5, 2), m)) {
        return make_error(Error(ErrorCode::DataFormat, "invalid month, expected YYYY-MM")
                              .with("text", std::string(text)));
    }
    auto r = make(y, static_cast<unsigned>(m));
    if (!r) return make_error(Error(ErrorCode::DataFormat, "invalid month").with("text", std::string(text)));
    return r;
}

Month Month::of(const Date& d) { return Month(chr::year_month{d.ymd().year(), d.ymd().month()}); }

Month Month::plus_months(int n) const { return Month(ym_ + chr::months{n}); }

std::string Month::to_string() const { return pad(year(), 4) + "-" + pad(static_cast<int>(month()), 2); }

Expected<Date> Month::day(unsigned d) const { return Date::make(year(), month(), d); }

}  // namespace iice
