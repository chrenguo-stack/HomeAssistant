#pragma once

#if __has_include("esphome/components/greenhouse_n3l_core/greenhouse_lora/ewm22m.hpp")
#include "esphome/components/greenhouse_n3l_core/greenhouse_lora/ewm22m.hpp"
#include "esphome/components/greenhouse_n3l_core/n3l_crypto.h"
#include "esphome/components/greenhouse_n3l_core/n3l_wire.h"
#else
#include "greenhouse_lora/ewm22m.hpp"
#include "n3l_crypto.h"
#include "n3l_wire.h"
#endif

#include <cstddef>
#include <cstdint>
#include <deque>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace greenhouse::n3l {

inline constexpr std::uint32_t kGatewayHeartbeatIntervalMs = 15000;
inline constexpr std::size_t kGatewayMaxChildrenLimit = 20;
inline constexpr std::size_t kGatewayMaxTxQueueLimit = 64;
inline constexpr std::uint64_t kMinValidUnixTimeS = 1700000000ULL;
inline constexpr std::uint8_t kProbePongFlagMqttUp = 0x01;
inline constexpr std::uint8_t kProbePongFlagAccepting = 0x02;
inline constexpr std::uint8_t kProbePongFlagMains = 0x04;

// Strict RFC 4648 Base64 helpers (zero external dependencies).
[[nodiscard]] std::string base64_encode(const std::uint8_t* data, std::size_t len);
[[nodiscard]] bool base64_decode(std::string_view b64, std::vector<std::uint8_t>& out);

// Schema identifier check: ^[A-Za-z0-9_-]{3,64}$
[[nodiscard]] bool is_valid_n3l_identifier(std::string_view id) noexcept;

enum class TxKind : std::uint8_t {
    cmd_req = 1,
    time_sync = 2,
    handover = 3,
};

struct LoraFrameEnvelope {
    std::string gateway_id;
    std::string node_id;
    std::uint64_t rx_ts_ms = 0;
    std::optional<std::int32_t> rssi_dbm;
    std::uint8_t channel = 23;
    std::vector<std::uint8_t> frame;
};

struct LoraTxCommand {
    std::string tx_id;
    std::string target_node_id;
    std::uint16_t target_short_addr = 0;
    std::uint8_t channel = 23;
    std::uint32_t path_version = 0;
    std::uint64_t expires_at_s = 0;
    TxKind kind = TxKind::cmd_req;
    std::vector<std::uint8_t> frame;
};

struct GwStatusReport {
    std::string gateway_id;
    std::uint16_t short_addr = 0;
    std::uint64_t uptime_s = 0;
    bool accepting_nodes = true;
    bool mains_powered = true;
    bool radio_healthy = false;
    std::vector<std::string> active_children;
    std::uint32_t tx_queue_depth = 0;
    std::uint32_t dropped_frames = 0;
    std::string fw_version;
};

[[nodiscard]] bool serialize_lora_frame_json(const LoraFrameEnvelope& env, std::string& out_json);
[[nodiscard]] bool serialize_gw_status_json(const GwStatusReport& report, std::string& out_json);
[[nodiscard]] bool parse_lora_tx_json(std::string_view json, LoraTxCommand& out_cmd);

// Minimal MQTT bridge interface implemented by ESPHome MQTT glue or host tests.
class MqttBridge {
public:
    virtual ~MqttBridge() = default;
    [[nodiscard]] virtual bool is_connected() const = 0;
    [[nodiscard]] virtual bool publish_frame(const std::string& topic,
                                             const std::string& payload_json) = 0;
    [[nodiscard]] virtual bool publish_gw_status(const std::string& topic,
                                                 const std::string& payload_json) = 0;
};

