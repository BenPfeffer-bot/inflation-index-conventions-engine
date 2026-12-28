#include "iice/io/toml_loaders.hpp"

#include <algorithm>
#include <cctype>
#include <fstream>
#include <initializer_list>
#include <sstream>

#define TOML_EXCEPTIONS 0
#include <toml++/toml.hpp>

#include "iice/io/csv.hpp"

namespace iice::io {

namespace {

Error data_error(std::string_view origin, const std::string& key, const std::string& why) {
    Error e(ErrorCode::DataFormat, why);
    e.with("file", std::string(origin));
    if (!key.empty()) e.with("key", key);
    return e;
}

Expected<toml::table> parse_toml(std::string_view text, std::string_view origin) {
    toml::parse_result result = toml::parse(text, origin);
    if (!result) {
        const auto& err = result.error();
        std::ostringstream where;
        where << err.source().begin;
        return make_error(data_error(origin, "", "TOML syntax error: " + std::string(err.description()))
                              .with("position", where.str()));
    }
    return std::move(result).table();
}

Expected<std::string> req_string(const toml::table& t, std::string_view key, std::string_view origin,
                                 const std::string& path) {
    const toml::node* n = t.get(key);
    if (!n) return make_error(data_error(origin, path, "missing required key"));
    if (auto s = n->value<std::string>()) return *s;
    return make_error(data_error(origin, path, "expected a string"));
}

std::optional<std::string> opt_string(const toml::table& t, std::string_view key) {
    if (const toml::node* n = t.get(key)) {
        if (auto s = n->value<std::string>()) return *s;
    }
    return std::nullopt;
}

// Any key of `t` outside `allowed` is a DataFormat error naming it: the
// schemas are closed, nothing is ignored silently.
Expected<void> check_keys(const toml::table& t, std::initializer_list<std::string_view> allowed,
                          std::string_view origin, const std::string& path) {
    for (const auto& [k, node] : t) {
        (void)node;
        bool ok = false;
        for (const auto a : allowed) {
            if (k.str() == a) {
                ok = true;
                break;
            }
        }
        if (!ok) {
            const std::string key = path.empty() ? std::string(k.str()) : path + "." + std::string(k.str());
            std::string expected;
            for (const auto a : allowed) {
                if (!expected.empty()) expected += "|";
                expected += a;
            }
            return make_error(data_error(origin, key, "unknown key '" + std::string(k.str()) + "' (expected " + expected + ")"));
        }
    }
    return {};
}

// A date written either as a TOML local date (2026-03-02) or as a string.
Expected<Date> node_date(const toml::node& n, std::string_view origin, const std::string& path) {
    if (const auto* d = n.as_date()) {
        const toml::date v = d->get();
        auto r = Date::make(v.year, v.month, v.day);
        if (!r) return make_error(data_error(origin, path, "invalid date"));
        return r;
    }
    if (auto s = n.value<std::string>()) {
        auto r = Date::parse(*s);
        if (!r) return make_error(data_error(origin, path, "invalid date, expected YYYY-MM-DD: " + *s));
        return r;
    }
    return make_error(data_error(origin, path, "expected a date"));
}

Expected<std::optional<Date>> opt_date(const toml::table& t, std::string_view key, std::string_view origin,
                                       const std::string& path) {
    const toml::node* n = t.get(key);
    if (!n) return std::optional<Date>{};
    if (auto s = n->value<std::string>(); s && s->empty()) return std::optional<Date>{};
    IICE_TRY(const Date d, node_date(*n, origin, path));
    return std::optional<Date>{d};
}

// Decimal values must be strings (ADR-0002): a TOML float has already lost the
// published representation.
Expected<Decimal> node_decimal(const toml::node& n, std::string_view origin, const std::string& path) {
    if (auto s = n.value_exact<std::string>()) {
        auto d = Decimal::parse(*s);
        if (!d) return make_error(data_error(origin, path, "invalid decimal string: " + *s));
        return d;
    }
    if (n.is_floating_point() || n.is_integer()) {
        return make_error(data_error(origin, path, "decimal values must be quoted strings, not TOML numbers (ADR-0002)"));
    }
    return make_error(data_error(origin, path, "expected a decimal string"));
}

std::string node_repr(const toml::node& n) {
    std::ostringstream os;
    if (const auto* s = n.as_string()) {
        os << s->get();
    } else if (const auto* t = n.as_table()) {
        os << toml::toml_formatter{*t, toml::format_flags::none};
    } else if (const auto* a = n.as_array()) {
        os << toml::toml_formatter{*a, toml::format_flags::none};
    } else {
        n.visit([&](const auto& v) { os << v; });
    }
    std::string out = os.str();
    // Collapse the formatter's line breaks into one line for the trace.
    for (auto& c : out) {
        if (c == '\n') c = ' ';
    }
    return out;
}

// ---- convention fields -------------------------------------------------

struct RawField {
    const toml::table* table = nullptr;
    const toml::node* value = nullptr;
    FieldMeta meta;
    std::string repr;
};

Expected<RawField> conv_field(const toml::table& root, std::string_view key, std::string_view origin, bool required) {
    const std::string k(key);
    const toml::node* n = root.get(key);
    if (!n) {
        if (required) return make_error(data_error(origin, k, "missing required convention field"));
        return RawField{};
    }
    const toml::table* t = n->as_table();
    if (!t) return make_error(data_error(origin, k, "convention field must be a table {value, source, status}"));
    if (key == "rebasing_rule") {
        IICE_TRY_VOID(check_keys(*t, {"value", "source", "status", "extract", "note", "switches"}, origin, k));
    } else {
        IICE_TRY_VOID(check_keys(*t, {"value", "source", "status", "extract", "note"}, origin, k));
    }
    RawField f;
    f.table = t;
    f.value = t->get("value");
    if (!f.value) return make_error(data_error(origin, k + ".value", "missing value"));
    IICE_TRY(const std::string source, req_string(*t, "source", origin, k + ".source"));
    IICE_TRY(const std::string status, req_string(*t, "status", origin, k + ".status"));
    if (status != "VERIFIED" && status != "UNVERIFIED") {
        return make_error(data_error(origin, k + ".status", "status must be VERIFIED or UNVERIFIED, got " + status));
    }
    if (source.empty()) return make_error(data_error(origin, k + ".source", "empty source key"));
    f.meta = FieldMeta{SourceKey(source), status, {}, {}};
    for (const char* doc : {"extract", "note"}) {
        if (const toml::node* d = t->get(doc)) {
            auto v = d->value_exact<std::string>();
            if (!v) return make_error(data_error(origin, k + "." + doc, "expected a string"));
            (std::string_view(doc) == "extract" ? f.meta.extract : f.meta.note) = *v;
        }
    }
    f.repr = node_repr(*f.value);
    return f;
}

template <class T>
Field<T> make_field(const RawField& r, T v) {
    return Field<T>{std::move(v), r.meta, r.repr};
}

Expected<std::string> field_string(const RawField& r, std::string_view origin, const std::string& key) {
    if (auto s = r.value->value_exact<std::string>()) return *s;
    return make_error(data_error(origin, key + ".value", "expected a string"));
}

Expected<int> field_int(const RawField& r, std::string_view origin, const std::string& key) {
    if (auto v = r.value->value_exact<std::int64_t>()) {
        if (*v < -1000 || *v > 1000) return make_error(data_error(origin, key + ".value", "integer out of range"));
        return static_cast<int>(*v);
    }
    return make_error(data_error(origin, key + ".value", "expected an integer"));
}

Expected<RoundingChain> field_rounding(const RawField& r, std::string_view origin, const std::string& key) {
    const toml::array* a = r.value->as_array();
    if (!a) return make_error(data_error(origin, key + ".value", "rounding must be an array of {decimals, mode}"));
    RoundingChain chain;
    for (std::size_t i = 0; i < a->size(); ++i) {
        const std::string p = key + ".value[" + std::to_string(i) + "]";
        const toml::table* t = a->get(i)->as_table();
        if (!t) return make_error(data_error(origin, p, "rounding step must be a table {decimals, mode}"));
        const auto dec = t->get("decimals") ? t->get("decimals")->value_exact<std::int64_t>() : std::nullopt;
        if (!dec || *dec < 0 || *dec > Decimal::kMaxScale) {
            return make_error(data_error(origin, p + ".decimals", "decimals must be an integer in [0, 18]"));
        }
        IICE_TRY(const std::string mode_s, req_string(*t, "mode", origin, p + ".mode"));
        auto mode = parse_rounding_mode(mode_s);
        if (!mode) return make_error(data_error(origin, p + ".mode", mode.error().message + ": " + mode_s));
        chain.push_back(RoundingRule{static_cast<int>(*dec), *mode});
    }
    if (chain.empty()) return make_error(data_error(origin, key + ".value", "empty rounding chain"));
    return chain;
}

Expected<RebasingRule> field_rebasing(const RawField& r, std::string_view origin, const std::string& key) {
    IICE_TRY(std::string method, field_string(r, origin, key));
    if (method != "published_base_index" && method != "rescale_by_link_month" && method != "none") {
        return make_error(data_error(origin, key + ".value",
                                     "unknown rebasing rule (expected published_base_index|rescale_by_link_month|none): " +
                                         method));
    }
    RebasingRule rule{method, {}};
    if (const toml::node* sw = r.table->get("switches")) {
        const toml::array* a = sw->as_array();
        if (!a) return make_error(data_error(origin, key + ".switches", "switches must be an array of tables"));
        for (std::size_t i = 0; i < a->size(); ++i) {
            const std::string p = key + ".switches[" + std::to_string(i) + "]";
            const toml::table* t = a->get(i)->as_table();
            if (!t) return make_error(data_error(origin, p, "switch must be a table {from_base, to_base, effective_from}"));
            IICE_TRY_VOID(check_keys(*t, {"from_base", "to_base", "effective_from", "source"}, origin, p));
            IICE_TRY(const std::string from, req_string(*t, "from_base", origin, p + ".from_base"));
            IICE_TRY(const std::string to, req_string(*t, "to_base", origin, p + ".to_base"));
            const toml::node* eff = t->get("effective_from");
            if (!eff) return make_error(data_error(origin, p + ".effective_from", "missing required key"));
            IICE_TRY(const Date d, node_date(*eff, origin, p + ".effective_from"));
            for (const auto& s : rule.switches) {
                if (s.effective_from == d) {
                    return make_error(data_error(origin, p + ".effective_from", "two switches on " + d.to_string()));
                }
            }
            std::optional<SourceKey> source;
            if (t->get("source")) {
                IICE_TRY(const std::string s, req_string(*t, "source", origin, p + ".source"));
                if (s.empty()) return make_error(data_error(origin, p + ".source", "empty source key"));
                source = SourceKey(s);
            }
            rule.switches.push_back(BaseSwitch{BaseId(from), BaseId(to), d, std::move(source)});
        }
    }
    if (method == "none" && !rule.switches.empty()) {
        return make_error(data_error(origin, key + ".switches", "switches not allowed when the rebasing rule is 'none'"));
    }
    if (method == "rescale_by_link_month" && rule.switches.empty()) {
        return make_error(data_error(origin, key + ".switches", "rescale_by_link_month needs at least one switch"));
    }
    // published_base_index with no switches is allowed: a single-base instrument set; the base comes
    // from the instrument.
    return rule;
}

}  // namespace

// ---- files ---------------------------------------------------------------

Expected<std::string> read_file(const std::filesystem::path& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        return make_error(Error(ErrorCode::IoError, "cannot open file").with("file", path.string()));
    }
    std::ostringstream ss;
    ss << in.rdbuf();
    return ss.str();
}

