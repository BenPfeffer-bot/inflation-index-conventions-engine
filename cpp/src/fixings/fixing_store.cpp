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
        case FixingPolicy::Final: return "Final";
        case FixingPolicy::LatestIncludingFlash: return "LatestIncludingFlash";
    }
    return "?";
}

Expected<FixingPolicy> parse_fixing_policy(std::string_view t) {
    if (t == "FirstPublication" || t == "first_publication") return FixingPolicy::FirstPublication;
    if (t == "Final" || t == "final") return FixingPolicy::Final;
    if (t == "LatestIncludingFlash" || t == "latest_including_flash") return FixingPolicy::LatestIncludingFlash;
    return make_error(Error(ErrorCode::DataFormat,
                            "unknown fixing policy (expected FirstPublication|Final|LatestIncludingFlash)")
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

// Both orders are total over one bucket: (vintage, revision, publisher) is unique there,
// and an unknown publication date sorts before every known one.
// Chronological order: vintage stage, revision, publication date, publisher.
bool earlier(const Fixing* a, const Fixing* b) {
    const int sa = stage(a->vintage), sb = stage(b->vintage);
    return std::tie(sa, a->revision, a->published_on, a->publisher) <
           std::tie(sb, b->revision, b->published_on, b->publisher);
}

// FirstPublication: the smallest revision among eligible rows; ties (one
// revision 0 per vintage) go to the earlier vintage stage, then the earlier
// publication date.
bool first_published(const Fixing* a, const Fixing* b) {
    const int sa = stage(a->vintage), sb = stage(b->vintage);
    return std::tie(a->revision, sa, a->published_on, a->publisher) <
           std::tie(b->revision, sb, b->published_on, b->publisher);
}

// A final and its revisions are one publication chain (python/src/iice/ingest/common.py _chain).
Vintage chain(Vintage v) { return v == Vintage::Revised ? Vintage::Final : v; }

std::vector<std::pair<std::string, std::string>> query_payload(const FixingQuery& q) {
    return {{"index", q.index.str()},
            {"base", q.base.str()},
            {"month", q.month.to_string()},
            {"policy", std::string(to_string(q.policy))}};
}

Error missing(const FixingQuery& q, const std::string& why) {
    return Error(ErrorCode::MissingFixing,
                 "no " + q.index.str() + " fixing for " + q.month.to_string() + " (" + q.base.str() + "): " + why,
                 query_payload(q));
}

}  // namespace

Expected<void> FixingStore::add(Fixing f) {
    auto& bucket = rows_[Key{f.index.str(), f.base.str(), month_key(f.ref_month)}];
    for (const auto& r : bucket) {
        if (chain(r.vintage) == chain(f.vintage) && r.revision == f.revision && r.publisher == f.publisher) {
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

    // Substitutes stand in only when the index itself has no eligible value (a flash counts
    // only under LatestIncludingFlash, which then takes the latest substitute revision).
    const bool latest = q.policy == FixingPolicy::LatestIncludingFlash;
    const bool flash_eligible = latest && !flash.empty();
    if (q.policy != FixingPolicy::FirstPublication && regular.empty() && !flash_eligible && !substitutes.empty()) {
        return latest ? *substitutes.back() : *substitutes.front();
    }

    switch (q.policy) {
        case FixingPolicy::FirstPublication: {
            const auto& candidates = regular.empty() ? substitutes : regular;
            if (candidates.empty()) {
                return make_error(missing(q, flash.empty() ? "no non-flash value and no accepted substitute"
                                                           : "only a flash value exists and the policy does not name flash"));
            }
            const Fixing* first = nullptr;
            for (const Fixing* f : candidates) {
                if (f->vintage == Vintage::Revised) continue;
                // A final may be numbered 1 after the same publisher's flash 0.
                if (f->revision != 0) {
                    if (f->vintage != Vintage::Final || f->revision != 1) continue;
                    if (!std::any_of(flash.begin(), flash.end(), [f](const Fixing* prior) {
                            return prior->revision == 0 && prior->publisher == f->publisher;
                        })) continue;
                }
                if (!first || first_published(f, first)) first = f;
            }
            if (!first) return make_error(missing(q, "only a revision is available, the first publication is missing"));
            return *first;
        }
        case FixingPolicy::Final: {
            for (const Fixing* f : regular) {
                if (f->vintage == Vintage::Final) return *f;
            }
            return make_error(missing(q, "no value tagged final yet"));
        }
        case FixingPolicy::LatestIncludingFlash: {
            std::vector<const Fixing*> pool = regular;
            pool.insert(pool.end(), flash.begin(), flash.end());
            if (pool.empty()) return make_error(missing(q, "no value and no accepted substitute"));
            std::sort(pool.begin(), pool.end(), earlier);
            return *pool.back();
        }
    }
    return make_error(missing(q, "unsupported policy"));
}

}  // namespace iice
