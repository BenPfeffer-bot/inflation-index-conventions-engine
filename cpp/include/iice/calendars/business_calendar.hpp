#pragma once

#include <map>
#include <set>
#include <string>
#include <vector>

#include "iice/core/dates.hpp"
#include "iice/core/expected.hpp"
#include "iice/core/units.hpp"

namespace iice {

// Holiday calendar with an explicit coverage window (SPEC §4.7). Any query
// outside the coverage window fails with CalendarCoverageError.
class BusinessCalendar {
public:
    BusinessCalendar(CalendarId id, Date coverage_from, Date coverage_to,
                     std::vector<unsigned> weekend_iso_days = {6, 7});

    void add_holiday(const Date& d, std::string name);

    [[nodiscard]] const CalendarId& id() const noexcept { return id_; }
    [[nodiscard]] Date coverage_from() const noexcept { return from_; }
    [[nodiscard]] Date coverage_to() const noexcept { return to_; }

    [[nodiscard]] Expected<bool> is_business_day(const Date& d) const;
    [[nodiscard]] Expected<bool> is_holiday(const Date& d) const;
    // Holidays in date order with their names (weekends are not listed).
    [[nodiscard]] const std::map<Date, std::string>& holidays() const noexcept { return holidays_; }
    [[nodiscard]] const std::vector<unsigned>& weekend() const noexcept { return weekend_; }

private:
    [[nodiscard]] Expected<void> check(const Date& d) const;

    CalendarId id_;
    Date from_;
    Date to_;
    std::vector<unsigned> weekend_;
    std::map<Date, std::string> holidays_;
};

class CalendarSet {
public:
    void add(BusinessCalendar c) { items_.insert_or_assign(c.id().str(), std::move(c)); }
    [[nodiscard]] const BusinessCalendar* find(const CalendarId& id) const {
        const auto it = items_.find(id.str());
        return it == items_.end() ? nullptr : &it->second;
    }
    [[nodiscard]] std::size_t size() const noexcept { return items_.size(); }
    [[nodiscard]] const std::map<std::string, BusinessCalendar>& all() const noexcept { return items_; }

private:
    std::map<std::string, BusinessCalendar> items_;
};

}  // namespace iice
