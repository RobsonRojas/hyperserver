// Unit tests for core/metrics.h (openspec: productionize-runtime-p1, 5.1-5.4).
#include <cstdint>
#include <cstdio>
#include <string>

#include "core/metrics.h"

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

void bucket_boundaries() {
    EXPECT_TRUE(core::latency_bucket(0) == 0);
    EXPECT_TRUE(core::latency_bucket(1) == 0);
    EXPECT_TRUE(core::latency_bucket(2) == 1);
    EXPECT_TRUE(core::latency_bucket(3) == 2);       // (2, 5]
    EXPECT_TRUE(core::latency_bucket(5000) == 11);
    EXPECT_TRUE(core::latency_bucket(5001) == core::kLatencyBuckets - 1);  // open bucket
}

void percentiles_from_the_histogram() {
    uint64_t buckets[core::kLatencyBuckets] = {};
    EXPECT_TRUE(core::latency_percentile(buckets, 0.5) == 0);  // nothing observed
    buckets[0] = 90;   // 90 requests at <= 1 ms
    buckets[5] = 9;    // 9 at <= 50 ms
    buckets[8] = 1;    // 1 at <= 500 ms
    long p50 = core::latency_percentile(buckets, 0.50);
    long p95 = core::latency_percentile(buckets, 0.95);
    long p99 = core::latency_percentile(buckets, 0.99);
    EXPECT_TRUE(p50 == 1);
    EXPECT_TRUE(p95 == 50);
    EXPECT_TRUE(p99 == 50);
    EXPECT_TRUE(p50 <= p95 && p95 <= p99);
}

void open_bucket_reports_the_last_finite_bound() {
    uint64_t buckets[core::kLatencyBuckets] = {};
    buckets[core::kLatencyBuckets - 1] = 3;
    EXPECT_TRUE(core::latency_percentile(buckets, 0.99) == 5000);
}

void host_names_are_checked() {
    EXPECT_TRUE(core::metric_host_ok("shop.example.com"));
    EXPECT_TRUE(!core::metric_host_ok(""));
    EXPECT_TRUE(!core::metric_host_ok("bad host"));
    EXPECT_TRUE(!core::metric_host_ok("evil\"label"));
    EXPECT_TRUE(!core::metric_host_ok(std::string(64, 'a')));
}

void status_classes() {
    EXPECT_TRUE(core::status_class(200) == 0);
    EXPECT_TRUE(core::status_class(304) == 1);
    EXPECT_TRUE(core::status_class(429) == 2);
    EXPECT_TRUE(core::status_class(503) == 3);
    EXPECT_TRUE(core::status_class(42) == 4);
}

}  // namespace

int main() {
    bucket_boundaries();
    percentiles_from_the_histogram();
    open_bucket_reports_the_last_finite_bound();
    host_names_are_checked();
    status_classes();
    if (failures == 0) {
        std::printf("test_core_metrics: all checks passed\n");
        return 0;
    }
    std::fprintf(stderr, "test_core_metrics: %d failure(s)\n", failures);
    return 1;
}
