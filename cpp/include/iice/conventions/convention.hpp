#pragma once

#include <map>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "iice/core/dates.hpp"
#include "iice/core/rounding.hpp"
#include "iice/core/units.hpp"
#include "iice/fixings/fixing_store.hpp"

namespace iice {

// Provenance of one convention field (SPEC §2.4, ADR-0005).
// `extract` (verbatim quote from the source) and `note` are documentation only;
// they are copied into the trace.
struct FieldMeta {
    SourceKey source;
    std::string status;  // "VERIFIED" or "UNVERIFIED"
    std::string extract;
    std::string note;
    [[nodiscard]] bool verified() const noexcept { return status == "VERIFIED"; }
};

template <class T>
struct Field {
    T value{};
    FieldMeta meta;
    std::string repr;  // value as written in the data, for the trace
};

enum class Interpolation { DailyLinear, FlatMonthly };
enum class RatioInputs { RoundedRef, RawRef };
enum class DeflationFloor { None, PrincipalAtMaturity };
enum class CouponFloor { None, CouponFloor };

// One change of base for the instruments of a convention: from `effective_from`
// on, fixings are read in `to_base` and the base reference index published for
// `to_base` is used.
struct BaseSwitch {
    BaseId from_base;
    BaseId to_base;
    Date effective_from;
    std::optional<SourceKey> source;  // when the switch has its own source; else the rule's
};

// rebasing_rule.value:
//   "published_base_index"  use the base reference index the issuer published
//                           for the base in effect (switches give the dates)
//   "rescale_by_link_month" as published_base_index; when the instrument has no
//                           published base reference in the base in effect, it is
//                           computed from a published one x new_value / old_value along
//                           the index rebasings, exact (ADR-0015)
//   "none"                  no rebasing expected; a single base is used
struct RebasingRule {
    std::string method;
    std::vector<BaseSwitch> switches;
};

struct Convention {
    ConventionId id;
    std::string kind;  // bond

    Field<IndexId> index;
    Field<int> lag_months;
    Field<Interpolation> interpolation;
    Field<int> anchor_day;
    Field<std::string> interpolation_daycount;
    Field<RoundingChain> ref_index_rounding;
    Field<RoundingChain> index_ratio_rounding;
    Field<RatioInputs> ratio_inputs;
    Field<DeflationFloor> deflation_floor;
    Field<FixingPolicy> fixing_policy;
    Field<RebasingRule> rebasing_rule;
    Field<std::string> missing_fixing;
    std::optional<Field<std::vector<std::string>>> accepts_substitutes;
    std::optional<Field<CouponFloor>> coupon_floor;

    // Every field as read, including ones the engine does not interpret.
    std::map<std::string, FieldMeta> field_meta;
    std::map<std::string, std::string> field_repr;

    // Base in effect for a date: the to_base of the latest switch with
    // effective_from <= date, else the from_base of the first switch; nullopt
    // when the rule has no switches.
    [[nodiscard]] std::optional<BaseId> base_for(const Date& d) const;
};

std::string_view to_string(Interpolation v) noexcept;
std::string_view to_string(RatioInputs v) noexcept;
std::string_view to_string(DeflationFloor v) noexcept;
std::string_view to_string(CouponFloor v) noexcept;

class ConventionRegistry {
public:
    void add(Convention c) { items_[c.id.str()] = std::move(c); }
    [[nodiscard]] const Convention* find(const ConventionId& id) const {
        const auto it = items_.find(id.str());
        return it == items_.end() ? nullptr : &it->second;
    }
    [[nodiscard]] const std::map<std::string, Convention>& all() const noexcept { return items_; }

private:
    std::map<std::string, Convention> items_;
};

}  // namespace iice
