#pragma once

#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace iice {

// Typed error codes. Each maps one-to-one onto a Python exception class and,
// later, onto a C error code (ADR-0003).
enum class ErrorCode {
    MissingFixing,
    FixingNotYetPublished,
    UnverifiedConvention,
    RebasingRuleMissing,
    CalendarCoverageError,
    UnknownInstrument,
    UnknownIndex,
    UnknownConvention,
    UnknownCalendar,
    Overflow,
    DivisionByZero,
    DataFormat,
    InvalidArgument,
    IoError,
};

std::string_view to_string(ErrorCode code) noexcept;

// An error value: a code, a human-readable message and a structured payload
// (ordered key/value pairs such as {"index", "HICPXT_EA"}, {"month", "2026-01"}).
struct Error {
    ErrorCode code;
    std::string message;
    std::vector<std::pair<std::string, std::string>> payload;

    Error(ErrorCode c, std::string msg, std::vector<std::pair<std::string, std::string>> p = {})
        : code(c), message(std::move(msg)), payload(std::move(p)) {}

    // Value of a payload key, or an empty string when absent.
    [[nodiscard]] std::string get(std::string_view key) const;

    Error& with(std::string key, std::string value) {
        payload.emplace_back(std::move(key), std::move(value));
        return *this;
    }

    // "MissingFixing: <message> (index=HICPXT_EA, month=2026-01)"
    [[nodiscard]] std::string what() const;
};

}  // namespace iice
