#include <gtest/gtest.h>

#include <string>

#include "iice/fixings/fixing_store.hpp"
#include "support.hpp"

using namespace iice;
using iice::testing::D;
using iice::testing::Dec;
using iice::testing::M;

namespace {

Fixing row(const char* month, const char* value, Vintage v, int revision, const char* published_on = "",
           const char* publisher = "EUROSTAT") {
    Fixing f;
    f.index = IndexId("HICPXT_EA");
    f.ref_month = M(month);
    f.base = BaseId("2015=100");
    f.value = Dec(value);
    f.published = value;
    f.vintage = v;
    f.revision = revision;
    f.publisher = publisher;
    if (*published_on) f.published_on = D(published_on);
    f.source = SourceKey("test-src");
    return f;
}

FixingQuery query(const char* month, FixingPolicy p, const char* as_of = "") {
    FixingQuery q{IndexId("HICPXT_EA"), BaseId("2015=100"), M(month), p, std::nullopt, {}};
    if (*as_of) q.as_of = D(as_of);
    return q;
}

std::string got(const Expected<Fixing>& f) { return f.has_value() ? f->published : "<" + f.error().what() + ">"; }

}  // namespace

// Two rows of the same month (ADR-0010: first publication 128.89, current
// value 128.91 stored as revision 1). Insertion order must not matter.
TEST(FixingStorePolicy, FirstPublicationTakesSmallestNonFlashRevision) {
    for (const bool revised_first : {false, true}) {
        FixingStore s;
        const Fixing first = row("2025-12", "128.89", Vintage::Final, 0);
        const Fixing revised = row("2025-12", "128.91", Vintage::Revised, 1, "2026-07-17");
        ASSERT_TRUE(s.add(revised_first ? revised : first).has_value());
        ASSERT_TRUE(s.add(revised_first ? first : revised).has_value());
        EXPECT_EQ(got(s.get(query("2025-12", FixingPolicy::FirstPublication))), "128.89") << revised_first;
        EXPECT_EQ(got(s.get(query("2025-12", FixingPolicy::LatestAsOf))), "128.91") << revised_first;
        EXPECT_EQ(got(s.get(query("2025-12", FixingPolicy::Final))), "128.89") << revised_first;
    }
}

TEST(FixingStorePolicy, FirstPublicationIgnoresFlashWithLowerRevision) {
    FixingStore s;
    ASSERT_TRUE(s.add(row("2026-01", "99.90", Vintage::Flash, 0, "2026-02-01")).has_value());
    ASSERT_TRUE(s.add(row("2026-01", "99.95", Vintage::Final, 1, "2026-02-25")).has_value());
    EXPECT_EQ(got(s.get(query("2026-01", FixingPolicy::FirstPublication))), "99.95");
}

TEST(FixingStorePolicy, FirstPublicationPrefersEarlierStageOnEqualRevision) {
    FixingStore s;
    ASSERT_TRUE(s.add(row("2026-01", "99.97", Vintage::Final, 0, "2026-03-13")).has_value());
    ASSERT_TRUE(s.add(row("2026-01", "99.95", Vintage::Provisional, 0, "2026-02-25")).has_value());
    EXPECT_EQ(got(s.get(query("2026-01", FixingPolicy::FirstPublication))), "99.95");
    EXPECT_EQ(got(s.get(query("2026-01", FixingPolicy::Final))), "99.97");
    EXPECT_EQ(got(s.get(query("2026-01", FixingPolicy::LatestAsOf))), "99.97");
    EXPECT_EQ(got(s.get(query("2026-01", FixingPolicy::LatestAsOf, "2026-03-01"))), "99.95");
}

TEST(FixingStorePolicy, LatestAsOfRespectsCut) {
    FixingStore s;
    ASSERT_TRUE(s.add(row("2025-12", "128.89", Vintage::Final, 0, "2026-01-20")).has_value());
    ASSERT_TRUE(s.add(row("2025-12", "128.91", Vintage::Revised, 1, "2026-07-17")).has_value());
    EXPECT_EQ(got(s.get(query("2025-12", FixingPolicy::LatestAsOf, "2026-07-16"))), "128.89");
    EXPECT_EQ(got(s.get(query("2025-12", FixingPolicy::LatestAsOf, "2026-07-17"))), "128.91");
    auto early = s.get(query("2025-12", FixingPolicy::LatestAsOf, "2026-01-19"));
    ASSERT_FALSE(early.has_value());
    EXPECT_EQ(early.error().code, ErrorCode::FixingNotYetPublished);
    EXPECT_EQ(early.error().get("published_on"), "2026-01-20");
    EXPECT_EQ(early.error().get("month"), "2025-12");
}

// An empty published_on cannot be placed relative to as_of: the query fails
// with a reason instead of skipping the row.
TEST(FixingStorePolicy, LatestAsOfWithEmptyPublishedOnIsExplicit) {
    FixingStore s;
    ASSERT_TRUE(s.add(row("2025-12", "128.89", Vintage::Final, 0, "2026-01-20")).has_value());
    ASSERT_TRUE(s.add(row("2025-12", "128.91", Vintage::Revised, 1, "")).has_value());
    // Without a cut, the latest row is returned whatever its date.
    EXPECT_EQ(got(s.get(query("2025-12", FixingPolicy::LatestAsOf))), "128.91");
    // With a cut, the undated latest row makes the answer undecidable.
    auto r = s.get(query("2025-12", FixingPolicy::LatestAsOf, "2026-12-31"));
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::MissingFixing);
    EXPECT_EQ(r.error().get("reason"), "published_on_unknown");
    EXPECT_EQ(r.error().get("revision"), "1");
    EXPECT_EQ(r.error().get("vintage"), "revised");
}

