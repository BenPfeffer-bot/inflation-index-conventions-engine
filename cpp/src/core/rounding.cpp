#include "iice/core/rounding.hpp"

#include "iice/core/checked.hpp"
#include "iice/trace/trace.hpp"

namespace iice {

std::string_view to_string(RoundingMode mode) noexcept {
    switch (mode) {
        case RoundingMode::HalfUp: return "HalfUp";
        case RoundingMode::HalfEven: return "HalfEven";
        case RoundingMode::Truncate: return "Truncate";
        case RoundingMode::Up: return "Up";
        case RoundingMode::Down: return "Down";
    }
    return "?";
}

Expected<RoundingMode> parse_rounding_mode(std::string_view text) {
    if (text == "HalfUp") return RoundingMode::HalfUp;
    if (text == "HalfEven") return RoundingMode::HalfEven;
    if (text == "Truncate") return RoundingMode::Truncate;
    if (text == "Up") return RoundingMode::Up;
    if (text == "Down") return RoundingMode::Down;
    return make_error(Error(ErrorCode::DataFormat, "unknown rounding mode (expected HalfUp|HalfEven|Truncate|Up|Down)")
                          .with("mode", std::string(text)));
}

std::string to_string(const RoundingRule& rule) {
    return std::to_string(rule.decimals) + " dp " + std::string(to_string(rule.mode));
}

std::string to_string(const RoundingChain& chain) {
    std::string out;
    for (std::size_t i = 0; i < chain.size(); ++i) {
        if (i) out += " -> ";
        out += to_string(chain[i]);
    }
    return out.empty() ? "none" : out;
}

Expected<Decimal> round(const Rational& value, const RoundingRule& rule) {
    if (rule.decimals < 0 || rule.decimals > Decimal::kMaxScale) {
        return make_error(Error(ErrorCode::InvalidArgument, "rounding decimals out of range")
                              .with("decimals", std::to_string(rule.decimals)));
    }
    auto overflow = [&] {
        return make_error(Error(ErrorCode::Overflow, "rounding result does not fit in int64")
                              .with("value", value.to_string())
                              .with("rule", to_string(rule)));
    };
    const std::int64_t den = value.den();  // > 0
    const std::int64_t num = value.num();
    const int sign = value.sign();
    // Work on the magnitude; the integer part and the remainder never exceed |num|.
    const std::uint64_t mag = num < 0 ? (~static_cast<std::uint64_t>(num) + 1U) : static_cast<std::uint64_t>(num);
    const auto uden = static_cast<std::uint64_t>(den);
    std::uint64_t q = mag / uden;
    std::uint64_t r = mag % uden;
    // Long division, one decimal digit at a time: r < den, so r * 10 only
    // overflows if den > 1.8e18, which no normalized index value reaches.
    for (int i = 0; i < rule.decimals; ++i) {
        if (r > (UINT64_MAX / 10U)) return overflow();
        r *= 10U;
        const std::uint64_t digit = r / uden;
        r %= uden;
        if (q > (UINT64_MAX - digit) / 10U) return overflow();
        q = q * 10U + digit;
    }
    // Now |value| * 10^d = q + r/den with 0 <= r < den.
    bool away = false;  // increment the magnitude by one unit
    if (r != 0) {
        const std::uint64_t rest = uden - r;  // compare r/den with 1/2 as r vs den - r
        switch (rule.mode) {
            case RoundingMode::Truncate: away = false; break;
            case RoundingMode::Up: away = sign > 0; break;
            case RoundingMode::Down: away = sign < 0; break;
            case RoundingMode::HalfUp: away = r >= rest; break;
            case RoundingMode::HalfEven: away = r > rest || (r == rest && (q % 2U) == 1U); break;
        }
    }
    if (away) {
        if (q == UINT64_MAX) return overflow();
        ++q;
    }
    if (q > static_cast<std::uint64_t>(INT64_MAX)) return overflow();
    const auto signed_q = static_cast<std::int64_t>(q);
    return Decimal::make(sign < 0 ? -signed_q : signed_q, rule.decimals);
}

Expected<Decimal> to_decimal_exact(const Rational& value) {
    for (int scale = 0; scale <= Decimal::kMaxScale; ++scale) {
        IICE_TRY(const Decimal d, round(value, RoundingRule{scale, RoundingMode::Truncate}));
        IICE_TRY(const Rational back, d.to_rational());
        if (back == value) return d;
    }
    return make_error(Error(ErrorCode::DataFormat, "value has no exact decimal representation; a rounding rule is required")
                          .with("value", value.to_string()));
}

Expected<Decimal> apply(const Rational& value, std::span<const RoundingRule> chain,
                        std::string_view quantity, Trace* trace) {
    if (chain.empty()) return to_decimal_exact(value);
    Rational current = value;
    Decimal result;
    for (const RoundingRule& rule : chain) {
        IICE_TRY(result, round(current, rule));
        if (trace) {
            trace->add("round", {{"quantity", std::string(quantity)},
                                 {"input", current.to_string()},
                                 {"rule", to_string(rule)},
                                 {"result", result.to_string()}});
        }
        IICE_TRY(current, result.to_rational());
    }
    return result;
}

}  // namespace iice
