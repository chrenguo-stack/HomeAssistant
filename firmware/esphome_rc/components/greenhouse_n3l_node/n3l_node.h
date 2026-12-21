#pragma once

#if __has_include("esphome/components/greenhouse_n3l_core/greenhouse_lora/ewm22m.hpp")
#include "esphome/components/greenhouse_n3l_core/greenhouse_lora/ewm22m.hpp"
#include "esphome/components/greenhouse_n3l_core/n3l_clock.h"
#include "esphome/components/greenhouse_n3l_core/n3l_crypto.h"
#include "esphome/components/greenhouse_n3l_core/n3l_state_store.h"
#include "esphome/components/greenhouse_n3l_core/n3l_wire.h"
#else
#include "greenhouse_lora/ewm22m.hpp"
#include "n3l_clock.h"
#include "n3l_crypto.h"
#include "n3l_state_store.h"
#include "n3l_wire.h"
#endif

#include <array>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <vector>

#if defined(ESP_PLATFORM) && __has_include("esphome/core/component.h")
#include "esphome/core/component.h"
#if __has_include("esphome/components/binary_sensor/binary_sensor.h")
#include "esphome/components/binary_sensor/binary_sensor.h"
#define N3L_HAS_ESPHOME_BINARY_SENSOR 1
#endif
#if __has_include("esphome/components/sensor/sensor.h")
#include "esphome/components/sensor/sensor.h"
#define N3L_HAS_ESPHOME_SENSOR 1
#endif
#if __has_include("esphome/components/switch/switch.h")
#include "esphome/components/switch/switch.h"
#define N3L_HAS_ESPHOME_SWITCH 1
#endif
#define N3L_HAS_ESPHOME_COMPONENT 1
#endif

namespace greenhouse::n3l {

inline constexpr std::uint8_t kGwFlagMqttUp = 0x01;
inline constexpr std::uint8_t kGwFlagAccepting = 0x02;
inline constexpr std::uint8_t kGwFlagMains = 0x04;
inline constexpr std::uint8_t kGwFlagHealthyMask = kGwFlagMqttUp | kGwFlagAccepting;

inline constexpr std::uint16_t kActionNoopPing = 0x0001;
inline constexpr std::uint16_t kActionRelaySet = 0x0010;

// Default timing budgets (control/mixed failover <= 30 s; battery sensor <= 120 s).
inline constexpr std::uint32_t kDefaultMainsTelemPeriodMs = 30000;
inline constexpr std::uint32_t kDefaultMainsTelemJitterMs = 4000;
inline constexpr std::uint32_t kDefaultMainsProbeIntervalMs = 8000;
inline constexpr std::uint32_t kDefaultMainsProbeRetryDelayMs = 2000;

inline constexpr std::uint32_t kDefaultBatteryTelemPeriodMs = 45000;
inline constexpr std::uint32_t kDefaultBatteryTelemJitterMs = 5000;
inline constexpr std::uint32_t kDefaultBatteryProbeIntervalMs = 30000;
inline constexpr std::uint32_t kDefaultBatteryProbeRetryDelayMs = 15000;

inline constexpr std::uint32_t kDefaultProbeTimeoutMs = 2000;
inline constexpr std::uint8_t kDefaultProbeMissThreshold = 2;

enum class NodeResult : std::uint8_t {
    ok = 0,
    invalid_config,
    not_initialized,
    storage_error,
    radio_error,
    wire_error,
    no_active_gateway,
};

enum class LinkState : std::uint8_t {
    unbound = 0,
    healthy,
    probing_active,
    discovering_backup,
};

struct NodeConfig {
    std::string system_id;
    std::uint16_t short_addr = 0;
    NodeRoleCode role = NodeRoleCode::control_mains;

    Key32 node_root_key{};
    Key32 cluster_link_key{};
    std::uint16_t initial_key_epoch = 1;

    std::uint16_t primary_gw_short = kShortUnbound;
    std::uint16_t backup_gw_short = kShortUnbound;

