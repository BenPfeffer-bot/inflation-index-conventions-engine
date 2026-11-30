#include "iice/core/rational.hpp"

#include <limits>
#include <numeric>

#include "iice/core/checked.hpp"

namespace iice {

namespace {

Error overflow(const char* op, const Rational& a, const Rational& b) {
    return Error(ErrorCode::Overflow, std::string("rational overflow in ") + op)
        .with("lhs", a.to_string())
        .with("rhs", b.to_string());
}

// gcd of magnitudes, safe for INT64_MIN as long as the other operand is not 0.
std::int64_t gcd64(std::int64_t a, std::int64_t b) {
    std::uint64_t x = a < 0 ? (~static_cast<std::uint64_t>(a) + 1U) : static_cast<std::uint64_t>(a);
    std::uint64_t y = b < 0 ? (~static_cast<std::uint64_t>(b) + 1U) : static_cast<std::uint64_t>(b);
    while (y != 0) {
        const std::uint64_t t = x % y;
        x = y;
        y = t;
    }
    return static_cast<std::int64_t>(x);  // only called where the result fits
}

}  // namespace

Expected<Rational> Rational::make(std::int64_t num, std::int64_t den) {
    constexpr auto min = std::numeric_limits<std::int64_t>::min();
    if (den == 0) {
        return make_error(Error(ErrorCode::DivisionByZero, "rational with zero denominator")
                              .with("num", std::to_string(num)));
    }
    if (num == 0) return Rational(0, 1);
    if (num == den) return Rational(1, 1);
    if (num == min || den == min) {
        // Reduce first; negating INT64_MIN would overflow.
        const std::int64_t g = gcd64(num, den);
        if (g > 1) return make(num / g, den / g);
        return make_error(Error(ErrorCode::Overflow, "rational component equals INT64_MIN"));
    }
    if (den < 0) {
        num = -num;
        den = -den;
    }
    const std::int64_t g = gcd64(num, den);
    return Rational(num / g, den / g);
}

Expected<Rational> Rational::add(const Rational& o) const {
    // a/b + c/d = (a*(d/g) + c*(b/g)) / (b/g*d), g = gcd(b, d)
    const std::int64_t g = gcd64(den_, o.den_);
    const std::int64_t db = den_ / g;
    const std::int64_t dd = o.den_ / g;
    std::int64_t x = 0, y = 0, n = 0, d = 0;
    if (checked::mul_overflow(num_, dd, &x) || checked::mul_overflow(o.num_, db, &y) ||
        checked::add_overflow(x, y, &n) || checked::mul_overflow(den_, dd, &d)) {
        return make_error(overflow("add", *this, o));
    }
    return make(n, d);
}

Expected<Rational> Rational::sub(const Rational& o) const {
    const std::int64_t g = gcd64(den_, o.den_);
    const std::int64_t db = den_ / g;
    const std::int64_t dd = o.den_ / g;
    std::int64_t x = 0, y = 0, n = 0, d = 0;
    if (checked::mul_overflow(num_, dd, &x) || checked::mul_overflow(o.num_, db, &y) ||
        checked::sub_overflow(x, y, &n) || checked::mul_overflow(den_, dd, &d)) {
        return make_error(overflow("sub", *this, o));
    }
    return make(n, d);
}

Expected<Rational> Rational::mul(const Rational& o) const {
    if (num_ == 0 || o.num_ == 0) return Rational(0, 1);
    // Cross-reduce before multiplying to keep magnitudes small.
    const std::int64_t g1 = gcd64(num_, o.den_);
    const std::int64_t g2 = gcd64(o.num_, den_);
    std::int64_t n = 0, d = 0;
    if (checked::mul_overflow(num_ / g1, o.num_ / g2, &n) ||
        checked::mul_overflow(den_ / g2, o.den_ / g1, &d)) {
        return make_error(overflow("mul", *this, o));
    }
    return make(n, d);
}

Expected<Rational> Rational::div(const Rational& o) const {
    if (o.num_ == 0) {
        return make_error(Error(ErrorCode::DivisionByZero, "rational division by zero")
                              .with("lhs", to_string()));
    }
    if (num_ == 0) return Rational(0, 1);
    const std::int64_t g1 = gcd64(num_, o.num_);
    const std::int64_t g2 = gcd64(den_, o.den_);
    std::int64_t n = 0, d = 0;
    if (checked::mul_overflow(num_ / g1, o.den_ / g2, &n) ||
        checked::mul_overflow(den_ / g2, o.num_ / g1, &d)) {
        return make_error(overflow("div", *this, o));
    }
    return make(n, d);
}

Expected<int> Rational::compare(const Rational& o) const {
    IICE_TRY(const Rational diff, sub(o));
    return diff.sign();
}

std::string Rational::to_string() const {
    if (den_ == 1) return std::to_string(num_);
    return std::to_string(num_) + "/" + std::to_string(den_);
}

}  // namespace iice
