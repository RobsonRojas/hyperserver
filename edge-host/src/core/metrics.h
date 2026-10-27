#pragma once

// Pure metric helpers (openspec: productionize-runtime-p1, group 5): fixed latency buckets,
// percentiles read from the histogram, and the per-host cardinality cap. No sockets, no globals.

#include <cstddef>
#include <cstdint>
#include <string>

namespace core {

// Upper bounds in milliseconds. The last bucket (index kLatencyBuckets - 1) has no bound.
inline constexpr long kLatencyBoundsMs[] = {1, 2, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000};
inline constexpr size_t kLatencyBuckets = sizeof(kLatencyBoundsMs) / sizeof(kLatencyBoundsMs[0]) + 1;

inline size_t latency_bucket(long ms) {
    for (size_t i = 0; i < kLatencyBuckets - 1; ++i) {
        if (ms <= kLatencyBoundsMs[i]) return i;
    }
    return kLatencyBuckets - 1;
}

// Percentile from the histogram, reported as the upper bound of the bucket that holds the
// rank (so it is an upper estimate, never below the true value). The open bucket reports the
// last finite bound. Returns 0 when nothing was observed.
inline long latency_percentile(const uint64_t* buckets, double p) {
    uint64_t total = 0;
    for (size_t i = 0; i < kLatencyBuckets; ++i) total += buckets[i];
    if (total == 0) return 0;
    double rank = p * static_cast<double>(total);
    uint64_t cumulative = 0;
    for (size_t i = 0; i < kLatencyBuckets; ++i) {
        cumulative += buckets[i];
        if (static_cast<double>(cumulative) >= rank) {
            return i < kLatencyBuckets - 1 ? kLatencyBoundsMs[i] : kLatencyBoundsMs[kLatencyBuckets - 2];
        }
    }
    return kLatencyBoundsMs[kLatencyBuckets - 2];
}

// Host names accepted as metric labels: the same characters the edge accepts as domains,
// at most 63 characters. Anything else (spaces, quotes, unusual bytes) is not counted per host.
inline bool metric_host_ok(const std::string& host) {
    if (host.empty() || host.size() > 63) return false;
    for (char c : host) {
        bool ok = (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '.' || c == '-';
        if (!ok) return false;
    }
    return true;
}

// Status class index: 0 = 2xx, 1 = 3xx, 2 = 4xx, 3 = 5xx, 4 = other.
inline size_t status_class(int status) {
    if (status >= 200 && status < 300) return 0;
    if (status >= 300 && status < 400) return 1;
    if (status >= 400 && status < 500) return 2;
    if (status >= 500 && status < 600) return 3;
    return 4;
}

}  // namespace core
