// Host cardinality cap of the shared request metrics (openspec: productionize-runtime-p1, 5.4).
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

}  // namespace

int main() {
    api::MetricsShared* metrics = api::metrics_create();
    api::metrics_bind(metrics);
    EXPECT_TRUE(metrics != nullptr);

    // 1100 distinct hosts: the first 1024 get their own row, the rest go to "_other".
    for (int i = 0; i < 1100; ++i) {
        api::metrics_observe("h" + std::to_string(i) + ".example.test", 200, 3);
    }
    int named = 0;
    unsigned long long other_total = 0, all_total = 0;
    for (int i = 0; i < api::kMetricsHostSlots; ++i) {
        const api::HostCounter& h = metrics->hosts[i];
        if (h.host[0] == '\0') continue;
        if (std::string(h.host) == "_other") {
            other_total = h.total;
        } else {
            ++named;
        }
        all_total += h.total;
    }
    EXPECT_TRUE(named == 1024);
    EXPECT_TRUE(other_total == 76);     // 1100 - 1024
    EXPECT_TRUE(all_total == 1100);     // nothing is lost, only grouped

    // Invalid host labels are not counted per host, but still count in the histogram.
    unsigned long long before = metrics->latency_count;
    api::metrics_observe("bad host", 200, 3);
    api::metrics_observe("evil\"label", 404, 3);
    EXPECT_TRUE(metrics->latency_count == before + 2);
    unsigned long long after_total = 0;
    for (int i = 0; i < api::kMetricsHostSlots; ++i) {
        const api::HostCounter& h = metrics->hosts[i];
        if (h.host[0] != '\0') after_total += h.total;
    }
    EXPECT_TRUE(after_total == 1100);

    if (failures == 0) {
        std::printf("test_metrics_cardinality: all checks passed\n");
        return 0;
    }
    std::fprintf(stderr, "test_metrics_cardinality: %d failure(s)\n", failures);
    return 1;
}
