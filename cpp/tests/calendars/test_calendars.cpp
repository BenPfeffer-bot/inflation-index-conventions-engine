// Business and publication calendars: loader contract, coverage windows, and the facts the
// shipped data files state (each fact is a line of the official source cited in
// data/sources/calendars.toml).

#include <gtest/gtest.h>

#include <filesystem>
#include <map>
#include <string>
#include <utility>

#include "iice/calendars/business_calendar.hpp"
#include "iice/calendars/publication_calendar.hpp"
#include "iice/engine.hpp"
#include "iice/io/csv.hpp"
#include "iice/io/data_dir.hpp"
#include "iice/io/toml_loaders.hpp"
#include "support.hpp"

namespace {

using namespace iice;
using iice::testing::D;
using iice::testing::M;

const std::filesystem::path kData = IICE_TEST_DATA_DIR;
const std::filesystem::path kSnapshot = IICE_TEST_FIXTURES_DIR;

BusinessCalendar load_business(const char* id, const std::filesystem::path& root = kData) {
    auto text = io::read_file(root / "calendars" / "business" / (std::string(id) + ".csv"));
    EXPECT_TRUE(text.has_value()) << id;
    auto cal = io::parse_business_calendar_csv(*text, CalendarId(id), id);
    EXPECT_TRUE(cal.has_value()) << id << (cal ? "" : cal.error().what());
    return std::move(*cal);
}

PublicationCalendar load_publication(const char* id, const std::filesystem::path& root = kData) {
    auto text = io::read_file(root / "calendars" / "publication" / (std::string(id) + ".csv"));
    EXPECT_TRUE(text.has_value()) << id;
    auto cal = io::parse_publication_calendar_csv(*text, IndexId(id), id);
    EXPECT_TRUE(cal.has_value()) << id << (cal ? "" : cal.error().what());
    return std::move(*cal);
}

constexpr const char* kHeader = "index_id,ref_month,release,release_date,release_time,tz,status,source_key\n";

std::string pub_csv(const std::string& rows, const char* coverage = "2026-01..2026-03") {
    return std::string("# coverage: ") + coverage + "\n" + kHeader + rows;
}

// ---- PublicationCalendar: format and coverage ------------------------------------------

TEST(PublicationCalendar, ParsesRowsAndOrdersThem) {
    auto cal = io::parse_publication_calendar_csv(
        pub_csv("X,2026-02,final,2026-03-18,11:00,Europe/Paris,scheduled,k\n"
                "X,2026-02,flash,2026-03-03,,Europe/Paris,published,k\n"
                "X,2026-01,final,2026-02-18,,Europe/Paris,published,k\n"),
        IndexId("X"), "x.csv");
    ASSERT_TRUE(cal.has_value());
    const auto rows = cal->rows();
    ASSERT_EQ(rows.size(), 3U);
    EXPECT_EQ(rows[0].ref_month, M("2026-01"));
    EXPECT_EQ(rows[1].kind, ReleaseKind::Flash);
    EXPECT_EQ(rows[2].kind, ReleaseKind::Final);
    EXPECT_EQ(rows[2].release_time, "11:00");
    EXPECT_EQ(rows[2].status, ReleaseStatus::Scheduled);
    EXPECT_EQ(rows[1].release_time, "");
    auto feb = cal->releases(M("2026-02"));
    ASSERT_TRUE(feb.has_value());
    EXPECT_EQ(feb->size(), 2U);
    auto fin = cal->release(M("2026-02"), ReleaseKind::Final);
    ASSERT_TRUE(fin.has_value());
    EXPECT_EQ(fin->release_date, D("2026-03-18"));
}

TEST(PublicationCalendar, QueryOutsideCoverage) {
    auto cal = io::parse_publication_calendar_csv(pub_csv("X,2026-01,final,2026-02-18,,UTC,published,k\n"),
                                                  IndexId("X"), "x.csv");
    ASSERT_TRUE(cal.has_value());
    for (const char* m : {"2025-12", "2026-04"}) {
        auto r = cal->releases(M(m));
        ASSERT_FALSE(r.has_value()) << m;
        EXPECT_EQ(r.error().code, ErrorCode::CalendarCoverageError);
        EXPECT_EQ(r.error().get("index"), "X");
        EXPECT_EQ(r.error().get("coverage_from"), "2026-01");
        EXPECT_EQ(r.error().get("coverage_to"), "2026-03");
    }
    // Inside the coverage, absence is a fact, not an error: no rows, and a typed refusal for a kind.
    auto empty = cal->releases(M("2026-02"));
    ASSERT_TRUE(empty.has_value());
    EXPECT_TRUE(empty->empty());
    auto missing = cal->release(M("2026-02"), ReleaseKind::Flash);
    ASSERT_FALSE(missing.has_value());
    EXPECT_EQ(missing.error().code, ErrorCode::InvalidArgument);
}

TEST(PublicationCalendar, RejectsMalformedFiles) {
    auto bad = [](const std::string& text) { return io::parse_publication_calendar_csv(text, IndexId("X"), "x.csv"); };
    EXPECT_EQ(bad(std::string(kHeader)).error().code, ErrorCode::DataFormat);  // no coverage header
    EXPECT_EQ(bad(pub_csv("X,2026-01,final,2026-02-18,,UTC,published,k\nX,2026-01,final,2026-02-19,,UTC,published,k\n"))
                  .error()
                  .code,
              ErrorCode::DataFormat);  // duplicate (month, release)
    EXPECT_EQ(bad(pub_csv("X,2026-07,final,2026-08-18,,UTC,published,k\n")).error().code,
              ErrorCode::CalendarCoverageError);  // row outside its own window
    EXPECT_EQ(bad(pub_csv("Y,2026-01,final,2026-02-18,,UTC,published,k\n")).error().code, ErrorCode::DataFormat);
    EXPECT_EQ(bad(pub_csv("X,2026-01,second,2026-02-18,,UTC,published,k\n")).error().code, ErrorCode::DataFormat);
    EXPECT_EQ(bad(pub_csv("X,2026-01,final,2026-02-18,,UTC,done,k\n")).error().code, ErrorCode::DataFormat);
    EXPECT_EQ(bad(pub_csv("X,2026-01,final,2026-02-18,25:00,UTC,published,k\n")).error().code, ErrorCode::DataFormat);
    EXPECT_EQ(bad(pub_csv("X,2026-01,final,2026-02-30,,UTC,published,k\n")).error().code, ErrorCode::DataFormat);
    EXPECT_EQ(bad(pub_csv("X,2026-01,final,2026-02-18,,,published,k\n")).error().code, ErrorCode::DataFormat);
    EXPECT_EQ(bad(pub_csv("X,2026-01,final,2026-02-18,,UTC,published,\n")).error().code, ErrorCode::DataFormat);
    EXPECT_EQ(bad("# coverage: 2026-03..2026-01\n" + std::string(kHeader)).error().code, ErrorCode::DataFormat);
}

TEST(PublicationCalendar, EnginePublicationsByIndex) {
    auto cal = io::parse_publication_calendar_csv(pub_csv("X,2026-01,final,2026-02-18,,UTC,published,k\n"),
                                                  IndexId("X"), "x.csv");
    ASSERT_TRUE(cal.has_value());
    PublicationSet set;
    set.add(std::move(*cal));
    const Engine eng(IndexRegistry{}, FixingStore{}, ConventionRegistry{}, InstrumentRegistry{}, CalendarSet{},
                     std::move(set));
    auto found = eng.publications(IndexId("X"));
    ASSERT_TRUE(found.has_value());
    EXPECT_EQ((*found)->size(), 1U);
    auto unknown = eng.publications(IndexId("USCPI_U_NSA"));
    ASSERT_FALSE(unknown.has_value());
    EXPECT_EQ(unknown.error().code, ErrorCode::UnknownCalendar);
    EXPECT_EQ(unknown.error().get("index"), "USCPI_U_NSA");
}

// ---- shipped publication calendars -----------------------------------------------------

TEST(ShippedPublication, HicpFlashAndFinal) {
    const auto cal = load_publication("HICPXT_EA");
    // The weekly fetch can extend either boundary and revise scheduled releases.
    const auto snapshot = load_publication("HICPXT_EA", kSnapshot);
    EXPECT_EQ(snapshot.coverage_from(), M("2016-01"));
    EXPECT_EQ(snapshot.coverage_to(), M("2027-11"));
    EXPECT_EQ(snapshot.size(), 286U);  // flash and final of 143 months (ADR-0020, ADR-0022)
    // Eurostat release calendar: « Flash estimate inflation euro area » and « Inflation (HICP) », October 2026.
    EXPECT_EQ(cal.release(M("2026-10"), ReleaseKind::Flash)->release_date, D("2026-11-04"));
    EXPECT_EQ(cal.release(M("2026-10"), ReleaseKind::Final)->release_date, D("2026-11-18"));
    EXPECT_EQ(cal.release(M("2026-10"), ReleaseKind::Final)->release_time, "10:00");
    EXPECT_EQ(cal.release(M("2026-10"), ReleaseKind::Final)->tz, "UTC");
    EXPECT_EQ(cal.release(M("2026-10"), ReleaseKind::Final)->status, ReleaseStatus::Published);
    EXPECT_EQ(snapshot.release(M("2026-12"), ReleaseKind::Final)->release_date, D("2027-01-19"));
    EXPECT_EQ(snapshot.release(M("2027-11"), ReleaseKind::Final)->status, ReleaseStatus::Scheduled);
    EXPECT_EQ(snapshot.releases(M("2028-01")).error().code, ErrorCode::CalendarCoverageError);
}

TEST(ShippedPublication, OnsBulletinSharedByRpiAndCpih) {
    // ONS iCal: « DTSTART:20261216T070000Z … Consumer price inflation, UK: November 2026 … Confirmed ».
    for (const char* id : {"UKRPI", "UKCPIH"}) {
        const auto cal = load_publication(id);
        const auto r = cal.release(M("2026-11"), ReleaseKind::Final);
        ASSERT_TRUE(r.has_value()) << id;
        EXPECT_EQ(r->release_date, D("2026-12-16"));
        EXPECT_EQ(r->release_time, "07:00");
        EXPECT_EQ(r->tz, "UTC");
        EXPECT_EQ(r->status, ReleaseStatus::Published);
        EXPECT_EQ(load_publication(id, kSnapshot).releases(M("2026-10")).error().code, ErrorCode::CalendarCoverageError);
    }
}

TEST(ShippedPublication, InseeAndStatisticsBureau) {
    // INSEE Informations Rapides: « Prochaine publication des résultats provisoires (sur le mois de novembre) :
    // le 27 novembre 2026, à 8h45 », definitive 11 December 2026.
    const auto fr = load_publication("FRCPI_XT");
    EXPECT_EQ(fr.release(M("2026-11"), ReleaseKind::Provisional)->release_time, "08:45");
    EXPECT_EQ(fr.release(M("2026-11"), ReleaseKind::Final)->release_date, D("2026-12-11"));
    // Statistics Bureau schedule: survey month December 2025 → January 23, 2026.
    const auto jp = load_publication("JPCPI_XFF");
    EXPECT_EQ(jp.release(M("2025-12"), ReleaseKind::Final)->release_date, D("2026-01-23"));
    const auto snapshot = load_publication("JPCPI_XFF", kSnapshot);
    EXPECT_EQ(snapshot.release(M("2027-02"), ReleaseKind::Final)->release_date, D("2027-03-19"));
}

TEST(ShippedPublication, NoCalendarWithoutAnAccessibleSource) {
    EXPECT_FALSE(std::filesystem::exists(kData / "calendars" / "publication" / "USCPI_U_NSA.csv"));
}

// ---- shipped business calendars --------------------------------------------------------

TEST(ShippedBusiness, Target2ClosingRules) {
    const auto cal = load_business("TARGET2");
    // ECB T2 page: 1 January, Good Friday, Easter Monday, 1 May, 25 and 26 December.
    for (const char* d : {"2026-01-01", "2026-04-03", "2026-04-06", "2026-05-01", "2026-12-25", "2026-12-26",
                          "2027-03-26", "2027-03-29", "2024-03-29", "2024-04-01"}) {
        EXPECT_FALSE(*cal.is_business_day(D(d))) << d;
    }
    EXPECT_TRUE(*cal.is_business_day(D("2026-04-07")));
    EXPECT_TRUE(*cal.is_business_day(D("2026-12-24")));
    EXPECT_TRUE(*cal.is_business_day(D("2026-05-04")));
    EXPECT_FALSE(*cal.is_business_day(D("2026-05-02")));  // Saturday

    const auto snapshot = load_business("TARGET2", kSnapshot);
    EXPECT_EQ(snapshot.is_business_day(D("2022-12-30")).error().code, ErrorCode::CalendarCoverageError);
    EXPECT_EQ(snapshot.is_business_day(D("2041-01-02")).error().code, ErrorCode::CalendarCoverageError);
}

TEST(ShippedBusiness, FedClosesTheMondayAfterASundayHoliday) {
    const auto cal = load_business("US_FED");
    // K.8: « For holidays falling on Sunday, all Federal Reserve offices will be closed the following Monday. »
    EXPECT_FALSE(*cal.is_business_day(D("2027-07-05")));
    EXPECT_FALSE(*cal.is_business_day(D("2029-11-12")));
    // « For holidays falling on Saturday, Federal Reserve Banks and Branches will be open the preceding Friday »
    EXPECT_TRUE(*cal.is_business_day(D("2026-07-03")));
    EXPECT_TRUE(*cal.is_business_day(D("2027-12-31")));
    EXPECT_FALSE(*cal.is_business_day(D("2026-06-19")));
    EXPECT_FALSE(*cal.is_business_day(D("2026-11-26")));

    const auto snapshot = load_business("US_FED", kSnapshot);
    EXPECT_EQ(snapshot.is_business_day(D("2025-12-25")).error().code, ErrorCode::CalendarCoverageError);
    EXPECT_EQ(snapshot.is_business_day(D("2031-01-02")).error().code, ErrorCode::CalendarCoverageError);
}

TEST(ShippedBusiness, SifmaRecommendations2026) {
    const auto cal = load_business("US_SIFMA");
    // SIFMA: « U.S. Independence Day (observed) Friday, July 3, 2026 »; Good Friday has an early close only.
    EXPECT_FALSE(*cal.is_business_day(D("2026-07-03")));
    EXPECT_TRUE(*cal.is_business_day(D("2026-04-03")));
    EXPECT_TRUE(*cal.is_business_day(D("2026-12-24")));  // early close

    const auto snapshot = load_business("US_SIFMA", kSnapshot);
    EXPECT_FALSE(*snapshot.is_business_day(D("2026-12-25")));
    EXPECT_FALSE(*snapshot.is_business_day(D("2027-01-01")));
    EXPECT_EQ(snapshot.is_business_day(D("2027-01-04")).error().code, ErrorCode::CalendarCoverageError);
    EXPECT_EQ(snapshot.is_business_day(D("2025-12-31")).error().code, ErrorCode::CalendarCoverageError);
}

TEST(ShippedBusiness, UkBankHolidaysEnglandAndWales) {
    const auto cal = load_business("UK_EW");
    EXPECT_TRUE(*cal.is_business_day(D("2026-12-24")));
    EXPECT_FALSE(*cal.is_business_day(D("2022-09-19")));  // State Funeral of Queen Elizabeth II

    const auto snapshot = load_business("UK_EW", kSnapshot);
    // gov.uk: Boxing Day 2026 falls on a Saturday, the substitute day is Monday 28 December.
    EXPECT_FALSE(*snapshot.is_business_day(D("2026-12-28")));
    EXPECT_FALSE(*snapshot.is_business_day(D("2026-12-25")));
    EXPECT_EQ(snapshot.holidays().size(), 75U);
    EXPECT_EQ(snapshot.is_business_day(D("2020-12-25")).error().code, ErrorCode::CalendarCoverageError);
}

// Check the CSV before the loaders sort it. Different release kinds can overlap.
void check_dates(const char* kind, const char* id, const char* column) {
    const auto text = io::read_file(kData / "calendars" / kind / (std::string(id) + ".csv"));
    ASSERT_TRUE(text.has_value()) << text.error().what();
    const auto csv = io::parse_csv(*text, id);
    ASSERT_TRUE(csv.has_value()) << csv.error().what();
    const int index = csv->column(column);
    ASSERT_GE(index, 0);
    ASSERT_FALSE(csv->rows.empty());
    const auto col = static_cast<std::size_t>(index);
    const int release = csv->column("release");
    std::map<std::string, std::string> previous;
    for (std::size_t i = 0; i < csv->rows.size(); ++i) {
        const auto& row = csv->rows[i];
        auto& last = previous[release < 0 ? "" : row[static_cast<std::size_t>(release)]];
        if (release < 0) {
            EXPECT_LT(last, row[col]) << "line " << csv->line_numbers[i];
        } else {
            EXPECT_LE(last, row[col]) << "line " << csv->line_numbers[i];
        }
        last = row[col];
    }
}

TEST(ShippedBusiness, DataDirectoryLoadsAllCalendars) {
    // A data directory made of the shipped calendars alone, so the check does not depend on the
    // state of the other data files.
    const auto dir = std::filesystem::temp_directory_path() / "iice_calendar_test_data";
    std::filesystem::remove_all(dir);
    for (const char* sub : {"indices", "conventions", "instruments"}) std::filesystem::create_directories(dir / sub);
    std::filesystem::copy(kData / "calendars", dir / "calendars", std::filesystem::copy_options::recursive);
    auto data = io::load_data_dir(dir);
    ASSERT_TRUE(data.has_value()) << data.error().what();
    std::filesystem::remove_all(dir);
    // Update this date and the snapshot together, including for official corrections to past events.
    const auto as_of = D("2026-12-24");
    for (const char* id : {"TARGET2", "US_FED", "US_SIFMA", "UK_EW"}) {
        SCOPED_TRACE(id);
        const auto* cal = data->calendars.find(CalendarId(id));
        ASSERT_NE(cal, nullptr);
        const auto snapshot = load_business(id, kSnapshot);
        EXPECT_LE(cal->coverage_from(), snapshot.coverage_from());
        EXPECT_GE(cal->coverage_to(), snapshot.coverage_to());
        check_dates("business", id, "date");
        std::map<int, int> missing;
        for (const auto& [date, name] : snapshot.holidays()) {
            ++missing[date.year()];
            if (date <= as_of) {
                EXPECT_TRUE(cal->holidays().contains(date)) << date.to_string() << " " << name;
            }
        }
        for (const auto& [date, name] : cal->holidays()) {
            --missing[date.year()];
            if (date >= snapshot.coverage_from() && date <= as_of) {
                EXPECT_TRUE(snapshot.holidays().contains(date)) << date.to_string() << " " << name;
            }
        }
        for (const auto& [year, count] : missing) {
            EXPECT_LE(count, 0) << year;
        }
    }
    // The generators write Eurostat and ONS in UTC, INSEE and Statistics Bureau in local time.
    constexpr std::pair<const char*, const char*> zones[] = {
        {"HICPXT_EA", "UTC"}, {"UKRPI", "UTC"}, {"UKCPIH", "UTC"},
        {"FRCPI_XT", "Europe/Paris"}, {"JPCPI_XFF", "Asia/Tokyo"},
    };
    for (const auto& [id, zone] : zones) {
        SCOPED_TRACE(id);
        const auto* cal = data->publications.find(IndexId(id));
        ASSERT_NE(cal, nullptr);
        const auto snapshot = load_publication(id, kSnapshot);
        EXPECT_LE(cal->coverage_from(), snapshot.coverage_from());
        EXPECT_GE(cal->coverage_to(), snapshot.coverage_to());
        check_dates("publication", id, "release_date");
        for (const auto& row : cal->rows()) {
            EXPECT_EQ(row.tz, zone) << row.ref_month.to_string();
            // A wrong year on the last release has no later row to catch it.
            EXPECT_LE(Month::of(row.release_date), row.ref_month.plus_months(12)) << row.release_date.to_string();
            if (row.kind == ReleaseKind::Final) continue;
            const auto final = cal->release(row.ref_month, ReleaseKind::Final);
            if (!final) continue;
            SCOPED_TRACE(row.ref_month.to_string());
            EXPECT_LE(row.release_date, final->release_date);
            if (row.release_date == final->release_date && !row.release_time.empty() && !final->release_time.empty()) {
                EXPECT_LE(row.release_time, final->release_time);
            }
        }
        if (cal->index().str() == "HICPXT_EA") {
            for (auto m = cal->coverage_from(); m <= cal->coverage_to(); m = m.plus_months(1)) {
                EXPECT_TRUE(cal->release(m, ReleaseKind::Flash).has_value()) << m.to_string();
                EXPECT_TRUE(cal->release(m, ReleaseKind::Final).has_value()) << m.to_string();
            }
        }
        for (const auto& row : snapshot.rows()) {
            SCOPED_TRACE(row.ref_month.to_string());
            const auto actual = cal->release(row.ref_month, row.kind);
            ASSERT_TRUE(actual.has_value()) << actual.error().what();
            if (row.release_date > as_of) continue;
            EXPECT_EQ(actual->release_date, row.release_date);
            if (!row.release_time.empty()) {
                EXPECT_EQ(actual->release_time, row.release_time);
            }
            EXPECT_EQ(actual->status, ReleaseStatus::Published);
        }
    }
    EXPECT_EQ(data->publications.find(IndexId("USCPI_U_NSA")), nullptr);
}

}  // namespace