// published_on is a date or a UTC instant YYYY-MM-DDTHH:MM:SSZ (ADR-0026).
// Anything else is returned whole, so that Date::parse rejects it.
static std::string utc_instant_date(const std::string& s) {
    if (s.size() != 20 || s[10] != 'T' || s[13] != ':' || s[16] != ':' || s[19] != 'Z') return s;
    for (int i : {11, 12, 14, 15, 17, 18}) {
        if (!std::isdigit(static_cast<unsigned char>(s[static_cast<std::size_t>(i)]))) return s;
    }
    if (s.substr(11, 2) > "23" || s.substr(14, 2) > "59" || s.substr(17, 2) > "59") return s;
    return s.substr(0, 10);
}

Expected<std::vector<Fixing>> parse_fixings_csv(std::string_view text, std::string_view origin) {
    IICE_TRY(const CsvTable t, parse_csv(text, origin));
    static const char* const cols[] = {"index_id", "ref_month", "base", "value", "vintage",
                                       "revision", "publisher", "published_on", "source_key", "retrieved_on"};
    int idx[10];
    for (int c = 0; c < 10; ++c) {
        idx[c] = t.column(cols[c]);
        if (idx[c] < 0) return make_error(data_error(origin, cols[c], "missing fixing column"));
    }
    if (t.header.size() != 10) {
        for (const auto& h : t.header) {
            if (std::find(std::begin(cols), std::end(cols), h) == std::end(cols)) {
                return make_error(data_error(origin, h, "unknown fixing column"));
            }
        }
        return make_error(data_error(origin, "", "duplicate fixing column"));
    }
    std::vector<Fixing> out;
    out.reserve(t.rows.size());
    for (std::size_t r = 0; r < t.rows.size(); ++r) {
        const auto& row = t.rows[r];
        const int line = t.line_numbers[r];
        auto err = [&](const char* col, const std::string& why) {
            return make_error(data_error(origin, col, why).with("line", std::to_string(line)));
        };
        auto cell = [&](int c) -> const std::string& { return row[static_cast<std::size_t>(idx[c])]; };
        Fixing f;
        if (cell(0).empty()) return err("index_id", "empty index_id");
        f.index = IndexId(cell(0));
        auto m = Month::parse(cell(1));
        if (!m) return err("ref_month", "invalid ref_month: " + cell(1));
        f.ref_month = *m;
        if (cell(2).empty()) return err("base", "empty base");
        f.base = BaseId(cell(2));
        auto v = Decimal::parse(cell(3));
        if (!v) return err("value", "invalid value: " + cell(3));
        f.value = *v;
        f.published = cell(3);
        auto vin = parse_vintage(cell(4));
        if (!vin) return err("vintage", vin.error().message + ": " + cell(4));
        f.vintage = *vin;
        const std::string& rev = cell(5);
        if (rev.empty() || rev.size() > 6 || rev.find_first_not_of("0123456789") != std::string::npos) {
            return err("revision", "revision must be a non-negative integer: " + rev);
        }
        f.revision = std::stoi(rev);
        f.publisher = cell(6);
        if (f.publisher.empty()) return err("publisher", "empty publisher");
        if (!cell(7).empty()) {
            const auto date = utc_instant_date(cell(7));
            auto d = Date::parse(date);
            if (!d) return err("published_on", "invalid published_on: " + cell(7));
            f.published_on = *d;
            if (date != cell(7)) f.published_at = cell(7);
        }
        if (cell(8).empty()) return err("source_key", "empty source_key");
        f.source = SourceKey(cell(8));
        if (!cell(9).empty()) {
            auto d = Date::parse(cell(9));
            if (!d) return err("retrieved_on", "invalid retrieved_on: " + cell(9));
            f.retrieved_on = *d;
        }
        out.push_back(std::move(f));
    }
    return out;
}

