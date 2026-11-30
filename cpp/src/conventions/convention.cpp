#include "iice/conventions/convention.hpp"

namespace iice {

std::string_view to_string(Interpolation v) noexcept {
    return v == Interpolation::DailyLinear ? "daily_linear" : "flat_monthly";
}

std::string_view to_string(RatioInputs v) noexcept {
    return v == RatioInputs::RoundedRef ? "rounded_ref" : "raw_ref";
}

std::string_view to_string(DeflationFloor v) noexcept {
    return v == DeflationFloor::None ? "none" : "principal_at_maturity";
}

std::string_view to_string(CouponFloor v) noexcept {
    return v == CouponFloor::None ? "none" : "coupon_floor";
}

std::optional<BaseId> Convention::base_for(const Date& d) const {
    const auto& sw = rebasing_rule.value.switches;
    if (sw.empty()) return std::nullopt;
    const BaseSwitch* active = nullptr;
    for (const auto& s : sw) {
        if (s.effective_from <= d && (!active || active->effective_from < s.effective_from)) active = &s;
    }
    if (active) return active->to_base;
    const BaseSwitch* first = &sw.front();
    for (const auto& s : sw) {
        if (s.effective_from < first->effective_from) first = &s;
    }
    return first->from_base;
}

}  // namespace iice
