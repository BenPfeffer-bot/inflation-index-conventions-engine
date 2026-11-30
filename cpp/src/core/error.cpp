#include "iice/core/error.hpp"

namespace iice {

std::string_view to_string(ErrorCode code) noexcept {
    switch (code) {
        case ErrorCode::MissingFixing: return "MissingFixing";
        case ErrorCode::FixingNotYetPublished: return "FixingNotYetPublished";
        case ErrorCode::UnverifiedConvention: return "UnverifiedConvention";
        case ErrorCode::RebasingRuleMissing: return "RebasingRuleMissing";
        case ErrorCode::CalendarCoverageError: return "CalendarCoverageError";
        case ErrorCode::UnknownInstrument: return "UnknownInstrument";
        case ErrorCode::UnknownIndex: return "UnknownIndex";
        case ErrorCode::UnknownConvention: return "UnknownConvention";
        case ErrorCode::UnknownCalendar: return "UnknownCalendar";
        case ErrorCode::Overflow: return "Overflow";
        case ErrorCode::DivisionByZero: return "DivisionByZero";
        case ErrorCode::DataFormat: return "DataFormat";
        case ErrorCode::InvalidArgument: return "InvalidArgument";
        case ErrorCode::IoError: return "IoError";
    }
    return "Unknown";
}

std::string Error::get(std::string_view key) const {
    for (const auto& [k, v] : payload) {
        if (k == key) return v;
    }
    return {};
}

std::string Error::what() const {
    std::string out(to_string(code));
    out += ": ";
    out += message;
    if (!payload.empty()) {
        out += " (";
        bool first = true;
        for (const auto& [k, v] : payload) {
            if (!first) out += ", ";
            first = false;
            out += k;
            out += '=';
            out += v;
        }
        out += ')';
    }
    return out;
}

}  // namespace iice