Expected<IndexDefinition> parse_index_toml(std::string_view text, std::string_view origin) {
    IICE_TRY(const toml::table root, parse_toml(text, origin));
    IICE_TRY_VOID(check_keys(root,
                             {"id", "name", "publisher", "series", "published_decimals", "current_base", "in_flash",
                              "bases", "rebasings"},
                             origin, ""));
    IndexDefinition def;
    IICE_TRY(const std::string id, req_string(root, "id", origin, "id"));
    def.id = IndexId(id);
    def.name = opt_string(root, "name").value_or("");
    def.publisher = opt_string(root, "publisher").value_or("");
    if (const toml::node* n = root.get("published_decimals")) {
        auto v = n->value_exact<std::int64_t>();
        if (!v || *v < 0 || *v > Decimal::kMaxScale) {
            return make_error(data_error(origin, "published_decimals", "expected an integer in [0, 18]"));
        }
        def.published_decimals = static_cast<int>(*v);
    }
    def.current_base = BaseId(opt_string(root, "current_base").value_or(""));
    if (const toml::node* n = root.get("bases")) {
        const toml::array* a = n->as_array();
        if (!a) return make_error(data_error(origin, "bases", "expected an array of tables"));
        for (std::size_t i = 0; i < a->size(); ++i) {
            const std::string p = "bases[" + std::to_string(i) + "]";
            const toml::table* t = a->get(i)->as_table();
            if (!t) return make_error(data_error(origin, p, "expected a table"));
            IICE_TRY_VOID(check_keys(*t, {"id", "series_key", "valid_from_ref_month"}, origin, p));
            IICE_TRY(const std::string bid, req_string(*t, "id", origin, p + ".id"));
            IndexBase b{BaseId(bid), std::nullopt, opt_string(*t, "series_key").value_or("")};
            if (auto vf = opt_string(*t, "valid_from_ref_month")) {
                auto m = Month::parse(*vf);
                if (!m) return make_error(data_error(origin, p + ".valid_from_ref_month", "expected YYYY-MM"));
                b.valid_from_ref_month = *m;
            }
            def.bases.push_back(std::move(b));
        }
    }
    if (def.bases.empty()) return make_error(data_error(origin, "bases", "an index needs at least one base"));
    if (def.current_base.empty()) def.current_base = def.bases.back().id;
    if (!def.has_base(def.current_base)) {
        return make_error(data_error(origin, "current_base",
                                     "current_base " + def.current_base.str() + " is not a base of the index"));
    }
    if (const toml::node* n = root.get("rebasings")) {
        const toml::array* a = n->as_array();
        if (!a) return make_error(data_error(origin, "rebasings", "expected an array of tables"));
        for (std::size_t i = 0; i < a->size(); ++i) {
            const std::string p = "rebasings[" + std::to_string(i) + "]";
            const toml::table* t = a->get(i)->as_table();
            if (!t) return make_error(data_error(origin, p, "expected a table"));
            IICE_TRY_VOID(check_keys(*t, {"from_base", "to_base", "link_month", "old_value", "new_value", "source"},
                                     origin, p));
            IICE_TRY(const std::string from, req_string(*t, "from_base", origin, p + ".from_base"));
            IICE_TRY(const std::string to, req_string(*t, "to_base", origin, p + ".to_base"));
            IICE_TRY(const std::string link, req_string(*t, "link_month", origin, p + ".link_month"));
            auto lm = Month::parse(link);
            if (!lm) return make_error(data_error(origin, p + ".link_month", "expected YYYY-MM"));
            const toml::node* ov = t->get("old_value");
            const toml::node* nv = t->get("new_value");
            if (!ov) return make_error(data_error(origin, p + ".old_value", "missing required key"));
            if (!nv) return make_error(data_error(origin, p + ".new_value", "missing required key"));
            IICE_TRY(const Decimal old_v, node_decimal(*ov, origin, p + ".old_value"));
            IICE_TRY(const Decimal new_v, node_decimal(*nv, origin, p + ".new_value"));
            IICE_TRY(const std::string src, req_string(*t, "source", origin, p + ".source"));
            for (const std::string& b : {from, to}) {
                if (!def.has_base(BaseId(b))) {
                    return make_error(data_error(origin, p, "base " + b + " is not a base of the index"));
                }
            }
            for (const auto& r : def.rebasings) {
                if (r.from_base == BaseId(from)) {
                    return make_error(data_error(origin, p + ".from_base", "two rebasings from base " + from));
                }
            }
            def.rebasings.push_back(Rebasing{BaseId(from), BaseId(to), *lm, old_v, new_v, SourceKey(src)});
        }
    }
    return def;
}

