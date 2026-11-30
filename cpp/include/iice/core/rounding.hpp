#pragma once

#include <span>
#include <string>
#include <string_view>
#include <vector>

#include "iice/core/decimal.hpp"
#include "iice/core/rational.hpp"

namespace iice {

class Trace;

// Rounding modes. Names are explicit; the data never says "nearest" (SPEC §5.3).
//   HalfUp    nearest, ties away from zero (the DMO's definition of "nearest" for positive values)
//   HalfEven  nearest, ties to the even neighbour
//   Truncate  toward zero
//   Up        toward +infinity (ceiling)
//   Down      toward -infinity (floor)
enum class RoundingMode { HalfUp, HalfEven, Truncate, Up, Down };

std::string_view to_string(RoundingMode mode) noexcept;
Expected<RoundingMode> parse_rounding_mode(std::string_view text);

struct RoundingRule {
    int decimals = 0;
    RoundingMode mode = RoundingMode::HalfUp;

    friend bool operator==(const RoundingRule&, const RoundingRule&) = default;
};

using RoundingChain = std::vector<RoundingRule>;

// "T6" / "R5" style label: "6 dp Truncate".
std::string to_string(const RoundingRule& rule);
std::string to_string(const RoundingChain& chain);

// Round an exact rational to `rule.decimals` digits. The result has exactly
// that scale. This is the only place where precision is lost.
Expected<Decimal> round(const Rational& value, const RoundingRule& rule);

// Apply a rounding chain step by step (SPEC §5.3). Each step appends a `round`
// entry to `trace` when it is non-null. An empty chain requires the value to be
// exactly representable as a decimal with at most 18 digits after the point.
Expected<Decimal> apply(const Rational& value, std::span<const RoundingRule> chain,
                        std::string_view quantity, Trace* trace);

// Exact conversion; DataFormat error if the value has no finite decimal
// expansion within kMaxScale digits.
Expected<Decimal> to_decimal_exact(const Rational& value);

}  // namespace iice
