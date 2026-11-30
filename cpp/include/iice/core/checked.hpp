#pragma once

// Checked int64 arithmetic. GCC and Clang use the overflow builtins; other
// compilers (MSVC has no __int128) use the portable versions below, which are
// also exercised directly by the unit tests.

#include <cstdint>
#include <limits>

namespace iice::checked {

namespace portable {

inline bool add_overflow(std::int64_t a, std::int64_t b, std::int64_t* r) noexcept {
    constexpr auto max = std::numeric_limits<std::int64_t>::max();
    constexpr auto min = std::numeric_limits<std::int64_t>::min();
    if ((b > 0 && a > max - b) || (b < 0 && a < min - b)) return true;
    *r = a + b;
    return false;
}

inline bool sub_overflow(std::int64_t a, std::int64_t b, std::int64_t* r) noexcept {
    constexpr auto max = std::numeric_limits<std::int64_t>::max();
    constexpr auto min = std::numeric_limits<std::int64_t>::min();
    if ((b < 0 && a > max + b) || (b > 0 && a < min + b)) return true;
    *r = a - b;
    return false;
}

inline bool mul_overflow(std::int64_t a, std::int64_t b, std::int64_t* r) noexcept {
    constexpr auto max = std::numeric_limits<std::int64_t>::max();
    constexpr auto min = std::numeric_limits<std::int64_t>::min();
    if (a == 0 || b == 0) {
        *r = 0;
        return false;
    }
    if (a > 0) {
        if (b > 0) {
            if (a > max / b) return true;
        } else {
            if (b < min / a) return true;
        }
    } else {
        if (b > 0) {
            if (a < min / b) return true;
        } else {
            if (a < max / b) return true;
        }
    }
    *r = a * b;
    return false;
}

}  // namespace portable

inline bool add_overflow(std::int64_t a, std::int64_t b, std::int64_t* r) noexcept {
#if defined(__GNUC__) || defined(__clang__)
    return __builtin_add_overflow(a, b, r);
#else
    return portable::add_overflow(a, b, r);
#endif
}

inline bool sub_overflow(std::int64_t a, std::int64_t b, std::int64_t* r) noexcept {
#if defined(__GNUC__) || defined(__clang__)
    return __builtin_sub_overflow(a, b, r);
#else
    return portable::sub_overflow(a, b, r);
#endif
}

inline bool mul_overflow(std::int64_t a, std::int64_t b, std::int64_t* r) noexcept {
#if defined(__GNUC__) || defined(__clang__)
    return __builtin_mul_overflow(a, b, r);
#else
    return portable::mul_overflow(a, b, r);
#endif
}

}  // namespace iice::checked
