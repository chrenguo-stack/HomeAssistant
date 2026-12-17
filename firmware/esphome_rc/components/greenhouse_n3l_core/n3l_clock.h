#pragma once

#include "n3l_wire.h"

#include <cstdint>
#include <optional>

namespace greenhouse::n3l {

struct ClockPolicy {
    std::uint32_t drift_ppm = 50;
    std::uint32_t max_age_s = kMaxTimeSyncAgeS;
    std::uint16_t max_initial_error_s = kMaxTimeSyncErrorS;
};

struct ClockEstimate {
    std::uint64_t unix_s = 0;
    std::uint64_t error_s = 0;
};

enum class TimeSyncApplyResult : std::uint8_t {
    ok = 0,
    boot_mismatch,
    stale_path,
    replay,
    invalid_payload,
    clock_backward,
};

enum class CommandWindowResult : std::uint8_t {
    ok = 0,
    clock_unsynced,
    invalid_window,
    expired,
    not_yet_valid,
};

// Fail-closed in-memory clock for RTC-less remote nodes.
// Always starts unsynchronized after cold boot / reset until a valid TS1 arrives.
class NodeClock final {
public:
    explicit NodeClock(std::uint32_t boot_id, std::uint32_t initial_sync_seq = 0,
                       ClockPolicy policy = {}) noexcept;

    [[nodiscard]] TimeSyncApplyResult apply(std::uint32_t header_boot_id, std::uint32_t sync_seq,
                                            std::uint32_t active_path_version,
                                            const TimeSyncPayload& ts,
                                            std::uint64_t local_mono_s) noexcept;

    [[nodiscard]] std::optional<ClockEstimate> now(std::uint64_t local_mono_s) const noexcept;

    [[nodiscard]] CommandWindowResult check_command_window(
        std::uint32_t issued_unix_s, std::uint32_t expires_unix_s,
        std::uint64_t local_mono_s) const noexcept;

    void invalidate() noexcept { anchor_.reset(); }
    [[nodiscard]] std::uint32_t last_sync_seq() const noexcept { return last_sync_seq_; }
    [[nodiscard]] bool is_synced(std::uint64_t local_mono_s) const noexcept {
        return now(local_mono_s).has_value();
    }

private:
    struct Anchor {
        std::uint64_t unix_s = 0;
        std::uint64_t error_s = 0;
        std::uint64_t mono_s = 0;
        std::uint32_t max_age_s = kMaxTimeSyncAgeS;
    };

    std::uint32_t boot_id_;
    std::uint32_t last_sync_seq_;
    ClockPolicy policy_;
    std::optional<Anchor> anchor_;
};

} // namespace greenhouse::n3l
