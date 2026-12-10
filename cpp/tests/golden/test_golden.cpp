// Golden runner (SPEC §10, layer 3): every row of data/golden/**/*.csv must
// match the engine exactly, as a string. A failing row prints the instrument,
// date, expected, got and the trace. An empty golden directory is a failure,
// never a skip.
//
// Rows are computed with QueryOptions::base set from the row's `base` column
// when it is filled. allow_unverified is passed only for rows whose computation
// reads an UNVERIFIED convention field (the trace records it, and those fields
// are printed); a fully verified convention runs in strict mode. For
// index_ratio rows the runner also reports how many rows the other
// ratio_inputs reading (raw_ref / rounded_ref) would match, as evidence for
// settling that field.

#include <gtest/gtest.h>

#include <algorithm>
#include <filesystem>
#include <iostream>
#include <map>
#include <set>
#include <string>
#include <vector>

#include "iice/engine.hpp"
#include "iice/io/data_dir.hpp"
#include "iice/io/toml_loaders.hpp"

using namespace iice;
namespace fs = std::filesystem;

namespace {

const fs::path kData = IICE_TEST_DATA_DIR;
constexpr std::size_t kShownMismatches = 3;

std::vector<fs::path> golden_files() {
    std::vector<fs::path> out;
    std::error_code ec;
    const fs::path dir = kData / "golden";
    if (!fs::is_directory(dir, ec)) return out;
    for (const auto& e : fs::recursive_directory_iterator(dir, ec)) {
        if (e.is_regular_file() && e.path().extension() == ".csv" && e.path().filename() != "manifest.csv") {
            out.push_back(e.path());
        }
    }
    std::sort(out.begin(), out.end());
    return out;
}

struct Outcome {
    bool ok = false;
    std::string got;  // value, or "<error>"
};

// UNVERIFIED convention fields that computing `row` reads.
std::vector<std::string> unverified_fields(const io::DataSet& data, const io::GoldenRow& row) {
    std::vector<std::string> out;
    const Instrument* ins = data.instruments.find(row.instrument);
    if (!ins) return out;
    const Convention* c = data.conventions.find(ins->family);
    if (!c) return out;
    const auto fields = row.quantity == "ref_index" ? fields_used_by_reference_index(*c) : fields_used_by_index_ratio(*c);
    for (const auto& f : fields) {
        const auto it = c->field_meta.find(f);
        if (it != c->field_meta.end() && !it->second.verified()) out.push_back(f);
    }
    return out;
}

Outcome compute(const Engine& eng, const io::GoldenRow& row, bool allow_unverified, bool with_trace,
                std::string* trace_text) {
    QueryOptions opts;
    opts.allow_unverified = allow_unverified;
    opts.with_trace = with_trace;
    opts.base = row.base;
    std::optional<Trace> trace;
    std::string got;
    if (row.quantity == "ref_index") {
        auto r = eng.reference_index(row.instrument, row.date, opts);
        if (!r) {
            got = "<" + r.error().what() + ">";
        } else {
            got = r->value.value.to_string();
            trace = r->trace;
        }
    } else {
        auto r = eng.index_ratio(row.instrument, row.date, opts);
        if (!r) {
            got = "<" + r.error().what() + ">";
        } else {
            got = r->value.value.to_string();
            trace = r->trace;
        }
    }
    if (trace_text && trace) *trace_text = trace->explain();
    return Outcome{got == row.expected, got};
}

// Rebuild the engine with ratio_inputs flipped for every convention.
Engine with_other_ratio_inputs(const io::DataSet& data) {
    ConventionRegistry flipped;
    for (const auto& [id, c] : data.conventions.all()) {
        Convention copy = c;
        copy.ratio_inputs.value =
            c.ratio_inputs.value == RatioInputs::RoundedRef ? RatioInputs::RawRef : RatioInputs::RoundedRef;
        flipped.add(std::move(copy));
    }
    return Engine(data.indices, data.fixings, flipped, data.instruments, data.calendars);
}

}  // namespace

