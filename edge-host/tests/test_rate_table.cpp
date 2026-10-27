// Unit tests for core/rate_table.h (openspec: productionize-runtime-p1, 3.1-3.3, 3.5).
#include <cstdio>
#include <string>

#include "core/rate_table.h"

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

using Table = core::RateTable<64>;

uint64_t key(const std::string& s) { return core::rate_key_hash(s.data(), s.size()); }

Table fresh() {
    Table t{};
    return t;
}

void burst_then_refuse() {
    Table t = fresh();
    uint64_t k = key("1.2.3.4:login");
    // capacity 3 tokens, refill 1 token per second (1e6 micro-tokens per second)
    int allowed = 0;
    for (int i = 0; i < 10; ++i) allowed += core::rate_table_allow(t, k, 3, 1000000, 1000) ? 1 : 0;
    EXPECT_TRUE(allowed == 3);
    EXPECT_TRUE(t.rejected == 7);
}

void refill_after_time() {
    Table t = fresh();
    uint64_t k = key("refill");
    for (int i = 0; i < 3; ++i) core::rate_table_allow(t, k, 3, 1000000, 0);
    EXPECT_TRUE(!core::rate_table_allow(t, k, 3, 1000000, 0));
    EXPECT_TRUE(!core::rate_table_allow(t, k, 3, 1000000, 500));      // half a second: not enough
    EXPECT_TRUE(core::rate_table_allow(t, k, 3, 1000000, 1000));      // one second: one token back
}

void fractional_refill_is_not_lost() {
    // 30 per 60 seconds = 0.5 tokens per second. Two seconds later exactly one token is back.
    Table t = fresh();
    uint64_t k = key("slow");
    int64_t refill = 30 * 1000000 / 60;
    for (int i = 0; i < 30; ++i) core::rate_table_allow(t, k, 30, refill, 0);
    EXPECT_TRUE(!core::rate_table_allow(t, k, 30, refill, 1000));
    EXPECT_TRUE(core::rate_table_allow(t, k, 30, refill, 2000));
}

void keys_are_isolated() {
    Table t = fresh();
    uint64_t a = key("client-a"), b = key("client-b");
    for (int i = 0; i < 5; ++i) core::rate_table_allow(t, a, 5, 1000000, 0);
    EXPECT_TRUE(!core::rate_table_allow(t, a, 5, 1000000, 0));
    EXPECT_TRUE(core::rate_table_allow(t, b, 5, 1000000, 0));
}

void memory_is_bounded_under_a_flood_of_keys() {
    Table t = fresh();
    for (int i = 0; i < 10000; ++i) {
        core::rate_table_allow(t, key("flood-" + std::to_string(i)), 5, 1000000, i);
    }
    size_t used = 0;
    for (const auto& slot : t.slots) used += slot.hash != 0 ? 1 : 0;
    EXPECT_TRUE(used <= 64);
    EXPECT_TRUE(t.evicted > 0);
}

void hash_is_never_zero() {
    EXPECT_TRUE(core::rate_key_hash("", 0) != 0);
}

}  // namespace

int main() {
    burst_then_refuse();
    refill_after_time();
    fractional_refill_is_not_lost();
    keys_are_isolated();
    memory_is_bounded_under_a_flood_of_keys();
    hash_is_never_zero();
    if (failures == 0) {
        std::printf("test_rate_table: all checks passed\n");
        return 0;
    }
    std::fprintf(stderr, "test_rate_table: %d failure(s)\n", failures);
    return 1;
}
