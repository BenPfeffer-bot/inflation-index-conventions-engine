#pragma once

#include <cassert>
#include <optional>
#include <type_traits>
#include <utility>
#include <variant>

#include "iice/core/error.hpp"

namespace iice {

// Minimal stand-in for C++23 std::expected (ADR-0003).
template <class E>
class Unexpected {
public:
    explicit Unexpected(E e) : error_(std::move(e)) {}
    E& error() & { return error_; }
    const E& error() const& { return error_; }
    E&& error() && { return std::move(error_); }

private:
    E error_;
};

template <class E>
Unexpected(E) -> Unexpected<E>;

inline Unexpected<Error> make_error(Error e) { return Unexpected<Error>(std::move(e)); }

template <class T, class E = Error>
class [[nodiscard]] Expected {
public:
    using value_type = T;
    using error_type = E;

    Expected(const T& v) : storage_(std::in_place_index<0>, v) {}  // NOLINT(google-explicit-constructor)
    Expected(T&& v) : storage_(std::in_place_index<0>, std::move(v)) {}  // NOLINT(google-explicit-constructor)
    Expected(Unexpected<E> u) : storage_(std::in_place_index<1>, std::move(u).error()) {}  // NOLINT
    Expected(E e) : storage_(std::in_place_index<1>, std::move(e)) {}  // NOLINT

    [[nodiscard]] bool has_value() const noexcept { return storage_.index() == 0; }
    explicit operator bool() const noexcept { return has_value(); }

    T& value() & { assert(has_value()); return std::get<0>(storage_); }
    const T& value() const& { assert(has_value()); return std::get<0>(storage_); }
    T&& value() && { assert(has_value()); return std::get<0>(std::move(storage_)); }

    T& operator*() & { return value(); }
    const T& operator*() const& { return value(); }
    T&& operator*() && { return std::move(*this).value(); }
    T* operator->() { return &value(); }
    const T* operator->() const { return &value(); }

    E& error() & { assert(!has_value()); return std::get<1>(storage_); }
    const E& error() const& { assert(!has_value()); return std::get<1>(storage_); }
    E&& error() && { assert(!has_value()); return std::get<1>(std::move(storage_)); }

private:
    std::variant<T, E> storage_;
};

// Expected<void>: success or an error.
template <class E>
class [[nodiscard]] Expected<void, E> {
public:
    Expected() = default;
    Expected(Unexpected<E> u) : error_(std::move(u).error()), ok_(false) {}  // NOLINT
    Expected(E e) : error_(std::move(e)), ok_(false) {}  // NOLINT

    [[nodiscard]] bool has_value() const noexcept { return ok_; }
    explicit operator bool() const noexcept { return ok_; }
    const E& error() const& { assert(!ok_); return *error_; }
    E&& error() && { assert(!ok_); return std::move(*error_); }

private:
    std::optional<E> error_;
    bool ok_ = true;
};

}  // namespace iice

// IICE_TRY(var, expr): evaluate an Expected expression, return its error from
// the enclosing function on failure, otherwise bind the value to `var`.
#define IICE_CONCAT_INNER(a, b) a##b
#define IICE_CONCAT(a, b) IICE_CONCAT_INNER(a, b)
#define IICE_TRY_IMPL(tmp, var, expr)                         \
    auto tmp = (expr);                                        \
    if (!tmp.has_value()) return ::iice::make_error(std::move(tmp).error()); \
    var = std::move(tmp).value()
#define IICE_TRY(var, expr) IICE_TRY_IMPL(IICE_CONCAT(iice_try_, __LINE__), var, expr)

// IICE_TRY_VOID(expr): same for Expected<void>.
#define IICE_TRY_VOID_IMPL(tmp, expr)                          \
    auto tmp = (expr);                                         \
    if (!tmp.has_value()) return ::iice::make_error(std::move(tmp).error())
#define IICE_TRY_VOID(expr) IICE_TRY_VOID_IMPL(IICE_CONCAT(iice_try_, __LINE__), expr)
