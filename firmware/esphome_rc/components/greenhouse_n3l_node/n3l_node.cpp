#include "n3l_node.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <limits>

#if defined(ESP_PLATFORM)
#include <driver/gpio.h>
#include <driver/uart.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#endif

#if defined(N3L_HAS_ESPHOME_COMPONENT)
#include "esphome/core/log.h"
#endif

namespace greenhouse::n3l {
namespace {

using greenhouse_lora::radio::EwmConfig;
using greenhouse_lora::radio::EwmResult;
using greenhouse_lora::radio::Mode;
using greenhouse_lora::radio::TxPower;

constexpr std::uint8_t kMaxChannel = 83;
constexpr std::uint32_t kMinTelemPeriodMs = 1000;
constexpr std::size_t kRxChunkSize = 128;
constexpr int kMaxRxDrainIterations = 32;

bool valid_system_id_str(const std::string& sid) noexcept {
    if (sid.size() < 3 || sid.size() > 64) {
        return false;
    }
    for (char c : sid) {
        const bool ok = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
                        (c >= '0' && c <= '9') || c == '_' || c == '-';
        if (!ok) {
            return false;
        }
    }
    return true;
}

bool valid_role(NodeRoleCode role) noexcept {
    return role == NodeRoleCode::sensor_battery || role == NodeRoleCode::control_mains ||
           role == NodeRoleCode::mixed_mains;
}

std::uint32_t splitmix32(std::uint32_t x) noexcept {
    x += 0x9E3779B9u;
    x = (x ^ (x >> 16u)) * 0x85EBCA6Bu;
    x = (x ^ (x >> 13u)) * 0xC2B2AE35u;
    return x ^ (x >> 16u);
}

bool is_gw_healthy(std::uint8_t flags) noexcept {
    return (flags & kGwFlagHealthyMask) == kGwFlagHealthyMask;
}

struct BatterySleepGuard {
    greenhouse_lora::radio::Ewm22mDriver& radio;
    bool active;
    NodeStats& stats;