Expected<Convention> parse_convention_toml(std::string_view text, std::string_view origin) {
    IICE_TRY(const toml::table root, parse_toml(text, origin));
    Convention c;
    IICE_TRY(const std::string id, req_string(root, "id", origin, "id"));
    c.id = ConventionId(id);
    c.kind = opt_string(root, "kind").value_or("bond");
    if (c.kind != "bond") {
        return make_error(data_error(origin, "kind", "kind must be bond, got " + c.kind));
    }

    // Closed schema (shared contract): an unknown top-level key is an error.
    IICE_TRY_VOID(check_keys(root,
                             {"id", "kind", "index", "lag_months", "interpolation", "anchor_day",
                              "interpolation_daycount", "ref_index_rounding", "index_ratio_rounding", "ratio_inputs",
                              "deflation_floor", "fixing_policy", "rebasing_rule", "missing_fixing",
                              "accepts_substitutes", "coupon_floor"},
                             origin, ""));
    // Record every field's provenance.
    for (const auto& [k, node] : root) {
        if (k.str() == "id" || k.str() == "kind") continue;
        IICE_TRY(const RawField rf, conv_field(root, k.str(), origin, true));
        c.field_meta[std::string(k.str())] = rf.meta;
        c.field_repr[std::string(k.str())] = rf.repr;
    }

    {
        IICE_TRY(const RawField r, conv_field(root, "index", origin, true));
        IICE_TRY(const std::string v, field_string(r, origin, "index"));
        c.index = make_field(r, IndexId(v));
    }
    {
        IICE_TRY(const RawField r, conv_field(root, "lag_months", origin, true));
        IICE_TRY(const int v, field_int(r, origin, "lag_months"));
        if (v < 0 || v > 24) return make_error(data_error(origin, "lag_months.value", "lag must be in [0, 24]"));
        c.lag_months = make_field(r, v);
    }
    {
        IICE_TRY(const RawField r, conv_field(root, "interpolation", origin, true));
        IICE_TRY(const std::string v, field_string(r, origin, "interpolation"));
        Interpolation interp{};
        if (v == "daily_linear") {
            interp = Interpolation::DailyLinear;
        } else if (v == "flat_monthly") {
            interp = Interpolation::FlatMonthly;
        } else {
            return make_error(data_error(origin, "interpolation.value",
                                         "unknown interpolation (expected daily_linear|flat_monthly): " + v));
        }
        c.interpolation = make_field(r, interp);
    }
    {
        IICE_TRY(const RawField r, conv_field(root, "anchor_day", origin, true));
        IICE_TRY(const int v, field_int(r, origin, "anchor_day"));
        if (v < 1 || v > 28) return make_error(data_error(origin, "anchor_day.value", "anchor day must be in [1, 28]"));
        c.anchor_day = make_field(r, v);
    }
    {
        IICE_TRY(const RawField r, conv_field(root, "interpolation_daycount", origin, true));
        IICE_TRY(const std::string v, field_string(r, origin, "interpolation_daycount"));
        if (v != "actual_days_between_anchors") {
            return make_error(data_error(origin, "interpolation_daycount.value",
                                         "unknown interpolation_daycount (expected actual_days_between_anchors): " + v));
        }
        c.interpolation_daycount = make_field(r, v);
    }
    {
        IICE_TRY(const RawField r, conv_field(root, "ref_index_rounding", origin, true));
        IICE_TRY(RoundingChain v, field_rounding(r, origin, "ref_index_rounding"));
        c.ref_index_rounding = make_field(r, std::move(v));
    }
    {
        IICE_TRY(const RawField r, conv_field(root, "index_ratio_rounding", origin, c.kind == "bond"));
        if (r.value) {
            IICE_TRY(RoundingChain v, field_rounding(r, origin, "index_ratio_rounding"));
            c.index_ratio_rounding = make_field(r, std::move(v));
        }
    }
    {
        IICE_TRY(const RawField r, conv_field(root, "ratio_inputs", origin, c.kind == "bond"));
        if (r.value) {
            IICE_TRY(const std::string v, field_string(r, origin, "ratio_inputs"));
            if (v == "rounded_ref") {
                c.ratio_inputs = make_field(r, RatioInputs::RoundedRef);
            } else if (v == "raw_ref") {
                c.ratio_inputs = make_field(r, RatioInputs::RawRef);
            } else {
                return make_error(data_error(origin, "ratio_inputs.value",
                                             "unknown ratio_inputs (expected rounded_ref|raw_ref): " + v));
            }
        }
    }
    {
        IICE_TRY(const RawField r, conv_field(root, "deflation_floor", origin, c.kind == "bond"));
        if (r.value) {
            IICE_TRY(const std::string v, field_string(r, origin, "deflation_floor"));
            if (v == "none") {
                c.deflation_floor = make_field(r, DeflationFloor::None);
            } else if (v == "principal_at_maturity") {
                c.deflation_floor = make_field(r, DeflationFloor::PrincipalAtMaturity);
            } else {
                return make_error(data_error(origin, "deflation_floor.value",
                                             "unknown deflation_floor (expected none|principal_at_maturity): " + v));
            }
        }
    }
    {
        IICE_TRY(const RawField r, conv_field(root, "fixing_policy", origin, true));
        IICE_TRY(const std::string v, field_string(r, origin, "fixing_policy"));
        FixingPolicy p{};
        if (v == "FirstPublication") {
            p = FixingPolicy::FirstPublication;
        } else if (v == "Final") {
            p = FixingPolicy::Final;
        } else {
            return make_error(data_error(origin, "fixing_policy.value",
                                         "unknown fixing_policy (expected FirstPublication|Final): " + v));
        }
        c.fixing_policy = make_field(r, p);
    }
    {
        IICE_TRY(const RawField r, conv_field(root, "rebasing_rule", origin, true));
        IICE_TRY(RebasingRule v, field_rebasing(r, origin, "rebasing_rule"));
        c.rebasing_rule = make_field(r, std::move(v));
    }
    {
        IICE_TRY(const RawField r, conv_field(root, "missing_fixing", origin, true));
        IICE_TRY(const std::string v, field_string(r, origin, "missing_fixing"));
        if (v != "error") {
            return make_error(data_error(origin, "missing_fixing.value", "unknown missing_fixing (expected error): " + v));
        }
        c.missing_fixing = make_field(r, v);
    }
    {
        IICE_TRY(const RawField r, conv_field(root, "accepts_substitutes", origin, false));
        if (r.value) {
            const toml::array* a = r.value->as_array();
            if (!a) return make_error(data_error(origin, "accepts_substitutes.value", "expected an array of strings"));
            std::vector<std::string> pubs;
            for (std::size_t i = 0; i < a->size(); ++i) {
                auto s = a->get(i)->value_exact<std::string>();
                if (!s) return make_error(data_error(origin, "accepts_substitutes.value", "expected an array of strings"));
                pubs.push_back(*s);
            }
            c.accepts_substitutes = make_field(r, std::move(pubs));
        }
    }
    {
        IICE_TRY(const RawField r, conv_field(root, "coupon_floor", origin, false));
        if (r.value) {
            IICE_TRY(const std::string v, field_string(r, origin, "coupon_floor"));
            if (v == "none") {
                c.coupon_floor = make_field(r, CouponFloor::None);
            } else if (v == "coupon_floor") {
                c.coupon_floor = make_field(r, CouponFloor::CouponFloor);
            } else {
                return make_error(data_error(origin, "coupon_floor.value",
                                             "unknown coupon_floor (expected none|coupon_floor): " + v));
            }
        }
    }
    return c;
}

