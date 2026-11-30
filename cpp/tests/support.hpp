#pragma once

// Helpers to build engines from conventions written in code. Index values used
// here are either the worked examples printed in official documents (cited at
// each use) or synthetic numbers for an index named TESTIDX.

#include <gtest/gtest.h>

#include <string>
#include <utility>
#include <vector>

#include "iice/engine.hpp"
#include "iice/io/toml_loaders.hpp"

namespace iice::testing {

inline Date D(const char* s) {
    auto d = Date::parse(s);
    EXPECT_TRUE(d.has_value()) << s;
    return d.has_value() ? *d : Date{};
}

inline Month M(const char* s) {
    auto m = Month::parse(s);
    EXPECT_TRUE(m.has_value()) << s;
    return m.has_value() ? *m : Month{};
}

inline Decimal Dec(const char* s) {
    auto d = Decimal::parse(s);
    EXPECT_TRUE(d.has_value()) << s;
    return d.has_value() ? *d : Decimal{};
}

// A convention described field by field; to_toml() renders the SPEC §4.4 schema.
struct ConvSpec {
    std::string id = "TEST_EI";
    std::string kind = "bond";
    std::string index = "TESTIDX";
    int lag = 3;
    std::string interpolation = "daily_linear";
    int anchor = 1;
    std::string daycount = "actual_days_between_anchors";
    std::string ref_rounding = R"([{ decimals = 6, mode = "Truncate" }, { decimals = 5, mode = "HalfUp" }])";
    std::string ratio_rounding = R"([{ decimals = 6, mode = "Truncate" }, { decimals = 5, mode = "HalfUp" }])";
    std::string ratio_inputs = "rounded_ref";
    std::string floor = "principal_at_maturity";
    std::string policy = "FirstPublication";
    std::string rebasing = "none";
    std::string switches;  // TOML array, e.g. [{ from_base = "a", to_base = "b", effective_from = "2026-03-02" }]
    std::string accepts_substitutes;  // TOML array of strings, empty = absent
    std::string status = "VERIFIED";
    std::vector<std::string> unverified_fields;

    [[nodiscard]] std::string st(const std::string& field) const {
        for (const auto& f : unverified_fields) {
            if (f == field) return "UNVERIFIED";
        }
        return status;
    }

    [[nodiscard]] std::string field(const std::string& name, const std::string& value) const {
        return name + " = { value = " + value + ", source = \"test-src\", status = \"" + st(name) + "\" }\n";
    }

    [[nodiscard]] std::string to_toml() const {
        std::string t = "id = \"" + id + "\"\nkind = \"" + kind + "\"\n";
        t += field("index", "\"" + index + "\"");
        t += field("lag_months", std::to_string(lag));
        t += field("interpolation", "\"" + interpolation + "\"");
        t += field("anchor_day", std::to_string(anchor));
        t += field("interpolation_daycount", "\"" + daycount + "\"");
        t += field("ref_index_rounding", ref_rounding);
        t += field("index_ratio_rounding", ratio_rounding);
        t += field("ratio_inputs", "\"" + ratio_inputs + "\"");
        t += field("deflation_floor", "\"" + floor + "\"");
        t += field("fixing_policy", "\"" + policy + "\"");
        std::string rb = "rebasing_rule = { value = \"" + rebasing + "\", source = \"test-src\", status = \"" +
                         st("rebasing_rule") + "\"";
        if (!switches.empty()) rb += ", switches = " + switches;
        t += rb + " }\n";
        t += "missing_fixing = { value = \"error\", source = \"project-policy\", status = \"VERIFIED\" }\n";
        if (!accepts_substitutes.empty()) t += field("accepts_substitutes", accepts_substitutes);
        return t;
    }

    [[nodiscard]] Convention build() const {
        auto c = io::parse_convention_toml(to_toml(), "inline:" + id);
        EXPECT_TRUE(c.has_value()) << (c.has_value() ? "" : c.error().what()) << "\n" << to_toml();
        return c.has_value() ? *c : Convention{};
    }
};

class EngineBuilder {
public:
    EngineBuilder& index(const std::string& id, const std::string& current_base) {
        IndexDefinition def;
        def.id = IndexId(id);
        def.current_base = BaseId(current_base);
        def.bases.push_back(IndexBase{BaseId(current_base), std::nullopt, ""});
        indices_.add(std::move(def));
        return *this;
    }

    EngineBuilder& fixing(const std::string& index, const char* month, const std::string& base, const char* value,
                          Vintage vintage = Vintage::Final, int revision = 0, const char* published_on = "",
                          const std::string& publisher = "EUROSTAT") {
        Fixing f;
        f.index = IndexId(index);
        f.ref_month = M(month);
        f.base = BaseId(base);
        f.value = Dec(value);
        f.published = value;
        f.vintage = vintage;
        f.revision = revision;
        f.publisher = publisher;
        if (*published_on) f.published_on = D(published_on);
        f.source = SourceKey("test-src");
        auto r = fixings_.add(std::move(f));
        EXPECT_TRUE(r.has_value());
        return *this;
    }

    EngineBuilder& convention(const ConvSpec& spec) {
        conventions_.add(spec.build());
        return *this;
    }

    EngineBuilder& instrument(const std::string& id, const std::string& family,
                              std::vector<std::pair<std::string, std::string>> base_refs,
                              const char* maturity = "") {
        Instrument ins;
        ins.id = InstrumentId(id);
        ins.family = ConventionId(family);
        ins.dated_date = D("2000-01-01");
        ins.maturity_date = *maturity ? D(maturity) : D("2099-12-31");
        for (const auto& [base, value] : base_refs) {
            ins.base_reference_index.push_back(BaseReferenceIndex{BaseId(base), Dec(value.c_str()), SourceKey("test-src")});
        }
        instruments_.add(std::move(ins));
        return *this;
    }

    EngineBuilder& calendar(BusinessCalendar cal) {
        calendars_.add(std::move(cal));
        return *this;
    }

    [[nodiscard]] Engine build() const { return Engine(indices_, fixings_, conventions_, instruments_, calendars_); }

private:
    IndexRegistry indices_;
    FixingStore fixings_;
    ConventionRegistry conventions_;
    InstrumentRegistry instruments_;
    CalendarSet calendars_;
};

template <class T>
std::string str(const Expected<Computed<T>>& r) {
    if (!r.has_value()) return "<" + r.error().what() + ">";
    return r->value.value.to_string();
}

inline QueryOptions traced() {
    QueryOptions o;
    o.with_trace = true;
    return o;
}

}  // namespace iice::testing