    // EWM22M Q-V1.2 RF profile (10 dBm default per M5 hardware iron rule).
    std::uint8_t net_id = 0x00;
    std::uint8_t channel = 23;
    greenhouse_lora::radio::UartBaud baud = greenhouse_lora::radio::UartBaud::b38400;
    greenhouse_lora::radio::AirRate air_rate = greenhouse_lora::radio::AirRate::r2400;
    greenhouse_lora::radio::SubPacket sub_packet = greenhouse_lora::radio::SubPacket::b240;
    greenhouse_lora::radio::TxPower tx_power = greenhouse_lora::radio::TxPower::dbm10;
    bool enable_lbt = true;
    bool enable_rssi_byte = false;

    // Scheduling & failover (0 selects role-appropriate defaults).
    std::uint32_t telem_base_period_ms = 0;
    std::uint32_t telem_jitter_ms = 0;
    std::uint32_t probe_interval_ms = 0;
    std::uint32_t probe_timeout_ms = kDefaultProbeTimeoutMs;
    std::uint32_t probe_retry_delay_ms = 0;
    std::uint8_t probe_miss_threshold = kDefaultProbeMissThreshold;

    // Optional extra entropy mixed with (short_addr, boot_id) for jitter PRNG.
    std::uint32_t rng_seed = 0;

    // KF-184: Set false for already-provisioned devices so missing NVS never resets high-water.
    bool allow_fresh_state_init = true;

    ClockPolicy clock_policy{};
};

struct TelemetrySample {
    bool mains_powered = true;
    std::uint16_t vbat_mv = 0;
    std::uint8_t battery_pct = 255;
    std::vector<MetricValue> metrics;
};

// Portable environmental sensor adapter input (bit 0..6 per gh-n3l-wire-v1.md, KF-182).
struct SensorReading {
    bool configured = false;
    QualityCode quality = QualityCode::not_present;
    double value = 0.0;
};

struct EnvSensorInputs {
    std::array<SensorReading, 7> slots{};
};

// Scales valid readings (x100 for temp/hum/soil_temp/soil_moist, x1 for co2/lux/soil_ec),
// preserves signed negative values (e.g. -2.50 C -> -250), and sanitizes non-ok/NaN to raw=0.
[[nodiscard]] std::vector<MetricValue> encode_env_metrics(const EnvSensorInputs& inputs);

struct NodeStats {
    std::uint32_t telem_sent = 0;
    std::uint32_t probe_sent = 0;
    std::uint32_t probe_pong_ok = 0;
    std::uint32_t probe_timeouts = 0;
    std::uint32_t handovers_completed = 0;
    std::uint32_t time_sync_applied = 0;
    std::uint32_t time_sync_rejected = 0;
    std::uint32_t cmd_executed = 0;
    std::uint32_t cmd_rejected = 0;
    std::uint32_t cmd_acks_sent = 0;
    std::uint32_t rx_frames_processed = 0;
    std::uint32_t rx_drop_invalid = 0;
    std::uint32_t rx_drop_addr = 0;
    std::uint32_t rx_drop_stale_path = 0;
    std::uint32_t rx_ignored_non_active_pong = 0;
    std::uint32_t storage_errors = 0;
    std::uint32_t radio_errors = 0;
};

using CommandHandler = std::function<CmdStatusCode(
    std::uint32_t cmd_id, std::uint16_t action_code, const std::vector<std::uint8_t>& args)>;

// Portable C++17 N3-L node state machine (M6-02/03/05/06/07).
// Depends exclusively on greenhouse_n3l_core abstractions.
class N3lNode final {
public:
    N3lNode(const NodeConfig& cfg, greenhouse_lora::radio::Ewm22mDriver& radio,
            const CryptoBackend& crypto, StateStore& store);

    void set_command_handler(CommandHandler handler) { cmd_handler_ = std::move(handler); }