Expected<Instrument> parse_instrument_toml(std::string_view text, std::string_view origin) {
    IICE_TRY(const toml::table root, parse_toml(text, origin));
    IICE_TRY_VOID(check_keys(root,
                             {"id", "family", "dated_date", "maturity_date", "base_reference_index", "name",
                              "coupon_percent", "first_coupon_date", "issue_date", "source"},
                             origin, ""));
    Instrument ins;
    IICE_TRY(const std::string id, req_string(root, "id", origin, "id"));
    if (id.empty()) return make_error(data_error(origin, "id", "empty id"));
    ins.id = InstrumentId(id);
    IICE_TRY(const std::string family, req_string(root, "family", origin, "family"));
    ins.family = ConventionId(family);
    for (const char* key : {"dated_date", "maturity_date"}) {
        const toml::node* n = root.get(key);
        if (!n) return make_error(data_error(origin, key, "missing required key"));
        IICE_TRY(const Date d, node_date(*n, origin, key));
        (std::string_view(key) == "dated_date" ? ins.dated_date : ins.maturity_date) = d;
    }
    if (ins.maturity_date <= ins.dated_date) {
        return make_error(data_error(origin, "maturity_date", "maturity_date must be after dated_date"));
    }
    if (const toml::node* n = root.get("name")) {
        auto v = n->value_exact<std::string>();
        if (!v) return make_error(data_error(origin, "name", "expected a string"));
        ins.name = *v;
    }
    if (const toml::node* n = root.get("source")) {
        auto v = n->value_exact<std::string>();
        if (!v) return make_error(data_error(origin, "source", "expected a string"));
        ins.source = SourceKey(*v);
    }
    if (const toml::node* n = root.get("coupon_percent")) {
        IICE_TRY(const Decimal v, node_decimal(*n, origin, "coupon_percent"));
        ins.coupon_percent = v;
    }
    IICE_TRY(ins.first_coupon_date, opt_date(root, "first_coupon_date", origin, "first_coupon_date"));
    IICE_TRY(ins.issue_date, opt_date(root, "issue_date", origin, "issue_date"));

    const toml::node* bri = root.get("base_reference_index");
    if (!bri) return make_error(data_error(origin, "base_reference_index", "missing required key"));
    const toml::array* entries = bri->as_array();
    if (!entries) {
        return make_error(data_error(origin, "base_reference_index", "expected an array of {base, value, source}"));
    }
    if (entries->empty()) return make_error(data_error(origin, "base_reference_index", "empty list"));
    for (std::size_t i = 0; i < entries->size(); ++i) {
        const std::string p = "base_reference_index[" + std::to_string(i) + "]";
        const toml::table* t = entries->get(i)->as_table();
        if (!t) return make_error(data_error(origin, p, "expected a table {base, value, source}"));
        IICE_TRY_VOID(check_keys(*t, {"base", "value", "source"}, origin, p));
        IICE_TRY(const std::string base, req_string(*t, "base", origin, p + ".base"));
        const toml::node* v = t->get("value");
        if (!v) return make_error(data_error(origin, p + ".value", "missing required key"));
        IICE_TRY(const Decimal value, node_decimal(*v, origin, p + ".value"));
        IICE_TRY(const std::string source, req_string(*t, "source", origin, p + ".source"));
        for (const auto& existing : ins.base_reference_index) {
            if (existing.base.str() == base) {
                return make_error(data_error(origin, p + ".base", "duplicate base " + base));
            }
        }
        ins.base_reference_index.push_back(BaseReferenceIndex{BaseId(base), value, SourceKey(source)});
    }
    return ins;
}

