#pragma once

#include <map>
#include <string>
#include <string_view>
#include <vector>

#include "iice/core/dates.hpp"
#include "iice/core/expected.hpp"
#include "iice/core/units.hpp"

namespace iice {

enum class ReleaseKind { Flash, Provisional, Final };
enum class ReleaseStatus { Scheduled, Published };

[[nodiscard]] std::string_view to_string(ReleaseKind k) noexcept;
[[nodiscard]] std::string_view to_string(ReleaseStatus s) noexcept;
[[nodiscard]] Expected<ReleaseKind> parse_release_kind(std::string_view text);
[[nodiscard]] Expected<ReleaseStatus> parse_release_status(std::string_view text);

// One publication of an index value for a reference month (SPEC §4.7).
// release_time is empty when the official calendar gives only a date.
struct Release {
    IndexId index;
    Month ref_month;
    ReleaseKind kind = ReleaseKind::Final;
    Date release_date;
    std::string release_time;  // "HH:MM" or empty
    std::string tz;            // IANA zone of release_time
    ReleaseStatus status = ReleaseStatus::Scheduled;
    SourceKey source;

    friend bool operator==(const Release&, const Release&) = default;
};

// Release schedule of one index with an explicit coverage window expressed in
// reference months. A query for a month outside the window fails with
// CalendarCoverageError (SPEC §4.7): absence of a row inside the window means
// "no such release", absence outside it means "unknown".
class PublicationCalendar {
public:
    PublicationCalendar(IndexId index, Month coverage_from, Month coverage_to);

    // Fails with CalendarCoverageError if the row's reference month is outside
    // the coverage, and with DataFormat on a duplicate (month, kind).
    [[nodiscard]] Expected<void> add(Release r);

    [[nodiscard]] const IndexId& index() const noexcept { return index_; }
    [[nodiscard]] Month coverage_from() const noexcept { return from_; }
    [[nodiscard]] Month coverage_to() const noexcept { return to_; }
    // All rows ordered by reference month, then release kind.
    [[nodiscard]] std::vector<Release> rows() const;
    [[nodiscard]] std::size_t size() const noexcept { return rows_.size(); }

    // Releases for a reference month, ordered flash < provisional < final.
    [[nodiscard]] Expected<std::vector<Release>> releases(const Month& ref_month) const;
    // One release of a given kind. CalendarCoverageError outside the coverage;
    // InvalidArgument when the month is covered but has no release of that kind.
    [[nodiscard]] Expected<Release> release(const Month& ref_month, ReleaseKind kind) const;

private:
    IndexId index_;
    Month from_;
    Month to_;
    std::map<std::pair<Month, int>, Release> rows_;
};

class PublicationSet {
public:
    void add(PublicationCalendar c) { items_.insert_or_assign(c.index().str(), std::move(c)); }
    [[nodiscard]] const PublicationCalendar* find(const IndexId& id) const {
        const auto it = items_.find(id.str());
        return it == items_.end() ? nullptr : &it->second;
    }
    [[nodiscard]] std::size_t size() const noexcept { return items_.size(); }
    [[nodiscard]] const std::map<std::string, PublicationCalendar>& all() const noexcept { return items_; }

private:
    std::map<std::string, PublicationCalendar> items_;
};

}  // namespace iice
