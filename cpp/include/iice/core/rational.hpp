#pragma once

#include <cstdint>
#include <string>

#include "iice/core/expected.hpp"

namespace iice {

// Exact rational num/den with checked int64 arithmetic. Always normalized:
// den > 0 and gcd(|num|, den) == 1. Overflow is reported as an Overflow error,
// never wrapped (ADR-0002).
class Rational {
public:
    constexpr Rational() = default;

    static Expected<Rational> make(std::int64_t num, std::int64_t den);
    static Rational from_int(std::int64_t v) noexcept { return Rational(v, 1); }

    [[nodiscard]] std::int64_t num() const noexcept { return num_; }
    [[nodiscard]] std::int64_t den() const noexcept { return den_; }

    [[nodiscard]] Expected<Rational> add(const Rational& o) const;
    [[nodiscard]] Expected<Rational> sub(const Rational& o) const;
    [[nodiscard]] Expected<Rational> mul(const Rational& o) const;
    [[nodiscard]] Expected<Rational> div(const Rational& o) const;

    // -1, 0 or 1; may fail with Overflow.
    [[nodiscard]] Expected<int> compare(const Rational& o) const;

    [[nodiscard]] bool is_zero() const noexcept { return num_ == 0; }
    [[nodiscard]] int sign() const noexcept { return (num_ > 0) - (num_ < 0); }

    // "num/den" (or "num" when den == 1).
    [[nodiscard]] std::string to_string() const;

    friend bool operator==(const Rational&, const Rational&) = default;

private:
    constexpr Rational(std::int64_t n, std::int64_t d) : num_(n), den_(d) {}

    std::int64_t num_ = 0;
    std::int64_t den_ = 1;
};

}  // namespace iice
