#pragma once

#include <compare>
#include <functional>
#include <string>
#include <string_view>
#include <utility>

#include "iice/core/decimal.hpp"

namespace iice {

// Strong string identifier: no implicit conversion between id kinds.
template <class Tag>
class StrongId {
public:
    StrongId() = default;
    explicit StrongId(std::string v) : value_(std::move(v)) {}
    explicit StrongId(std::string_view v) : value_(v) {}
    explicit StrongId(const char* v) : value_(v) {}

    [[nodiscard]] const std::string& str() const noexcept { return value_; }
    [[nodiscard]] bool empty() const noexcept { return value_.empty(); }

    friend bool operator==(const StrongId&, const StrongId&) = default;
    friend auto operator<=>(const StrongId&, const StrongId&) = default;

private:
    std::string value_;
};

struct IndexIdTag {};
struct BaseIdTag {};
struct ConventionIdTag {};
struct InstrumentIdTag {};
struct CalendarIdTag {};
struct SourceKeyTag {};

using IndexId = StrongId<IndexIdTag>;
using BaseId = StrongId<BaseIdTag>;            // e.g. "2015=100"
using ConventionId = StrongId<ConventionIdTag>;
using InstrumentId = StrongId<InstrumentIdTag>;
using CalendarId = StrongId<CalendarIdTag>;
using SourceKey = StrongId<SourceKeyTag>;

// An index level in a given base, at its published or rounded precision.
struct IndexValue {
    Decimal value;
    IndexId index;
    BaseId base;
};

// Dimensionless index ratio; its rounding provenance is in the trace.
struct IndexRatio {
    Decimal value;
};

}  // namespace iice

template <class Tag>
struct std::hash<iice::StrongId<Tag>> {
    std::size_t operator()(const iice::StrongId<Tag>& id) const noexcept {
        return std::hash<std::string>{}(id.str());
    }
};