Expected<std::map<std::string, std::map<std::string, std::string>>> parse_sources_toml(std::string_view text,
                                                                                         std::string_view origin) {
    IICE_TRY(const toml::table root, parse_toml(text, origin));
    std::map<std::string, std::map<std::string, std::string>> out;
    // Accept either top-level tables per key, or a [sources] / [[sources]] wrapper.
    auto add_table = [&](const std::string& key, const toml::table& t) {
        auto& fields = out[key];
        for (const auto& [k, v] : t) fields[std::string(k.str())] = node_repr(v);
    };
    for (const auto& [k, node] : root) {
        const std::string key(k.str());
        if (const toml::table* tbl = node.as_table()) {
            if (key == "sources") {
                for (const auto& [k2, n2] : *tbl) {
                    if (const toml::table* t2 = n2.as_table()) add_table(std::string(k2.str()), *t2);
                }
            } else {
                add_table(key, *tbl);
            }
        } else if (const toml::array* a = node.as_array(); a && key == "sources") {
            for (std::size_t i = 0; i < a->size(); ++i) {
                const toml::table* entry = a->get(i)->as_table();
                if (!entry) continue;
                auto skey = opt_string(*entry, "key");
                if (!skey) skey = opt_string(*entry, "id");
                if (!skey) {
                    return make_error(data_error(origin, "sources[" + std::to_string(i) + "]", "source entry without key"));
                }
                add_table(*skey, *entry);
            }
        }
    }
    return out;
}

