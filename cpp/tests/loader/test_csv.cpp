#include <gtest/gtest.h>

#include "iice/io/csv.hpp"

using iice::ErrorCode;
using iice::io::parse_csv;

TEST(Csv, QuotedFieldsCommentsAndCrlf) {
    const char* text =
        "# coverage: 2000-01-01..2027-12-31\r\n"
        "a,b,c\r\n"
        "1,\"x,y\",\"he said \"\"hi\"\"\"\r\n"
        "\r\n"
        "# a comment between rows\n"
        "2,,\"\"\n";
    auto t = parse_csv(text, "inline");
    ASSERT_TRUE(t.has_value()) << t.error().what();
    ASSERT_EQ(t->header.size(), 3U);
    ASSERT_EQ(t->rows.size(), 2U);
    EXPECT_EQ(t->rows[0][1], "x,y");
    EXPECT_EQ(t->rows[0][2], "he said \"hi\"");
    EXPECT_EQ(t->rows[1][1], "");
    EXPECT_EQ(t->rows[1][2], "");
    EXPECT_EQ(t->line_numbers[0], 3);
    EXPECT_EQ(t->line_numbers[1], 6);
    EXPECT_EQ(t->column("c"), 2);
    EXPECT_EQ(t->column("zz"), -1);
}

TEST(Csv, NoTrailingNewline) {
    auto t = parse_csv("a,b\n1,2", "inline");
    ASSERT_TRUE(t.has_value());
    ASSERT_EQ(t->rows.size(), 1U);
    EXPECT_EQ(t->rows[0][1], "2");
}

TEST(Csv, RejectsMalformedRows) {
    struct Case {
        const char* text;
        int line;
    };
    for (const Case& c : {Case{"a,b\n1,2,3\n", 2}, Case{"a,b\n1\n", 2}, Case{"a,b\n\"1,2\n", 2},
                          Case{"a,b\n1\"x\",2\n", 2}, Case{"a,b\n\"1\"x,2\n", 2}}) {
        auto t = parse_csv(c.text, "bad.csv");
        ASSERT_FALSE(t.has_value()) << c.text;
        EXPECT_EQ(t.error().code, ErrorCode::DataFormat);
        EXPECT_EQ(t.error().get("file"), "bad.csv");
        EXPECT_EQ(t.error().get("line"), std::to_string(c.line)) << c.text;
    }
    EXPECT_FALSE(parse_csv("", "empty.csv").has_value());
    EXPECT_FALSE(parse_csv("# only a comment\n", "c.csv").has_value());
}

TEST(Csv, CommentFields) {
    auto f = iice::io::csv_comment_fields("# coverage: 2021-01-01..2027-12-31\n# weekend: 6,7\ndate,name\n# late: x\n");
    ASSERT_EQ(f.size(), 2U);
    EXPECT_EQ(f[0].first, "coverage");
    EXPECT_EQ(f[0].second, "2021-01-01..2027-12-31");
    EXPECT_EQ(f[1].second, "6,7");
}
