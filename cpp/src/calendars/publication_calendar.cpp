#include "iice/calendars/publication_calendar.hpp"

namespace iice {

std::string_view to_string(ReleaseKind k) noexcept {
    switch (k) {
        case ReleaseKind::Flash: return "flash";
        case ReleaseKind::Provisional: return "provisional";
        case ReleaseKind::Final: return "final";
    }
    return "final";
}

std::string_view to_string(ReleaseStatus s) noexcept {
    switch (s) {
        case ReleaseStatus::Scheduled: return "scheduled";
        case ReleaseStatus::Published: return "published";
    }
    return "scheduled";
}

Expected<ReleaseKind> parse_release_kind(std::string_view text) {
    if (text == "flash") return ReleaseKind::Flash;
    if (text == "provisional") return ReleaseKind::Provisional;
    if (text == "final") return ReleaseKind::Final;
    return make_error(Error(ErrorCode::DataFormat, "release must be flash, provisional or final: " + std::string(text))
                          .with("release", std::string(text)));
}

Expected<ReleaseStatus> parse_release_status(std::string_view text) {
    if (text == "scheduled") return ReleaseStatus::Scheduled;
    if (text == "published") return ReleaseStatus::Published;
    return make_error(Error(ErrorCode::DataFormat, "status must be scheduled or published: " + std::string(text))
                          .with("status", std::string(text)));
}

namespace {

Error coverage_error(const IndexId& index, const Month& m, const Month& from, const Month& to) {
    return Error(ErrorCode::CalendarCoverageError,
                 "reference month " + m.to_string() + " is outside the coverage of the publication calendar of " +
                     index.str())
        .with("index", index.str())
        .with("month", m.to_string())
        .with("coverage_from", from.to_string())
        .with("coverage_to", to.to_string());
}

}  // namespace

PublicationCalendar::PublicationCalendar(IndexId index, Month coverage_from, Month coverage_to)
    : index_(std::move(index)), from_(coverage_from), to_(coverage_to) {}

Expected<void> PublicationCalendar::add(Release r) {
    if (r.ref_month < from_ || r.ref_month > to_) {
        return make_error(coverage_error(index_, r.ref_month, from_, to_));
    }
    const auto key = std::make_pair(r.ref_month, static_cast<int>(r.kind));
    if (rows_.count(key) > 0) {
        return make_error(Error(ErrorCode::DataFormat, "duplicate release " + std::string(to_string(r.kind)) +
                                                           " for " + r.ref_month.to_string() + " of " + index_.str())
                              .with("index", index_.str())
                              .with("month", r.ref_month.to_string())
                              .with("release", std::string(to_string(r.kind))));
    }
    rows_.emplace(key, std::move(r));
    return {};
}

std::vector<Release> PublicationCalendar::rows() const {
    std::vector<Release> out;
    out.reserve(rows_.size());
    for (const auto& [k, r] : rows_) out.push_back(r);
    return out;
}

Expected<std::vector<Release>> PublicationCalendar::releases(const Month& ref_month) const {
    if (ref_month < from_ || ref_month > to_) return make_error(coverage_error(index_, ref_month, from_, to_));
    std::vector<Release> out;
    for (const auto& [k, r] : rows_) {
        if (k.first == ref_month) out.push_back(r);
    }
    return out;
}

Expected<Release> PublicationCalendar::release(const Month& ref_month, ReleaseKind kind) const {
    if (ref_month < from_ || ref_month > to_) return make_error(coverage_error(index_, ref_month, from_, to_));
    const auto it = rows_.find(std::make_pair(ref_month, static_cast<int>(kind)));
    if (it == rows_.end()) {
        return make_error(Error(ErrorCode::InvalidArgument, "no " + std::string(to_string(kind)) + " release for " +
                                                                ref_month.to_string() + " in the publication calendar of " +
                                                                index_.str())
                              .with("index", index_.str())
                              .with("month", ref_month.to_string())
                              .with("release", std::string(to_string(kind))));
    }
    return it->second;
}

}  // namespace iice