Expected<BusinessCalendar> parse_business_calendar_csv(std::string_view text, const CalendarId& id,
                                                       std::string_view origin) {
    std::optional<Date> from, to;
    std::vector<unsigned> weekend{6, 7};
    for (const auto& [k, v] : csv_comment_fields(text)) {
        if (k == "coverage") {
            const auto dots = v.find("..");
            if (dots == std::string::npos) return make_error(data_error(origin, "coverage", "expected YYYY-MM-DD..YYYY-MM-DD"));
            auto a = Date::parse(v.substr(0, dots));
            auto b = Date::parse(v.substr(dots + 2));
            if (!a || !b) return make_error(data_error(origin, "coverage", "expected YYYY-MM-DD..YYYY-MM-DD"));
            from = *a;
            to = *b;
        } else if (k == "weekend") {
            weekend.clear();
            for (std::size_t start = 0;;) {
                const std::size_t comma = v.find(',', start);
                const std::string item = v.substr(start, comma == std::string::npos ? std::string::npos : comma - start);
                const auto a = item.find_first_not_of(' ');
                const auto b = item.find_last_not_of(' ');
                if (a == std::string::npos || a != b || item[a] < '1' || item[a] > '7') {
                    return make_error(data_error(origin, "weekend", "expected ISO weekday numbers, e.g. 6,7"));
                }
                weekend.push_back(static_cast<unsigned>(item[a] - '0'));
                if (comma == std::string::npos) break;
                start = comma + 1;
            }
        }
    }
    if (!from || !to) return make_error(data_error(origin, "coverage", "missing '# coverage: YYYY-MM-DD..YYYY-MM-DD' header"));
    IICE_TRY(const CsvTable t, parse_csv(text, origin));
    const int cd = t.column("date");
    const int cn = t.column("name");
    if (cd < 0) return make_error(data_error(origin, "date", "missing calendar column"));
    BusinessCalendar cal(id, *from, *to, weekend);
    for (std::size_t r = 0; r < t.rows.size(); ++r) {
        auto d = Date::parse(t.rows[r][static_cast<std::size_t>(cd)]);
        if (!d) return make_error(data_error(origin, "date", "invalid date").with("line", std::to_string(t.line_numbers[r])));
        cal.add_holiday(*d, cn >= 0 ? t.rows[r][static_cast<std::size_t>(cn)] : std::string());
    }
    return cal;
}