    // Cold-boot initialization:
    // 1. Loads & increments persistent boot_id in StateStore (preserving cmd_hw/sync_seq/path_ver/active_gw).
    // 2. Resets NodeClock to unsynced cold-boot state.
    // 3. Enters EWM22M Mode 2, calls apply_config(cfg, false) (C2 temp write + clears CRYPT_H/L),
    //    then transitions to Mode 0 (mains control/mixed) or Mode 3 (battery sensor). Never Mode 1 WOR.
    [[nodiscard]] NodeResult begin(std::uint64_t now_ms);

    // Non-blocking supervisor & RX step (for Mode 0 continuous listen or active battery wake window).
    void poll(std::uint64_t now_ms);

    // Encodes and transmits a single Q-V1.2 TELEM frame (<= 128 B) and schedules next jittered period.
    // On Mode 3 battery nodes, wakes Mode 0 -> sends -> returns Mode 3 if radio was asleep.
    [[nodiscard]] NodeResult send_telemetry(std::uint64_t now_ms, const TelemetrySample& sample);

    // Complete Mode 3 battery wake cycle:
    // Wake Mode 0 -> initial discovery (if unbound) -> send TELEM -> optional active probe
    // (+ immediate backup discovery & HANDOVER if miss threshold reached) -> return Mode 3 sleep.
    [[nodiscard]] NodeResult run_battery_cycle(std::uint64_t now_ms, const TelemetrySample& sample,
                                               bool allow_probe = true);

    // Explicit wake/sleep helpers for step-by-step battery RX window polling.
    [[nodiscard]] NodeResult begin_battery_wake();
    [[nodiscard]] NodeResult end_battery_wake();

    // Immediately initiates a health probe (or broadcast discovery if unbound).
    [[nodiscard]] NodeResult trigger_probe(std::uint64_t now_ms);

    [[nodiscard]] bool is_initialized() const noexcept { return initialized_; }
    [[nodiscard]] bool is_battery_role() const noexcept {
        return cfg_.role == NodeRoleCode::sensor_battery;
    }
    [[nodiscard]] bool is_telemetry_due(std::uint64_t now_ms) const noexcept {
        return initialized_ && now_ms >= next_telem_ms_;
    }
    [[nodiscard]] std::uint64_t next_telemetry_due_ms() const noexcept { return next_telem_ms_; }
    [[nodiscard]] const PersistedState& persisted_state() const noexcept { return state_; }
    [[nodiscard]] const NodeConfig& config() const noexcept { return cfg_; }
    [[nodiscard]] const NodeClock& clock() const noexcept { return clock_; }
    [[nodiscard]] const NodeStats& stats() const noexcept { return stats_; }
    [[nodiscard]] LinkState link_state() const noexcept { return link_state_; }
    [[nodiscard]] std::uint32_t effect_count() const noexcept { return effect_count_; }
    [[nodiscard]] std::uint32_t last_telem_delay_ms() const noexcept {
        return last_telem_delay_ms_;
    }
    [[nodiscard]] greenhouse_lora::radio::Mode radio_mode() const noexcept { return radio_.mode(); }
    [[nodiscard]] StateLoadStatus last_state_load_status() const noexcept {
        return last_state_load_status_;
    }
    [[nodiscard]] NodeResult last_handover_result() const noexcept { return last_handover_result_; }

private:
    bool validate_config() const noexcept;
    void seed_prng() noexcept;
    std::uint32_t next_prng() noexcept;
    std::uint32_t next_nonce() noexcept;
    std::uint32_t compute_next_telem_delay_ms() noexcept;

    std::uint32_t effective_telem_base_ms() const noexcept;
    std::uint32_t effective_telem_jitter_ms() const noexcept;
    std::uint32_t effective_probe_interval_ms() const noexcept;
    std::uint32_t effective_probe_timeout_ms() const noexcept;
    std::uint32_t effective_probe_retry_delay_ms() const noexcept;
    std::uint8_t effective_probe_miss_threshold() const noexcept;

    NodeResult send_telem_locked(std::uint64_t now_ms, const TelemetrySample& sample);
    NodeResult send_probe_ping(std::uint64_t now_ms, std::uint16_t dst_short, bool discovery);
    NodeResult commit_handover(std::uint64_t now_ms, std::uint16_t new_gw, HandoverReason reason);
    void send_cmd_ack(const FrameHeader& req_hdr, CmdStatusCode status,
                      std::uint32_t executed_unix_s);

