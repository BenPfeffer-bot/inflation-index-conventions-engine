// pybind11 module iice._core (SPEC §6.2). Values cross the boundary as
// decimal.Decimal built from the exact decimal string; C++ error values become
// Python exceptions named after their ErrorCode, subclasses of iice.Error,
// carrying the structured payload as attributes.

#include <pybind11/pybind11.h>
#include <pybind11/stl.h>
#include <pybind11/stl/filesystem.h>

#include <map>
#include <memory>
#include <optional>
#include <string>
#include <utility>
#include <vector>

#include "iice/calendars/business_calendar.hpp"
#include "iice/calendars/publication_calendar.hpp"
#include "iice/engine.hpp"
#include "iice/fixings/fixing_store.hpp"

namespace py = pybind11;
using namespace iice;

namespace {

// ---- exceptions ---------------------------------------------------------------

const ErrorCode kAllCodes[] = {
    ErrorCode::MissingFixing,       ErrorCode::UnverifiedConvention, ErrorCode::RebasingRuleMissing,
    ErrorCode::CalendarCoverageError, ErrorCode::UnknownInstrument,  ErrorCode::UnknownIndex,
    ErrorCode::UnknownConvention,   ErrorCode::UnknownCalendar,      ErrorCode::Overflow,
    ErrorCode::DivisionByZero,      ErrorCode::DataFormat,           ErrorCode::InvalidArgument,
    ErrorCode::IoError,             ErrorCode::OutsideInstrumentLife,
};

// Exception classes live for the whole process (module objects are never unloaded).
PyObject* g_base_error = nullptr;
std::map<ErrorCode, PyObject*>& error_classes() {
    static std::map<ErrorCode, PyObject*> m;
    return m;
}

[[noreturn]] void raise(const Error& e) {
    PyObject* cls = error_classes().count(e.code) ? error_classes()[e.code] : g_base_error;
    py::dict payload;
    for (const auto& [k, v] : e.payload) payload[py::str(k)] = py::str(v);
    py::object exc = py::reinterpret_borrow<py::object>(cls)(py::str(e.what()));
    exc.attr("code") = py::str(std::string(to_string(e.code)));
    exc.attr("message") = py::str(e.message);
    exc.attr("payload") = payload;
    for (const auto& [k, v] : e.payload) {
        // Payload keys become attributes unless they would shadow an exception attribute.
        if (k != "args" && k != "code" && k != "message" && k != "payload" && !py::hasattr(exc, k.c_str())) {
            exc.attr(k.c_str()) = py::str(v);
        }
    }
    PyErr_SetObject(cls, exc.ptr());
    throw py::error_already_set();
}

template <class T>
T unwrap(Expected<T> r) {
    if (!r.has_value()) raise(r.error());
    return std::move(r).value();
}

// ---- conversions --------------------------------------------------------------

py::object decimal_of(const Decimal& d) {
    static py::object cls = py::module_::import("decimal").attr("Decimal");
    return cls(d.to_string());
}

[[noreturn]] void invalid(const std::string& what) { raise(Error(ErrorCode::InvalidArgument, what)); }

// datetime.date or an ISO "YYYY-MM-DD" string. A datetime.datetime is refused: its time would be dropped.
Date to_date(const py::handle& o, const char* name) {
    if (py::isinstance<py::str>(o)) {
        auto d = Date::parse(o.cast<std::string>());
        if (!d) invalid(std::string(name) + ": expected a date or 'YYYY-MM-DD', got '" + o.cast<std::string>() + "'");
        return *d;
    }
    static py::object datetime_cls = py::module_::import("datetime").attr("datetime");
    if (py::isinstance(o, datetime_cls)) {
        invalid(std::string(name) + ": expected datetime.date, got datetime.datetime (pass .date())");
    }
    if (py::hasattr(o, "year") && py::hasattr(o, "month") && py::hasattr(o, "day")) {
        auto d = Date::make(o.attr("year").cast<int>(), o.attr("month").cast<unsigned>(), o.attr("day").cast<unsigned>());
        if (!d) invalid(std::string(name) + ": invalid date");
        return *d;
    }
    invalid(std::string(name) + ": expected datetime.date or 'YYYY-MM-DD'");
}

// "YYYY-MM" string, or a date (its month).
Month to_month(const py::handle& o) {
    if (py::isinstance<py::str>(o)) {
        auto m = Month::parse(o.cast<std::string>());
        if (!m) invalid("month: expected 'YYYY-MM', got '" + o.cast<std::string>() + "'");
        return *m;
    }
    return Month::of(to_date(o, "month"));
}

py::object py_date(const std::optional<Date>& d) {
    if (!d) return py::none();
    static py::object cls = py::module_::import("datetime").attr("date");
    return cls(d->year(), d->month(), d->day());
}

py::tuple py_dates(const Date& a, const Date& b) { return py::make_tuple(py_date(a), py_date(b)); }

py::list py_releases(const std::vector<Release>& rows) {
    py::list out;
    for (const auto& r : rows) out.append(py::cast(r));
    return out;
}

ReleaseKind to_kind(const std::string& s) {
    auto k = parse_release_kind(s);
    if (!k) invalid("release must be flash, provisional or final, got '" + s + "'");
    return *k;
}

QueryOptions options(bool allow_unverified, bool trace, const std::optional<std::string>& base) {
    QueryOptions o;
    o.allow_unverified = allow_unverified;
    o.with_trace = trace;
    if (base) o.base = BaseId(*base);
    return o;
}

py::dict trace_to_dict(const Trace& t) {
    py::list steps;
    for (const auto& s : t.steps()) {
        py::dict fields;
        for (const auto& [k, v] : s.fields) fields[py::str(k)] = py::str(v);
        py::dict step;
        step["kind"] = py::str(s.kind);
        step["fields"] = fields;
        steps.append(step);
    }
    py::dict d;
    d["header"] = py::str(t.header());
    d["steps"] = steps;
    return d;
}

// ---- result type ----------------------------------------------------------------

struct Result {
    Decimal value;
    std::optional<std::string> index;
    std::optional<std::string> base;
    std::optional<Trace> trace;
    bool projected;

