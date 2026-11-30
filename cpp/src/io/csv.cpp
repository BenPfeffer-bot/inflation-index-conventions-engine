#include "iice/io/csv.hpp"

namespace iice::io {

int CsvTable::column(std::string_view name) const {
    for (std::size_t i = 0; i < header.size(); ++i) {
        if (header[i] == name) return static_cast<int>(i);
    }
    return -1;
}

namespace {

Error csv_error(std::string_view origin, int line, const std::string& why) {
    return Error(ErrorCode::DataFormat, "CSV: " + why)
        .with("file", std::string(origin))
        .with("line", std::to_string(line));
}

}  // namespace

Expected<CsvTable> parse_csv(std::string_view text, std::string_view origin) {
    CsvTable table;
    std::size_t i = 0;
    int line = 1;
    // Skip a UTF-8 byte order mark.
    if (text.size() >= 3 && text.substr(0, 3) == "\xEF\xBB\xBF") i = 3;

    bool have_header = false;
    while (i < text.size()) {
        const int start_line = line;
        // Blank or comment line.
        if (text[i] == '\n' || text[i] == '\r' || text[i] == '#') {
            if (text[i] == '#') {
                while (i < text.size() && text[i] != '\n') ++i;
            } else if (text[i] == '\r') {
                ++i;
            }
            if (i < text.size() && text[i] == '\n') {
                ++i;
                ++line;
            }
            continue;
        }
        std::vector<std::string> fields;
        std::string field;
        bool in_quotes = false;
        bool was_quoted = false;
        bool end_of_record = false;
        while (i < text.size() && !end_of_record) {
            const char c = text[i];
            if (in_quotes) {
                if (c == '"') {
                    if (i + 1 < text.size() && text[i + 1] == '"') {
                        field += '"';
                        i += 2;
                    } else {
                        in_quotes = false;
                        ++i;
                    }
                } else {
                    if (c == '\n') ++line;
                    field += c;
                    ++i;
                }
                continue;
            }
            switch (c) {
                case '"':
                    if (!field.empty() || was_quoted) return make_error(csv_error(origin, line, "quote inside an unquoted field"));
                    in_quotes = true;
                    was_quoted = true;
                    ++i;
                    break;
                case ',':
                    fields.push_back(std::move(field));
                    field.clear();
                    was_quoted = false;
                    ++i;
                    break;
                case '\r':
                    ++i;
                    break;
                case '\n':
                    end_of_record = true;
                    ++i;
                    ++line;
                    break;
                default:
                    if (was_quoted) return make_error(csv_error(origin, line, "character after a closing quote"));
                    field += c;
                    ++i;
            }
        }
        if (in_quotes) return make_error(csv_error(origin, start_line, "unterminated quoted field"));
        fields.push_back(std::move(field));
        if (!have_header) {
            table.header = std::move(fields);
            have_header = true;
            continue;
        }
        if (fields.size() != table.header.size()) {
            return make_error(csv_error(origin, start_line,
                                        "expected " + std::to_string(table.header.size()) + " fields, got " +
                                            std::to_string(fields.size())));
        }
        table.rows.push_back(std::move(fields));
        table.line_numbers.push_back(start_line);
    }
    if (!have_header) return make_error(csv_error(origin, line, "no header row"));
    return table;
}

std::vector<std::pair<std::string, std::string>> csv_comment_fields(std::string_view text) {
    std::vector<std::pair<std::string, std::string>> out;
    std::size_t i = 0;
    while (i < text.size()) {
        std::size_t end = text.find('\n', i);
        if (end == std::string_view::npos) end = text.size();
        std::string_view ln = text.substr(i, end - i);
        if (!ln.empty() && ln.back() == '\r') ln.remove_suffix(1);
        i = end + 1;
        if (ln.empty()) continue;
        if (ln[0] != '#') break;
        ln.remove_prefix(1);
        const auto colon = ln.find(':');
        if (colon == std::string_view::npos) continue;
        auto trim = [](std::string_view s) {
            while (!s.empty() && (s.front() == ' ' || s.front() == '\t')) s.remove_prefix(1);
            while (!s.empty() && (s.back() == ' ' || s.back() == '\t')) s.remove_suffix(1);
            return std::string(s);
        };
        out.emplace_back(trim(ln.substr(0, colon)), trim(ln.substr(colon + 1)));
    }
    return out;
}

}  // namespace iice::io
