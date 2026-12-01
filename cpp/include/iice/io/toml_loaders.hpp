#pragma once

#include <filesystem>
#include <map>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "iice/calendars/business_calendar.hpp"
#include "iice/calendars/publication_calendar.hpp"
#include "iice/conventions/convention.hpp"
#include "iice/core/expected.hpp"
#include "iice/fixings/fixing_store.hpp"
#include "iice/index/index_definition.hpp"
#include "iice/instruments/instrument.hpp"

namespace iice::io {

// Each parser takes the file contents and an `origin` (path) used in error
// payloads. Malformed input fails with DataFormat naming the file and key.

// data/fixings/<INDEX>.csv (SPEC §4.3, columns
// index_id,ref_month,base,value,vintage,revision,publisher,published_on,source_key,retrieved_on).
Expected<std::vector<Fixing>> parse_fixings_csv(std::string_view text, std::string_view origin);

// data/indices/*.toml (SPEC §4.2).
Expected<IndexDefinition> parse_index_toml(std::string_view text, std::string_view origin);

// data/conventions/*.toml (SPEC §4.4). Every field is {value, source, status}.
Expected<Convention> parse_convention_toml(std::string_view text, std::string_view origin);

// data/instruments/*.toml (SPEC §4.5).
Expected<Instrument> parse_instrument_toml(std::string_view text, std::string_view origin);

// data/sources.toml: one table per source key. Returns key -> flattened fields.
Expected<std::map<std::string, std::map<std::string, std::string>>> parse_sources_toml(std::string_view text,
                                                                                         std::string_view origin);

// data/calendars/business/<CAL>.csv: header comment "# coverage: YYYY-MM-DD..YYYY-MM-DD",
// optional "# weekend: 6,7", then date,name,source_key.
Expected<BusinessCalendar> parse_business_calendar_csv(std::string_view text, const CalendarId& id,
                                                       std::string_view origin);

// data/calendars/publication/<INDEX>.csv: header comment "# coverage: YYYY-MM..YYYY-MM"
// (reference months), then index_id,ref_month,release,release_date,release_time,tz,status,source_key.
// Every row's index_id must equal `index`.
Expected<PublicationCalendar> parse_publication_calendar_csv(std::string_view text, const IndexId& index,
                                                             std::string_view origin);

// One golden row (data/golden/<issuer>/*.csv).
struct GoldenRow {
    std::string issuer;
    InstrumentId instrument;
    Date date;
    std::string quantity;  // ref_index | index_ratio
    std::string expected;
    // Base of the fixings the issuer published this row under; empty when the
    // issuer publishes in a single base. Passed to QueryOptions::base.
    std::optional<BaseId> base;
    SourceKey source;
    int line = 0;
};
Expected<std::vector<GoldenRow>> parse_golden_csv(std::string_view text, std::string_view origin);

// Reads a whole file; IoError if it cannot be opened.
Expected<std::string> read_file(const std::filesystem::path& path);

}  // namespace iice::io