    [[nodiscard]] std::string explain() const {
        if (!trace) {
            return "no trace recorded: call with trace=True";
        }
        return trace->explain();
    }
};

Result from(Computed<IndexValue> c) {
    return Result{c.value.value, c.value.index.str(), c.value.base.str(), std::move(c.trace), c.projected};
}

Result from(Computed<IndexRatio> c) {
    return Result{c.value.value, std::nullopt, std::nullopt, std::move(c.trace), c.projected};
}

// Engine.fixings: the fixing store plus the index registry, so a query without a base
// uses the index's current base (SPEC §6.2).
struct EngineFixings {
    py::object owner;  // keeps the Engine alive: keep_alive is ignored on def_property_readonly
    const Engine* engine;

    [[nodiscard]] BaseId base_or_current(const std::string& index, const std::optional<std::string>& base) const {
        if (base) return BaseId(*base);
        const IndexDefinition* def = engine->indices().find(IndexId(index));
        if (!def) raise(Error(ErrorCode::UnknownIndex, "unknown index " + index).with("index", index));
        return def->current_base;
    }
};

// Default data directory, resolved by the Python package.
std::string default_data_dir() { return py::module_::import("iice").attr("_default_data_dir")().cast<std::string>(); }

Projection projection_of(const py::object& engine, const py::object& swap_curve) {
    const py::object read = py::module_::import("iice.swap_curve").attr("project")(engine, swap_curve);
    const auto text = [&](const char* field) { return read.attr(field).cast<std::string>(); };
    Projection p{IndexId(text("index")), BaseId(text("base")), unwrap(Month::parse(text("first_month"))), {}, text("source")};
    for (const auto& level : read.attr("levels").cast<std::vector<std::string>>()) {
        p.levels.push_back(unwrap(Decimal::parse(level)));
    }
    return p;
}

}  // namespace

