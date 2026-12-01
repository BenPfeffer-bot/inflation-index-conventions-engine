#pragma once

#include <filesystem>
#include <map>
#include <string>
#include <vector>

#include "iice/calendars/business_calendar.hpp"
#include "iice/calendars/publication_calendar.hpp"
#include "iice/conventions/convention.hpp"
#include "iice/core/expected.hpp"
#include "iice/fixings/fixing_store.hpp"
#include "iice/index/index_definition.hpp"
#include "iice/instruments/instrument.hpp"

namespace iice::io {

// Everything under a data directory (SPEC §3):
//   indices/*.toml, conventions/*.toml, instruments/*.toml, sources.toml,
//   fixings/*.csv, calendars/business/*.csv and
//   calendars/publication/*.csv (both optional).
struct DataSet {
    IndexRegistry indices;
    FixingStore fixings;
    ConventionRegistry conventions;
    InstrumentRegistry instruments;
    CalendarSet calendars;
    PublicationSet publications;
    std::map<std::string, std::map<std::string, std::string>> sources;
};

// Loads and cross-checks the directory: duplicate ids, instruments naming an
// unknown convention, conventions naming an unknown index and fixings for an
// unknown index all fail with DataFormat.
Expected<DataSet> load_data_dir(const std::filesystem::path& dir);

// Data-integrity problems that do not prevent loading: every source key used
// by a convention field, instrument, index rebasing or fixing row must exist
// in sources.toml. Returns one line per problem; empty means clean.
std::vector<std::string> check_source_keys(const DataSet& data);

}  // namespace iice::io
