#include "iice/core/decimal.hpp"

#include <cstdlib>

#include "iice/core/checked.hpp"
#include "iice/core/rational.hpp"

namespace iice {

Expected<std::int64_t> pow10(int n) {
    if (n < 0 || n > 18) {
        return make_error(Error(ErrorCode::Overflow, "power of ten out of int64 range")
                              .with("exponent", std::to_string(n)));
    }
    std::int64_t r = 1;
    for (int i = 0; i < n; ++i) r *= 10;
    return r;
}

Expected<Decimal> Decimal::make(std::int64_t mantissa, int scale) {
    if (scale < 0 || scale > kMaxScale) {
        return make_error(Error(ErrorCode::InvalidArgument, "decimal scale out of range")
                              .with("scale", std::to_string(scale)));
    }
    return Decimal(mantissa, static_cast<std::int8_t>(scale));
}

Expected<Decimal> Decimal::parse(std::string_view text) {
    auto bad = [&](const char* why) {
        return make_error(Error(ErrorCode::DataFormat, std::string("invalid decimal: ") + why)
                              .with("text", std::string(text)));
    };
    if (text.empty()) return bad("empty");
    std::size_t i = 0;
    bool negative = false;
    if (text[0] == '+' || text[0] == '-') {
        negative = text[0] == '-';
        i = 1;
    }
    std::int64_t mantissa = 0;
    int scale = 0;
    bool seen_point = false;
    bool seen_digit_before = false;
    bool seen_digit_after = false;
    for (; i < text.size(); ++i) {
        const char c = text[i];
        if (c == '.') {
            if (seen_point) return bad("two decimal points");
            seen_point = true;
            continue;
        }
        if (c < '0' || c > '9') return bad("unexpected character");
        if (seen_point) {
            seen_digit_after = true;
            if (++scale > kMaxScale) return bad("more than 18 digits after the point");
        } else {
            seen_digit_before = true;
        }
        std::int64_t next = 0;
        if (checked::mul_overflow(mantissa, 10, &next) ||
            checked::add_overflow(next, c - '0', &next)) {
            return make_error(Error(ErrorCode::Overflow, "decimal does not fit in int64")
                                  .with("text", std::string(text)));
        }
        mantissa = next;
    }
    if (!seen_digit_before) return bad("no digit before the point");
    if (seen_point && !seen_digit_after) return bad("no digit after the point");
    return Decimal(negative ? -mantissa : mantissa, static_cast<std::int8_t>(scale));
}

std::string Decimal::to_string() const {
    // |mantissa| as unsigned to handle INT64_MIN.
    const bool negative = mantissa_ < 0;
    std::uint64_t mag = negative ? (~static_cast<std::uint64_t>(mantissa_) + 1U)
                                 : static_cast<std::uint64_t>(mantissa_);
    std::string digits = std::to_string(mag);
    if (scale_ > 0) {
        const auto s = static_cast<std::size_t>(scale_);
        if (digits.size() <= s) digits.insert(0, s + 1 - digits.size(), '0');
        digits.insert(digits.size() - s, 1, '.');
    }
    if (negative) digits.insert(0, 1, '-');
    return digits;
}

Expected<Rational> Decimal::to_rational() const {
    IICE_TRY(const std::int64_t den, pow10(scale_));
    return Rational::make(mantissa_, den);
}

Expected<int> Decimal::compare(const Decimal& other) const {
    IICE_TRY(const Rational a, to_rational());
    IICE_TRY(const Rational b, other.to_rational());
    return a.compare(b);
}

}  // namespace iice
