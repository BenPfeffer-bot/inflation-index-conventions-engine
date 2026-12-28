#pragma once

#include <filesystem>
#include <map>
#include <optional>
#include <string>
#include <vector>

#include "iice/calendars/business_calendar.hpp"
#include "iice/calendars/publication_calendar.hpp"
#include "iice/conventions/convention.hpp"
#include "iice/core/dates.hpp"
#include "iice/core/expected.hpp"
#include "iice/core/units.hpp"
#include "iice/fixings/fixing_store.hpp"
#include "iice/index/index_definition.hpp"
#include "iice/instruments/instrument.hpp"
#include "iice/trace/trace.hpp"

namespace iice {

struct QueryOptions {
    bool allow_unverified = false;
    bool with_trace = false;
    // Forces the index base instead of the one the convention's rebasing rule
    // selects for the date (used to reproduce a publication made in a given base).
    std::optional<BaseId> base;
};

template <class T>
struct Computed {
    T value;
    std::optional<Trace> trace;
    bool projected = false;  // at least one value read came from a Projection, not from a published fixing
};

// Monthly index levels that the caller derived from its own swap curve (ADR-0023), one per month from
// `first_month`. They are not published values, so they are not Fixings and never enter the FixingStore.
struct Projection {
    IndexId index;
    BaseId base;
    Month first_month;
    std::vector<Decimal> levels;
    std::string source;
};

// Single entry point (SPEC §6.1). Stateless after construction; every method
// is const and deterministic.
class Engine {
public:
    static Expected<Engine> from_data_dir(const std::filesystem::path& dir);

    Engine(IndexRegistry indices, FixingStore fixings, ConventionRegistry conventions, InstrumentRegistry instruments,
           CalendarSet calendars = {}, PublicationSet publications = {});

    // A copy that reads `projection` only after the last non-flash month for the index and base.
    // A bond whose latest eligible fixing is a substitute cannot use the shared projection.
    [[nodiscard]] Engine with_projection(Projection projection) const;

    // Reference index for an instrument at a date (SPEC §5.1).
    [[nodiscard]] Expected<Computed<IndexValue>> reference_index(const InstrumentId& id, const Date& date,
                                                                 const QueryOptions& opts = {}) const;
    // Index ratio = Ref(settlement) / base reference index (SPEC §5.2).
    [[nodiscard]] Expected<Computed<IndexRatio>> index_ratio(const InstrumentId& id, const Date& settlement,
                                                             const QueryOptions& opts = {}) const;
    // Index ratio at maturity with the convention's deflation floor (SPEC §5.4).
    [[nodiscard]] Expected<Computed<IndexRatio>> redemption_ratio(const InstrumentId& id,
                                                                  const QueryOptions& opts = {}) const;
    // Reference index under a convention, without an instrument. The base is
    // opts.base, else the convention's rebasing rule, else the index's current base.
    [[nodiscard]] Expected<Computed<IndexValue>> reference_index_for_convention(const ConventionId& convention,
                                                                                const Date& date,
                                                                                const QueryOptions& opts = {}) const;

    [[nodiscard]] const FixingStore& fixings() const noexcept { return fixings_; }
    [[nodiscard]] const IndexRegistry& indices() const noexcept { return indices_; }
    [[nodiscard]] const ConventionRegistry& conventions() const noexcept { return conventions_; }
    [[nodiscard]] const InstrumentRegistry& instruments() const noexcept { return instruments_; }
    [[nodiscard]] Expected<const BusinessCalendar*> calendar(const CalendarId& id) const;
    // Release schedule of an index (SPEC §4.7); UnknownCalendar when the data holds none for it.
    [[nodiscard]] Expected<const PublicationCalendar*> publications(const IndexId& index) const;
    [[nodiscard]] const CalendarSet& calendars() const noexcept { return calendars_; }
    [[nodiscard]] const PublicationSet& publication_calendars() const noexcept { return publications_; }

private:
    struct RefResult {
        Decimal rounded;
        Rational raw;
        BaseId base;
        bool projected;
    };
    struct Level {
        Decimal value;
        std::string text;
        bool projected;
    };

    Expected<const Convention*> convention_of(const Instrument& ins) const;
    Expected<BaseId> resolve_base(const Convention& c, const Instrument* ins, const Date& date,
                                  const QueryOptions& opts, Trace* trace) const;
    Expected<RefResult> compute_ref(const Convention& c, const BaseId& base, const Date& date, Trace* trace) const;
    Expected<Level> fixing(const Convention& c, const BaseId& base, const Month& m, Trace* trace) const;
    Expected<Computed<IndexRatio>> ratio_impl(const Instrument& ins, const Convention& c, const Date& date,
                                              const QueryOptions& opts, Trace* trace) const;
    // rebasing_rule "rescale_by_link_month" (ADR-0015): base reference in `base` computed from a
    // published base reference x new_value / old_value along the index rebasings, exact, no
    // intermediate rounding. std::nullopt when no chain reaches `base`.
    Expected<std::optional<Rational>> rescale_by_link_month(const Convention& c, const Instrument& ins,
                                                            const BaseId& base, Trace* trace) const;

    IndexRegistry indices_;
    FixingStore fixings_;
    ConventionRegistry conventions_;
    InstrumentRegistry instruments_;
    CalendarSet calendars_;
    PublicationSet publications_;
    std::optional<Projection> projection_;
    std::vector<Month> projection_history_;
};

// Convention fields read by each computation, in trace order.
std::vector<std::string> fields_used_by_reference_index(const Convention& c);
std::vector<std::string> fields_used_by_index_ratio(const Convention& c);
std::vector<std::string> fields_used_by_redemption_ratio(const Convention& c);

// Rescale a base reference index published in `rebasing.from_base` into
// `rebasing.to_base`: value * new_value / old_value, unrounded key, then the
// rounding chain (used to check published Basisindex values per base).
Expected<Decimal> rescale_base_reference(const Decimal& value, const Rebasing& rebasing, const RoundingChain& chain);

}  // namespace iice
