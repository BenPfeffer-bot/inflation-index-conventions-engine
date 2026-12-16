#include "iice/trace/trace.hpp"

#include <cstdio>

namespace iice {

std::string TraceStep::get(std::string_view key) const {
    for (const auto& [k, v] : fields) {
        if (k == key) return v;
    }
    return {};
}

namespace {

std::string json_escape(std::string_view s) {
    std::string out;
    out.reserve(s.size() + 2);
    out += '"';
    for (const char c : s) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (static_cast<unsigned char>(c) < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof buf, "\\u%04x", static_cast<unsigned>(static_cast<unsigned char>(c)));
                    out += buf;
                } else {
                    out += c;
                }
        }
    }
    out += '"';
    return out;
}

std::string bracket(const TraceStep& s, std::string_view key) {
    const std::string v = s.get(key);
    return v.empty() ? std::string() : "   [" + v + "]";
}

std::string render(const TraceStep& s) {
    const auto g = [&](std::string_view k) { return s.get(k); };
    if (s.kind == "convention") {
        return "convention  " + g("field") + " = " + g("value") + "   [" + g("source") + ", " + g("status") + "]";
    }
    if (s.kind == "unverified") {
        return "unverified  computed with allow_unverified: " + g("fields");
    }
    if (s.kind == "fixing") {
        const std::string level = "fixing      " + g("index") + " " + g("ref_month") + " (" + g("base") + ") = " + g("value");
        if (g("vintage") == "projected") {
            return level + "  (projected, no published fixing in the data directory)" + bracket(s, "source");
        }
        std::string pub = g("published_on");
        if (pub.empty()) pub = "unknown";
        return level + "  (" + g("vintage") + " rev " + g("revision") + ", " + g("publisher") + ", published " + pub + ")" +
               bracket(s, "source");
    }
    if (s.kind == "weight") {
        return "weight      " + g("weight") + "  (" + g("numerator") + " days from " + g("from") + " to " + g("date") +
               " / " + g("denominator") + " days from " + g("from") + " to " + g("to") + ")";
    }
    if (s.kind == "interpolate") {
        return "raw         " + g("formula") + " = " + g("result");
    }
    if (s.kind == "round") {
        return "round       " + g("quantity") + "  " + g("input") + "  " + g("rule") + " -> " + g("result");
    }
    if (s.kind == "base_index") {
        return "base index  " + g("instrument") + " (" + g("base") + ") = " + g("value") + bracket(s, "source");
    }
    if (s.kind == "rebase") {
        return "rebase      " + g("from_base") + " -> " + g("to_base") + "  rule " + g("rule") + ", effective " +
               g("effective_from") + bracket(s, "source");
    }
    if (s.kind == "base") {
        return "base        " + g("base") + "  (" + g("reason") + ")";
    }
    if (s.kind == "ratio") {
        return "ratio       " + g("numerator") + " / " + g("denominator") + " = " + g("result");
    }
    if (s.kind == "floor") {
        return "floor       " + g("rule") + "  " + g("before") + " -> " + g("after");
    }
    std::string out = s.kind;
    for (const auto& [k, v] : s.fields) out += "  " + k + "=" + v;
    return out;
}

}  // namespace

std::string Trace::explain() const {
    std::string out = header_;
    for (const auto& s : steps_) {
        if (!out.empty()) out += '\n';
        out += "  ";
        out += render(s);
    }
    return out;
}

std::string Trace::to_json() const {
    std::string out = "{\"header\": " + json_escape(header_) + ", \"steps\": [";
    for (std::size_t i = 0; i < steps_.size(); ++i) {
        if (i) out += ", ";
        out += "{\"kind\": " + json_escape(steps_[i].kind) + ", \"fields\": {";
        const auto& f = steps_[i].fields;
        for (std::size_t j = 0; j < f.size(); ++j) {
            if (j) out += ", ";
            out += json_escape(f[j].first) + ": " + json_escape(f[j].second);
        }
        out += "}}";
    }
    out += "]}";
    return out;
}

}  // namespace iice