    void drain_rx_and_process(std::uint64_t now_ms, std::uint32_t first_read_timeout_ms);
    void process_rx_frame(const std::vector<std::uint8_t>& frame, std::uint64_t now_ms);
    void handle_time_sync(const std::vector<std::uint8_t>& frame, std::uint64_t now_ms);
    void handle_cmd_req(const std::vector<std::uint8_t>& frame, std::uint64_t now_ms);
    void handle_probe_pong(const std::vector<std::uint8_t>& frame, std::uint64_t now_ms);
    void tick_link_supervisor(std::uint64_t now_ms);
    void handle_probe_timeout(std::uint64_t now_ms);

    NodeConfig cfg_;
    greenhouse_lora::radio::Ewm22mDriver& radio_;
    const CryptoBackend& crypto_;
    StateStore& store_;
    CommandHandler cmd_handler_;

    PersistedState state_{};
    StateLoadStatus last_state_load_status_ = StateLoadStatus::not_found_fresh;
    NodeResult last_handover_result_ = NodeResult::ok;
    bool last_handover_tx_ok_ = false;
    NodeClock clock_{1, 0, {}};
    StreamFrameExtractor extractor_{512};
    NodeStats stats_{};

    bool initialized_ = false;
    LinkState link_state_ = LinkState::unbound;
    std::uint64_t boot_ms_ = 0;
    std::uint64_t next_telem_ms_ = 0;
    std::uint32_t last_telem_delay_ms_ = 0;
    std::uint64_t next_probe_ms_ = 0;
    std::uint64_t probe_sent_ms_ = 0;
    bool probe_pending_ = false;
    bool probe_is_discovery_ = false;
    bool recovered_active_gw_seen_ = false;
    std::uint32_t pending_probe_nonce_ = 0;
    std::uint8_t consecutive_probe_misses_ = 0;

    std::uint32_t sample_seq_ = 0;
    std::uint32_t probe_seq_ = 0;
    std::uint32_t effect_count_ = 0;
    std::uint32_t rng_state_ = 0x6D2B79F5u;
};

#if defined(ESP_PLATFORM)
// Thin ESP-IDF UART/GPIO adapter implementing EwmPort for ESP32-C6 boards.
class EspIdfEwmPort final : public greenhouse_lora::radio::EwmPort {
public:
    EspIdfEwmPort(int uart_port, int tx_pin, int rx_pin, int m0_pin, int m1_pin,
                  int aux_pin) noexcept;
    ~EspIdfEwmPort() override;

    bool init_hardware();
    void set_mode_pins(bool m0, bool m1) override;
    bool read_aux() override;
    std::uint64_t now_ms() override;
    void sleep_ms(std::uint32_t ms) override;
    bool set_baud(std::uint32_t baud) override;
    std::size_t write(const std::uint8_t* data, std::size_t len) override;
    std::size_t read(std::uint8_t* out, std::size_t max_len, std::uint32_t timeout_ms) override;
    void flush_rx() override;

private:
    int uart_port_;
    int tx_pin_;
    int rx_pin_;
    int m0_pin_;
    int m1_pin_;
    int aux_pin_;
    bool installed_ = false;
};
#endif

} // namespace greenhouse::n3l