// Note: N3lGateway NEVER holds or uses any node_root_key (ADR-0012 #3 / #6).
struct N3lGatewayConfig {
    std::string system_id = "gh_lab_01";
    std::string gateway_id = "gw_n3l_01";
    std::string fw_version = "n3l-m6-dev";
    std::uint16_t local_short_addr = 0x0001;
    std::uint8_t net_id = 0x42;
    std::uint8_t channel = 23; // 433.125 MHz
    greenhouse_lora::radio::UartBaud uart_baud = greenhouse_lora::radio::UartBaud::b38400;
    greenhouse_lora::radio::AirRate air_rate = greenhouse_lora::radio::AirRate::r2400;
    greenhouse_lora::radio::TxPower tx_power = greenhouse_lora::radio::TxPower::dbm10;
    Key32 cluster_link_key{};
    bool standby_mode = false;
    bool accepting_nodes = true;
    bool mains_powered = true;
    std::uint32_t heartbeat_interval_ms = kGatewayHeartbeatIntervalMs;
    std::size_t max_children = kGatewayMaxChildrenLimit;
    std::size_t max_tx_queue = 16;
    std::size_t max_tx_queue_per_child = 4;
};

struct ChildEntry {
    std::uint16_t short_addr = 0;
    std::string node_id;
    bool active = false;
    std::uint32_t path_version = 0;
    std::uint64_t last_rx_ms = 0;
};

enum class TxAcceptResult : std::uint8_t {
    accepted = 0,
    not_initialized,
    mqtt_disconnected,
    invalid_payload,
    expired,
    stale_path_version,
    not_active_child,
    queue_full,
    duplicate_tx_id,
    clock_unsynced,
};

struct GatewayStats {
    std::uint32_t uplink_forwarded = 0;
    std::uint32_t probe_pongs_sent = 0;
    std::uint32_t handovers_activated = 0;
    std::uint32_t tx_sent_frames = 0;
    std::uint32_t heartbeats_sent = 0;
    std::uint32_t dropped_frames = 0;
    std::uint32_t standby_ignored_frames = 0;
    std::uint32_t radio_tx_errors = 0;
};

class N3lGateway final {
public:
    N3lGateway(greenhouse_lora::radio::Ewm22mDriver& radio, const CryptoBackend& crypto,
               MqttBridge& mqtt, N3lGatewayConfig config);

    // Enters Mode 2, applies temporary C2 config (clearing CRYPT_H/L), then enters Mode 0.
    [[nodiscard]] bool begin(std::uint64_t now_ms);

    // Polls radio RX, drains bounded downlink TX queue, and emits 15 s gw-status heartbeats.
    void tick(std::uint64_t now_ms, std::uint64_t now_unix_s);

    // Handles an incoming gh.lora.tx/1 MQTT payload from T1.
    [[nodiscard]] TxAcceptResult handle_mqtt_tx(std::string_view payload_json,
                                                std::uint64_t now_unix_s);

    // Child table management (for initial provisioning or explicit demotion).
    [[nodiscard]] bool register_child(std::uint16_t short_addr, std::string_view node_id,
                                      bool active, std::uint32_t path_version = 0);
    bool deactivate_child(std::uint16_t short_addr);
    void set_accepting_nodes(bool accepting) noexcept { accepting_nodes_ = accepting; }

    [[nodiscard]] const ChildEntry* find_child(std::uint16_t short_addr) const noexcept;
    [[nodiscard]] std::size_t active_child_count() const noexcept;
    [[nodiscard]] std::size_t tx_queue_depth() const noexcept { return tx_queue_.size(); }
    [[nodiscard]] bool radio_healthy() const noexcept { return radio_healthy_; }
    [[nodiscard]] bool accepting_nodes() const noexcept { return accepting_nodes_; }
    [[nodiscard]] bool initialized() const noexcept { return initialized_; }
    [[nodiscard]] const GatewayStats& stats() const noexcept { return stats_; }
    [[nodiscard]] const N3lGatewayConfig& config() const noexcept { return cfg_; }