    ~BatterySleepGuard() {
        if (active && radio.mode() != Mode::sleep_3) {
            if (radio.set_mode(Mode::sleep_3) != EwmResult::ok) {
                ++stats.radio_errors;
            }
        }
    }
};

} // namespace

N3lNode::N3lNode(const NodeConfig& cfg, greenhouse_lora::radio::Ewm22mDriver& radio,
                 const CryptoBackend& crypto, StateStore& store)
    : cfg_(cfg), radio_(radio), crypto_(crypto), store_(store) {}

bool is_nonzero_key(const Key32& key) noexcept {
    std::uint8_t acc = 0;
    for (std::uint8_t b : key) {
        acc = static_cast<std::uint8_t>(acc | b);
    }
    return acc != 0;
}

bool N3lNode::validate_config() const noexcept {
    if (!valid_system_id_str(cfg_.system_id)) {
        return false;
    }
    if (!is_valid_unicast_short(cfg_.short_addr)) {
        return false;
    }
    if (!valid_role(cfg_.role)) {
        return false;
    }
    if (!is_nonzero_key(cfg_.node_root_key) || !is_nonzero_key(cfg_.cluster_link_key)) {
        return false;
    }
    if (cfg_.initial_key_epoch == 0 || cfg_.channel > kMaxChannel) {
        return false;
    }
    if (cfg_.primary_gw_short != kShortUnbound && !is_valid_unicast_short(cfg_.primary_gw_short)) {
        return false;
    }
    if (cfg_.backup_gw_short != kShortUnbound && !is_valid_unicast_short(cfg_.backup_gw_short)) {
        return false;
    }
    return true;
}

void N3lNode::seed_prng() noexcept {
    std::uint32_t seed = splitmix32(static_cast<std::uint32_t>(cfg_.short_addr) ^
                                    (static_cast<std::uint32_t>(cfg_.role) << 16u));
    seed = splitmix32(seed ^ state_.boot_id);
    seed = splitmix32(seed ^ cfg_.rng_seed);
    rng_state_ = (seed == 0) ? 0x6D2B79F5u : seed;
}

std::uint32_t N3lNode::next_prng() noexcept {
    std::uint32_t x = rng_state_;
    x ^= x << 13u;
    x ^= x >> 17u;
    x ^= x << 5u;
    rng_state_ = (x == 0) ? 0x6D2B79F5u : x;
    return rng_state_;
}

std::uint32_t N3lNode::next_nonce() noexcept {
    const std::uint32_t v = next_prng();
    return v == 0 ? 1u : v;
}

std::uint32_t N3lNode::effective_telem_base_ms() const noexcept {
    if (cfg_.telem_base_period_ms != 0) {
        return std::max(cfg_.telem_base_period_ms, kMinTelemPeriodMs);
    }
    return is_battery_role() ? kDefaultBatteryTelemPeriodMs : kDefaultMainsTelemPeriodMs;
}

std::uint32_t N3lNode::effective_telem_jitter_ms() const noexcept {
    if (cfg_.telem_jitter_ms != 0) {
        return cfg_.telem_jitter_ms;
    }
    return is_battery_role() ? kDefaultBatteryTelemJitterMs : kDefaultMainsTelemJitterMs;
}

std::uint32_t N3lNode::effective_probe_interval_ms() const noexcept {
    if (cfg_.probe_interval_ms != 0) {
        return cfg_.probe_interval_ms;
    }
    return is_battery_role() ? kDefaultBatteryProbeIntervalMs : kDefaultMainsProbeIntervalMs;
}

std::uint32_t N3lNode::effective_probe_timeout_ms() const noexcept {
    return cfg_.probe_timeout_ms != 0 ? cfg_.probe_timeout_ms : kDefaultProbeTimeoutMs;
}

std::uint32_t N3lNode::effective_probe_retry_delay_ms() const noexcept {
    if (cfg_.probe_retry_delay_ms != 0) {
        return cfg_.probe_retry_delay_ms;
    }
    return is_battery_role() ? kDefaultBatteryProbeRetryDelayMs : kDefaultMainsProbeRetryDelayMs;
}

std::uint8_t N3lNode::effective_probe_miss_threshold() const noexcept {
    return cfg_.probe_miss_threshold != 0 ? cfg_.probe_miss_threshold : kDefaultProbeMissThreshold;
}

std::uint32_t N3lNode::compute_next_telem_delay_ms() noexcept {
    const std::uint32_t base = effective_telem_base_ms();
    const std::uint32_t jitter = effective_telem_jitter_ms();
    const std::uint64_t span = static_cast<std::uint64_t>(jitter) * 2ULL + 1ULL;
    const std::uint64_t r = static_cast<std::uint64_t>(next_prng()) % span;
    const std::int64_t offset = static_cast<std::int64_t>(r) - static_cast<std::int64_t>(jitter);
    std::int64_t delay = static_cast<std::int64_t>(base) + offset;
    if (delay < static_cast<std::int64_t>(kMinTelemPeriodMs)) {
        delay = static_cast<std::int64_t>(kMinTelemPeriodMs);
    }
    if (delay > static_cast<std::int64_t>(std::numeric_limits<std::uint32_t>::max())) {
        delay = static_cast<std::int64_t>(std::numeric_limits<std::uint32_t>::max());
    }
    last_telem_delay_ms_ = static_cast<std::uint32_t>(delay);
    return last_telem_delay_ms_;
}

NodeResult N3lNode::begin(std::uint64_t now_ms) {
    initialized_ = false;
    if (!validate_config()) {
        return NodeResult::invalid_config;
    }

    // M6-07 / KF-184: Restore persisted state from n3l_state and monotonically advance boot_id.
    PersistedState loaded{};
    if (!advance_boot_id(store_, loaded, cfg_.allow_fresh_state_init, &last_state_load_status_)) {
        ++stats_.storage_errors;
        return NodeResult::storage_error;
    }

    PersistedState reconciled = loaded;
    bool needs_save = false;
    if (reconciled.key_epoch < cfg_.initial_key_epoch) {
        reconciled.key_epoch = cfg_.initial_key_epoch;
        needs_save = true;
    }
    if (reconciled.active_gw == kShortUnbound && cfg_.primary_gw_short != kShortUnbound) {
        reconciled.active_gw = cfg_.primary_gw_short;
        if (reconciled.path_ver == 0) {
            reconciled.path_ver = 1;
        }
        needs_save = true;
    }
    if (reconciled.backup_gw == kShortUnbound && cfg_.backup_gw_short != kShortUnbound &&
        cfg_.backup_gw_short != reconciled.active_gw) {
        reconciled.backup_gw = cfg_.backup_gw_short;
        needs_save = true;
    }
    if (needs_save) {
        if (!commit_monotonic_state(store_, loaded, reconciled)) {
            ++stats_.storage_errors;
            return NodeResult::storage_error;
        }
    }
    state_ = reconciled;

    // M6-06 / M6-07: Cold boot ALWAYS resets clock to unsynced, bound to new boot_id & persisted sync_seq.
    clock_ = NodeClock(state_.boot_id, state_.sync_seq, cfg_.clock_policy);
    seed_prng();

    // M6-02 & M5 hardware iron rules:
    // 1. Always enter Mode 2 (9600 8N1) on boot.
    // 2. Always call apply_config(cfg, false) (0xC2 temp write + explicit CRYPT_H/L = 0x00, 0x00).
    // 3. Enter Mode 0 (mains control/mixed) or Mode 3 (battery monitoring). NEVER Mode 1 WOR.
    if (radio_.begin(Mode::config_2) != EwmResult::ok) {
        ++stats_.radio_errors;
        return NodeResult::radio_error;
    }

    EwmConfig ewm_cfg{};
    ewm_cfg.address = cfg_.short_addr;
    ewm_cfg.net_id = cfg_.net_id;
    ewm_cfg.baud = cfg_.baud;
    ewm_cfg.air_rate = cfg_.air_rate;
    ewm_cfg.sub_packet = cfg_.sub_packet;
    ewm_cfg.power = cfg_.tx_power;
    ewm_cfg.channel = cfg_.channel;
    ewm_cfg.fixed_transmission = true;
    ewm_cfg.enable_rssi_byte = cfg_.enable_rssi_byte;
    ewm_cfg.enable_lbt = cfg_.enable_lbt;

    if (radio_.apply_config(ewm_cfg, /*persist=*/false) != EwmResult::ok) {
        ++stats_.radio_errors;
        return NodeResult::radio_error;
    }

    const Mode operational_mode = is_battery_role() ? Mode::sleep_3 : Mode::normal_0;
    if (radio_.set_mode(operational_mode) != EwmResult::ok) {
        ++stats_.radio_errors;
        return NodeResult::radio_error;
    }

    extractor_.clear();
    boot_ms_ = now_ms;
    sample_seq_ = 0;
    probe_seq_ = 0;
    effect_count_ = 0;
    probe_pending_ = false;
    probe_is_discovery_ = false;
    recovered_active_gw_seen_ = false;
    pending_probe_nonce_ = 0;
    consecutive_probe_misses_ = 0;

    link_state_ = (state_.active_gw == kShortUnbound) ? LinkState::unbound : LinkState::healthy;
    next_telem_ms_ = now_ms + compute_next_telem_delay_ms();
    next_probe_ms_ =
        (state_.active_gw == kShortUnbound) ? now_ms : (now_ms + effective_probe_interval_ms());

    initialized_ = true;
    return NodeResult::ok;
}

NodeResult N3lNode::begin_battery_wake() {
    if (!initialized_) {
        return NodeResult::not_initialized;
    }
    if (!is_battery_role()) {
        return NodeResult::ok;
    }
    if (radio_.mode() != Mode::normal_0) {
        if (radio_.set_mode(Mode::normal_0) != EwmResult::ok) {
            ++stats_.radio_errors;
            return NodeResult::radio_error;
        }
    }
    return NodeResult::ok;
}

NodeResult N3lNode::end_battery_wake() {
    if (!initialized_) {
        return NodeResult::not_initialized;
    }
    if (!is_battery_role()) {
        return NodeResult::ok;
    }
    if (radio_.mode() != Mode::sleep_3) {
        if (radio_.set_mode(Mode::sleep_3) != EwmResult::ok) {
            ++stats_.radio_errors;
            return NodeResult::radio_error;
        }
    }
    return NodeResult::ok;
}

NodeResult N3lNode::send_telem_locked(std::uint64_t now_ms, const TelemetrySample& sample) {
    if (state_.active_gw == kShortUnbound) {
        return NodeResult::no_active_gateway;
    }
    const std::uint64_t mono_s = now_ms / 1000ULL;
    const auto clock_est = clock_.now(mono_s);

    FrameHeader hdr{};
    hdr.type = FrameType::telem;
    hdr.flags = static_cast<std::uint8_t>(
        (clock_est.has_value() ? kTelemFlagClockValid : 0u) |
        (sample.mains_powered ? kTelemFlagMainsPowered : 0u));
    hdr.src_short = cfg_.short_addr;
    hdr.dst_short = state_.active_gw;
    hdr.key_epoch = state_.key_epoch;
    hdr.boot_id = state_.boot_id;
    hdr.seq = sample_seq_ + 1u;

    TelemPayload body{};
    body.uptime_s =
        static_cast<std::uint32_t>((now_ms >= boot_ms_ ? (now_ms - boot_ms_) : 0ULL) / 1000ULL);
    body.sampled_unix_s = clock_est.has_value() ? static_cast<std::uint32_t>(clock_est->unix_s) : 0u;
    body.vbat_mv = sample.vbat_mv;
    body.battery_pct = sample.battery_pct;
    body.metrics = sample.metrics;
    for (auto& m : body.metrics) {
        if (m.quality != QualityCode::ok) {
            m.raw = 0;
        }
    }

    std::vector<std::uint8_t> wire;
    if (seal_telem(crypto_, cfg_.system_id, cfg_.node_root_key, hdr, body, wire) != WireError::ok) {
        return NodeResult::wire_error;
    }
    if (wire.size() > kMaxFrameSize) {
        return NodeResult::wire_error;
    }

    if (radio_.send_fixed(state_.active_gw, cfg_.channel, wire.data(), wire.size()) !=
        EwmResult::ok) {
        ++stats_.radio_errors;
        return NodeResult::radio_error;
    }

    ++sample_seq_;
    ++stats_.telem_sent;
    next_telem_ms_ = now_ms + compute_next_telem_delay_ms();
    return NodeResult::ok;
}

NodeResult N3lNode::send_telemetry(std::uint64_t now_ms, const TelemetrySample& sample) {
    if (!initialized_) {
        return NodeResult::not_initialized;
    }
    const bool need_wake = is_battery_role() && (radio_.mode() != Mode::normal_0);
    if (need_wake) {
        if (radio_.set_mode(Mode::normal_0) != EwmResult::ok) {
            ++stats_.radio_errors;
            return NodeResult::radio_error;
        }
    }
    BatterySleepGuard sleep_guard{radio_, need_wake, stats_};
    return send_telem_locked(now_ms, sample);
}

NodeResult N3lNode::run_battery_cycle(std::uint64_t now_ms, const TelemetrySample& sample,
                                      bool allow_probe) {
    if (!initialized_) {
        return NodeResult::not_initialized;
    }
    if (!is_battery_role()) {
        const NodeResult res = send_telem_locked(now_ms, sample);
        if (allow_probe) {
            poll(now_ms);
        }
        return res;
    }

    if (radio_.mode() != Mode::normal_0) {
        if (radio_.set_mode(Mode::normal_0) != EwmResult::ok) {
            ++stats_.radio_errors;
            return NodeResult::radio_error;
        }
    }
    // Guarantee return to Mode 3 sleep on all exit paths.
    BatterySleepGuard sleep_guard{radio_, true, stats_};

    const std::uint32_t timeout_ms = effective_probe_timeout_ms();

    // If unbound, attempt initial discovery before sending telemetry.
    if (state_.active_gw == kShortUnbound && allow_probe) {
        if (send_probe_ping(now_ms, kShortBroadcast, /*discovery=*/true) == NodeResult::ok) {
            drain_rx_and_process(now_ms, timeout_ms);
            if (probe_pending_) {
                handle_probe_timeout(now_ms + timeout_ms);
            }
        }
    }

    const std::uint16_t pre_gw = state_.active_gw;
    const std::uint32_t pre_path = state_.path_ver;
    const std::uint32_t pre_ho_count = stats_.handovers_completed;
    last_handover_tx_ok_ = false;
    last_handover_result_ = NodeResult::ok;

    NodeResult telem_res = NodeResult::no_active_gateway;
    if (state_.active_gw != kShortUnbound) {
        telem_res = send_telem_locked(now_ms, sample);
    } else {
        // Still advance jittered schedule so wake loop never busy-spins.
        next_telem_ms_ = now_ms + compute_next_telem_delay_ms();
    }

    std::uint64_t cycle_now_ms = now_ms;
    if (allow_probe && state_.active_gw != kShortUnbound &&
        (now_ms >= next_probe_ms_ || link_state_ == LinkState::discovering_backup)) {
        const bool is_disc = (link_state_ == LinkState::discovering_backup);
        const std::uint16_t dst = is_disc ? kShortBroadcast : state_.active_gw;
        if (send_probe_ping(cycle_now_ms, dst, is_disc) == NodeResult::ok) {
            drain_rx_and_process(cycle_now_ms, timeout_ms);
            // Do NOT prematurely time out a newly-emitted broadcast discovery probe that
            // handle_probe_pong() just triggered on an unhealthy/inactive active PONG (KF-188).
            if (probe_pending_ && (is_disc || !probe_is_discovery_)) {
                cycle_now_ms += timeout_ms;
                handle_probe_timeout(cycle_now_ms);
            }
            // If active probe missed threshold or active GW reported unhealthy,
            // a broadcast discovery probe was immediately emitted; collect backup PONG now.
            if (probe_pending_ && probe_is_discovery_) {
                drain_rx_and_process(cycle_now_ms, timeout_ms);
                if (probe_pending_) {
                    cycle_now_ms += timeout_ms;
                    handle_probe_timeout(cycle_now_ms);
                }
            }
        }
    }

    // KF-180 / KF-188: If this wake committed a monotonic HANDOVER (either switching to a
    // backup GW or re-activating a rebooted active GW) and HANDOVER TX succeeded, immediately
    // deliver a fresh TELEM frame before returning to Mode 3 sleep so first post-recovery
    // sample meets the Q3 <= 120 s SLA without waiting for another wake cycle.
    const bool failover_succeeded =
        (pre_gw != kShortUnbound) && (stats_.handovers_completed > pre_ho_count) &&
        last_handover_tx_ok_ && (state_.path_ver > pre_path);
    if (failover_succeeded) {
        telem_res = send_telem_locked(cycle_now_ms, sample);
    } else if (last_handover_result_ != NodeResult::ok) {
        telem_res = last_handover_result_;
    }

    return telem_res;
}

NodeResult N3lNode::trigger_probe(std::uint64_t now_ms) {
    if (!initialized_) {
        return NodeResult::not_initialized;
    }
    if (radio_.mode() != Mode::normal_0) {
        return NodeResult::radio_error;
    }
    const bool discovery =
        (state_.active_gw == kShortUnbound || link_state_ == LinkState::discovering_backup);
    const std::uint16_t dst = discovery ? kShortBroadcast : state_.active_gw;
    return send_probe_ping(now_ms, dst, discovery);
}

NodeResult N3lNode::send_probe_ping(std::uint64_t now_ms, std::uint16_t dst_short, bool discovery) {
    const std::uint32_t nonce = next_nonce();
    FrameHeader hdr{};
    hdr.type = FrameType::probe_ping;
    hdr.flags = 0;
    hdr.src_short = cfg_.short_addr;
    hdr.dst_short = dst_short;
    hdr.key_epoch = state_.key_epoch;
    hdr.boot_id = state_.boot_id;
    hdr.seq = probe_seq_ + 1u;

    ProbePingPayload body{};
    body.path_version = state_.path_ver;
    body.nonce_u32 = nonce;
    body.role = cfg_.role;

    std::vector<std::uint8_t> wire;
    if (seal_probe_ping(crypto_, cfg_.system_id, cfg_.cluster_link_key, hdr, body, wire) !=
        WireError::ok) {
        return NodeResult::wire_error;
    }
    if (radio_.send_fixed(dst_short, cfg_.channel, wire.data(), wire.size()) != EwmResult::ok) {
        ++stats_.radio_errors;
        return NodeResult::radio_error;
    }

    ++probe_seq_;
    ++stats_.probe_sent;
    probe_pending_ = true;
    probe_is_discovery_ = discovery;
    recovered_active_gw_seen_ = false;
    pending_probe_nonce_ = nonce;
    probe_sent_ms_ = now_ms;
    link_state_ = discovery ? (state_.active_gw == kShortUnbound ? LinkState::unbound
                                                                 : LinkState::discovering_backup)
                            : LinkState::probing_active;
    return NodeResult::ok;
}

NodeResult N3lNode::commit_handover(std::uint64_t now_ms, std::uint16_t new_gw,
                                    HandoverReason reason) {
    last_handover_tx_ok_ = false;
    if (!is_valid_unicast_short(new_gw)) {
        last_handover_result_ = NodeResult::invalid_config;
        return NodeResult::invalid_config;
    }
    if (state_.path_ver == std::numeric_limits<std::uint32_t>::max()) {
        last_handover_result_ = NodeResult::storage_error;
        return NodeResult::storage_error;
    }

    const std::uint16_t prev_gw = state_.active_gw;
    PersistedState next = state_;
    next.active_gw = new_gw;
    if (prev_gw != kShortUnbound && prev_gw != new_gw) {
        next.backup_gw = prev_gw;
    } else if (next.backup_gw == new_gw) {
        next.backup_gw = kShortUnbound;
    }
    next.path_ver = state_.path_ver + 1u;

    if (!commit_monotonic_state(store_, state_, next)) {
        ++stats_.storage_errors;
        last_handover_result_ = NodeResult::storage_error;
        return NodeResult::storage_error;
    }
    state_ = next;

    FrameHeader hdr{};
    hdr.type = FrameType::handover;
    hdr.flags = 0;
    hdr.src_short = cfg_.short_addr;
    hdr.dst_short = new_gw;
    hdr.key_epoch = state_.key_epoch;
    hdr.boot_id = state_.boot_id;
    hdr.seq = probe_seq_ + 1u;

    HandoverPayload body{};
    body.new_path_version = state_.path_ver;
    body.prev_gw_short = prev_gw;
    body.reason = reason;

    std::vector<std::uint8_t> wire;
    if (seal_handover(crypto_, cfg_.system_id, cfg_.cluster_link_key, hdr, body, wire) !=
        WireError::ok) {
        probe_pending_ = false;
        probe_is_discovery_ = false;
        link_state_ = LinkState::discovering_backup;
        next_probe_ms_ = now_ms + effective_probe_retry_delay_ms();
        last_handover_result_ = NodeResult::wire_error;
        return NodeResult::wire_error;
    }
    if (radio_.send_fixed(new_gw, cfg_.channel, wire.data(), wire.size()) != EwmResult::ok) {
        ++stats_.radio_errors;
        probe_pending_ = false;
        probe_is_discovery_ = false;
        // Preserve committed monotonic path_ver (never regress), schedule bounded retry.
        link_state_ = LinkState::discovering_backup;
        next_probe_ms_ = now_ms + effective_probe_retry_delay_ms();
        last_handover_result_ = NodeResult::radio_error;
        return NodeResult::radio_error;
    }

    ++probe_seq_;
    ++stats_.handovers_completed;
    last_handover_tx_ok_ = true;
    last_handover_result_ = NodeResult::ok;
    probe_pending_ = false;
    probe_is_discovery_ = false;
    recovered_active_gw_seen_ = false;
    consecutive_probe_misses_ = 0;
    link_state_ = LinkState::healthy;
    next_probe_ms_ = now_ms + effective_probe_interval_ms();
    return NodeResult::ok;
}

void N3lNode::send_cmd_ack(const FrameHeader& req_hdr, CmdStatusCode status,
                           std::uint32_t executed_unix_s) {
    const std::uint16_t target_gw =
        (state_.active_gw != kShortUnbound) ? state_.active_gw : req_hdr.src_short;
    if (!is_valid_unicast_short(target_gw)) {
        return;
    }

    FrameHeader ack_hdr{};
    ack_hdr.type = FrameType::cmd_ack;
    ack_hdr.flags = 0;
    ack_hdr.src_short = cfg_.short_addr;
    ack_hdr.dst_short = target_gw;
    ack_hdr.key_epoch = state_.key_epoch;
    ack_hdr.boot_id = state_.boot_id;
    ack_hdr.seq = req_hdr.seq;

    CmdAckPayload ack_body{};
    ack_body.path_version = (state_.path_ver > 0) ? state_.path_ver : 1u;
    ack_body.status = status;
    ack_body.executed_unix_s = executed_unix_s;
    ack_body.cmd_high_water = state_.cmd_hw;
    ack_body.effect_count = effect_count_;

    std::vector<std::uint8_t> wire;
    if (seal_cmd_ack(crypto_, cfg_.system_id, cfg_.node_root_key, ack_hdr, ack_body, wire) !=
        WireError::ok) {
        return;
    }
    if (radio_.send_fixed(target_gw, cfg_.channel, wire.data(), wire.size()) != EwmResult::ok) {
        ++stats_.radio_errors;
        return;
    }
    ++stats_.cmd_acks_sent;
}

void N3lNode::poll(std::uint64_t now_ms) {
    if (!initialized_) {
        return;
    }
    if (radio_.mode() != Mode::normal_0) {
        return;
    }
    drain_rx_and_process(now_ms, /*first_read_timeout_ms=*/0);
    tick_link_supervisor(now_ms);
}

void N3lNode::drain_rx_and_process(std::uint64_t now_ms, std::uint32_t first_read_timeout_ms) {
    std::array<std::uint8_t, kRxChunkSize> buf{};
    const bool started_discovery = probe_is_discovery_;
    std::uint32_t follow_up_budget_ms = std::min<std::uint32_t>(first_read_timeout_ms, 800u);
    for (int iter = 0; iter < kMaxRxDrainIterations; ++iter) {
        std::uint32_t timeout = 0u;
        if (iter == 0) {
            timeout = first_read_timeout_ms;
        } else if (first_read_timeout_ms > 0u && probe_pending_ &&
                   probe_is_discovery_ == started_discovery && follow_up_budget_ms > 0u) {
            timeout = std::min<std::uint32_t>(follow_up_budget_ms, 500u);
            follow_up_budget_ms -= timeout;
        }
        const std::size_t n = radio_.read_bytes(buf.data(), buf.size(), timeout);
        if (n == 0) {
            break;
        }
        extractor_.push(buf.data(), n);
        std::vector<std::uint8_t> frame;
        while (extractor_.pop_frame(frame)) {
            process_rx_frame(frame, now_ms);
        }
        if (first_read_timeout_ms > 0u &&
            (!probe_pending_ || probe_is_discovery_ != started_discovery)) {
            break;
        }
    }
}

void N3lNode::process_rx_frame(const std::vector<std::uint8_t>& frame, std::uint64_t now_ms) {
    FrameHeader hdr{};
    if (peek_header(frame.data(), frame.size(), hdr) != WireError::ok) {
        ++stats_.rx_drop_invalid;
        return;
    }
    ++stats_.rx_frames_processed;
    switch (hdr.type) {
        case FrameType::time_sync:
            handle_time_sync(frame, now_ms);
            break;
        case FrameType::cmd_req:
            handle_cmd_req(frame, now_ms);
            break;
        case FrameType::probe_pong:
            handle_probe_pong(frame, now_ms);
            break;
        default:
            // Nodes ignore uplinks (TELEM/CMD_ACK/PROBE_PING/HANDOVER).
            ++stats_.rx_drop_invalid;
            break;
    }
}

void N3lNode::handle_time_sync(const std::vector<std::uint8_t>& frame, std::uint64_t now_ms) {
    FrameHeader hdr{};
    TimeSyncPayload body{};
    if (open_time_sync(crypto_, cfg_.system_id, cfg_.node_root_key, frame.data(), frame.size(), hdr,
                       body) != WireError::ok) {
        ++stats_.rx_drop_invalid;
        return;
    }
    if (hdr.dst_short != cfg_.short_addr) {
        ++stats_.rx_drop_addr;
        return;
    }
    if (hdr.key_epoch != state_.key_epoch) {
        ++stats_.rx_drop_invalid;
        return;
    }
    if (state_.active_gw != kShortUnbound && hdr.src_short != state_.active_gw) {
        ++stats_.rx_drop_stale_path;
        ++stats_.time_sync_rejected;
        return;
    }

    const std::uint64_t mono_s = now_ms / 1000ULL;
    const TimeSyncApplyResult res =
        clock_.apply(hdr.boot_id, hdr.seq, state_.path_ver, body, mono_s);
    if (res != TimeSyncApplyResult::ok) {
        ++stats_.time_sync_rejected;
        return;
    }

    PersistedState next = state_;
    next.sync_seq = hdr.seq;
    if (!commit_monotonic_state(store_, state_, next)) {
        // Fail-closed: if durable sync_seq persistence fails, invalidate the clock.
        clock_.invalidate();
        ++stats_.storage_errors;
        ++stats_.time_sync_rejected;
        return;
    }
    state_ = next;
    ++stats_.time_sync_applied;
}

void N3lNode::handle_cmd_req(const std::vector<std::uint8_t>& frame, std::uint64_t now_ms) {
    FrameHeader hdr{};
    CmdReqPayload body{};
    if (open_cmd_req(crypto_, cfg_.system_id, cfg_.node_root_key, frame.data(), frame.size(), hdr,
                     body) != WireError::ok) {
        ++stats_.rx_drop_invalid;
        return;
    }
    if (hdr.dst_short != cfg_.short_addr) {
        ++stats_.rx_drop_addr;
        return;
    }
    if (hdr.key_epoch != state_.key_epoch) {
        ++stats_.rx_drop_invalid;
        return;
    }

    // 1. Strict monotonic anti-replay check (survives cold reboot via n3l_state.cmd_hw).
    if (hdr.seq <= state_.cmd_hw) {
        ++stats_.cmd_rejected;
        send_cmd_ack(hdr, CmdStatusCode::reject_replay, 0);
        return;
    }

    // 2. Single-active-path check (reject old path_version or non-active gateway).
    if (state_.path_ver == 0 || body.path_version != state_.path_ver ||
        (state_.active_gw != kShortUnbound && hdr.src_short != state_.active_gw)) {
        ++stats_.cmd_rejected;
        ++stats_.rx_drop_stale_path;
        send_cmd_ack(hdr, CmdStatusCode::reject_stale_path, 0);
        return;
    }

    // 3. Fail-closed TS1 clock & execution window check.
    const std::uint64_t mono_s = now_ms / 1000ULL;
    const CommandWindowResult win =
        clock_.check_command_window(body.issued_unix_s, body.expires_unix_s, mono_s);
    if (win == CommandWindowResult::clock_unsynced) {
        ++stats_.cmd_rejected;
        send_cmd_ack(hdr, CmdStatusCode::reject_clock_unsynced, 0);
        return;
    }
    if (win != CommandWindowResult::ok) {
        ++stats_.cmd_rejected;
        send_cmd_ack(hdr, CmdStatusCode::reject_expired, 0);
        return;
    }

    // 4. Role & action validation before mutating durable high-water mark.
    if (is_battery_role()) {
        ++stats_.cmd_rejected;
        send_cmd_ack(hdr, CmdStatusCode::reject_invalid_action, 0);
        return;
    }
    if (body.action_code != kActionNoopPing && body.action_code != kActionRelaySet) {
        ++stats_.cmd_rejected;
        send_cmd_ack(hdr, CmdStatusCode::reject_invalid_action, 0);
        return;
    }
    if (body.action_code == kActionRelaySet && !cmd_handler_) {
        ++stats_.cmd_rejected;
        send_cmd_ack(hdr, CmdStatusCode::reject_invalid_action, 0);
        return;
    }

    // 5. Atomically persist cmd_hw BEFORE committing any physical side effect.
    PersistedState next = state_;
    next.cmd_hw = hdr.seq;
    if (!commit_monotonic_state(store_, state_, next)) {
        ++stats_.storage_errors;
        ++stats_.cmd_rejected;
        send_cmd_ack(hdr, CmdStatusCode::exec_failed, 0);
        return;
    }
    state_ = next;

    // 6. Execute callback ONCE and reply with authenticated CMD_ACK.
    CmdStatusCode exec_status = CmdStatusCode::exec_ok;
    if (cmd_handler_) {
        exec_status = cmd_handler_(hdr.seq, body.action_code, body.args);
    }
    if (exec_status == CmdStatusCode::exec_ok) {
        ++effect_count_;
        ++stats_.cmd_executed;
        const auto est = clock_.now(mono_s);
        const std::uint32_t exec_unix =
            est.has_value() ? static_cast<std::uint32_t>(est->unix_s) : 0u;
        send_cmd_ack(hdr, CmdStatusCode::exec_ok, exec_unix);
    } else {
        ++stats_.cmd_rejected;
        send_cmd_ack(hdr, exec_status, 0);
    }
}

void N3lNode::handle_probe_pong(const std::vector<std::uint8_t>& frame, std::uint64_t now_ms) {
    FrameHeader hdr{};
    ProbePongPayload body{};
    if (open_probe_pong(crypto_, cfg_.system_id, cfg_.cluster_link_key, frame.data(), frame.size(),
                        hdr, body) != WireError::ok) {
        ++stats_.rx_drop_invalid;
        return;
    }
    if (hdr.dst_short != cfg_.short_addr) {
        ++stats_.rx_drop_addr;
        return;
    }
    if (hdr.key_epoch != state_.key_epoch) {
        ++stats_.rx_drop_invalid;
        return;
    }
    if (!probe_pending_ || body.echo_nonce_u32 != pending_probe_nonce_) {
        ++stats_.rx_ignored_non_active_pong;
        return;
    }

    const bool healthy = is_gw_healthy(body.gw_status_flags);

    if (!probe_is_discovery_) {
        // Active gateway health check: NEVER preempt from a non-active gateway.
        if (hdr.src_short != state_.active_gw) {
            ++stats_.rx_ignored_non_active_pong;
            return;
        }
        probe_pending_ = false;
        if (healthy) {
            ++stats_.probe_pong_ok;
            consecutive_probe_misses_ = 0;
            link_state_ = LinkState::healthy;
            next_probe_ms_ = now_ms + effective_probe_interval_ms();
        } else {
            // Active gateway explicitly reports MQTT down or not accepting: failover immediately.
            consecutive_probe_misses_ = effective_probe_miss_threshold();
            link_state_ = LinkState::discovering_backup;
            (void)send_probe_ping(now_ms, kShortBroadcast, /*discovery=*/true);
        }
        return;
    }

    // Discovery mode (unbound initial bind OR failover from dead active gateway).
    if (!healthy) {
        return;
    }

    if (state_.active_gw == kShortUnbound) {
        ++stats_.probe_pong_ok;
        (void)commit_handover(now_ms, hdr.src_short, HandoverReason::initial_bind);
        return;
    }

    if (hdr.src_short == state_.active_gw) {
        // Record that the old active GW recovered, but allow backup gateways until timeout.
        recovered_active_gw_seen_ = true;
        return;
    }

    // Healthy backup gateway responded: failover with monotonic path_version + HANDOVER.
    ++stats_.probe_pong_ok;
    const HandoverReason reason =
        is_battery_role() ? HandoverReason::primary_timeout : HandoverReason::control_failover;
    (void)commit_handover(now_ms, hdr.src_short, reason);
}

void N3lNode::handle_probe_timeout(std::uint64_t now_ms) {
    probe_pending_ = false;
    ++stats_.probe_timeouts;

    if (!probe_is_discovery_) {
        ++consecutive_probe_misses_;
        if (consecutive_probe_misses_ >= effective_probe_miss_threshold()) {
            link_state_ = LinkState::discovering_backup;
            (void)send_probe_ping(now_ms, kShortBroadcast, /*discovery=*/true);
        } else {
            link_state_ = LinkState::healthy;
            next_probe_ms_ = now_ms + effective_probe_retry_delay_ms();
        }
        return;
    }

    // Discovery probe timed out.
    if (recovered_active_gw_seen_ && state_.active_gw != kShortUnbound) {
        recovered_active_gw_seen_ = false;
        // KF-188: Re-announce HANDOVER (path_ver + 1) to the recovered active gateway so
        // a rebooted standby/primary gateway re-activates this child in RAM and syncs T1.
        const HandoverReason reason =
            is_battery_role() ? HandoverReason::primary_timeout : HandoverReason::control_failover;
        (void)commit_handover(now_ms, state_.active_gw, reason);
        return;
    }

    next_probe_ms_ = now_ms + effective_probe_retry_delay_ms();
}

void N3lNode::tick_link_supervisor(std::uint64_t now_ms) {
    if (probe_pending_) {
        if (now_ms >= probe_sent_ms_ && (now_ms - probe_sent_ms_) >= effective_probe_timeout_ms()) {
            handle_probe_timeout(now_ms);
        }
        return;
    }
    if (now_ms >= next_probe_ms_) {
        const bool discovery =
            (state_.active_gw == kShortUnbound || link_state_ == LinkState::discovering_backup);
        const std::uint16_t dst = discovery ? kShortBroadcast : state_.active_gw;
        (void)send_probe_ping(now_ms, dst, discovery);
    }
}

#if defined(ESP_PLATFORM)

EspIdfEwmPort::EspIdfEwmPort(int uart_port, int tx_pin, int rx_pin, int m0_pin, int m1_pin,
                             int aux_pin) noexcept
    : uart_port_(uart_port),
      tx_pin_(tx_pin),
      rx_pin_(rx_pin),
      m0_pin_(m0_pin),
      m1_pin_(m1_pin),
      aux_pin_(aux_pin) {}

EspIdfEwmPort::~EspIdfEwmPort() {
    if (installed_) {
        (void)uart_driver_delete(static_cast<uart_port_t>(uart_port_));
        installed_ = false;
    }
}

bool EspIdfEwmPort::init_hardware() {
    gpio_config_t out_cfg{};
    out_cfg.pin_bit_mask = (1ULL << m0_pin_) | (1ULL << m1_pin_);
    out_cfg.mode = GPIO_MODE_OUTPUT;
    out_cfg.pull_up_en = GPIO_PULLUP_DISABLE;
    out_cfg.pull_down_en = GPIO_PULLDOWN_DISABLE;
    out_cfg.intr_type = GPIO_INTR_DISABLE;
    if (gpio_config(&out_cfg) != ESP_OK) {
        return false;
    }

    gpio_config_t in_cfg{};
    in_cfg.pin_bit_mask = (1ULL << aux_pin_);
    in_cfg.mode = GPIO_MODE_INPUT;
    in_cfg.pull_up_en = GPIO_PULLUP_ENABLE;
    in_cfg.pull_down_en = GPIO_PULLDOWN_DISABLE;
    in_cfg.intr_type = GPIO_INTR_DISABLE;
    if (gpio_config(&in_cfg) != ESP_OK) {
        return false;
    }

    uart_config_t ucfg{};
    ucfg.baud_rate = 9600;
    ucfg.data_bits = UART_DATA_8_BITS;
    ucfg.parity = UART_PARITY_DISABLE;
    ucfg.stop_bits = UART_STOP_BITS_1;
    ucfg.flow_ctrl = UART_HW_FLOWCTRL_DISABLE;
    ucfg.source_clk = UART_SCLK_DEFAULT;

    const auto port = static_cast<uart_port_t>(uart_port_);
    if (uart_driver_install(port, 512, 0, 0, nullptr, 0) != ESP_OK) {
        return false;
    }
    installed_ = true;
    if (uart_param_config(port, &ucfg) != ESP_OK ||
        uart_set_pin(port, tx_pin_, rx_pin_, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE) != ESP_OK) {
        return false;
    }
    return true;
}

void EspIdfEwmPort::set_mode_pins(bool m0, bool m1) {
    (void)gpio_set_level(static_cast<gpio_num_t>(m0_pin_), m0 ? 1 : 0);
    (void)gpio_set_level(static_cast<gpio_num_t>(m1_pin_), m1 ? 1 : 0);
}

bool EspIdfEwmPort::read_aux() {
    return gpio_get_level(static_cast<gpio_num_t>(aux_pin_)) != 0;
}

std::uint64_t EspIdfEwmPort::now_ms() {
    return static_cast<std::uint64_t>(esp_timer_get_time() / 1000LL);
}

void EspIdfEwmPort::sleep_ms(std::uint32_t ms) {
    vTaskDelay(pdMS_TO_TICKS(ms));
}

bool EspIdfEwmPort::set_baud(std::uint32_t baud) {
    return uart_set_baudrate(static_cast<uart_port_t>(uart_port_), baud) == ESP_OK;
}

std::size_t EspIdfEwmPort::write(const std::uint8_t* data, std::size_t len) {
    if (data == nullptr || len == 0) {
        return 0;
    }
    const int written = uart_write_bytes(static_cast<uart_port_t>(uart_port_), data, len);
    return written > 0 ? static_cast<std::size_t>(written) : 0;
}

std::size_t EspIdfEwmPort::read(std::uint8_t* out, std::size_t max_len, std::uint32_t timeout_ms) {
    if (out == nullptr || max_len == 0) {
        return 0;
    }
    const auto port = static_cast<uart_port_t>(uart_port_);
    if (timeout_ms == 0) {
        const int got = uart_read_bytes(port, out, max_len, 0);
        return got > 0 ? static_cast<std::size_t>(got) : 0;
    }

    // Read in 20 ms slices and return promptly once an incoming frame burst completes
    // (20 ms idle gap > 19 byte-times at 9600 bps), instead of blocking the entire
    // timeout_ms waiting to fill max_len (128 bytes). This avoids 5 s ESP-IDF TWDT
    // resets during two-phase KF-188 battery recovery and cuts Mode 0 RX time ~10x.
    constexpr std::uint32_t kSliceMs = 20u;
    const std::uint64_t deadline = now_ms() + timeout_ms;
    std::size_t got = 0;
    while (got < max_len) {
        std::size_t avail = 0;
        (void)uart_get_buffered_data_len(port, &avail);
        if (avail > 0) {
            const std::size_t to_read = std::min(avail, max_len - got);
            const int n = uart_read_bytes(port, out + got, to_read, 0);
            if (n > 0) {
                got += static_cast<std::size_t>(n);
                continue;
            }
        }
        const std::uint64_t now = now_ms();
        if (now >= deadline) {
            break;
        }
        const std::uint32_t rem = static_cast<std::uint32_t>(deadline - now);
        const std::uint32_t wait_ms = std::min<std::uint32_t>(kSliceMs, rem);
        const TickType_t ticks = std::max<TickType_t>(1, pdMS_TO_TICKS(wait_ms));
        const int n = uart_read_bytes(port, out + got, 1, ticks);
        if (n > 0) {
            got += static_cast<std::size_t>(n);
        } else if (got > 0) {
            break;
        }
    }
    return got;
}

void EspIdfEwmPort::flush_rx() {
    (void)uart_flush_input(static_cast<uart_port_t>(uart_port_));
}

#endif // ESP_PLATFORM

std::vector<MetricValue> encode_env_metrics(const EnvSensorInputs& inputs) {
    static constexpr std::array<double, 7> kScales = {
        100.0, // 0: air_temperature_c
        100.0, // 1: air_humidity_pct
        1.0,   // 2: co2_ppm
        1.0,   // 3: illuminance_lx
        100.0, // 4: soil_temperature_c
        100.0, // 5: soil_moisture_pct
        1.0,   // 6: soil_ec_us_cm
    };
    std::vector<MetricValue> out;
    out.reserve(inputs.slots.size());
    for (std::size_t i = 0; i < inputs.slots.size(); ++i) {
        const SensorReading& r = inputs.slots[i];
        if (!r.configured || r.quality == QualityCode::not_present) {
            continue;
        }
        MetricValue mv{};
        mv.bit = static_cast<std::uint8_t>(i);
        if (r.quality != QualityCode::ok) {
            mv.quality = r.quality;
            mv.raw = 0;
            out.push_back(mv);
            continue;
        }
        if (!std::isfinite(r.value)) {
            mv.quality = QualityCode::fault;
            mv.raw = 0;
            out.push_back(mv);
            continue;
        }
        const double scaled = r.value * kScales[i];
        const double lo = static_cast<double>(std::numeric_limits<std::int32_t>::min());
        const double hi = static_cast<double>(std::numeric_limits<std::int32_t>::max());
        if (!std::isfinite(scaled) || scaled < lo || scaled > hi) {
            mv.quality = QualityCode::fault;
            mv.raw = 0;
            out.push_back(mv);
            continue;
        }
        const long long rounded = std::llround(scaled);
        if (rounded < static_cast<long long>(std::numeric_limits<std::int32_t>::min()) ||
            rounded > static_cast<long long>(std::numeric_limits<std::int32_t>::max())) {
            mv.quality = QualityCode::fault;
            mv.raw = 0;
            out.push_back(mv);
            continue;
        }
        mv.quality = QualityCode::ok;
        mv.raw = static_cast<std::int32_t>(rounded);
        out.push_back(mv);
    }
    return out;
}

} // namespace greenhouse::n3l