TEST(FixingStorePolicy, LatestAsOfUndatedEarlierRowNotReachedWhenLaterRowQualifies) {
    FixingStore s;
    ASSERT_TRUE(s.add(row("2025-12", "128.89", Vintage::Final, 0, "")).has_value());
    ASSERT_TRUE(s.add(row("2025-12", "128.91", Vintage::Revised, 1, "2026-07-17")).has_value());
    EXPECT_EQ(got(s.get(query("2025-12", FixingPolicy::LatestAsOf, "2026-08-01"))), "128.91");
    auto r = s.get(query("2025-12", FixingPolicy::LatestAsOf, "2026-07-01"));
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().get("reason"), "published_on_unknown");
    EXPECT_EQ(r.error().get("revision"), "0");
}

TEST(FixingStorePolicy, FirstPublicationWithCutAndEmptyPublishedOn) {
    FixingStore s;
    ASSERT_TRUE(s.add(row("2025-12", "128.89", Vintage::Final, 0, "")).has_value());
    EXPECT_EQ(got(s.get(query("2025-12", FixingPolicy::FirstPublication))), "128.89");
    auto r = s.get(query("2025-12", FixingPolicy::FirstPublication, "2026-12-31"));
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::MissingFixing);
    EXPECT_EQ(r.error().get("reason"), "published_on_unknown");
}

TEST(FixingStorePolicy, FlashOnlyIsAnErrorUnlessNamed) {
    FixingStore s;
    ASSERT_TRUE(s.add(row("2026-10", "101.50", Vintage::Flash, 0, "2026-10-31")).has_value());
    for (const auto p : {FixingPolicy::FirstPublication, FixingPolicy::LatestAsOf, FixingPolicy::Final}) {
        auto r = s.get(query("2026-10", p));
        ASSERT_FALSE(r.has_value()) << to_string(p);
        EXPECT_EQ(r.error().code, ErrorCode::MissingFixing);
    }
    EXPECT_EQ(got(s.get(query("2026-10", FixingPolicy::LatestIncludingFlash))), "101.50");
}

TEST(FixingStorePolicy, FinalAbsent) {
    FixingStore s;
    ASSERT_TRUE(s.add(row("2026-10", "101.50", Vintage::Provisional, 0, "2026-11-13")).has_value());
    auto r = s.get(query("2026-10", FixingPolicy::Final));
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::MissingFixing);
    EXPECT_EQ(got(s.get(query("2026-10", FixingPolicy::FirstPublication))), "101.50");
}

TEST(FixingStorePolicy, MissingFixingNamesTheMonth) {
    FixingStore s;
    auto r = s.get(query("2031-01", FixingPolicy::FirstPublication, "2031-03-01"));
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::MissingFixing);
    EXPECT_EQ(r.error().get("index"), "HICPXT_EA");
    EXPECT_EQ(r.error().get("base"), "2015=100");
    EXPECT_EQ(r.error().get("month"), "2031-01");
    EXPECT_EQ(r.error().get("policy"), "FirstPublication");
    EXPECT_EQ(r.error().get("as_of"), "2031-03-01");
}

TEST(FixingStorePolicy, NotYetPublished) {
    FixingStore s;
    ASSERT_TRUE(s.add(row("2026-01", "100.10", Vintage::Final, 0, "2026-02-25")).has_value());
    auto r = s.get(query("2026-01", FixingPolicy::FirstPublication, "2026-02-24"));
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::FixingNotYetPublished);
    EXPECT_EQ(r.error().get("published_on"), "2026-02-25");
    EXPECT_EQ(got(s.get(query("2026-01", FixingPolicy::FirstPublication, "2026-02-25"))), "100.10");
}

// ADR-0007: substitutes are used only when the index was never published and
// only from an accepted publisher.
TEST(FixingStorePolicy, SubstitutesFromAcceptedPublishersOnly) {
    FixingStore s;
    ASSERT_TRUE(s.add(row("2025-10", "325.604", Vintage::Substitute, 0, "2025-11-13", "US_TREASURY")).has_value());
    ASSERT_TRUE(s.add(row("2025-10", "325.500", Vintage::Substitute, 0, "2025-11-14", "ISDA")).has_value());
    auto none = s.get(query("2025-10", FixingPolicy::FirstPublication));
    ASSERT_FALSE(none.has_value());
    EXPECT_EQ(none.error().code, ErrorCode::MissingFixing);
    FixingQuery q = query("2025-10", FixingPolicy::FirstPublication);
    q.accepted_substitutes = {"US_TREASURY"};
    EXPECT_EQ(got(s.get(q)), "325.604");
    q.accepted_substitutes = {"ISDA"};
    EXPECT_EQ(got(s.get(q)), "325.500");
}

TEST(FixingStorePolicy, BasesAreSeparate) {
    FixingStore s;
    ASSERT_TRUE(s.add(row("2025-12", "128.89", Vintage::Final, 0)).has_value());
    FixingQuery q = query("2025-12", FixingPolicy::FirstPublication);
    q.base = BaseId("2025=100");
    auto r = s.get(q);
    ASSERT_FALSE(r.has_value());
    EXPECT_EQ(r.error().code, ErrorCode::MissingFixing);
    EXPECT_EQ(r.error().get("base"), "2025=100");
}

TEST(FixingStorePolicy, PolicyNames) {
    EXPECT_EQ(*parse_fixing_policy("first_publication"), FixingPolicy::FirstPublication);
    EXPECT_EQ(*parse_fixing_policy("LatestAsOf"), FixingPolicy::LatestAsOf);
    EXPECT_FALSE(parse_fixing_policy("latest").has_value());
}