    [[nodiscard]] std::string tx_subscribe_topic() const;
    [[nodiscard]] std::string gw_status_topic() const;
    [[nodiscard]] std::string frame_ingress_topic(std::string_view node_id) const;
    [[nodiscard]] bool build_gw_status_json(std::uint64_t now_ms, std::string& out_json) const;

private:
    ChildEntry* find_child_mut(std::uint16_t short_addr) noexcept;
    void poll_radio(std::uint64_t now_ms);
    void handle_rx_frame(const std::vector<std::uint8_t>& frame, std::uint64_t now_ms);
    void handle_probe_ping(const std::vector<std::uint8_t>& frame);
    void handle_handover(const std::vector<std::uint8_t>& frame, const FrameHeader& hdr,
                         std::uint64_t now_ms);
    void handle_transparent_uplink(const std::vector<std::uint8_t>& frame, const FrameHeader& hdr,
                                   std::uint64_t now_ms);
    void forward_raw_frame(const std::string& node_id, const std::vector<std::uint8_t>& frame,
                           std::uint64_t now_ms);
    void drain_tx_queue(std::uint64_t now_unix_s);
    void maybe_emit_heartbeat(std::uint64_t now_ms);
    void purge_stale_tx_for_child(std::uint16_t short_addr, std::uint32_t min_path_version);
    void purge_all_tx_for_child(std::uint16_t short_addr);
    [[nodiscard]] std::size_t queued_count_for_child(std::uint16_t short_addr) const noexcept;
    [[nodiscard]] std::uint8_t compute_load_pct() const noexcept;
    [[nodiscard]] static std::string fallback_node_id(std::uint16_t short_addr);

    greenhouse_lora::radio::Ewm22mDriver& radio_;
    const CryptoBackend& crypto_;
    MqttBridge& mqtt_;
    N3lGatewayConfig cfg_;
    StreamFrameExtractor extractor_;

    bool initialized_ = false;
    bool radio_healthy_ = false;
    bool accepting_nodes_ = true;
    std::uint64_t boot_ms_ = 0;
    std::uint64_t last_rx_unix_s_ = 0;
    bool heartbeat_sent_ = false;
    std::uint64_t last_heartbeat_ms_ = 0;
    std::uint8_t consecutive_radio_errors_ = 0;

    std::vector<ChildEntry> children_;
    std::deque<LoraTxCommand> tx_queue_;
    GatewayStats stats_{};
};

} // namespace greenhouse::n3l

#if defined(ESP_PLATFORM)
#include "esphome/core/component.h"
#include <memory>

namespace esphome::greenhouse_n3l_gateway {

class EspIdfEwmPort;
class EspHomeMqttBridge;

class GreenhouseN3lGatewayComponent final : public esphome::Component {
public:
    GreenhouseN3lGatewayComponent();
    ~GreenhouseN3lGatewayComponent() override;

    void set_identity(const std::string& system_id, const std::string& gateway_id,
                      const std::string& fw_version);
    void set_radio_pins(int uart_num, int tx_pin, int rx_pin, int m0_pin, int m1_pin, int aux_pin);
    void set_radio_params(std::uint16_t local_short_addr, std::uint8_t net_id, std::uint8_t channel,
                          int tx_power_dbm);
    void set_gateway_options(bool standby_mode, bool accepting_nodes, bool mains_powered,
                             std::uint32_t heartbeat_interval_ms, std::size_t max_children,
                             std::size_t max_tx_queue, std::size_t max_tx_queue_per_child);
    void set_cluster_link_key_hex(const std::string& hex);
    void add_authorized_child(std::uint16_t short_addr, const std::string& node_id, bool active,
                              std::uint32_t path_version);

    void setup() override;
    void loop() override;
    void dump_config() override;
    float get_setup_priority() const override;

private:
    struct InitialChild {
        std::uint16_t short_addr = 0;
        std::string node_id;
        bool active = false;
        std::uint32_t path_version = 1;
    };

    int uart_num_ = 1;
    int tx_pin_ = 19;
    int rx_pin_ = 18;
    int m0_pin_ = 10;
    int m1_pin_ = 11;
    int aux_pin_ = 20;
    std::string cluster_link_key_hex_;
    std::vector<InitialChild> initial_children_;
    greenhouse::n3l::N3lGatewayConfig cfg_{};

    std::unique_ptr<EspIdfEwmPort> port_;
    std::unique_ptr<greenhouse_lora::radio::Ewm22mDriver> radio_;
    std::unique_ptr<EspHomeMqttBridge> mqtt_bridge_;
    std::unique_ptr<greenhouse::n3l::N3lGateway> gateway_;
};

} // namespace esphome::greenhouse_n3l_gateway
#endif // defined(ESP_PLATFORM)