#if defined(N3L_HAS_ESPHOME_COMPONENT)
namespace esphome::greenhouse_n3l_node {

// Thin ESPHome glue component wiring EspIdfEwmPort + EspNvsStateStore + greenhouse::n3l::N3lNode.
class GreenhouseN3lNodeComponent : public esphome::Component {
public:
    void set_system_id(const std::string& sid) { cfg_.system_id = sid; }
    void set_short_addr(std::uint16_t addr) { cfg_.short_addr = addr; }
    void set_role(std::uint8_t role_code) {
        cfg_.role = static_cast<greenhouse::n3l::NodeRoleCode>(role_code);
    }
    void set_primary_gw_short(std::uint16_t gw) { cfg_.primary_gw_short = gw; }
    void set_backup_gw_short(std::uint16_t gw) { cfg_.backup_gw_short = gw; }
    void set_key_epoch(std::uint16_t epoch) { cfg_.initial_key_epoch = epoch; }
    void set_channel(std::uint8_t ch) { cfg_.channel = ch; }
    void set_net_id(std::uint8_t nid) { cfg_.net_id = nid; }
    void set_tx_power_dbm(std::uint8_t dbm);
    void set_telem_period_ms(std::uint32_t ms) { cfg_.telem_base_period_ms = ms; }
    void set_telem_jitter_ms(std::uint32_t ms) { cfg_.telem_jitter_ms = ms; }
    void set_probe_interval_ms(std::uint32_t ms) { cfg_.probe_interval_ms = ms; }
    void set_pins(int uart_port, int tx_pin, int rx_pin, int m0_pin, int m1_pin, int aux_pin) {
        uart_port_ = uart_port;
        tx_pin_ = tx_pin;
        rx_pin_ = rx_pin;
        m0_pin_ = m0_pin;
        m1_pin_ = m1_pin;
        aux_pin_ = aux_pin;
    }
    void set_node_root_key(const greenhouse::n3l::Key32& key) { cfg_.node_root_key = key; }
    void set_cluster_link_key(const greenhouse::n3l::Key32& key) { cfg_.cluster_link_key = key; }
    void set_node_root_key_hex(const std::string& hex) { node_root_key_hex_ = hex; }
    void set_cluster_link_key_hex(const std::string& hex) { cluster_link_key_hex_ = hex; }
#if defined(N3L_HAS_ESPHOME_BINARY_SENSOR)
    void set_pwr_st_sensor(esphome::binary_sensor::BinarySensor* s) { pwr_st_sensor_ = s; }
#endif
#if defined(N3L_HAS_ESPHOME_SENSOR)
    void set_vbat_sensor(esphome::sensor::Sensor* s) { vbat_sensor_ = s; }
    void set_env_sensor(std::uint8_t bit, esphome::sensor::Sensor* s) {
        if (bit < env_sensors_.size()) {
            env_sensors_[bit] = s;
        }
    }
#endif
#if defined(N3L_HAS_ESPHOME_SWITCH)
    void set_test_relay_switch(esphome::switch_::Switch* sw) { test_relay_switch_ = sw; }
#endif

    float get_setup_priority() const override { return esphome::setup_priority::LATE; }
    void setup() override;
    void loop() override;
    void dump_config() override;

    greenhouse::n3l::N3lNode* node() noexcept { return node_.get(); }

private:
    greenhouse::n3l::TelemetrySample build_sample() const;

    greenhouse::n3l::NodeConfig cfg_{};
    std::string node_root_key_hex_;
    std::string cluster_link_key_hex_;
    int uart_port_ = 1;
    int tx_pin_ = 19;
    int rx_pin_ = 18;
    int m0_pin_ = 10;
    int m1_pin_ = 11;
    int aux_pin_ = 20;
#if defined(N3L_HAS_ESPHOME_BINARY_SENSOR)
    esphome::binary_sensor::BinarySensor* pwr_st_sensor_ = nullptr;
#endif
#if defined(N3L_HAS_ESPHOME_SENSOR)
    esphome::sensor::Sensor* vbat_sensor_ = nullptr;
    std::array<esphome::sensor::Sensor*, 7> env_sensors_{};
#endif
#if defined(N3L_HAS_ESPHOME_SWITCH)
    esphome::switch_::Switch* test_relay_switch_ = nullptr;
#endif
    std::unique_ptr<greenhouse::n3l::EspIdfEwmPort> port_;
    std::unique_ptr<greenhouse_lora::radio::Ewm22mDriver> radio_;
    std::unique_ptr<greenhouse::n3l::EspNvsStateStore> store_;
    std::unique_ptr<greenhouse::n3l::N3lNode> node_;
};

} // namespace esphome::greenhouse_n3l_node
#endif
