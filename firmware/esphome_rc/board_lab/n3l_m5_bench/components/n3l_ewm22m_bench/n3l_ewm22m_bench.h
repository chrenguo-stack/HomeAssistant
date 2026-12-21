#pragma once

#include "esphome/core/component.h"
#include "ewm22m_driver.h"

#include <array>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

namespace esphome {
namespace n3l_ewm22m_bench {

class N3lEwm22mBench : public Component {
public:
    void set_role(const std::string& role) { role_ = role; }
    void set_tx_enabled(bool enabled) { tx_enabled_ = enabled; }
    void set_uart_num(int num) { uart_num_ = num; }
    void set_pins(int tx, int rx, int m0, int m1, int aux, int pwr_st) {
        tx_pin_ = tx;
        rx_pin_ = rx;
        m0_pin_ = m0;
        m1_pin_ = m1;
        aux_pin_ = aux;
        pwr_st_pin_ = pwr_st;
    }
    void set_radio_params(std::uint16_t local_addr, std::uint16_t peer_addr,
                          std::uint8_t net_id, std::uint8_t channel, int power_dbm) {
        local_addr_ = local_addr;
        peer_addr_ = peer_addr;
        net_id_ = net_id;
        channel_ = channel;
        power_dbm_ = power_dbm;
    }
    void set_intervals(std::uint32_t sample_ms, std::uint32_t control_ms) {
        sample_interval_ms_ = sample_ms;
        control_interval_ms_ = control_ms;
    }
    void set_failover_params(std::uint16_t backup_peer, bool standby_gw,
                             std::uint32_t probe_ms, std::uint32_t failover_ms) {
        backup_peer_addr_ = backup_peer;
        standby_gateway_ = standby_gw;
        probe_interval_ms_ = probe_ms;
        failover_timeout_ms_ = failover_ms;
    }

    float get_setup_priority() const override { return setup_priority::LATE; }
    void setup() override;
    void loop() override;

private:
    void load_nvs_state();
    void save_nvs_high_water(std::uint32_t cmd_id);
    bool compute_tag(const std::uint8_t* body, std::size_t len, std::uint8_t out_tag[16]) const;
    bool send_signed_frame_to(std::uint16_t target_addr, char type,
                              const std::uint8_t* payload, std::size_t len);
    bool send_signed_frame(char type, const std::uint8_t* payload, std::size_t len);
    void poll_rx();
    void handle_frame(char type, const std::uint8_t* payload, std::size_t len);

    void send_boot_notice();
    void send_sample();
    void send_probe(std::uint16_t target_addr);
    void send_handover(std::uint16_t target_addr);
    void send_time_sync(std::uint32_t target_boot);
    void send_control_cmd(std::uint32_t cmd_id, bool is_duplicate_probe);
    void print_rtt_summary();

    std::string role_{"no_tx_probe"};
    bool tx_enabled_{false};
    int uart_num_{1};
    int tx_pin_{19};
    int rx_pin_{18};
    int m0_pin_{10};
    int m1_pin_{11};
    int aux_pin_{20};
    int pwr_st_pin_{0};
    std::uint16_t local_addr_{0x0001};
    std::uint16_t peer_addr_{0x0002};
    std::uint16_t backup_peer_addr_{0x0000};
    std::uint16_t active_peer_addr_{0x0002};
    bool standby_gateway_{false};
    bool gw_active_{true};
    std::uint8_t net_id_{0x42};
    std::uint8_t channel_{23};
    int power_dbm_{10};
    std::uint32_t sample_interval_ms_{10000};
    std::uint32_t control_interval_ms_{15000};
    std::uint32_t probe_interval_ms_{8000};
    std::uint32_t failover_timeout_ms_{18000};

    std::unique_ptr<EwmPort> port_;
    std::unique_ptr<Ewm22mDriver> driver_;
    bool ready_{false};
    bool boot_summary_printed_{false};
    std::array<std::uint8_t, 7> cached_pid_{};
    std::array<std::uint8_t, 7> cached_raw_regs_{};
    EwmConfig cached_factory_cfg_{};
    std::uint64_t last_boot_notice_ms_{0};

    // Bench state & metrics
    std::uint64_t last_heartbeat_ms_{0};
    std::uint64_t last_sample_ms_{0};
    std::uint64_t last_control_ms_{0};
    std::uint64_t last_probe_ms_{0};
    std::uint64_t last_active_gw_rx_ms_{0};
    std::uint32_t boot_id_{1};
    std::uint32_t sample_seq_{0};
    std::uint32_t probe_seq_{0};
    std::uint32_t failover_seq_{0};
    bool probe_pong_seen_{false};
    std::uint8_t sensor_wait_state_{0}; // 0=idle/sleep, 1=wait_active_pong, 2=wait_backup_pong
    std::uint64_t sensor_wait_deadline_ms_{0};
    std::uint32_t sync_seq_{0};
    std::uint32_t next_cmd_id_{1};

    // Node clock (TS1 fail-closed: unsynchronized on cold boot, 6h expiry)
    bool clock_synced_{false};
    std::uint64_t clock_anchor_unix_s_{0};
    std::uint64_t clock_anchor_mono_s_{0};
    std::uint32_t last_sync_seq_rx_{0};
    std::uint32_t nvs_cmd_high_water_{0};
    std::uint32_t node_effects_{0};
    std::uint32_t node_unsynced_rejects_{0};
    std::uint32_t node_replay_rejects_{0};

    // Gateway stats
    std::uint32_t gw_last_node_boot_{0};
    std::uint32_t gw_last_sample_seq_{0};
    std::uint32_t gw_samples_ok_{0};
    std::uint32_t gw_samples_first_seq_{0};
    std::uint32_t gw_stale_rejected_{0};
    std::uint32_t gw_pending_cmd_id_{0};
    std::uint64_t gw_pending_cmd_sent_ms_{0};
    bool gw_pending_cmd_acked_{true};
    bool gw_sent_pre_sync_probe_{false};
    std::uint32_t gw_last_dup_id_{0};
    std::uint32_t gw_cmd_confirmed_{0};
    std::uint32_t gw_cmd_sent_{0};
    std::uint32_t gw_unsynced_nacks_{0};
    std::uint64_t gw_last_ts1_tx_ms_{0};
    std::uint64_t gw_epoch_base_s_{1765670400ULL};
    std::uint32_t gw_pending_replay_probe_id_{0};
    std::vector<std::uint32_t> gw_rtts_ms_;

    // Stream frame parser buffer: magic "NL"(2) + type(1) + len(1) + payload(len) + tag(16)
    std::vector<std::uint8_t> rx_buf_;
};

} // namespace n3l_ewm22m_bench
} // namespace esphome
