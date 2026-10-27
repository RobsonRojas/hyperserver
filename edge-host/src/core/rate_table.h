#pragma once

// Fixed-size token-bucket table for rate limiting (openspec: productionize-runtime-p1, 3.1-3.3).
//
// Plain data only: no pointers, no heap, so it can live in shared memory created by the
// master before the workers fork. The caller serialises access (a process-shared mutex).
// Memory is bounded by the table size. Keys are 64-bit hashes; two keys with the same hash
// share a bucket, which can only make the limit stricter for those two keys.
//
// Expiry is a clock sweep: when a new key needs a slot in its probe window, a slot whose
// bucket has fully refilled is reused first, otherwise the least recently used one is evicted.

#include <cstddef>
#include <cstdint>

namespace core {

struct RateSlot {
    uint64_t hash;        // 0 means the slot is free
    int64_t tokens_micro; // tokens * 1e6, so refills stay integer
    int64_t last_ms;      // last time the bucket was touched
};

template <size_t N>
struct RateTable {
    static_assert(N >= 8 && (N & (N - 1)) == 0, "N must be a power of two, at least 8");
    static constexpr size_t kProbe = 8;

    RateSlot slots[N];
    uint64_t rejected;    // requests refused since the table was created
    uint64_t evicted;     // buckets reclaimed to make room for new keys
};

// 64-bit FNV-1a: stable across processes, cheap, good enough for bucket indexing.
inline uint64_t rate_key_hash(const char* data, size_t len) {
    uint64_t h = 1469598103934665603ULL;
    for (size_t i = 0; i < len; ++i) {
        h ^= static_cast<unsigned char>(data[i]);
        h *= 1099511628211ULL;
    }
    return h == 0 ? 1 : h;  // 0 is reserved for free slots
}

// Consumes one token for `hash`. `capacity_tokens` is the burst size and
// `refill_micro_per_second` the tokens added per second, in micro-tokens (tokens * 1e6).
// Returns true when the request is allowed.
template <size_t N>
bool rate_table_allow(RateTable<N>& table, uint64_t hash, int64_t capacity_tokens,
                      int64_t refill_micro_per_second, int64_t now_ms) {
    const int64_t kOne = 1000000;
    const int64_t capacity_micro = capacity_tokens * kOne;
    const size_t mask = N - 1;
    const size_t start = static_cast<size_t>(hash) & mask;

    RateSlot* match = nullptr;
    RateSlot* reusable = nullptr;   // free, or fully refilled and therefore safe to drop
    RateSlot* oldest = nullptr;     // least recently used, eviction candidate
    for (size_t i = 0; i < RateTable<N>::kProbe; ++i) {
        RateSlot& slot = table.slots[(start + i) & mask];
        if (slot.hash == hash) {
            match = &slot;
            break;
        }
        if (slot.hash == 0) {
            if (!reusable) reusable = &slot;
            continue;
        }
        int64_t elapsed = now_ms - slot.last_ms;
        int64_t refilled = slot.tokens_micro + elapsed * refill_micro_per_second / 1000;
        if (!reusable && refilled >= capacity_micro) {
            reusable = &slot;
        }
        if (!oldest || slot.last_ms < oldest->last_ms) oldest = &slot;
    }

    if (match) {
        int64_t elapsed = now_ms - match->last_ms;
        int64_t tokens = match->tokens_micro + elapsed * refill_micro_per_second / 1000;
        if (tokens > capacity_micro) tokens = capacity_micro;
        match->last_ms = now_ms;
        if (tokens >= kOne) {
            match->tokens_micro = tokens - kOne;
            return true;
        }
        match->tokens_micro = tokens;
        ++table.rejected;
        return false;
    }

    RateSlot* target = reusable;
    if (!target) {
        target = oldest;
        ++table.evicted;
    }
    target->hash = hash;
    target->tokens_micro = capacity_micro - kOne;
    target->last_ms = now_ms;
    return true;
}

}  // namespace core