#if defined(N3L_HAS_ESPHOME_COMPONENT)
namespace esphome::greenhouse_n3l_node {

static const char* const kTag = "greenhouse_n3l_node";

namespace {

int hex_nibble(char c) noexcept {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return 10 + (c - 'a');
    if (c >= 'A' && c <= 'F') return 10 + (c - 'A');
    return -1;
}

bool parse_hex_key32(const std::string& hex, greenhouse::n3l::Key32& out) noexcept {
    if (hex.size() != 64) {
        return false;
    }
    greenhouse::n3l::Key32 tmp{};
    for (std::size_t i = 0; i < 32; ++i) {
        const int hi = hex_nibble(hex[i * 2]);
        const int lo = hex_nibble(hex[i * 2 + 1]);
        if (hi < 0 || lo < 0) {
            return false;
        }
        tmp[i] = static_cast<std::uint8_t>((hi << 4) | lo);
    }
    out = tmp;
    return true;
}

void wipe_string(std::string& s) noexcept {
    volatile char* p = s.empty() ? nullptr : &s[0];
    for (std::size_t i = 0; i < s.size(); ++i) {
        p[i] = '\0';
    }
    s.clear();
}

} // namespace

void GreenhouseN3lNodeComponent::set_tx_power_dbm(std::uint8_t dbm) {
    using greenhouse_lora::radio::TxPower;
    switch (dbm) {
        case 22:
            cfg_.tx_power = TxPower::dbm22;
            break;
        case 17:
            cfg_.tx_power = TxPower::dbm17;
            break;
        case 13:
            cfg_.tx_power = TxPower::dbm13;
            break;
        case 10:
        default:
            cfg_.tx_power = TxPower::dbm10;
            break;
    }
}

void GreenhouseN3lNodeComponent::setup() {
    using namespace greenhouse::n3l;
    if (!node_root_key_hex_.empty()) {
        const bool ok = parse_hex_key32(node_root_key_hex_, cfg_.node_root_key);
        wipe_string(node_root_key_hex_);
        if (!ok) {
            ESP_LOGE(kTag, "Invalid node_root_key_hex (expected 64 hex chars)");
            this->mark_failed();
            return;
        }
    }
    if (!cluster_link_key_hex_.empty()) {
        const bool ok = parse_hex_key32(cluster_link_key_hex_, cfg_.cluster_link_key);
        wipe_string(cluster_link_key_hex_);
        if (!ok) {
            ESP_LOGE(kTag, "Invalid cluster_link_key_hex (expected 64 hex chars)");
            this->mark_failed();
            return;
        }
    }

    port_ = std::make_unique<EspIdfEwmPort>(uart_port_, tx_pin_, rx_pin_, m0_pin_, m1_pin_,
                                            aux_pin_);
    if (!port_->init_hardware()) {
        ESP_LOGE(kTag, "Failed to initialize EWM22M UART/GPIO pins");
        this->mark_failed();
        return;
    }
    radio_ = std::make_unique<greenhouse_lora::radio::Ewm22mDriver>(*port_);
    store_ = std::make_unique<EspNvsStateStore>(kNvsNamespace);
    node_ = std::make_unique<N3lNode>(cfg_, *radio_, default_crypto_backend(), *store_);
#if defined(N3L_HAS_ESPHOME_SWITCH)
    if (test_relay_switch_ != nullptr && !node_->is_battery_role()) {
        auto* sw = test_relay_switch_;
        node_->set_command_handler(
            [sw](std::uint32_t /*cmd_id*/, std::uint16_t action_code,
                 const std::vector<std::uint8_t>& args) -> CmdStatusCode {
                if (action_code == kActionNoopPing) {
                    return CmdStatusCode::exec_ok;
                }
                if (action_code != kActionRelaySet) {
                    return CmdStatusCode::reject_invalid_action;
                }
                std::uint8_t target = 0;
                if (args.size() == 1 && (args[0] == 0 || args[0] == 1)) {
                    target = args[0];
                } else if (args.size() == 2 && args[0] == 0 && (args[1] == 0 || args[1] == 1)) {
                    target = args[1];
                } else {
                    return CmdStatusCode::reject_invalid_action;
                }
                if (target == 1) {
                    sw->turn_on();
                } else {
                    sw->turn_off();
                }
                return CmdStatusCode::exec_ok;
            });
    }
#endif
    const NodeResult res = node_->begin(port_->now_ms());
    if (res != NodeResult::ok) {
        ESP_LOGE(kTag, "N3lNode::begin failed (err=%u, state_status=%u)",
                 static_cast<unsigned>(res),
                 static_cast<unsigned>(node_->last_state_load_status()));
        this->mark_failed();
        return;
    }
}

greenhouse::n3l::TelemetrySample GreenhouseN3lNodeComponent::build_sample() const {
    greenhouse::n3l::TelemetrySample s{};
    s.mains_powered = !node_->is_battery_role();
#if defined(N3L_HAS_ESPHOME_BINARY_SENSOR)
    if (pwr_st_sensor_ != nullptr && pwr_st_sensor_->has_state()) {
        s.mains_powered = pwr_st_sensor_->state;
    }
#endif
#if defined(N3L_HAS_ESPHOME_SENSOR)
    if (vbat_sensor_ != nullptr && vbat_sensor_->has_state() && std::isfinite(vbat_sensor_->state) &&
        vbat_sensor_->state > 0.0f) {
        const float mv = vbat_sensor_->state * 1000.0f;
        s.vbat_mv = static_cast<std::uint16_t>(
            std::min(mv, static_cast<float>(std::numeric_limits<std::uint16_t>::max())));
    }
    greenhouse::n3l::EnvSensorInputs env_inputs{};
    for (std::size_t i = 0; i < env_sensors_.size(); ++i) {
        esphome::sensor::Sensor* sensor_ptr = env_sensors_[i];
        if (sensor_ptr == nullptr) {
            continue;
        }
        auto& slot = env_inputs.slots[i];
        slot.configured = true;
        if (!sensor_ptr->has_state()) {
            slot.quality = greenhouse::n3l::QualityCode::warming;
        } else if (!std::isfinite(sensor_ptr->state)) {
            slot.quality = greenhouse::n3l::QualityCode::fault;
        } else {
            slot.quality = greenhouse::n3l::QualityCode::ok;
            slot.value = static_cast<double>(sensor_ptr->state);
        }
    }
    s.metrics = greenhouse::n3l::encode_env_metrics(env_inputs);
#endif
    return s;
}

void GreenhouseN3lNodeComponent::loop() {
    if (!node_ || !node_->is_initialized() || !port_) {
        return;
    }
    const std::uint64_t now = port_->now_ms();
    if (node_->is_battery_role()) {
        if (node_->is_telemetry_due(now)) {
            (void)node_->run_battery_cycle(now, build_sample(), /*allow_probe=*/true);
        }
    } else {
        node_->poll(now);
        if (node_->is_telemetry_due(now)) {
            (void)node_->send_telemetry(now, build_sample());
        }
    }
}

void GreenhouseN3lNodeComponent::dump_config() {
    ESP_LOGCONFIG(kTag, "Greenhouse N3-L Node:");
    ESP_LOGCONFIG(kTag, "  System ID: %s", cfg_.system_id.c_str());
    ESP_LOGCONFIG(kTag, "  Short Addr: 0x%04X, Role: %u, Channel: %u",
                  static_cast<unsigned>(cfg_.short_addr), static_cast<unsigned>(cfg_.role),
                  static_cast<unsigned>(cfg_.channel));
    ESP_LOGCONFIG(kTag, "  UART%d TX=GPIO%d RX=GPIO%d M0=GPIO%d M1=GPIO%d AUX=GPIO%d", uart_port_,
                  tx_pin_, rx_pin_, m0_pin_, m1_pin_, aux_pin_);
    if (node_ && node_->is_initialized()) {
        const auto& st = node_->persisted_state();
        (void)st;
        ESP_LOGCONFIG(kTag, "  Boot ID: %u, Path Ver: %u, Active GW: 0x%04X, Cmd HW: %u",
                      static_cast<unsigned>(st.boot_id), static_cast<unsigned>(st.path_ver),
                      static_cast<unsigned>(st.active_gw), static_cast<unsigned>(st.cmd_hw));
    }
}

} // namespace esphome::greenhouse_n3l_node
#endif // N3L_HAS_ESPHOME_COMPONENT
