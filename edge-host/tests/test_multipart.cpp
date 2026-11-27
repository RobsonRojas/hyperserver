// Unit tests for core/multipart.h (openspec: add-two-screen-intake-template, 2.1 and 2.3).
#include <cstdio>
#include <string>
#include <vector>

#include "core/multipart.h"

namespace {

int failures = 0;

#define EXPECT_TRUE(cond)                                                              \
    do {                                                                               \
        if (!(cond)) {                                                                 \
            std::fprintf(stderr, "%s:%d: expected true: %s\n", __FILE__, __LINE__, #cond); \
            ++failures;                                                                \
        }                                                                              \
    } while (0)

using namespace core::multipart;

const std::string kType = "multipart/form-data; boundary=XyZ";

std::string field(const std::string& name, const std::string& value) {
    return "--XyZ\r\nContent-Disposition: form-data; name=\"" + name + "\"\r\n\r\n" + value + "\r\n";
}
std::string file(const std::string& name, const std::string& filename, const std::string& data) {
    return "--XyZ\r\nContent-Disposition: form-data; name=\"" + name + "\"; filename=\"" + filename +
           "\"\r\nContent-Type: application/pdf\r\n\r\n" + data + "\r\n";
}
const std::string kEnd = "--XyZ--\r\n";

void boundary_rules() {
    EXPECT_TRUE(boundary_of("multipart/form-data; boundary=abc") == "abc");
    EXPECT_TRUE(boundary_of("Multipart/Form-Data; Boundary=\"a b\"") == "a b");
    EXPECT_TRUE(boundary_of("multipart/form-data") == "");
    EXPECT_TRUE(boundary_of("text/plain; boundary=abc") == "");
    EXPECT_TRUE(boundary_of("multipart/form-data; boundary=") == "");
    EXPECT_TRUE(boundary_of("multipart/form-data; boundary=" + std::string(71, 'a')) == "");
    EXPECT_TRUE(boundary_of("multipart/form-data; boundary=a\"b") == "");
    EXPECT_TRUE(boundary_of("multipart/form-data; boundary=a<b") == "");
}

void text_and_file_parts() {
    std::vector<Part> parts;
    std::string body = field("name", "Ana") + file("cv", "cv.pdf", "%PDF-1.4\r\nbinary\r\n--not-a-boundary") + kEnd;
    EXPECT_TRUE(parse(body, kType, parts, 10, 1024) == Status::Ok);
    EXPECT_TRUE(parts.size() == 2);
    EXPECT_TRUE(parts[0].name == "name" && !parts[0].is_file && parts[0].data == "Ana");
    EXPECT_TRUE(parts[1].name == "cv" && parts[1].is_file && parts[1].filename == "cv.pdf");
    EXPECT_TRUE(parts[1].data == "%PDF-1.4\r\nbinary\r\n--not-a-boundary");
}

void empty_file_input_is_a_file_part() {
    std::vector<Part> parts;
    EXPECT_TRUE(parse(file("cv", "", "") + kEnd, kType, parts, 10, 1024) == Status::Ok);
    EXPECT_TRUE(parts.size() == 1 && parts[0].is_file && parts[0].data.empty());
}

void escaped_quotes_in_filename() {
    std::vector<Part> parts;
    EXPECT_TRUE(parse(file("cv", "a\\\"b.pdf", "x") + kEnd, kType, parts, 10, 1024) == Status::Ok);
    EXPECT_TRUE(parts.size() == 1 && parts[0].filename == "a\"b.pdf");
}

void malformed_bodies() {
    std::vector<Part> parts;
    EXPECT_TRUE(parse("", kType, parts, 10, 1024) == Status::Malformed);
    EXPECT_TRUE(parse("garbage--XyZ\r\n", kType, parts, 10, 1024) == Status::Malformed);
    EXPECT_TRUE(parse(field("a", "1"), kType, parts, 10, 1024) == Status::Malformed);                 // no closing
    EXPECT_TRUE(parse(field("a", "1") + "--XyZ--\r\njunk", kType, parts, 10, 1024) == Status::Malformed);
    EXPECT_TRUE(parse("--XyZ\r\nContent-Type: text/plain\r\n\r\nx\r\n" + kEnd, kType, parts, 10, 1024) == Status::Malformed);
    EXPECT_TRUE(parse("--XyZ\r\nContent-Disposition: attachment; name=\"a\"\r\n\r\nx\r\n" + kEnd, kType, parts, 10, 1024) == Status::Malformed);
    EXPECT_TRUE(parse("--XyZ\r\nContent-Disposition: form-data; name=\"a\r\n\r\nx\r\n" + kEnd, kType, parts, 10, 1024) == Status::Malformed);
    EXPECT_TRUE(parse("--XyZ\r\nContent-Disposition: form-data\r\n\r\nx\r\n" + kEnd, kType, parts, 10, 1024) == Status::Malformed);
    EXPECT_TRUE(parse("--XyZ\r\nNoColonHere\r\n\r\nx\r\n" + kEnd, kType, parts, 10, 1024) == Status::Malformed);
    EXPECT_TRUE(parse("--XyZ\r\nContent-Disposition: form-data; name=\"a\"\r\n", kType, parts, 10, 1024) == Status::Malformed);
    EXPECT_TRUE(parts.empty());
}

void content_type_problems() {
    std::vector<Part> parts;
    EXPECT_TRUE(parse(field("a", "1") + kEnd, "application/json", parts, 10, 1024) == Status::NotMultipart);
    EXPECT_TRUE(parse(field("a", "1") + kEnd, "multipart/form-data", parts, 10, 1024) == Status::BadBoundary);
}

void limits() {
    std::vector<Part> parts;
    std::string many;
    for (int i = 0; i < 4; ++i) many += field("f" + std::to_string(i), "v");
    EXPECT_TRUE(parse(many + kEnd, kType, parts, 3, 1024) == Status::TooManyParts);
    EXPECT_TRUE(parts.empty());
    EXPECT_TRUE(parse(file("cv", "a.pdf", std::string(11, 'x')) + kEnd, kType, parts, 10, 10) == Status::PartTooLarge);
    EXPECT_TRUE(parse(file("cv", "a.pdf", std::string(10, 'x')) + kEnd, kType, parts, 10, 10) == Status::Ok);
    EXPECT_TRUE(parse(field("a", std::string(9, 'x')) + kEnd, kType, parts, 10, 1024, 8) == Status::PartTooLarge);
}

void detection() {
    EXPECT_TRUE(detect("%PDF-1.7 ...").kind == "pdf");
    EXPECT_TRUE(detect(std::string("\x89PNG\r\n\x1a\n", 8) + "x").kind == "png");
    EXPECT_TRUE(detect("\xff\xd8\xff\xe0 jfif").kind == "jpeg");
    EXPECT_TRUE(detect(std::string("PK\x03\x04", 4) + "...word/document.xml").kind == "docx");
    EXPECT_TRUE(detect(std::string("PK\x03\x04", 4) + "...xl/workbook.xml").kind == "xlsx");
    EXPECT_TRUE(detect(std::string("PK\x03\x04", 4) + "...other.txt").kind == "");   // a zip that is not an office file
    EXPECT_TRUE(detect("Olá, tudo bem?\nlinha 2\n").kind == "txt");
    EXPECT_TRUE(detect("MZ\x90\x00\x03\x00").kind == "");                              // Windows executable
    EXPECT_TRUE(detect("\x7f" "ELF\x02\x01").kind == "");                              // Linux executable
    EXPECT_TRUE(detect(std::string("a\0b", 3)).kind == "");                            // NUL byte: not text
    EXPECT_TRUE(detect("<script>alert(1)</script>").kind == "txt");                    // text is text; the download is forced anyway
    EXPECT_TRUE(detect("\xC3").kind == "");                                            // truncated UTF-8
    EXPECT_TRUE(detect("\xC0\x80").kind == "");                                        // overlong UTF-8
    EXPECT_TRUE(detect("").kind == "");
}

}  // namespace

int main() {
    boundary_rules();
    text_and_file_parts();
    empty_file_input_is_a_file_part();
    escaped_quotes_in_filename();
    malformed_bodies();
    content_type_problems();
    limits();
    detection();
    if (failures) { std::fprintf(stderr, "%d failure(s)\n", failures); return 1; }
    std::puts("test_multipart: ok");
    return 0;
}
