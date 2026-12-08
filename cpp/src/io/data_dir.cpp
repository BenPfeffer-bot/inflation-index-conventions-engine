#include "iice/io/data_dir.hpp"

#include <algorithm>
#include <set>

#include "iice/io/toml_loaders.hpp"

namespace iice::io {

namespace fs = std::filesystem;

namespace {

// Regular files with the given extension, sorted by name for determinism.
std::vector<fs::path> list_files(const fs::path& dir, std::string_view ext) {
    std::vector<fs::path> out;
    std::error_code ec;
    if (!fs::is_directory(dir, ec)) return out;
    for (const auto& entry : fs::directory_iterator(dir, ec)) {
        if (entry.is_regular_file() && entry.path().extension() == ext) out.push_back(entry.path());
    }
    std::sort(out.begin(), out.end());
    return out;
}

Error dup(const std::string& what, const std::string& id, const fs::path& file) {
    return Error(ErrorCode::DataFormat, "duplicate " + what + " id").with("id", id).with("file", file.string());
}

Error unknown_base(const std::string& what, const IndexDefinition& def, const BaseId& base, const fs::path& file) {
    return Error(ErrorCode::DataFormat, what + " names base " + base.str() + ", which index " + def.id.str() + " does not have")
        .with("index", def.id.str())
        .with("base", base.str())
        .with("file", file.string());
}

}  // namespace

Expected<DataSet> load_data_dir(const fs::path& dir) {
    std::error_code ec;
    if (!fs::is_directory(dir, ec)) {
        return make_error(Error(ErrorCode::IoError, "data directory not found").with("path", dir.string()));
    }
    for (const char* sub : {"indices", "conventions", "instruments"}) {
        if (!fs::is_directory(dir / sub, ec)) {
            return make_error(Error(ErrorCode::IoError, std::string("not an iice data directory: no ") + sub + "/")
                                  .with("path", dir.string()));
        }
    }
    DataSet data;

    for (const auto& p : list_files(dir / "indices", ".toml")) {
        IICE_TRY(const std::string text, read_file(p));
        IICE_TRY(IndexDefinition def, parse_index_toml(text, p.string()));
        if (data.indices.find(def.id)) return make_error(dup("index", def.id.str(), p));
        data.indices.add(std::move(def));
    }
    for (const auto& p : list_files(dir / "conventions", ".toml")) {
        IICE_TRY(const std::string text, read_file(p));
        IICE_TRY(Convention c, parse_convention_toml(text, p.string()));
        if (data.conventions.find(c.id)) return make_error(dup("convention", c.id.str(), p));
        const IndexDefinition* def = data.indices.find(c.index.value);
        if (!def) {
            return make_error(Error(ErrorCode::DataFormat, "convention names an unknown index")
                                  .with("convention", c.id.str())
                                  .with("index", c.index.value.str())
                                  .with("file", p.string()));
        }
        for (const auto& s : c.rebasing_rule.value.switches) {
            for (const BaseId& b : {s.from_base, s.to_base}) {
                if (!def->has_base(b)) return make_error(unknown_base("convention switch", *def, b, p));
            }
        }
        data.conventions.add(std::move(c));
    }
    for (const auto& p : list_files(dir / "instruments", ".toml")) {
        IICE_TRY(const std::string text, read_file(p));
        IICE_TRY(Instrument ins, parse_instrument_toml(text, p.string()));
        if (data.instruments.find(ins.id)) return make_error(dup("instrument", ins.id.str(), p));
        const Convention* c = data.conventions.find(ins.family);
        if (!c) {
            return make_error(Error(ErrorCode::DataFormat, "instrument names an unknown convention")
                                  .with("instrument", ins.id.str())
                                  .with("family", ins.family.str())
                                  .with("file", p.string()));
        }
        const IndexDefinition& def = *data.indices.find(c->index.value);
        for (const auto& b : ins.base_reference_index) {
            if (!def.has_base(b.base)) return make_error(unknown_base("base_reference_index", def, b.base, p));
        }
        data.instruments.add(std::move(ins));
    }
    for (const auto& p : list_files(dir / "fixings", ".csv")) {
        IICE_TRY(const std::string text, read_file(p));
        IICE_TRY(std::vector<Fixing> rows, parse_fixings_csv(text, p.string()));
        for (auto& f : rows) {
            const IndexDefinition* def = data.indices.find(f.index);
            if (!def) {
                return make_error(Error(ErrorCode::DataFormat, "fixing for an unknown index")
                                      .with("index", f.index.str())
                                      .with("file", p.string()));
            }
            if (!def->has_base(f.base)) return make_error(unknown_base("fixing", *def, f.base, p));
            IICE_TRY_VOID(data.fixings.add(std::move(f)));
        }
    }
    // Source bibliography: data/sources.toml plus one file per family under data/sources/.
    // A key defined twice is an error, never a silent override.
    std::vector<fs::path> source_files;
    if (const fs::path main = dir / "sources.toml"; fs::exists(main, ec)) source_files.push_back(main);
    for (const auto& p : list_files(dir / "sources", ".toml")) source_files.push_back(p);
    for (const auto& p : source_files) {
        IICE_TRY(const std::string text, read_file(p));
        IICE_TRY(auto entries, parse_sources_toml(text, p.string()));
        for (auto& [key, entry] : entries) {
            if (data.sources.count(key)) {
                return make_error(Error(ErrorCode::DataFormat, "source key defined twice")
                                      .with("key", key)
                                      .with("file", p.string()));
            }
            data.sources.emplace(key, std::move(entry));
        }
    }
    for (const auto& p : list_files(dir / "calendars" / "business", ".csv")) {
        IICE_TRY(const std::string text, read_file(p));
        IICE_TRY(BusinessCalendar cal, parse_business_calendar_csv(text, CalendarId(p.stem().string()), p.string()));
        data.calendars.add(std::move(cal));
    }
    for (const auto& p : list_files(dir / "calendars" / "publication", ".csv")) {
        IICE_TRY(const std::string text, read_file(p));
        IICE_TRY(PublicationCalendar cal, parse_publication_calendar_csv(text, IndexId(p.stem().string()), p.string()));
        data.publications.add(std::move(cal));
    }
    return data;
}

std::vector<std::string> check_source_keys(const DataSet& data) {
    std::vector<std::string> problems;
    auto check = [&](const std::string& key, const std::string& where) {
        if (key.empty()) {
            problems.push_back(where + ": empty source key");
        } else if (!data.sources.count(key)) {
            problems.push_back(where + ": source key '" + key + "' not in the source bibliography (sources.toml, sources/*.toml)");
        }
    };
    for (const auto& [id, c] : data.conventions.all()) {
        for (const auto& [field, meta] : c.field_meta) check(meta.source.str(), "convention " + id + "." + field);
        for (const auto& s : c.rebasing_rule.value.switches) {
            if (s.source) check(s.source->str(), "convention " + id + ".rebasing_rule.switches[" + s.effective_from.to_string() + "]");
        }
    }
    for (const auto& [id, ins] : data.instruments.all()) {
        for (const auto& b : ins.base_reference_index) {
            check(b.source.str(), "instrument " + id + ".base_reference_index[" + b.base.str() + "]");
        }
    }
    for (const auto& [id, def] : data.indices.all()) {
        for (const auto& r : def.rebasings) check(r.source.str(), "index " + id + ".rebasings[" + r.link_month.to_string() + "]");
    }
    std::set<std::string> fixing_keys;
    data.fixings.for_each([&](const Fixing& f) { fixing_keys.insert(f.source.str()); });
    for (const auto& key : fixing_keys) check(key, "fixings source_key");
    return problems;
}

}  // namespace iice::io
