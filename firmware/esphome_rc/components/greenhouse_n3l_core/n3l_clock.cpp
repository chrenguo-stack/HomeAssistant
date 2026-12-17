#include "n3l_clock.h"

#include <limits>

namespace greenhouse::n3l {
namespace {

std::optional<std::uint64_t> compute_drift(std::uint64_t elapsed_s, std::uint32_t ppm) noexcept {
    if (elapsed_s == 0 || ppm == 0) {
        return 0;
    }
    constexpr std::uint64_t scale = 1'000'000ULL;
    if (elapsed_s > (std::numeric_limits<std::uint64_t>::max() - (scale - 1)) / ppm) {
        return std::nullopt;
    }
    return (elapsed_s * ppm + (scale - 1)) / scale;
}

} // namespace

NodeClock::NodeClock(std::uint32_t boot_id, std::uint32_t initial_sync_seq,
                     ClockPolicy policy) noexcept
    : boot_id_(boot_id), last_sync_seq_(initial_sync_seq), policy_(policy) {}

TimeSyncApplyResult NodeClock::apply(std::uint32_t header_boot_id, std::uint32_t sync_seq,
                                     std::uint32_t active_path_version, const TimeSyncPayload& ts,
                                     std::uint64_t local_mono_s) noexcept {
    if (boot_id_ == 0 || header_boot_id != boot_id_) {
        return TimeSyncApplyResult::boot_mismatch;
    }
    if (ts.path_version == 0 || ts.path_version < active_path_version) {
        return TimeSyncApplyResult::stale_path;
    }
    if (sync_seq == 0 || sync_seq <= last_sync_seq_) {
        return TimeSyncApplyResult::replay;
    }
    if (ts.error_s > policy_.max_initial_error_s || ts.unix_s < ts.error_s ||
        ts.max_age_s < kMinTimeSyncAgeS || ts.max_age_s > policy_.max_age_s) {
        return TimeSyncApplyResult::invalid_payload;
    }
    if (const auto current = now(local_mono_s); current.has_value()) {
        // Reject backward jumps larger than combined uncertainty intervals.
        const std::uint64_t new_upper =
            (ts.unix_s > std::numeric_limits<std::uint64_t>::max() - ts.error_s)
                ? std::numeric_limits<std::uint64_t>::max()
                : ts.unix_s + ts.error_s;
        const std::uint64_t cur_lower =
            (current->unix_s > current->error_s) ? (current->unix_s - current->error_s) : 0;
        if (new_upper < cur_lower) {
            return TimeSyncApplyResult::clock_backward;
        }
    }
    anchor_ = Anchor{ts.unix_s, ts.error_s, local_mono_s, ts.max_age_s};
    last_sync_seq_ = sync_seq;
    return TimeSyncApplyResult::ok;
}

std::optional<ClockEstimate> NodeClock::now(std::uint64_t local_mono_s) const noexcept {
    if (!anchor_.has_value() || local_mono_s < anchor_->mono_s) {
        return std::nullopt;
    }
    const std::uint64_t elapsed = local_mono_s - anchor_->mono_s;
    if (elapsed > anchor_->max_age_s) {
        return std::nullopt;
    }
    const auto drift = compute_drift(elapsed, policy_.drift_ppm);
    if (!drift.has_value()) {
        return std::nullopt;
    }
    if (anchor_->unix_s > std::numeric_limits<std::uint64_t>::max() - elapsed ||
        anchor_->error_s > std::numeric_limits<std::uint64_t>::max() - *drift) {
        return std::nullopt;
    }
    return ClockEstimate{anchor_->unix_s + elapsed, anchor_->error_s + *drift};
}

CommandWindowResult NodeClock::check_command_window(std::uint32_t issued_unix_s,
                                                    std::uint32_t expires_unix_s,
                                                    std::uint64_t local_mono_s) const noexcept {
    if (expires_unix_s <= issued_unix_s || (expires_unix_s - issued_unix_s) > kMaxCommandWindowS) {
        return CommandWindowResult::invalid_window;
    }
    const auto est = now(local_mono_s);
    if (!est.has_value()) {
        return CommandWindowResult::clock_unsynced;
    }
    // Fail-closed expiry: worst-case real time (unix_s + error_s) must not exceed expires_unix_s.
    if (est->unix_s > std::numeric_limits<std::uint64_t>::max() - est->error_s ||
        est->unix_s + est->error_s > expires_unix_s) {
        return CommandWindowResult::expired;
    }
    // Allow immediate execution when real time could already be >= issued_unix_s.
    if (est->unix_s + est->error_s < issued_unix_s) {
        return CommandWindowResult::not_yet_valid;
    }
    return CommandWindowResult::ok;
}

} // namespace greenhouse::n3l