TEST(Golden, AllRowsMatchExactly) {
    const auto files = golden_files();
    ASSERT_FALSE(files.empty()) << "no golden CSV under " << (kData / "golden") << ": the golden test cannot pass on an empty directory";

    auto data = io::load_data_dir(kData);
    ASSERT_TRUE(data.has_value()) << "cannot load " << kData << ": " << data.error().what();
    const Engine eng(data->indices, data->fixings, data->conventions, data->instruments, data->calendars);
    const Engine alt = with_other_ratio_inputs(*data);

    std::size_t total = 0;
    std::size_t matched = 0;
    std::size_t ratio_rows = 0;
    std::size_t ratio_alt_matched = 0;
    std::size_t ratio_matched = 0;
    std::map<std::string, std::set<std::string>> unverified_used;  // convention -> fields
    std::size_t shown = 0;

    for (const auto& file : files) {
        auto text = io::read_file(file);
        ASSERT_TRUE(text.has_value()) << text.error().what();
        auto rows = io::parse_golden_csv(*text, file.string());
        ASSERT_TRUE(rows.has_value()) << rows.error().what();
        std::size_t file_ok = 0;
        for (const auto& row : *rows) {
            ++total;
            const auto unverified = unverified_fields(*data, row);
            const bool allow = !unverified.empty();
            if (allow) {
                const Instrument* ins = data->instruments.find(row.instrument);
                for (const auto& f : unverified) unverified_used[ins->family.str()].insert(f);
            }
            const Outcome o = compute(eng, row, allow, false, nullptr);
            if (o.ok) {
                ++matched;
                ++file_ok;
            } else if (shown < kShownMismatches) {
                ++shown;
                std::string trace_text;
                compute(eng, row, allow, true, &trace_text);
                std::cout << "MISMATCH " << file.filename().string() << ":" << row.line << "  " << row.instrument.str()
                          << " " << row.date.to_string() << " " << row.quantity
                          << (row.base ? " base " + row.base->str() : std::string()) << "  expected " << row.expected
                          << "  got " << o.got << "\n"
                          << trace_text << "\n";
            }
            if (row.quantity == "index_ratio") {
                ++ratio_rows;
                if (o.ok) ++ratio_matched;
                if (compute(alt, row, true, false, nullptr).ok) ++ratio_alt_matched;
            }
        }
        std::cout << "golden " << file.filename().string() << ": " << file_ok << "/" << rows->size() << " rows match\n";
    }

    for (const auto& [conv, fields] : unverified_used) {
        for (const auto& f : fields) {
            const Convention* c = data->conventions.find(ConventionId(conv));
            const auto& meta = c->field_meta.at(f);
            std::cout << "UNVERIFIED field used (allow_unverified): " << conv << "." << f << " = "
                      << c->field_repr.at(f) << "  [" << meta.source.str() << "]\n";
        }
    }
    if (unverified_used.empty()) std::cout << "UNVERIFIED fields used: none\n";
    if (ratio_rows > 0) {
        const Convention* any = data->conventions.all().empty() ? nullptr : &data->conventions.all().begin()->second;
        const std::string declared = any ? std::string(to_string(any->ratio_inputs.value)) : "?";
        const std::string other = declared == "rounded_ref" ? "raw_ref" : "rounded_ref";
        std::cout << "index_ratio rows: " << ratio_matched << "/" << ratio_rows << " match with ratio_inputs = "
                  << declared << " (convention); " << ratio_alt_matched << "/" << ratio_rows << " would match with "
                  << other << "\n";
    }
    std::cout << "golden total: " << matched << "/" << total << " rows match\n";

    EXPECT_GT(total, 0U) << "golden files contain no rows";
    EXPECT_EQ(matched, total) << (total - matched) << " golden rows differ (first " << kShownMismatches
                              << " printed above with their trace)";
}

// Anchor day with the next fixing unpublished, on the real archive: the bj2025
// file publishes the Ref index for 2027-01-01, which depends only on October
// 2026 (M-3). The store is rebuilt without any fixing from November 2026 on, so
// the test keeps its meaning once November is published; every 2027-01-01 row
// must still match, in strict mode (no allow_unverified).
TEST(Golden, AnchorDayWithNextFixingUnpublished) {
    auto data = io::load_data_dir(kData);
    ASSERT_TRUE(data.has_value()) << data.error().what();
    const Month cutoff = *Month::parse("2026-11");
    FixingStore truncated;
    data->fixings.for_each([&](const Fixing& f) {
        if (f.ref_month < cutoff) ASSERT_TRUE(truncated.add(f).has_value());
    });
    const Engine eng(data->indices, std::move(truncated), data->conventions, data->instruments, data->calendars);

    std::size_t checked = 0;
    for (const auto& file : golden_files()) {
        auto text = io::read_file(file);
        ASSERT_TRUE(text.has_value());
        auto rows = io::parse_golden_csv(*text, file.string());
        ASSERT_TRUE(rows.has_value()) << rows.error().what();
        for (const auto& row : *rows) {
            if (row.date.to_string() != "2027-01-01") continue;
            // Only conventions anchored on the 1st read a single month on 2027-01-01 (JGBi: 10th).
            const Instrument* ins = data->instruments.find(row.instrument);
            const Convention* conv = ins ? data->conventions.find(ins->family) : nullptr;
            if (!conv || conv->anchor_day.value != 1) continue;
            ++checked;
            std::string trace_text;
            const Outcome o = compute(eng, row, false, true, &trace_text);
            EXPECT_TRUE(o.ok) << row.instrument.str() << " " << row.quantity << " expected " << row.expected << " got "
                              << o.got << "\n"
                              << trace_text;
            EXPECT_EQ(trace_text.find(" 2026-11 ("), std::string::npos) << trace_text;  // no fixing line of 2026-11
        }
    }
    EXPECT_GE(checked, 4U) << "the golden files should contain the 2027-01-01 rows (1 ref_index, 3 index_ratio)";
}
