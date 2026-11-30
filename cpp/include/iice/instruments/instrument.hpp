#pragma once

#include <map>
#include <optional>
#include <string>
#include <vector>

#include "iice/core/dates.hpp"
#include "iice/core/decimal.hpp"
#include "iice/core/units.hpp"

namespace iice {

// The base reference index ("Basisindex") as published by the issuer for one
// index base (SPEC §4.5). After a rebasing the issuer publishes a value per base.
struct BaseReferenceIndex {
    BaseId base;
    Decimal value;
    SourceKey source;
};

// SPEC §4.5 as revised in the shared contract: `dated_date` is the start of
// interest accrual ("Zinsen ab"); `issue_date` is optional because the
// archives do not give it.
struct Instrument {
    InstrumentId id;  // ISIN
    ConventionId family;
    Date dated_date;
    Date maturity_date;
    std::vector<BaseReferenceIndex> base_reference_index;
    std::string name;
    std::optional<Decimal> coupon_percent;
    std::optional<Date> first_coupon_date;
    std::optional<Date> issue_date;
    SourceKey source;

    [[nodiscard]] const BaseReferenceIndex* base_reference(const BaseId& base) const {
        for (const auto& b : base_reference_index) {
            if (b.base == base) return &b;
        }
        return nullptr;
    }
};

class InstrumentRegistry {
public:
    void add(Instrument i) { items_[i.id.str()] = std::move(i); }
    [[nodiscard]] const Instrument* find(const InstrumentId& id) const {
        const auto it = items_.find(id.str());
        return it == items_.end() ? nullptr : &it->second;
    }
    [[nodiscard]] const std::map<std::string, Instrument>& all() const noexcept { return items_; }

private:
    std::map<std::string, Instrument> items_;
};

}  // namespace iice
