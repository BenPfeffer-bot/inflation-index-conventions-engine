#include "iice/fixings/fixing_store.hpp"

#include <algorithm>

namespace iice {

std::string_view to_string(Vintage v) noexcept {
    switch (v) {
        case Vintage::Flash: return "flash";
        case Vintage::Provisional: return "provisional";
        case Vintage::Final: return "final";
        case Vintage::Revised: return "revised";
        case Vintage::Substitute: return "substitute";
    }
    return "?";
}

Expected<Vintage> parse_vintage(std::string_view t) {
    if (t == "flash") return Vintage::Flash;
    if (t == "provisional") return Vintage::Provisional;
    if (t == "final") return Vintage::Final;
    if (t == "revised") return Vintage::Revised;
    if (t == "substitute") return Vintage::Substitute;
    return make_error(Error(ErrorCode::DataFormat, "unknown vintage (expected flash|provisional|final|revised|substitute)")
                          .with("vintage", std::string(t)));
}

std::string_view to_string(FixingPolicy p) noexcept {
    switch (p) {
        case FixingPolicy::FirstPublication: return "FirstPublication";
        case FixingPolicy::LatestAsOf: return "LatestAsOf";
        case FixingPolicy::Final: return "Final";
        case FixingPolicy::LatestIncludingFlash: return "LatestIncludingFlash";
    }
    return "?";
}

Expected<FixingPolicy> parse_fixing_policy(std::string_view t) {
    if (t == "FirstPublication" || t == "first_publication") return FixingPolicy::FirstPublication;
    if (t == "LatestAsOf" || t == "latest_as_of") return FixingPolicy::LatestAsOf;
    if (t == "Final" || t == "final") return FixingPolicy::Final;
    if (t == "LatestIncludingFlash" || t == "latest_including_flash") return FixingPolicy::LatestIncludingFlash;
    return make_error(Error(ErrorCode::DataFormat,
                            "unknown fixing policy (expected FirstPublication|LatestAsOf|Final|LatestIncludingFlash)")
                          .with("policy", std::string(t)));
}

namespace {

int month_key(const Month& m) { return m.year() * 12 + static_cast<int>(m.month()) - 1; }

// Chronological order of publications for one month: vintage stage, then
// revision, then publication date when known.
int stage(Vintage v) {
    switch (v) {
        case Vintage::Flash: return 0;
        case Vintage::Provisional: return 1;
        case Vintage::Final: return 2;
        case Vintage::Revised: return 3;
        case Vintage::Substitute: return 4;
    }
    return 5;
}

// Chronological order used by the "latest" policies: vintage stage, then
// revision, then publication date when both are known.
bool earlier(const Fixing* a, const Fixing* b) {
    if (stage(a->vintage) != stage(b->vintage)) return stage(a->vintage) < stage(b->vintage);
    if (a->revision != b->revision) return a->revision < b->revision;
    if (a->published_on && b->published_on) return *a->published_on < *b->published_on;
    return false;
}

// FirstPublication: the smallest revision among non-flash rows; ties (one
// revision 0 per vintage) go to the earlier vintage stage, then the earlier
// publication date.
bool first_published(const Fixing* a, const Fixing* b) {
    if (a->revision != b->revision) return a->revision < b->revision;
    if (stage(a->vintage) != stage(b->vintage)) return stage(a->vintage) < stage(b->vintage);
    if (a->published_on && b->published_on) return *a->published_on < *b->published_on;
    return false;
}

std::vector<std::pair<std::string, std::string>> query_payload(const FixingQuery& q) {
    return {{"index", q.index.str()},
            {"base", q.base.str()},
            {"month", q.month.to_string()},
            {"policy", std::string(to_string(q.policy))},
            {"as_of", q.as_of ? q.as_of->to_string() : std::string()}};
}

Error missing(const FixingQuery& q, const std::string& why) {
    return Error(ErrorCode::MissingFixing,
                 "no " + q.index.str() + " fixing for " + q.month.to_string() + " (" + q.base.str() + "): " + why,
                 query_payload(q));
}

// Check the as_of cut for one selected row.
Expected<Fixing> check_as_of(const FixingQuery& q, const Fixing& f) {
    if (!q.as_of) return f;
    if (!f.published_on) {
        Error e = missing(q, "the selected value has an empty published_on, so the as_of cut cannot be applied");
        e.with("reason", "published_on_unknown");
        e.with("vintage", std::string(to_string(f.vintage)));
        e.with("revision", std::to_string(f.revision));
        return make_error(std::move(e));
    }
    if (*f.published_on > *q.as_of) {
        Error e(ErrorCode::FixingNotYetPublished,
                q.index.str() + " " + q.month.to_string() + " (" + q.base.str() + ") was published on " +
                    f.published_on->to_string() + ", after as_of " + q.as_of->to_string(),
                query_payload(q));
        e.with("published_on", f.published_on->to_string());
        return make_error(std::move(e));
    }
    return f;
}

}  // namespace

Expected<void> FixingStore::add(Fixing f) {
    auto& bucket = rows_[Key{f.index.str(), f.base.str(), month_key(f.ref_month)}];
    for (const auto& r : bucket) {
        if (r.vintage == f.vintage && r.revision == f.revision && r.publisher == f.publisher) {
            return make_error(Error(ErrorCode::DataFormat, "duplicate fixing row")
                                  .with("index", f.index.str())
                                  .with("base", f.base.str())
                                  .with("month", f.ref_month.to_string())
                                  .with("vintage", std::string(to_string(f.vintage)))
                                  .with("revision", std::to_string(f.revision)));
        }
    }
    bucket.push_back(std::move(f));
    ++count_;
    return {};
}

std::vector<Fixing> FixingStore::rows(const IndexId& index, const BaseId& base, const Month& month) const {
    const auto it = rows_.find(Key{index.str(), base.str(), month_key(month)});
    return it == rows_.end() ? std::vector<Fixing>{} : it->second;
}

Expected<Fixing> FixingStore::get(const FixingQuery& q) const {
    const auto it = rows_.find(Key{q.index.str(), q.base.str(), month_key(q.month)});
    if (it == rows_.end() || it->second.empty()) return make_error(missing(q, "no row in the fixing store"));

    std::vector<const Fixing*> regular, flash, substitutes;
    for (const auto& f : it->second) {
        if (f.vintage == Vintage::Flash) {
            flash.push_back(&f);
        } else if (f.vintage == Vintage::Substitute) {
            if (std::find(q.accepted_substitutes.begin(), q.accepted_substitutes.end(), f.publisher) !=
                q.accepted_substitutes.end()) {
                substitutes.push_back(&f);
            }
        } else {
            regular.push_back(&f);
        }
    }
    std::sort(regular.begin(), regular.end(), earlier);
    std::sort(flash.begin(), flash.end(), earlier);
    std::sort(substitutes.begin(), substitutes.end(), earlier);

    // Substitutes stand in only when the index itself was never published.
    if (regular.empty() && !substitutes.empty() && q.policy != FixingPolicy::LatestIncludingFlash) {
        return check_as_of(q, *substitutes.front());
    }

    switch (q.policy) {
        case FixingPolicy::FirstPublication: {
            if (regular.empty()) {
                return make_error(missing(q, flash.empty() ? "no non-flash value and no accepted substitute"
                                                           : "only a flash value exists and the policy does not name flash"));
            }
            const Fixing* first = *std::min_element(regular.begin(), regular.end(), first_published);
            return check_as_of(q, *first);
        }
        case FixingPolicy::Final: {
            for (const Fixing* f : regular) {
                if (f->vintage == Vintage::Final) return check_as_of(q, *f);
            }
            return make_error(missing(q, "no value tagged final yet"));
        }
        case FixingPolicy::LatestAsOf:
        case FixingPolicy::LatestIncludingFlash: {
            std::vector<const Fixing*> pool = regular;
            if (q.policy == FixingPolicy::LatestIncludingFlash) {
                pool.insert(pool.end(), flash.begin(), flash.end());
                pool.insert(pool.end(), substitutes.begin(), substitutes.end());
                std::sort(pool.begin(), pool.end(), earlier);
            }
            if (pool.empty()) {
                return make_error(missing(q, flash.empty() ? "no non-flash value"
                                                           : "only a flash value exists and the policy does not name flash"));
            }
            if (!q.as_of) return *pool.back();
            // Walk back from the latest publication. A row published after
            // as_of is skipped; a row with no published_on cannot be placed
            // relative to as_of, so the query fails instead of guessing
            // (SPEC §2.5: no silent fallback).
            const Fixing* earliest_later = nullptr;
            for (auto it2 = pool.rbegin(); it2 != pool.rend(); ++it2) {
                const Fixing* f = *it2;
                if (!f->published_on) {
                    Error e = missing(q, "the " + std::string(to_string(f->vintage)) + " revision " +
                                             std::to_string(f->revision) +
                                             " row has an empty published_on, so the as_of cut cannot be applied");
                    e.with("reason", "published_on_unknown");
                    e.with("vintage", std::string(to_string(f->vintage)));
                    e.with("revision", std::to_string(f->revision));
                    return make_error(std::move(e));
                }
                if (*f->published_on <= *q.as_of) return *f;
                earliest_later = f;
            }
            return check_as_of(q, *earliest_later);
        }
    }
    return make_error(missing(q, "unsupported policy"));
}

}  // namespace iice
