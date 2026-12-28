#pragma once

#include <map>
#include <optional>
#include <string>
#include <string_view>
#include <tuple>
#include <vector>

#include "iice/core/dates.hpp"
#include "iice/core/decimal.hpp"
#include "iice/core/expected.hpp"
#include "iice/core/units.hpp"

namespace iice {

enum class Vintage { Flash, Provisional, Final, Revised, Substitute };

std::string_view to_string(Vintage v) noexcept;
Expected<Vintage> parse_vintage(std::string_view text);

// One published value of an index for a reference month, in a given base
// (SPEC §4.3). `published` is the string exactly as published.
struct Fixing {
    IndexId index;
    Month ref_month;
    BaseId base;
    Decimal value;
    std::string published;
    Vintage vintage = Vintage::Final;
    int revision = 0;
    std::string publisher;
    std::optional<Date> published_on;
    SourceKey source;
    std::optional<Date> retrieved_on;
    std::optional<std::string> published_at;  // YYYY-MM-DDTHH:MM:SSZ, only when supplied
};

// Which published value a query selects (SPEC §4.3).
//   FirstPublication      original non-flash value, never a revision
//   Final                 the first value tagged final; error if not yet final
//   LatestIncludingFlash  latest value, flash values included
// Flash values are only ever returned by a policy that names them.
enum class FixingPolicy { FirstPublication, Final, LatestIncludingFlash };

std::string_view to_string(FixingPolicy p) noexcept;
// Accepts "FirstPublication" | "Final" | "LatestIncludingFlash"
// and the snake_case spellings used by the Python API.
Expected<FixingPolicy> parse_fixing_policy(std::string_view text);

struct FixingQuery {
    IndexId index;
    BaseId base;
    Month month;
    FixingPolicy policy = FixingPolicy::FirstPublication;
    // Publishers whose `substitute` rows may be used in the absence of regular rows, revisions included.
    std::vector<std::string> accepted_substitutes;
};

class FixingStore {
public:
    FixingStore() = default;

    // Fails with DataFormat on a duplicate (index, base, month, vintage, revision, publisher).
    Expected<void> add(Fixing f);

    // MissingFixing{index, base, month, policy} when no row qualifies, including a missing original.
    [[nodiscard]] Expected<Fixing> get(const FixingQuery& q) const;

    // All rows for an (index, base, month), in insertion order.
    [[nodiscard]] std::vector<Fixing> rows(const IndexId& index, const BaseId& base, const Month& month) const;

    // All non-flash publication months, newest first, regardless of publisher or policy.
    [[nodiscard]] std::vector<Month> non_flash_months(const IndexId& index, const BaseId& base) const;

    [[nodiscard]] std::size_t size() const noexcept { return count_; }

    template <class F>
    void for_each(F&& f) const {
        for (const auto& [key, bucket] : rows_) {
            for (const auto& row : bucket) f(row);
        }
    }

private:
    using Key = std::tuple<std::string, std::string, int>;  // index, base, year*12+month
    std::map<Key, std::vector<Fixing>> rows_;
    std::size_t count_ = 0;
};

}  // namespace iice
