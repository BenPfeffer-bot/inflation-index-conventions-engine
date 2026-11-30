#pragma once

#include <compare>
#include <cstdint>
#include <string>
#include <string_view>

#include "iice/core/expected.hpp"

namespace iice {

class Rational;

// Exact fixed-point decimal: value = mantissa * 10^-scale (ADR-0002).
// Built from strings, never from binary floating point. The scale is the
// number of digits after the decimal point and is preserved on formatting,
// so a published "128.89" round-trips to "128.89" and "1.00000" stays "1.00000".
class Decimal {
public:
    static constexpr int kMaxScale = 18;

    constexpr Decimal() = default;

    // Fails with InvalidArgument if scale is outside [0, kMaxScale].
    static Expected<Decimal> make(std::int64_t mantissa, int scale);

    // Accepts an optional sign, digits, and an optional '.' followed by digits
    // ("128.89", "-0.5", "100"). No exponent, no thousands separator, no spaces.
    static Expected<Decimal> parse(std::string_view text);

    [[nodiscard]] std::int64_t mantissa() const noexcept { return mantissa_; }
    [[nodiscard]] int scale() const noexcept { return scale_; }

    [[nodiscard]] std::string to_string() const;
    [[nodiscard]] Expected<Rational> to_rational() const;

    // Structural equality: same mantissa and same scale ("1.0" != "1.00").
    friend bool operator==(const Decimal&, const Decimal&) = default;

    // Numeric comparison, independent of scale.
    [[nodiscard]] Expected<int> compare(const Decimal& other) const;

private:
    constexpr Decimal(std::int64_t m, std::int8_t s) : mantissa_(m), scale_(s) {}

    std::int64_t mantissa_ = 0;
    std::int8_t scale_ = 0;
};

// 10^n for 0 <= n <= 18.
Expected<std::int64_t> pow10(int n);

}  // namespace iice
