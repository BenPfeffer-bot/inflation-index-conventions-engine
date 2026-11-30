#include "iice/calendars/business_calendar.hpp"

#include <algorithm>

namespace iice {

BusinessCalendar::BusinessCalendar(CalendarId id, Date coverage_from, Date coverage_to,
                                   std::vector<unsigned> weekend_iso_days)
    : id_(std::move(id)), from_(coverage_from), to_(coverage_to), weekend_(std::move(weekend_iso_days)) {}

void BusinessCalendar::add_holiday(const Date& d, std::string name) { holidays_.insert_or_assign(d, std::move(name)); }

Expected<void> BusinessCalendar::check(const Date& d) const {
    if (d < from_ || d > to_) {
        return make_error(Error(ErrorCode::CalendarCoverageError,
                                "date " + d.to_string() + " is outside the coverage of calendar " + id_.str())
                              .with("calendar", id_.str())
                              .with("date", d.to_string())
                              .with("coverage_from", from_.to_string())
                              .with("coverage_to", to_.to_string()));
    }
    return {};
}

Expected<bool> BusinessCalendar::is_holiday(const Date& d) const {
    IICE_TRY_VOID(check(d));
    return holidays_.count(d) > 0;
}

Expected<bool> BusinessCalendar::is_business_day(const Date& d) const {
    IICE_TRY_VOID(check(d));
    if (std::find(weekend_.begin(), weekend_.end(), d.iso_weekday()) != weekend_.end()) return false;
    return holidays_.count(d) == 0;
}

}  // namespace iice
