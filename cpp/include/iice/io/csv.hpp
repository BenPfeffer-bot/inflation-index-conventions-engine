#pragma once

#include <string>
#include <string_view>
#include <vector>

#include "iice/core/expected.hpp"

namespace iice::io {

// Minimal RFC 4180 reader: comma separator, double-quoted fields with ""
// escapes, LF or CRLF line ends. Blank lines and lines starting with '#' are
// skipped. Every row must have as many fields as the header.
struct CsvTable {
    std::vector<std::string> header;
    std::vector<std::vector<std::string>> rows;
    std::vector<int> line_numbers;  // 1-based source line of each row

    // Column index of `name`, or -1.
    [[nodiscard]] int column(std::string_view name) const;
};

// `origin` names the source (a path) in error payloads.
Expected<CsvTable> parse_csv(std::string_view text, std::string_view origin);

// Lines of the form "# key: value" before the header, e.g. "# coverage: 2000-01-01..2027-12-31".
std::vector<std::pair<std::string, std::string>> csv_comment_fields(std::string_view text);

}  // namespace iice::io
