#pragma once

#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace iice {

// One step of a computation trace (SPEC §7). `kind` is one of: convention,
// unverified, fixing, weight, interpolate, round, base_index, rebase, ratio,
// floor. `fields` is an ordered list of key/value strings, so the JSON
// serialization is stable byte for byte.
struct TraceStep {
    std::string kind;
    std::vector<std::pair<std::string, std::string>> fields;

    [[nodiscard]] std::string get(std::string_view key) const;
};

class Trace {
public:
    Trace() = default;
    explicit Trace(std::string header) : header_(std::move(header)) {}

    void add(std::string kind, std::vector<std::pair<std::string, std::string>> fields) {
        steps_.push_back(TraceStep{std::move(kind), std::move(fields)});
    }
    void append(const Trace& other) {
        steps_.insert(steps_.end(), other.steps_.begin(), other.steps_.end());
    }

    [[nodiscard]] const std::string& header() const noexcept { return header_; }
    void set_header(std::string h) { header_ = std::move(h); }
    [[nodiscard]] const std::vector<TraceStep>& steps() const noexcept { return steps_; }

    // Human-readable rendering.
    [[nodiscard]] std::string explain() const;
    // Stable JSON: {"header": "...", "steps": [{"kind": "...", "fields": {...}}, ...]}.
    [[nodiscard]] std::string to_json() const;

private:
    std::string header_;
    std::vector<TraceStep> steps_;
};

}  // namespace iice
