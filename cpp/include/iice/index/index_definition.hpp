#pragma once

#include <map>
#include <optional>
#include <string>
#include <vector>

#include "iice/core/dates.hpp"
#include "iice/core/decimal.hpp"
#include "iice/core/units.hpp"

namespace iice {

struct IndexBase {
    BaseId id;
    std::optional<Month> valid_from_ref_month;
    std::string series_key;
};

// A published change of base: the two series overlap at link_month.
struct Rebasing {
    BaseId from_base;
    BaseId to_base;
    Month link_month;
    Decimal old_value;
    Decimal new_value;
    SourceKey source;
};

struct IndexDefinition {
    IndexId id;
    std::string name;
    std::string publisher;
    int published_decimals = 0;
    BaseId current_base;
    std::vector<IndexBase> bases;
    std::vector<Rebasing> rebasings;

    [[nodiscard]] bool has_base(const BaseId& b) const {
        if (b == current_base) return true;
        for (const auto& x : bases) {
            if (x.id == b) return true;
        }
        return false;
    }

    [[nodiscard]] const Rebasing* find_rebasing(const BaseId& from, const BaseId& to) const {
        for (const auto& r : rebasings) {
            if (r.from_base == from && r.to_base == to) return &r;
        }
        return nullptr;
    }
};

class IndexRegistry {
public:
    void add(IndexDefinition def) { items_[def.id.str()] = std::move(def); }
    [[nodiscard]] const IndexDefinition* find(const IndexId& id) const {
        const auto it = items_.find(id.str());
        return it == items_.end() ? nullptr : &it->second;
    }
    [[nodiscard]] const std::map<std::string, IndexDefinition>& all() const noexcept { return items_; }

private:
    std::map<std::string, IndexDefinition> items_;
};

}  // namespace iice