Expected<PublicationCalendar> parse_publication_calendar_csv(std::string_view text, const IndexId& index,
                                                             std::string_view origin) {
    std::optional<Month> from, to;
    for (const auto& [k, v] : csv_comment_fields(text)) {
        if (k != "coverage") continue;
        const auto dots = v.find("..");
        if (dots == std::string::npos) return make_error(data_error(origin, "coverage", "expected YYYY-MM..YYYY-MM"));
        auto a = Month::parse(v.substr(0, dots));
        auto b = Month::parse(v.substr(dots + 2));
        if (!a || !b || *b < *a) return make_error(data_error(origin, "coverage", "expected YYYY-MM..YYYY-MM"));
        from = *a;
        to = *b;
    }
    if (!from || !to) return make_error(data_error(origin, "coverage", "missing '# coverage: YYYY-MM..YYYY-MM' header"));
    IICE_TRY(const CsvTable t, parse_csv(text, origin));
    static const char* const cols[] = {"index_id", "ref_month", "release",     "release_date",
                                       "release_time", "tz",     "status",      "source_key"};
    int idx[8];
    for (int c = 0; c < 8; ++c) {
        idx[c] = t.column(cols[c]);
        if (idx[c] < 0) return make_error(data_error(origin, cols[c], "missing publication calendar column"));
    }
    PublicationCalendar cal(index, *from, *to);
    for (std::size_t r = 0; r < t.rows.size(); ++r) {
        const auto& row = t.rows[r];
        const std::string line = std::to_string(t.line_numbers[r]);
        auto cell = [&](int c) -> const std::string& { return row[static_cast<std::size_t>(idx[c])]; };
        if (cell(0) != index.str()) {
            return make_error(data_error(origin, "index_id", "row of index " + cell(0) + " in the calendar of " + index.str())
                                  .with("line", line));
        }
        auto m = Month::parse(cell(1));
        if (!m) return make_error(data_error(origin, "ref_month", "invalid month: " + cell(1)).with("line", line));
        auto kind = parse_release_kind(cell(2));
        if (!kind) return make_error(Error(kind.error()).with("file", std::string(origin)).with("line", line));
        auto d = Date::parse(cell(3));
        if (!d) return make_error(data_error(origin, "release_date", "invalid date: " + cell(3)).with("line", line));
        const std::string& time = cell(4);
        if (!time.empty()) {
            const bool ok = time.size() == 5 && time[2] == ':' && std::isdigit(static_cast<unsigned char>(time[0])) &&
                            std::isdigit(static_cast<unsigned char>(time[1])) &&
                            std::isdigit(static_cast<unsigned char>(time[3])) &&
                            std::isdigit(static_cast<unsigned char>(time[4])) && time.substr(0, 2) < "24" &&
                            time.substr(3, 2) < "60";
            if (!ok) return make_error(data_error(origin, "release_time", "expected HH:MM: " + time).with("line", line));
        }
        if (cell(5).empty()) return make_error(data_error(origin, "tz", "empty time zone").with("line", line));
        auto status = parse_release_status(cell(6));
        if (!status) return make_error(Error(status.error()).with("file", std::string(origin)).with("line", line));
        if (cell(7).empty()) return make_error(data_error(origin, "source_key", "empty source key").with("line", line));
        Release rel{index, *m, *kind, *d, time, cell(5), *status, SourceKey(cell(7))};
        auto added = cal.add(std::move(rel));
        if (!added) return make_error(Error(added.error()).with("file", std::string(origin)).with("line", line));
    }
    return cal;
}

Expected<std::vector<GoldenRow>> parse_golden_csv(std::string_view text, std::string_view origin) {
    IICE_TRY(const CsvTable t, parse_csv(text, origin));
    static const char* const cols[] = {"issuer", "instrument_id", "date", "quantity", "expected", "base", "source_key"};
    int idx[7];
    for (int c = 0; c < 7; ++c) {
        idx[c] = t.column(cols[c]);
        if (idx[c] < 0) return make_error(data_error(origin, cols[c], "missing golden column"));
    }
    if (t.header.size() != 7) {
        for (const auto& h : t.header) {
            if (std::find(std::begin(cols), std::end(cols), h) == std::end(cols)) {
                return make_error(data_error(origin, h, "unknown golden column"));
            }
        }
        return make_error(data_error(origin, "", "duplicate golden column"));
    }
    std::vector<GoldenRow> out;
    for (std::size_t r = 0; r < t.rows.size(); ++r) {
        const auto& row = t.rows[r];
        auto cell = [&](int c) -> const std::string& { return row[static_cast<std::size_t>(idx[c])]; };
        auto d = Date::parse(cell(2));
        if (!d) {
            return make_error(data_error(origin, "date", "invalid date: " + cell(2)).with("line", std::to_string(t.line_numbers[r])));
        }
        if (cell(3) != "ref_index" && cell(3) != "index_ratio") {
            return make_error(data_error(origin, "quantity", "quantity must be ref_index or index_ratio: " + cell(3))
                                  .with("line", std::to_string(t.line_numbers[r])));
        }
        if (cell(1).empty() || cell(4).empty()) {
            return make_error(data_error(origin, cell(1).empty() ? "instrument_id" : "expected", "empty cell")
                                  .with("line", std::to_string(t.line_numbers[r])));
        }
        GoldenRow g{cell(0), InstrumentId(cell(1)), *d, cell(3), cell(4), std::nullopt, SourceKey(cell(6)),
                    t.line_numbers[r]};
        if (!cell(5).empty()) g.base = BaseId(cell(5));
        out.push_back(std::move(g));
    }
    return out;
}

}  // namespace iice::io
