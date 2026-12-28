#include "iice/engine.hpp"

#include <algorithm>

#include "iice/core/rounding.hpp"
#include "iice/io/data_dir.hpp"

namespace iice {

namespace {

void add_if_present(std::vector<std::string>& out, const Convention& c, const char* name) {
    if (c.field_meta.count(name)) out.emplace_back(name);
}

// Records the convention fields in the trace and refuses unverified ones
// unless the caller allowed them (ADR-0005).
Expected<void> check_verified(const Convention& c, const std::vector<std::string>& fields, const QueryOptions& opts,
                              Trace* trace) {
    std::string unverified;
    for (const auto& f : fields) {
        const auto it = c.field_meta.find(f);
        if (it == c.field_meta.end()) continue;
        if (trace) {
            const auto repr = c.field_repr.find(f);
            std::vector<std::pair<std::string, std::string>> step{
                {"convention", c.id.str()},
                {"field", f},
                {"value", repr == c.field_repr.end() ? std::string() : repr->second},
                {"source", it->second.source.str()},
                {"status", it->second.status}};
            if (!it->second.extract.empty()) step.emplace_back("extract", it->second.extract);
            if (!it->second.note.empty()) step.emplace_back("note", it->second.note);
            trace->add("convention", std::move(step));
        }
        if (!it->second.verified()) {
            if (!unverified.empty()) unverified += ",";
            unverified += f;
        }
    }
    if (unverified.empty()) return {};
    if (!opts.allow_unverified) {
        return make_error(Error(ErrorCode::UnverifiedConvention,
                                "convention " + c.id.str() + " has UNVERIFIED fields used by this computation: " +
                                    unverified + " (pass allow_unverified to compute anyway)")
                              .with("convention", c.id.str())
                              .with("fields", unverified));
    }
    if (trace) trace->add("unverified", {{"convention", c.id.str()}, {"fields", unverified}});
    return {};
}

Trace* trace_ptr(std::optional<Trace>& t) { return t ? &*t : nullptr; }

// An instrument has no reference index or index ratio before it accrues or after it matures.
Expected<void> check_life(const Instrument& ins, const Date& date) {
    if (ins.dated_date <= date && date <= ins.maturity_date) return {};
    return make_error(Error(ErrorCode::OutsideInstrumentLife,
                            date.to_string() + " is outside the life of " + ins.id.str() + " (" +
                                ins.dated_date.to_string() + " to " + ins.maturity_date.to_string() + ")")
                          .with("instrument", ins.id.str())
                          .with("date", date.to_string())
                          .with("dated_date", ins.dated_date.to_string())
                          .with("maturity_date", ins.maturity_date.to_string()));
}

}  // namespace

std::vector<std::string> fields_used_by_reference_index(const Convention& c) {
    std::vector<std::string> f{"index", "lag_months", "interpolation"};
    if (c.interpolation.value == Interpolation::DailyLinear) {
        f.emplace_back("anchor_day");
        f.emplace_back("interpolation_daycount");
    }
    f.emplace_back("ref_index_rounding");
    f.emplace_back("fixing_policy");
    f.emplace_back("missing_fixing");
    add_if_present(f, c, "accepts_substitutes");
    if (!c.rebasing_rule.value.switches.empty()) f.emplace_back("rebasing_rule");
    return f;
}

std::vector<std::string> fields_used_by_index_ratio(const Convention& c) {
    std::vector<std::string> f = fields_used_by_reference_index(c);
    if (c.rebasing_rule.value.switches.empty()) f.emplace_back("rebasing_rule");
    f.emplace_back("ratio_inputs");
    f.emplace_back("index_ratio_rounding");
    return f;
}

std::vector<std::string> fields_used_by_redemption_ratio(const Convention& c) {
    std::vector<std::string> f = fields_used_by_index_ratio(c);
    f.emplace_back("deflation_floor");
    return f;
}

Expected<Decimal> rescale_base_reference(const Decimal& value, const Rebasing& rebasing, const RoundingChain& chain) {
    IICE_TRY(const Rational v, value.to_rational());
    IICE_TRY(const Rational n, rebasing.new_value.to_rational());
    IICE_TRY(const Rational o, rebasing.old_value.to_rational());
    IICE_TRY(const Rational key, n.div(o));
    IICE_TRY(const Rational raw, v.mul(key));
    return apply(raw, chain, "base_reference_index", nullptr);
}

Expected<Engine> Engine::from_data_dir(const std::filesystem::path& dir) {
    IICE_TRY(io::DataSet data, io::load_data_dir(dir));
    return Engine(std::move(data.indices), std::move(data.fixings), std::move(data.conventions),
                  std::move(data.instruments), std::move(data.calendars), std::move(data.publications));
}

Engine::Engine(IndexRegistry indices, FixingStore fixings, ConventionRegistry conventions,
               InstrumentRegistry instruments, CalendarSet calendars, PublicationSet publications)
    : indices_(std::move(indices)),
      fixings_(std::move(fixings)),
      conventions_(std::move(conventions)),
      instruments_(std::move(instruments)),
      calendars_(std::move(calendars)),
      publications_(std::move(publications)) {}

Engine Engine::with_projection(Projection projection) const {
    Engine e = *this;
    e.projection_history_ = fixings_.non_flash_months(projection.index, projection.base);
    e.projection_ = std::move(projection);
    return e;
}

Expected<const BusinessCalendar*> Engine::calendar(const CalendarId& id) const {
    if (const auto* c = calendars_.find(id)) return c;
    return make_error(Error(ErrorCode::UnknownCalendar, "unknown calendar " + id.str()).with("calendar", id.str()));
}

Expected<const PublicationCalendar*> Engine::publications(const IndexId& index) const {
    if (const auto* c = publications_.find(index)) return c;
    return make_error(Error(ErrorCode::UnknownCalendar, "no publication calendar for index " + index.str())
                          .with("index", index.str()));
}

Expected<const Convention*> Engine::convention_of(const Instrument& ins) const {
    if (const auto* c = conventions_.find(ins.family)) return c;
    return make_error(Error(ErrorCode::UnknownConvention, "instrument " + ins.id.str() + " names unknown convention " +
                                                              ins.family.str())
                          .with("instrument", ins.id.str())
                          .with("convention", ins.family.str()));
}

Expected<BaseId> Engine::resolve_base(const Convention& c, const Instrument* ins, const Date& date,
                                      const QueryOptions& opts, Trace* trace) const {
    if (opts.base) {
        if (trace) trace->add("base", {{"base", opts.base->str()}, {"reason", "forced by the caller"}});
        return *opts.base;
    }
    if (auto b = c.base_for(date)) {
        if (trace) {
            const BaseSwitch* active = nullptr;
            for (const auto& s : c.rebasing_rule.value.switches) {
                if (s.effective_from <= date && (!active || active->effective_from < s.effective_from)) active = &s;
            }
            if (active) {
                trace->add("rebase", {{"from_base", active->from_base.str()},
                                      {"to_base", active->to_base.str()},
                                      {"rule", c.rebasing_rule.value.method},
                                      {"effective_from", active->effective_from.to_string()},
                                      {"source", (active->source ? *active->source : c.rebasing_rule.meta.source).str()}});
            } else {
                trace->add("base", {{"base", b->str()}, {"reason", "date before the first base switch"}});
            }
        }
        return *b;
    }
    if (ins && ins->base_reference_index.size() == 1) {
        const BaseId b = ins->base_reference_index.front().base;
        if (trace) trace->add("base", {{"base", b.str()}, {"reason", "single base reference index of the instrument"}});
        return b;
    }
    const IndexDefinition* def = indices_.find(c.index.value);
    if (!def) {
        return make_error(Error(ErrorCode::UnknownIndex, "unknown index " + c.index.value.str())
                              .with("index", c.index.value.str()));
    }
    if (ins && ins->base_reference_index.size() > 1) {
        return make_error(Error(ErrorCode::RebasingRuleMissing,
                                "instrument " + ins->id.str() + " has base reference values in several bases but convention " +
                                    c.id.str() + " has no base switch to choose between them")
                              .with("instrument", ins->id.str())
                              .with("convention", c.id.str()));
    }
    if (trace) trace->add("base", {{"base", def->current_base.str()}, {"reason", "current base of the index"}});
    return def->current_base;
}

Expected<Engine::Level> Engine::fixing(const Convention& c, const BaseId& base, const Month& m, Trace* trace) const {
    FixingQuery q{c.index.value, base, m, c.fixing_policy.value, {}};
    if (c.accepts_substitutes) q.accepted_substitutes = c.accepts_substitutes->value;
    auto found = fixings_.get(q);
    const bool curve = projection_ && projection_->index == q.index && projection_->base == base;
    const auto curve_end = [this] {
        return projection_->first_month.plus_months(static_cast<int>(projection_->levels.size()) - 1);
    };
    if (!found && curve && !projection_history_.empty() && m <= projection_history_.front()) {
        Error e = found.error();
        // An older gap stays out of the curve's reach: a later regular fixing anchors it after that month.
        FixingQuery later{q.index, q.base, m, q.policy, {}};
        const bool held_back = projection_->first_month <= m ||
                               std::none_of(projection_history_.begin(), projection_history_.end(), [&](const Month& month) {
                                   later.month = month;
                                   return m < month && fixings_.get(later).has_value();
                               });
        if (held_back) {
            e.message += ", and the swap curve projects only after " + projection_history_.front().to_string() +
                         ", the last month with a non-flash value";
            if (curve_end() < m) e.message += ", and nothing after " + curve_end().to_string();
        }
        return make_error(std::move(e));
    }
    if (!found && curve && projection_->first_month <= m) {
        const auto i = static_cast<std::size_t>((m.ym() - projection_->first_month.ym()).count());
        const std::size_t n = projection_->levels.size();
        if (i >= n) {
            Error e = found.error();
            e.message += ", and the swap curve projects nothing after " + curve_end().to_string();
            return make_error(std::move(e));
        }
        // The shared index curve cannot start from a convention-specific substitute.
        if (!q.accepted_substitutes.empty()) {
            auto anchor = q;
            for (const Month& month : projection_history_) {
                anchor.month = month;
                const auto prior = fixings_.get(anchor);
                if (!prior) continue;
                if (prior->vintage != Vintage::Substitute) break;
                Error e = found.error();
                e.message += ", the swap curve cannot project from a " + prior->publisher + " substitute for " +
                             month.to_string();
                return make_error(std::move(e));
            }
        }
        const Decimal& value = projection_->levels[i];
        if (trace) {
            trace->add("fixing", {{"index", q.index.str()},
                                  {"ref_month", m.to_string()},
                                  {"base", base.str()},
                                  {"value", value.to_string()},
                                  {"vintage", "projected"},
                                  {"source", projection_->source}});
        }
        return Level{value, value.to_string(), true};
    }
    IICE_TRY(const Fixing f, std::move(found));
    if (trace) {
        trace->add("fixing", {{"index", f.index.str()},
                              {"ref_month", f.ref_month.to_string()},
                              {"base", f.base.str()},
                              {"value", f.published},
                              {"vintage", std::string(to_string(f.vintage))},
                              {"revision", std::to_string(f.revision)},
                              {"publisher", f.publisher},
                              {"published_on", f.published_on ? f.published_on->to_string() : std::string()},
                              {"source", f.source.str()}});
    }
    return Level{f.value, f.published, false};
}

Expected<Engine::RefResult> Engine::compute_ref(const Convention& c, const BaseId& base, const Date& date,
                                                Trace* trace) const {
    const MonthLag lag{c.lag_months.value};
    if (c.interpolation.value == Interpolation::FlatMonthly) {
        IICE_TRY(const Level f, fixing(c, base, Month::of(date) - lag, trace));
        IICE_TRY(const Rational raw, f.value.to_rational());
        IICE_TRY(const Decimal rounded, apply(raw, c.ref_index_rounding.value, "ref_index", trace));
        return RefResult{rounded, raw, base, f.projected};
    }

    const auto a = static_cast<unsigned>(c.anchor_day.value);
    Month mk = Month::of(date);
    if (date.day() < a) mk = mk.plus_months(-1);
    IICE_TRY(const Date anchor0, mk.day(a));
    IICE_TRY(const Date anchor1, mk.plus_months(1).day(a));
    const std::int64_t num = days_between(anchor0, date);
    const std::int64_t den = days_between(anchor0, anchor1);
    IICE_TRY(const Rational w, Rational::make(num, den));

    IICE_TRY(const Level f0, fixing(c, base, mk - lag, trace));
    IICE_TRY(const Rational r0, f0.value.to_rational());
    if (trace) {
        trace->add("weight", {{"weight", std::to_string(num) + "/" + std::to_string(den)},
                              {"numerator", std::to_string(num)},
                              {"denominator", std::to_string(den)},
                              {"from", anchor0.to_string()},
                              {"date", date.to_string()},
                              {"to", anchor1.to_string()},
                              {"daycount", c.interpolation_daycount.value}});
    }
    Rational raw = r0;
    bool projected = f0.projected;
    if (num == 0) {
        if (trace) trace->add("interpolate", {{"formula", f0.text + " (weight 0)"}, {"result", raw.to_string()}});
    } else {
        IICE_TRY(const Level f1, fixing(c, base, mk.plus_months(1) - lag, trace));
        projected = projected || f1.projected;
        IICE_TRY(const Rational r1, f1.value.to_rational());
        IICE_TRY(const Rational diff, r1.sub(r0));
        IICE_TRY(const Rational step, w.mul(diff));
        IICE_TRY(raw, r0.add(step));
        if (trace) {
            trace->add("interpolate",
                       {{"formula", f0.text + " + " + std::to_string(num) + "/" + std::to_string(den) + " x (" +
                                        f1.text + " - " + f0.text + ")"},
                        {"result", raw.to_string()}});
        }
    }
    IICE_TRY(const Decimal rounded, apply(raw, c.ref_index_rounding.value, "ref_index", trace));
    return RefResult{rounded, raw, base, projected};
}

Expected<Computed<IndexValue>> Engine::reference_index(const InstrumentId& id, const Date& date,
                                                       const QueryOptions& opts) const {
    const Instrument* ins = instruments_.find(id);
    if (!ins) {
        return make_error(Error(ErrorCode::UnknownInstrument, "unknown instrument " + id.str()).with("instrument", id.str()));
    }
    IICE_TRY_VOID(check_life(*ins, date));
    IICE_TRY(const Convention* c, convention_of(*ins));
    std::optional<Trace> trace;
    if (opts.with_trace) {
        trace.emplace("reference_index(" + id.str() + ", " + date.to_string() + ")  convention " + c->id.str());
    }
    IICE_TRY_VOID(check_verified(*c, fields_used_by_reference_index(*c), opts, trace_ptr(trace)));
    IICE_TRY(const BaseId base, resolve_base(*c, ins, date, opts, trace_ptr(trace)));
    IICE_TRY(const RefResult ref, compute_ref(*c, base, date, trace_ptr(trace)));
    return Computed<IndexValue>{IndexValue{ref.rounded, c->index.value, ref.base}, std::move(trace), ref.projected};
}

Expected<std::optional<Rational>> Engine::rescale_by_link_month(const Convention& c, const Instrument& ins,
                                                                 const BaseId& base, Trace* trace) const {
    const IndexDefinition* def = indices_.find(c.index.value);
    if (!def) {
        return make_error(Error(ErrorCode::UnknownIndex, "unknown index " + c.index.value.str())
                              .with("index", c.index.value.str()));
    }
    // Try each published base reference; follow the index rebasings forward until `base`.
    for (const auto& published : ins.base_reference_index) {
        std::vector<const Rebasing*> chain;
        BaseId at = published.base;
        while (at != base && chain.size() < def->rebasings.size()) {
            const Rebasing* next = nullptr;
            for (const auto& r : def->rebasings) {
                if (r.from_base == at) {
                    next = &r;
                    break;
                }
            }
            if (!next) break;
            chain.push_back(next);
            at = next->to_base;
        }
        if (at != base || chain.empty()) continue;
        IICE_TRY(Rational value, published.value.to_rational());
        if (trace) {
            trace->add("base_index", {{"instrument", ins.id.str()},
                                      {"base", published.base.str()},
                                      {"value", published.value.to_string()},
                                      {"source", published.source.str()}});
        }
        for (const Rebasing* r : chain) {
            IICE_TRY(const Rational n, r->new_value.to_rational());
            IICE_TRY(const Rational o, r->old_value.to_rational());
            IICE_TRY(const Rational key, n.div(o));
            IICE_TRY(value, value.mul(key));
            if (trace) {
                trace->add("base_index_rescaled", {{"from_base", r->from_base.str()},
                                                   {"to_base", r->to_base.str()},
                                                   {"link_month", r->link_month.to_string()},
                                                   {"old_value", r->old_value.to_string()},
                                                   {"new_value", r->new_value.to_string()},
                                                   {"result", value.to_string()},
                                                   {"rule", "rescale_by_link_month"},
                                                   {"source", r->source.str()}});
            }
        }
        return std::optional<Rational>(value);
    }
    return std::optional<Rational>{};
}

Expected<Computed<IndexRatio>> Engine::ratio_impl(const Instrument& ins, const Convention& c, const Date& date,
                                                  const QueryOptions& opts, Trace* trace) const {
    IICE_TRY(const BaseId base, resolve_base(c, &ins, date, opts, trace));
    IICE_TRY(const RefResult ref, compute_ref(c, base, date, trace));
    Rational base_value;
    std::string base_repr;
    if (const BaseReferenceIndex* bri = ins.base_reference(base)) {
        if (trace) {
            trace->add("base_index", {{"instrument", ins.id.str()},
                                      {"base", bri->base.str()},
                                      {"value", bri->value.to_string()},
                                      {"source", bri->source.str()}});
        }
        IICE_TRY(base_value, bri->value.to_rational());
        base_repr = bri->value.to_string();
    } else {
        std::optional<Rational> rescaled;
        if (c.rebasing_rule.value.method == "rescale_by_link_month") {
            IICE_TRY(rescaled, rescale_by_link_month(c, ins, base, trace));
        }
        if (!rescaled) {
            std::string have;
            for (const auto& b : ins.base_reference_index) {
                if (!have.empty()) have += ",";
                have += b.base.str();
            }
            return make_error(Error(ErrorCode::RebasingRuleMissing,
                                    "instrument " + ins.id.str() + " has no base reference index in base " + base.str())
                                  .with("instrument", ins.id.str())
                                  .with("base", base.str())
                                  .with("available_bases", have)
                                  .with("rebasing_rule", c.rebasing_rule.value.method));
        }
        base_value = *rescaled;
        base_repr = base_value.to_string();
    }
    Rational numerator = ref.raw;
    std::string numerator_repr = ref.raw.to_string();
    if (c.ratio_inputs.value == RatioInputs::RoundedRef) {
        IICE_TRY(numerator, ref.rounded.to_rational());
        numerator_repr = ref.rounded.to_string();
    }
    IICE_TRY(const Rational raw, numerator.div(base_value));
    if (trace) {
        trace->add("ratio", {{"numerator", numerator_repr},
                             {"denominator", base_repr},
                             {"result", raw.to_string()},
                             {"inputs", std::string(to_string(c.ratio_inputs.value))}});
    }
    IICE_TRY(const Decimal rounded, apply(raw, c.index_ratio_rounding.value, "index_ratio", trace));
    return Computed<IndexRatio>{IndexRatio{rounded}, std::nullopt, ref.projected};
}

Expected<Computed<IndexRatio>> Engine::index_ratio(const InstrumentId& id, const Date& settlement,
                                                   const QueryOptions& opts) const {
    const Instrument* ins = instruments_.find(id);
    if (!ins) {
        return make_error(Error(ErrorCode::UnknownInstrument, "unknown instrument " + id.str()).with("instrument", id.str()));
    }
    IICE_TRY_VOID(check_life(*ins, settlement));
    IICE_TRY(const Convention* c, convention_of(*ins));
    std::optional<Trace> trace;
    if (opts.with_trace) {
        trace.emplace("index_ratio(" + id.str() + ", " + settlement.to_string() + ")  convention " + c->id.str());
    }
    IICE_TRY_VOID(check_verified(*c, fields_used_by_index_ratio(*c), opts, trace_ptr(trace)));
    IICE_TRY(Computed<IndexRatio> r, ratio_impl(*ins, *c, settlement, opts, trace_ptr(trace)));
    r.trace = std::move(trace);
    return r;
}

Expected<Computed<IndexRatio>> Engine::redemption_ratio(const InstrumentId& id, const QueryOptions& opts) const {
    const Instrument* ins = instruments_.find(id);
    if (!ins) {
        return make_error(Error(ErrorCode::UnknownInstrument, "unknown instrument " + id.str()).with("instrument", id.str()));
    }
    IICE_TRY(const Convention* c, convention_of(*ins));
    std::optional<Trace> trace;
    if (opts.with_trace) {
        trace.emplace("redemption_ratio(" + id.str() + ", maturity " + ins->maturity_date.to_string() + ")  convention " +
                      c->id.str());
    }
    IICE_TRY_VOID(check_verified(*c, fields_used_by_redemption_ratio(*c), opts, trace_ptr(trace)));
    IICE_TRY(Computed<IndexRatio> r, ratio_impl(*ins, *c, ins->maturity_date, opts, trace_ptr(trace)));
    const Decimal before = r.value.value;
    if (c->deflation_floor.value == DeflationFloor::PrincipalAtMaturity) {
        IICE_TRY(const Decimal one, Decimal::make(1, 0));
        IICE_TRY(const int cmp, before.compare(one));
        if (cmp < 0) {
            IICE_TRY(const std::int64_t unit, pow10(before.scale()));
            IICE_TRY(r.value.value, Decimal::make(unit, before.scale()));
        }
    }
    if (trace) {
        trace->add("floor", {{"rule", std::string(to_string(c->deflation_floor.value))},
                             {"before", before.to_string()},
                             {"after", r.value.value.to_string()}});
    }
    r.trace = std::move(trace);
    return r;
}

Expected<Computed<IndexValue>> Engine::reference_index_for_convention(const ConventionId& convention, const Date& date,
                                                                      const QueryOptions& opts) const {
    const Convention* c = conventions_.find(convention);
    if (!c) {
        return make_error(Error(ErrorCode::UnknownConvention, "unknown convention " + convention.str())
                              .with("convention", convention.str()));
    }
    std::optional<Trace> trace;
    if (opts.with_trace) {
        trace.emplace("reference_index(" + date.to_string() + ")  convention " + c->id.str());
    }
    IICE_TRY_VOID(check_verified(*c, fields_used_by_reference_index(*c), opts, trace_ptr(trace)));
    IICE_TRY(const BaseId base, resolve_base(*c, nullptr, date, opts, trace_ptr(trace)));
    IICE_TRY(const RefResult ref, compute_ref(*c, base, date, trace_ptr(trace)));
    return Computed<IndexValue>{IndexValue{ref.rounded, c->index.value, ref.base}, std::move(trace), ref.projected};
}

}  // namespace iice