PYBIND11_MODULE(_core, m) {
    m.doc() = "iice core: exact reference index and index ratio computations (C++20)";

    // Exceptions: iice._core.Error and one subclass per error code.
    g_base_error = PyErr_NewExceptionWithDoc("iice._core.Error",
                                             "Base class of every iice error. Attributes: code, message, payload.",
                                             PyExc_Exception, nullptr);
    m.add_object("Error", py::handle(g_base_error));
    for (const ErrorCode code : kAllCodes) {
        const std::string name(to_string(code));
        const std::string qualified = "iice._core." + name;
        PyObject* cls = PyErr_NewException(qualified.c_str(), g_base_error, nullptr);
        error_classes()[code] = cls;
        m.add_object(name.c_str(), py::handle(cls));
    }

    py::class_<Trace>(m, "Trace")
        .def_property_readonly("header", &Trace::header)
        .def_property_readonly("steps",
                               [](const Trace& t) {
                                   const py::dict d = trace_to_dict(t);
                                   return py::list(d["steps"]);
                               })
        .def("explain", &Trace::explain, "Human-readable rendering.")
        .def("to_json", &Trace::to_json, "Stable JSON serialization.")
        .def("to_dict", &trace_to_dict, "JSON-serializable dict {header, steps: [{kind, fields}]}.")
        .def("__repr__", [](const Trace& t) { return "<iice.Trace " + t.header() + ">"; });

    py::class_<Result>(m, "Result")
        .def_property_readonly("value", [](const Result& r) { return decimal_of(r.value); },
                               "The value as decimal.Decimal, at the precision of the last rounding step.")
        .def_property_readonly("index", [](const Result& r) { return r.index; })
        .def_property_readonly("base", [](const Result& r) { return r.base; })
        .def_property_readonly("trace", [](const Result& r) { return r.trace; })
        .def_property_readonly("projected", [](const Result& r) { return r.projected; },
                               "True when the value uses at least one fixing projected from a swap curve.")
        .def("explain", &Result::explain)
        .def("__str__", [](const Result& r) { return r.value.to_string(); })
        .def("__repr__", [](const Result& r) {
            std::string s = "<iice.Result " + r.value.to_string();
            if (r.base) s += " (" + *r.base + ")";
            if (r.projected) s += " projected";
            return s + ">";
        });

    py::class_<Fixing>(m, "Fixing")
        .def_property_readonly("index", [](const Fixing& f) { return f.index.str(); })
        .def_property_readonly("ref_month", [](const Fixing& f) { return f.ref_month.to_string(); })
        .def_property_readonly("base", [](const Fixing& f) { return f.base.str(); })
        .def_property_readonly("value", [](const Fixing& f) { return decimal_of(f.value); })
        .def_property_readonly("published", [](const Fixing& f) { return f.published; })
        .def_property_readonly("vintage", [](const Fixing& f) { return std::string(to_string(f.vintage)); })
        .def_property_readonly("revision", [](const Fixing& f) { return f.revision; })
        .def_property_readonly("publisher", [](const Fixing& f) { return f.publisher; })
        .def_property_readonly("published_on", [](const Fixing& f) { return py_date(f.published_on); })
        .def_property_readonly("published_at", [](const Fixing& f) -> py::object {
            if (!f.published_at) return py::none();
            static py::object cls = py::module_::import("datetime").attr("datetime");
            return cls.attr("fromisoformat")(*f.published_at);
        })
        .def_property_readonly("source_key", [](const Fixing& f) { return f.source.str(); })
        .def_property_readonly("retrieved_on", [](const Fixing& f) { return py_date(f.retrieved_on); })
        .def("__repr__", [](const Fixing& f) {
            return "<iice.Fixing " + f.index.str() + " " + f.ref_month.to_string() + " (" + f.base.str() + ") = " +
                   f.published + " " + std::string(to_string(f.vintage)) + " rev " + std::to_string(f.revision) + ">";
        });

    py::class_<EngineFixings>(m, "FixingStore")
        .def(
            "get",
            [](const EngineFixings& s, const std::string& index, const py::object& month,
               const std::optional<std::string>& base, const std::string& policy,
               const std::vector<std::string>& accepted_substitutes) {
                auto p = parse_fixing_policy(policy);
                if (!p) invalid("policy: expected first_publication | final | latest_including_flash, got '" + policy + "'");
                FixingQuery q{IndexId(index), s.base_or_current(index, base), to_month(month), *p, accepted_substitutes};
                return unwrap(s.engine->fixings().get(q));
            },
            py::arg("index"), py::arg("month"), py::kw_only(), py::arg("base") = py::none(),
            py::arg("policy") = "first_publication", py::arg("accepted_substitutes") = std::vector<std::string>{},
            "Select one published value. policy: first_publication | final | latest_including_flash. "
            "Without base, the index's current base.")
        .def(
            "rows",
            [](const EngineFixings& s, const std::string& index, const py::object& month,
               const std::optional<std::string>& base) {
                return s.engine->fixings().rows(IndexId(index), s.base_or_current(index, base), to_month(month));
            },
            py::arg("index"), py::arg("month"), py::kw_only(), py::arg("base") = py::none())
        .def("_non_flash_offsets", [](const EngineFixings& s, const Fixing& start) {
            std::vector<int> offsets;
            for (const Month& m : s.engine->fixings().non_flash_months(start.index, start.base)) {
                if (m <= start.ref_month) break;
                offsets.push_back(static_cast<int>((m.ym() - start.ref_month.ym()).count()));
            }
            return offsets;
        })
        .def("__len__", [](const EngineFixings& s) { return s.engine->fixings().size(); });

    py::class_<BusinessCalendar>(m, "BusinessCalendar")
        .def_property_readonly("id", [](const BusinessCalendar& c) { return c.id().str(); })
        .def_property_readonly("coverage", [](const BusinessCalendar& c) { return py_dates(c.coverage_from(), c.coverage_to()); },
                               "(first, last) dates the calendar covers; any query outside raises CalendarCoverageError.")
        .def_property_readonly("weekend", [](const BusinessCalendar& c) { return c.weekend(); }, "ISO weekdays (1=Monday).")
        .def(
            "is_business_day",
            [](const BusinessCalendar& c, const py::object& date) { return unwrap(c.is_business_day(to_date(date, "date"))); },
            py::arg("date"))
        .def(
            "is_holiday",
            [](const BusinessCalendar& c, const py::object& date) { return unwrap(c.is_holiday(to_date(date, "date"))); },
            py::arg("date"), "True for a listed holiday; weekends are not holidays.")
        .def("holidays",
             [](const BusinessCalendar& c) {
                 py::list out;
                 for (const auto& [d, name] : c.holidays()) out.append(py::make_tuple(py_date(d), name));
                 return out;
             },
             "[(date, name)] in date order.")
        .def("__repr__", [](const BusinessCalendar& c) {
            return "<iice.BusinessCalendar " + c.id().str() + " " + c.coverage_from().to_string() + ".." +
                   c.coverage_to().to_string() + ">";
        });

    py::class_<Release>(m, "Release", "One publication of an index value (SPEC §4.7).")
        .def_property_readonly("index", [](const Release& r) { return r.index.str(); })
        .def_property_readonly("ref_month", [](const Release& r) { return r.ref_month.to_string(); })
        .def_property_readonly("release", [](const Release& r) { return std::string(to_string(r.kind)); })
        .def_property_readonly("release_date", [](const Release& r) { return py_date(r.release_date); })
        .def_property_readonly("release_time", [](const Release& r) {
            return r.release_time.empty() ? py::object(py::none()) : py::object(py::str(r.release_time));
        })
        .def_property_readonly("tz", [](const Release& r) { return r.tz; })
        .def_property_readonly("status", [](const Release& r) { return std::string(to_string(r.status)); })
        .def_property_readonly("source_key", [](const Release& r) { return r.source.str(); })
        .def("__eq__", [](const Release& a, const Release& b) { return a == b; }, py::is_operator())
        .def("__repr__", [](const Release& r) {
            return "<iice.Release " + r.index.str() + " " + r.ref_month.to_string() + " " + std::string(to_string(r.kind)) +
                   " " + r.release_date.to_string() + " " + std::string(to_string(r.status)) + ">";
        });

    py::class_<PublicationCalendar>(m, "PublicationCalendar")
        .def_property_readonly("index", [](const PublicationCalendar& c) { return c.index().str(); })
        .def_property_readonly("coverage",
                               [](const PublicationCalendar& c) {
                                   return py::make_tuple(c.coverage_from().to_string(), c.coverage_to().to_string());
                               },
                               "(first, last) reference months 'YYYY-MM'; a month outside raises CalendarCoverageError.")
        .def("rows", [](const PublicationCalendar& c) { return py_releases(c.rows()); },
             "Every release, by reference month then flash < provisional < final.")
        .def("month", [](const PublicationCalendar& c, const py::object& month) {
                 return py_releases(unwrap(c.releases(to_month(month))));
             },
             py::arg("month"), "Releases of a reference month ('YYYY-MM' or a date).")
        .def("release",
             [](const PublicationCalendar& c, const py::object& month, const std::string& kind) {
                 return unwrap(c.release(to_month(month), to_kind(kind)));
             },
             py::arg("month"), py::arg("release"))
        .def("__len__", &PublicationCalendar::size)
        .def("__iter__", [](const PublicationCalendar& c) { return py::iter(py_releases(c.rows())); })
        .def("__repr__", [](const PublicationCalendar& c) {
            return "<iice.PublicationCalendar " + c.index().str() + " " + c.coverage_from().to_string() + ".." +
                   c.coverage_to().to_string() + ">";
        });

    py::class_<Engine>(m, "Engine")
        .def_static(
            "from_data_dir",
            [](const std::optional<std::filesystem::path>& path, const py::object& swap_curve) {
                const std::filesystem::path dir = path ? *path : std::filesystem::path(default_data_dir());
                const py::object engine = py::cast(unwrap(Engine::from_data_dir(dir)));
                if (swap_curve.is_none()) return engine;
                return py::cast(engine.cast<const Engine&>().with_projection(projection_of(engine, swap_curve)));
            },
            py::arg("path") = py::none(), py::kw_only(), py::arg("swap_curve") = py::none(),
            "Load a data directory (SPEC §3). Without a path: IICE_DATA_DIR, else the data/ directory of an "
            "editable checkout, else the per-user directory filled by `iice fetch all`. swap_curve: your own "
            "zero-coupon swap curve (CSV), which projects the fixings missing after the last one in the directory (ADR-0023).")
        .def(
            "reference_index",
            [](const Engine& e, const std::string& id, const py::object& date, bool allow_unverified, bool trace, const std::optional<std::string>& base) {
                return from(unwrap(e.reference_index(InstrumentId(id), to_date(date, "date"),
                                                     options(allow_unverified, trace, base))));
            },
            py::arg("instrument_id"), py::arg("date"), py::kw_only(), py::arg("allow_unverified") = false,
            py::arg("trace") = false, py::arg("base") = py::none())
        .def(
            "index_ratio",
            [](const Engine& e, const std::string& id, const py::object& date, bool allow_unverified, bool trace, const std::optional<std::string>& base) {
                return from(unwrap(e.index_ratio(InstrumentId(id), to_date(date, "settlement"),
                                                 options(allow_unverified, trace, base))));
            },
            py::arg("instrument_id"), py::arg("settlement"), py::kw_only(), py::arg("allow_unverified") = false,
            py::arg("trace") = false, py::arg("base") = py::none())
        .def(
            "redemption_ratio",
            [](const Engine& e, const std::string& id, bool allow_unverified, bool trace,
               const std::optional<std::string>& base) {
                return from(unwrap(e.redemption_ratio(InstrumentId(id), options(allow_unverified, trace, base))));
            },
            py::arg("instrument_id"), py::kw_only(), py::arg("allow_unverified") = false,
            py::arg("trace") = false, py::arg("base") = py::none())
        .def(
            "reference_index_for_convention",
            [](const Engine& e, const std::string& convention, const py::object& date, bool allow_unverified, bool trace, const std::optional<std::string>& base) {
                return from(unwrap(e.reference_index_for_convention(ConventionId(convention), to_date(date, "date"),
                                                                    options(allow_unverified, trace, base))));
            },
            py::arg("convention"), py::arg("date"), py::kw_only(), py::arg("allow_unverified") = false,
            py::arg("trace") = false, py::arg("base") = py::none())
        .def(
            "calendar",
            [](const Engine& e, const std::string& id) -> const BusinessCalendar& {
                return *unwrap(e.calendar(CalendarId(id)));
            },
            py::arg("id"), py::return_value_policy::reference_internal,
            "Business calendar by id (TARGET2, US_FED, US_SIFMA, UK_EW); UnknownCalendar if absent.")
        .def(
            "publications",
            [](const Engine& e, const std::string& index) -> const PublicationCalendar& {
                return *unwrap(e.publications(IndexId(index)));
            },
            py::arg("index"), py::return_value_policy::reference_internal,
            "Release schedule of an index; UnknownCalendar if the data holds none for it.")
        .def_property_readonly("calendars",
                               [](const Engine& e) {
                                   std::vector<std::string> ids;
                                   for (const auto& [id, c] : e.calendars().all()) ids.push_back(id);
                                   return ids;
                               })
        .def_property_readonly("publication_calendars",
                               [](const Engine& e) {
                                   std::vector<std::string> ids;
                                   for (const auto& [id, c] : e.publication_calendars().all()) ids.push_back(id);
                                   return ids;
                               })
        .def_property_readonly("fixings", [](const py::object& self) { return EngineFixings{self, &self.cast<const Engine&>()}; })
        .def_property_readonly("instruments",
                               [](const Engine& e) {
                                   std::vector<std::string> ids;
                                   for (const auto& [id, ins] : e.instruments().all()) ids.push_back(id);
                                   return ids;
                               })
        .def_property_readonly("conventions",
                               [](const Engine& e) {
                                   std::vector<std::string> ids;
                                   for (const auto& [id, c] : e.conventions().all()) ids.push_back(id);
                                   return ids;
                               })
        .def(
            "unverified_fields",
            [](const Engine& e, const std::string& convention, const std::string& quantity) {
                const Convention* c = e.conventions().find(ConventionId(convention));
                if (!c) raise(Error(ErrorCode::UnknownConvention, "unknown convention " + convention).with("convention", convention));
                std::vector<std::string> fields;
                if (quantity == "ref_index") {
                    fields = fields_used_by_reference_index(*c);
                } else if (quantity == "index_ratio") {
                    fields = fields_used_by_index_ratio(*c);
                } else if (quantity == "redemption_ratio") {
                    fields = fields_used_by_redemption_ratio(*c);
                } else {
                    invalid("quantity must be ref_index, index_ratio or redemption_ratio, got '" + quantity + "'");
                }
                std::vector<std::string> out;
                for (const auto& f : fields) {
                    const auto it = c->field_meta.find(f);
                    if (it != c->field_meta.end() && !it->second.verified()) out.push_back(f);
                }
                return out;
            },
            py::arg("convention"), py::arg("quantity"),
            "UNVERIFIED convention fields that a computation of `quantity` reads.")
        .def("instrument_family", [](const Engine& e, const std::string& id) {
            const Instrument* ins = e.instruments().find(InstrumentId(id));
            if (!ins) raise(Error(ErrorCode::UnknownInstrument, "unknown instrument " + id).with("instrument", id));
            return ins->family.str();
        });
}
