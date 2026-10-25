// Unit tests for api::run_process: program execution without a shell.
// Build and run from edge-host/ (see also tests/test_http_request.cpp):
//   g++ -std=c++23 -Wall -Wextra -I src -o <scratch>/test_run_process tests/test_run_process.cpp -lcrypto
// Run it from a scratch directory so the injection probe file lands there.

#include <sys/stat.h>

#include <cstdio>
#include <string>

#include "api.h"

namespace {

int failures = 0;

#define EXPECT_TRUE(cond)                                                \
    do {                                                                 \
        if (!(cond)) {                                                   \
            std::fprintf(stderr, "%s:%d: expected true: %s\n", __FILE__, \
                         __LINE__, #cond);                               \
            ++failures;                                                  \
        }                                                                \
    } while (0)

bool exists(const char* path) {
    struct stat st{};
    return stat(path, &st) == 0;
}

void metacharacters_are_literal_arguments() {
    const char* probe = "injected-probe.txt";
    std::string payload = std::string("$(touch ") + probe + ") ; touch " + probe + " `touch " + probe + "`";
    int rc = -1;
    std::string out = api::run_process({"printf", "%s", payload}, 5, rc);
    EXPECT_TRUE(rc == 0);
    // The payload is printed back verbatim: nothing was expanded or executed.
    EXPECT_TRUE(out == payload);
    EXPECT_TRUE(!exists(probe));
}

void nonzero_exit_is_reported_without_command_line() {
    int rc = -1;
    std::string out = api::run_process({"sh", "-c", "echo boom >&2; exit 3"}, 5, rc);
    EXPECT_TRUE(rc == 3);
    EXPECT_TRUE(out == "boom");
}

void missing_program_is_a_controlled_failure() {
    int rc = 0;
    api::run_process({"definitely-not-a-real-binary-xyz"}, 5, rc);
    EXPECT_TRUE(rc == 127 || rc == -1);
}

void timeout_kills_the_child() {
    int rc = 0;
    auto started = std::chrono::steady_clock::now();
    api::run_process({"sleep", "30"}, 1, rc);
    auto took = std::chrono::duration_cast<std::chrono::seconds>(
                    std::chrono::steady_clock::now() - started).count();
    EXPECT_TRUE(rc == -1);
    EXPECT_TRUE(took < 10);
}

void output_is_capped() {
    int rc = -1;
    std::string out = api::run_process({"sh", "-c", "yes x | head -c 2000000"}, 5, rc, 1024);
    EXPECT_TRUE(rc == -1);
    EXPECT_TRUE(out.size() <= 1024);
}

}  // namespace

int main() {
    metacharacters_are_literal_arguments();
    nonzero_exit_is_reported_without_command_line();
    missing_program_is_a_controlled_failure();
    timeout_kills_the_child();
    output_is_capped();
    if (failures == 0) {
        std::printf("test_run_process: all checks passed\n");
        return 0;
    }
    std::fprintf(stderr, "test_run_process: %d failure(s)\n", failures);
    return 1;
}
