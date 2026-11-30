#include <gtest/gtest.h>

#include "iice/core/error.hpp"
#include "iice/core/expected.hpp"
#include "iice/trace/trace.hpp"

TEST(Trace, ExplainAndJsonAreStable) {
    iice::Trace t("reference_index(X, 2026-03-15)  convention C");
    t.add("fixing", {{"index", "HICPXT_EA"},
                     {"ref_month", "2025-12"},
                     {"base", "2025=100"},
                     {"value", "100.61"},
                     {"vintage", "final"},
                     {"revision", "0"},
                     {"publisher", "EUROSTAT"},
                     {"published_on", ""},
                     {"source", "eurostat-hicp-api"}});
    t.add("round", {{"quantity", "ref_index"}, {"input", "1/3"}, {"rule", "5 dp HalfUp"}, {"result", "0.33333"}});
    const std::string text = t.explain();
    EXPECT_NE(text.find("fixing      HICPXT_EA 2025-12 (2025=100) = 100.61"), std::string::npos) << text;
    EXPECT_NE(text.find("published unknown"), std::string::npos);
    EXPECT_NE(text.find("round       ref_index  1/3  5 dp HalfUp -> 0.33333"), std::string::npos) << text;
    const std::string json = t.to_json();
    EXPECT_EQ(json.rfind("{\"header\": \"reference_index(X, 2026-03-15)  convention C\", \"steps\": [", 0), 0U) << json;
    EXPECT_NE(json.find("{\"kind\": \"round\", \"fields\": {\"quantity\": \"ref_index\""), std::string::npos);
    EXPECT_EQ(json, t.to_json());
}

TEST(Trace, JsonEscapes) {
    iice::Trace t("a\"b\\c\n");
    EXPECT_EQ(t.to_json(), "{\"header\": \"a\\\"b\\\\c\\n\", \"steps\": []}");
}

TEST(Error, WhatAndPayload) {
    iice::Error e(iice::ErrorCode::MissingFixing, "no fixing");
    e.with("index", "HICPXT_EA").with("month", "2026-01");
    EXPECT_EQ(e.get("month"), "2026-01");
    EXPECT_EQ(e.get("absent"), "");
    EXPECT_EQ(e.what(), "MissingFixing: no fixing (index=HICPXT_EA, month=2026-01)");
}

namespace {

iice::Expected<int> half(int v) {
    if (v % 2) return iice::make_error(iice::Error(iice::ErrorCode::InvalidArgument, "odd"));
    return v / 2;
}

iice::Expected<int> quarter(int v) {
    IICE_TRY(const int h, half(v));
    IICE_TRY(const int q, half(h));
    return q;
}

}  // namespace

TEST(Expected, TryPropagatesErrors) {
    EXPECT_EQ(*quarter(8), 2);
    auto r = quarter(6);
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, iice::ErrorCode::InvalidArgument);
}
