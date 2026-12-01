// Data integrity (SPEC §10, layer 5) on the shipped data/ directory.

#include <gtest/gtest.h>

#include <filesystem>
#include <set>
#include <string>

#include "iice/engine.hpp"
#include "iice/io/data_dir.hpp"
#include "iice/io/toml_loaders.hpp"

using namespace iice;
namespace fs = std::filesystem;

namespace {

const fs::path kData = IICE_TEST_DATA_DIR;

const io::DataSet& data() {
    static const io::DataSet d = [] {
        auto r = io::load_data_dir(kData);
        EXPECT_TRUE(r.has_value()) << (r.has_value() ? "" : r.error().what());
        return r.has_value() ? std::move(r).value() : io::DataSet{};
    }();
    return d;
}

}  // namespace

TEST(DataIntegrity, DataDirectoryLoads) {
    auto r = io::load_data_dir(kData);
    ASSERT_TRUE(r.has_value()) << r.error().what();
    EXPECT_FALSE(r->conventions.all().empty());
    EXPECT_FALSE(r->instruments.all().empty());
    EXPECT_GT(r->fixings.size(), 0U);
}

TEST(DataIntegrity, EverySourceKeyExists) {
    const auto problems = io::check_source_keys(data());
    for (const auto& p : problems) ADD_FAILURE() << p;
}

TEST(DataIntegrity, InstrumentSourceKeysExist) {
    for (const auto& [id, ins] : data().instruments.all()) {
        if (!ins.source.empty()) {
            EXPECT_TRUE(data().sources.count(ins.source.str())) << id << ".source = " << ins.source.str();
        }
    }
}

// No fixing value reformatted: the parsed decimal prints back to the published string.
TEST(DataIntegrity, FixingValuesKeptAsPublished) {
    std::size_t n = 0;
    data().fixings.for_each([&](const Fixing& f) {
        ++n;
        EXPECT_EQ(f.value.to_string(), f.published) << f.index.str() << " " << f.ref_month.to_string();
    });
    EXPECT_GT(n, 0U);
}

// Shared contract: the Basisindex published in the new base equals the old one
// rescaled by the index's rebasing key (new_value / old_value). The rounding of
// the rescaled value is not stated by the issuer; 5 decimals half-up reproduces
// every published value.
TEST(DataIntegrity, RescaledBaseReferenceMatchesKey) {
    std::size_t checked = 0;
    for (const auto& [id, ins] : data().instruments.all()) {
        const Convention* c = data().conventions.find(ins.family);
        ASSERT_NE(c, nullptr) << id;
        const IndexDefinition* def = data().indices.find(c->index.value);
        ASSERT_NE(def, nullptr) << id;
        for (const auto& rb : def->rebasings) {
            const BaseReferenceIndex* from = ins.base_reference(rb.from_base);
            const BaseReferenceIndex* to = ins.base_reference(rb.to_base);
            if (!from || !to) continue;
            auto v = rescale_base_reference(from->value, rb, {RoundingRule{5, RoundingMode::HalfUp}});
            ASSERT_TRUE(v.has_value()) << v.error().what();
            EXPECT_EQ(v->to_string(), to->value.to_string()) << id << " " << rb.from_base.str() << " -> " << rb.to_base.str();
            ++checked;
        }
    }
    EXPECT_GT(checked, 0U) << "no instrument publishes a base reference index in two bases";
}

// Every base reference index is published in a base the index defines.
TEST(DataIntegrity, InstrumentBasesAreIndexBases) {
    for (const auto& [id, ins] : data().instruments.all()) {
        const Convention* c = data().conventions.find(ins.family);
        ASSERT_NE(c, nullptr);
        const IndexDefinition* def = data().indices.find(c->index.value);
        ASSERT_NE(def, nullptr);
        std::set<std::string> bases;
        for (const auto& b : def->bases) bases.insert(b.id.str());
        for (const auto& b : ins.base_reference_index) {
            EXPECT_TRUE(bases.count(b.base.str())) << id << " uses base " << b.base.str();
        }
    }
}

// Base switches of a convention name bases of its index, and the convention's
// instruments alive after a switch publish a value in the new base.
TEST(DataIntegrity, BaseSwitchesAreConsistent) {
    for (const auto& [cid, c] : data().conventions.all()) {
        const IndexDefinition* def = data().indices.find(c.index.value);
        ASSERT_NE(def, nullptr);
        const auto& switches = c.rebasing_rule.value.switches;
        for (std::size_t i = 0; i < switches.size(); ++i) {
            const auto& sw = switches[i];
            EXPECT_NE(def->find_rebasing(sw.from_base, sw.to_base), nullptr)
                << cid << ": switch " << sw.from_base.str() << " -> " << sw.to_base.str() << " has no index rebasing";
            // Only the latest base is required: an issuer may not publish base references in an
            // intermediate base (AFT, OATi base 2015), and the engine then refuses to compute in it.
            if (i + 1 != switches.size()) continue;
            for (const auto& [iid, ins] : data().instruments.all()) {
                if (ins.family != c.id || ins.maturity_date < sw.effective_from) continue;
                if (c.rebasing_rule.value.method == "rescale_by_link_month") {
                    // ADR-0015: the latest base may be computed from any published base the index
                    // rebasings lead to it from.
                    bool reachable = false;
                    for (const auto& b : ins.base_reference_index) {
                        BaseId at = b.base;
                        for (std::size_t k = 0; k <= def->rebasings.size() && at != sw.to_base; ++k) {
                            const Rebasing* next = nullptr;
                            for (const auto& r : def->rebasings) {
                                if (r.from_base == at) next = &r;
                            }
                            if (!next) break;
                            at = next->to_base;
                        }
                        reachable = reachable || at == sw.to_base;
                    }
                    EXPECT_TRUE(reachable) << iid << ": no index rebasing chain leads to " << sw.to_base.str();
                    continue;
                }
                EXPECT_NE(ins.base_reference(sw.to_base), nullptr)
                    << iid << " matures after " << sw.effective_from.to_string() << " but has no base reference in "
                    << sw.to_base.str();
            }
        }
    }
}

TEST(DataIntegrity, GoldenRowsReferenceKnownInstruments) {
    std::error_code ec;
    std::size_t files = 0;
    for (const auto& e : fs::recursive_directory_iterator(kData / "golden", ec)) {
        if (!e.is_regular_file() || e.path().extension() != ".csv" || e.path().filename() == "manifest.csv") continue;
        ++files;
        auto text = io::read_file(e.path());
        ASSERT_TRUE(text.has_value());
        auto rows = io::parse_golden_csv(*text, e.path().string());
        ASSERT_TRUE(rows.has_value()) << rows.error().what();
        std::set<std::string> unknown;
        for (const auto& r : *rows) {
            if (!data().instruments.find(r.instrument)) unknown.insert(r.instrument.str());
            EXPECT_TRUE(data().sources.count(r.source.str())) << e.path() << ":" << r.line << " " << r.source.str();
        }
        for (const auto& u : unknown) ADD_FAILURE() << e.path().filename() << " names unknown instrument " << u;
    }
    EXPECT_GT(files, 0U);
}
