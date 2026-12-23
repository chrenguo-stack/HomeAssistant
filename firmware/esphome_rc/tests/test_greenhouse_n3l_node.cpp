#include "../components/greenhouse_n3l_node/n3l_node.h"

#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <limits>
#include <set>
#include <string>
#include <vector>

namespace {

using namespace greenhouse::n3l;
using namespace greenhouse_lora::radio;

constexpr const char* kSystemId = "gh_lab_01";
constexpr std::uint16_t kNodeAddr = 0x0002;
constexpr std::uint16_t kSensorAddr = 0x0004;
constexpr std::uint16_t kGw1Addr = 0x0001;
constexpr std::uint16_t kGw2Addr = 0x0003;
constexpr std::uint8_t kChannel = 23;

Key32 make_key(std::uint8_t base) {
    Key32 k{};
    for (std::size_t i = 0; i < k.size(); ++i) {
        k[i] = static_cast<std::uint8_t>(base + i);
    }
    return k;
}

struct CapturedTx {
    std::uint16_t target_addr = 0;
    std::uint8_t channel = 0;
    std::vector<std::uint8_t> frame;
};

class MockEwmPort final : public EwmPort {
public:
    void set_mode_pins(bool m0, bool m1) override {
        m0_ = m0;
        m1_ = m1;
        const auto mode_val = static_cast<std::uint8_t>((m1 ? 2u : 0u) | (m0 ? 1u : 0u));
        mode_history.push_back(static_cast<Mode>(mode_val));
        if (mode_val == static_cast<std::uint8_t>(Mode::wor_1)) {
            ever_entered_wor = true;
        }
    }

    bool read_aux() override { return true; }
    std::uint64_t now_ms() override { return now_; }
    void sleep_ms(std::uint32_t ms) override { now_ += ms; }

    bool set_baud(std::uint32_t baud) override {
        baud_ = baud;
        return true;
    }

    std::size_t write(const std::uint8_t* data, std::size_t len) override {
        if (fail_data_tx && !m1_ && !m0_) {
            return 0;
        }
        raw_writes.emplace_back(data, data + len);

        // Mode 2 register access simulation.
        if (m1_ && !m0_ && len >= 3 && (data[0] == 0xC2 || data[0] == 0xC0)) {
            rx_queue.clear();
            rx_queue.push_back(0xC1);
            rx_queue.insert(rx_queue.end(), data + 1, data + len);
            return len;
        }

        // Mode 0 fixed transmission capture: [target_hi, target_lo, channel, frame...].
        if (!m1_ && !m0_ && len > 3) {
            if (tx_air_time_ms > 0) {
                now_ += tx_air_time_ms;
            }
            CapturedTx tx{};
            tx.target_addr = static_cast<std::uint16_t>((std::uint16_t(data[0]) << 8u) | data[1]);
            tx.channel = data[2];
            tx.frame.assign(data + 3, data + len);
            tx_frames.push_back(tx);
            if (on_tx) {
                on_tx(tx);
            }
        }
        return len;
    }

    std::size_t read(std::uint8_t* out, std::size_t max_len, std::uint32_t timeout_ms) override {
        if (rx_queue.empty() && on_read) {
            on_read(timeout_ms);
        }
        if (rx_queue.empty()) {
            if (advance_clock_on_read_timeout && timeout_ms > 0) {
                now_ += timeout_ms;
            }
            return 0;
        }
        std::size_t n = std::min(max_len, rx_queue.size());
        if (max_read_chunk > 0 && n > max_read_chunk) {
            n = max_read_chunk;
        }
        std::memcpy(out, rx_queue.data(), n);
        rx_queue.erase(rx_queue.begin(), rx_queue.begin() + static_cast<std::ptrdiff_t>(n));
        return n;
    }

    void flush_rx() override { rx_queue.clear(); }

    void push_rx(const std::vector<std::uint8_t>& bytes) {
        rx_queue.insert(rx_queue.end(), bytes.begin(), bytes.end());
    }

    bool m0_ = false;
    bool m1_ = false;
    bool ever_entered_wor = false;
    bool fail_data_tx = false;
    bool advance_clock_on_read_timeout = false;
    std::uint32_t tx_air_time_ms = 0;
    std::size_t max_read_chunk = 0;
    std::uint32_t baud_ = 0;
    std::uint64_t now_ = 0;
    std::vector<Mode> mode_history;
    std::vector<std::vector<std::uint8_t>> raw_writes;
    std::vector<CapturedTx> tx_frames;
    std::vector<std::uint8_t> rx_queue;
    std::function<void(const CapturedTx&)> on_tx;
    std::function<void(std::uint32_t)> on_read;
};

NodeConfig base_config(NodeRoleCode role, std::uint16_t addr = kNodeAddr) {
    NodeConfig cfg{};
    cfg.system_id = kSystemId;
    cfg.short_addr = addr;
    cfg.role = role;
    cfg.node_root_key = make_key(0x00);
    cfg.cluster_link_key = make_key(0xA0);
    cfg.initial_key_epoch = 1;
    cfg.primary_gw_short = kGw1Addr;
    cfg.backup_gw_short = kGw2Addr;
    cfg.channel = kChannel;
    cfg.net_id = 0x42;
    return cfg;
}

std::vector<std::uint8_t> make_pong(const CryptoBackend& crypto, const Key32& link_key,
                                    std::uint16_t gw_short, std::uint16_t node_short,
                                    std::uint32_t boot_id, std::uint32_t seq,
                                    std::uint32_t path_ver, std::uint32_t echo_nonce,
                                    std::uint8_t flags = kGwFlagHealthyMask | kGwFlagMains,
                                    std::uint8_t load_pct = 15, std::uint16_t key_epoch = 1) {
    FrameHeader h{FrameType::probe_pong, 0, gw_short, node_short, key_epoch, boot_id, seq};
    ProbePongPayload p{path_ver, echo_nonce, flags, load_pct};
    std::vector<std::uint8_t> wire;
    assert(seal_probe_pong(crypto, kSystemId, link_key, h, p, wire) == WireError::ok);
    return wire;
}

std::vector<std::uint8_t> make_ts1(const CryptoBackend& crypto, const Key32& key,
                                   std::uint16_t gw_short, std::uint16_t node_short,
                                   std::uint32_t boot_id, std::uint32_t sync_seq,
                                   std::uint32_t path_ver, std::uint64_t unix_s,
                                   std::uint16_t error_s = 1, std::uint32_t max_age_s = 21600,
                                   std::uint16_t key_epoch = 1) {
    FrameHeader h{FrameType::time_sync, 0, gw_short, node_short, key_epoch, boot_id, sync_seq};
    TimeSyncPayload p{path_ver, unix_s, error_s, max_age_s};
    std::vector<std::uint8_t> wire;
    assert(seal_time_sync(crypto, kSystemId, key, h, p, wire) == WireError::ok);
    return wire;
}

std::vector<std::uint8_t> make_cmd_req(const CryptoBackend& crypto, const Key32& key,
                                       std::uint16_t gw_short, std::uint16_t node_short,
                                       std::uint32_t boot_id, std::uint32_t cmd_id,
                                       std::uint32_t path_ver, std::uint32_t issued_s,
                                       std::uint32_t expires_s, std::uint16_t action_code,
                                       std::vector<std::uint8_t> args = {0x01, 0x01},
                                       std::uint16_t key_epoch = 1) {
    FrameHeader h{FrameType::cmd_req, 0, gw_short, node_short, key_epoch, boot_id, cmd_id};
    CmdReqPayload p{path_ver, issued_s, expires_s, action_code, std::move(args)};
    std::vector<std::uint8_t> wire;
    assert(seal_cmd_req(crypto, kSystemId, key, h, p, wire) == WireError::ok);
    return wire;
}

void test_m6_02_boot_and_iron_rules() {
    const auto& crypto = default_crypto_backend();

    // 1. Mains control node: Mode 2 -> C2 apply (CRYPT=0, 10 dBm, 0 C0 writes) -> Mode 0.
    {
        MockEwmPort port;
        Ewm22mDriver radio(port);
        MemoryStateStore store;
        NodeConfig cfg = base_config(NodeRoleCode::control_mains);
        N3lNode node(cfg, radio, crypto, store);

        assert(node.begin(1000) == NodeResult::ok);
        assert(node.is_initialized());
        assert(node.radio_mode() == Mode::normal_0);
        assert(!port.ever_entered_wor);
        assert(port.mode_history.size() == 2);
        assert(port.mode_history[0] == Mode::config_2);
        assert(port.mode_history[1] == Mode::normal_0);
        assert(port.baud_ == 38400);
        assert(radio.stats().persistent_writes == 0);
        assert(radio.stats().temp_writes == 1);

        // Verify C2 config write cleared CRYPT_H/L (0x07..0x08 = 0x00, 0x00) and set 10 dBm (bits 1:0 = 3).
        bool saw_regs_c2 = false;
        bool saw_crypt_zero = false;
        for (const auto& w : port.raw_writes) {
            assert(w[0] != 0xC0); // Never persistent EEPROM write.
            if (w.size() == 10 && w[0] == 0xC2 && w[1] == 0x00 && w[2] == 0x07) {
                saw_regs_c2 = true;
                assert((w[7] & 0x03u) == static_cast<std::uint8_t>(TxPower::dbm10)); // 10 dBm
                assert((w[9] & 0x40u) != 0);                                        // fixed_transmission
                assert((w[9] & 0x10u) != 0);                                        // LBT
            }
            if (w.size() == 5 && w[0] == 0xC2 && w[1] == 0x07 && w[2] == 0x02 && w[3] == 0x00 &&
                w[4] == 0x00) {
                saw_crypt_zero = true;
            }
        }
        assert(saw_regs_c2);
        assert(saw_crypt_zero);
        assert(node.persisted_state().boot_id == 1);
        assert(node.persisted_state().active_gw == kGw1Addr);
        assert(node.persisted_state().path_ver == 1);
    }

    // 2. Battery sensor node: Mode 2 -> C2 apply -> Mode 3 deep sleep; poll() stays asleep.
    {
        MockEwmPort port;
        Ewm22mDriver radio(port);
        MemoryStateStore store;
        NodeConfig cfg = base_config(NodeRoleCode::sensor_battery, kSensorAddr);
        N3lNode node(cfg, radio, crypto, store);

        assert(node.begin(1000) == NodeResult::ok);
        assert(node.radio_mode() == Mode::sleep_3);
        assert(!port.ever_entered_wor);
        assert(port.mode_history.size() == 2);
        assert(port.mode_history[0] == Mode::config_2);
        assert(port.mode_history[1] == Mode::sleep_3);

        node.poll(20000);
        assert(node.radio_mode() == Mode::sleep_3);
        assert(port.tx_frames.empty());
        assert(!port.ever_entered_wor);
    }

    // 3. Invalid config fails cleanly.
    {
        MockEwmPort port;
        Ewm22mDriver radio(port);
        MemoryStateStore store;
        NodeConfig bad = base_config(NodeRoleCode::control_mains, 0x0000);
        N3lNode node(bad, radio, crypto, store);
        assert(node.begin(0) == NodeResult::invalid_config);
        assert(!node.is_initialized());
    }
}

void test_m6_03_telem_jitter_and_battery_cycle() {
    const auto& crypto = default_crypto_backend();

    // 1. Single-frame TELEM encoding, key isolation, and bounded jitter.
    {
        MockEwmPort port;
        Ewm22mDriver radio(port);
        MemoryStateStore store;
        NodeConfig cfg = base_config(NodeRoleCode::control_mains, kNodeAddr);
        cfg.telem_base_period_ms = 30000;
        cfg.telem_jitter_ms = 4000;
        N3lNode node(cfg, radio, crypto, store);
        assert(node.begin(10000) == NodeResult::ok);

        TelemetrySample sample{};
        sample.mains_powered = true;
        sample.vbat_mv = 4680;
        sample.battery_pct = 92;
        sample.metrics = {
            {0, QualityCode::ok, 2345},
            {1, QualityCode::ok, 6120},
            {2, QualityCode::ok, 820},
            {4, QualityCode::warming, 9999}, // Must be sanitized to 0 when quality != ok.
        };

        std::uint64_t now = 10000;
        std::set<std::uint32_t> observed_delays;
        for (int i = 0; i < 16; ++i) {
            now = node.next_telemetry_due_ms();
            assert(node.is_telemetry_due(now));
            assert(node.send_telemetry(now, sample) == NodeResult::ok);
            const std::uint32_t d = node.last_telem_delay_ms();
            assert(d >= 26000 && d <= 34000);
            observed_delays.insert(d);
        }
        // Anti-harmonic-collision: intervals must not all be identical.
        assert(observed_delays.size() >= 4);
        assert(port.tx_frames.size() == 16);

        // Verify first frame wire format, size <= 128 B, and key isolation.
        const auto& tx0 = port.tx_frames[0];
        assert(tx0.target_addr == kGw1Addr);
        assert(tx0.channel == kChannel);
        assert(tx0.frame.size() <= kMaxFrameSize);

        FrameHeader out_h{};
        TelemPayload out_p{};
        assert(open_telem(crypto, kSystemId, cfg.node_root_key, tx0.frame.data(), tx0.frame.size(),
                          out_h, out_p) == WireError::ok);
        assert(out_h.src_short == kNodeAddr);
        assert(out_h.dst_short == kGw1Addr);
        assert(out_h.boot_id == 1);
        assert(out_h.seq == 1);
        assert((out_h.flags & kTelemFlagClockValid) == 0);
        assert((out_h.flags & kTelemFlagMainsPowered) != 0);
        assert(out_p.sampled_unix_s == 0);
        assert(out_p.metrics.size() == 4);
        assert(out_p.metrics[3].quality == QualityCode::warming && out_p.metrics[3].raw == 0);

        // Cluster link key MUST NOT decrypt TELEM.
        assert(open_telem(crypto, kSystemId, cfg.cluster_link_key, tx0.frame.data(),
                          tx0.frame.size(), out_h, out_p) == WireError::auth);
    }

    // 2. Different short_addr nodes have desynchronized jitter schedules.
    {
        MockEwmPort port_a, port_b;
        Ewm22mDriver radio_a(port_a), radio_b(port_b);
        MemoryStateStore store_a, store_b;
        NodeConfig cfg_a = base_config(NodeRoleCode::control_mains, 0x0002);
        NodeConfig cfg_b = base_config(NodeRoleCode::control_mains, 0x0005);
        N3lNode node_a(cfg_a, radio_a, crypto, store_a);
        N3lNode node_b(cfg_b, radio_b, crypto, store_b);
        assert(node_a.begin(0) == NodeResult::ok);
        assert(node_b.begin(0) == NodeResult::ok);
        assert(node_a.next_telemetry_due_ms() != node_b.next_telemetry_due_ms());
    }

    // 3. Mode 3 battery wake -> TELEM + probe -> sleep Mode 3 (and sleep even on TX error).
    {
        MockEwmPort port;
        Ewm22mDriver radio(port);
        MemoryStateStore store;
        NodeConfig cfg = base_config(NodeRoleCode::sensor_battery, kSensorAddr);
        N3lNode node(cfg, radio, crypto, store);
        assert(node.begin(0) == NodeResult::ok);
        assert(node.radio_mode() == Mode::sleep_3);

        // Wire GW1 to answer PROBE_PING + piggyback TS1.
        port.on_tx = [&](const CapturedTx& tx) {
            FrameHeader h{};
            if (peek_header(tx.frame.data(), tx.frame.size(), h) == WireError::ok &&
                h.type == FrameType::probe_ping) {
                ProbePingPayload ping{};
                assert(open_probe_ping(crypto, kSystemId, cfg.cluster_link_key, tx.frame.data(),
                                       tx.frame.size(), h, ping) == WireError::ok);
                port.push_rx(make_pong(crypto, cfg.cluster_link_key, kGw1Addr, kSensorAddr,
                                       h.boot_id, h.seq, ping.path_version, ping.nonce_u32));
                port.push_rx(make_ts1(crypto, cfg.node_root_key, kGw1Addr, kSensorAddr, h.boot_id,
                                      1, 1, 1765980100ULL));
            }
        };

        TelemetrySample bat_sample{};
        bat_sample.mains_powered = false;
        bat_sample.vbat_mv = 3920;
        bat_sample.battery_pct = 70;
        bat_sample.metrics = {{0, QualityCode::ok, 2150}};

        const std::uint64_t t1 = 45000;
        assert(node.run_battery_cycle(t1, bat_sample, /*allow_probe=*/true) == NodeResult::ok);
        assert(node.radio_mode() == Mode::sleep_3);
        assert(!port.ever_entered_wor);
        assert(node.stats().telem_sent == 1);
        assert(node.stats().probe_sent == 1);
        assert(node.stats().probe_pong_ok == 1);
        assert(node.stats().time_sync_applied == 1);
        assert(node.clock().is_synced(t1 / 1000ULL));

        // Next cycle after TS1 has clock_valid=1 and non-zero sampled_unix_s.
        const std::uint64_t t2 = 90000;
        assert(node.run_battery_cycle(t2, bat_sample, /*allow_probe=*/false) == NodeResult::ok);
        assert(node.radio_mode() == Mode::sleep_3);
        FrameHeader h2{};
        TelemPayload p2{};
        const auto& last_tx = port.tx_frames.back();
        assert(open_telem(crypto, kSystemId, cfg.node_root_key, last_tx.frame.data(),
                          last_tx.frame.size(), h2, p2) == WireError::ok);
        assert((h2.flags & kTelemFlagClockValid) != 0);
        assert((h2.flags & kTelemFlagMainsPowered) == 0);
        assert(p2.sampled_unix_s >= 1765980100u);

        // Radio TX failure must STILL return battery radio to Mode 3 sleep.
        port.fail_data_tx = true;
        assert(node.run_battery_cycle(135000, bat_sample, /*allow_probe=*/false) ==
               NodeResult::radio_error);
        assert(node.radio_mode() == Mode::sleep_3);
        assert(!port.ever_entered_wor);
    }
}

void test_m6_05_control_failover_and_non_preemption() {
    const auto& crypto = default_crypto_backend();
    MockEwmPort port;
    Ewm22mDriver radio(port);
    MemoryStateStore store;
    NodeConfig cfg = base_config(NodeRoleCode::control_mains, kNodeAddr);
    N3lNode node(cfg, radio, crypto, store);
    assert(node.begin(0) == NodeResult::ok);

    bool gw1_alive = true;
    bool gw2_alive = true;
    std::vector<HandoverPayload> handovers_to_gw2;

    port.on_tx = [&](const CapturedTx& tx) {
        FrameHeader h{};
        if (peek_header(tx.frame.data(), tx.frame.size(), h) != WireError::ok) {
            return;
        }
        if (h.type == FrameType::probe_ping) {
            ProbePingPayload ping{};
            assert(open_probe_ping(crypto, kSystemId, cfg.cluster_link_key, tx.frame.data(),
                                   tx.frame.size(), h, ping) == WireError::ok);
            const bool to_gw1 = (tx.target_addr == kGw1Addr || tx.target_addr == kShortBroadcast);
            const bool to_gw2 = (tx.target_addr == kGw2Addr || tx.target_addr == kShortBroadcast);
            if (to_gw1 && gw1_alive) {
                port.push_rx(make_pong(crypto, cfg.cluster_link_key, kGw1Addr, kNodeAddr, h.boot_id,
                                       h.seq, ping.path_version, ping.nonce_u32,
                                       kGwFlagHealthyMask | kGwFlagMains, 5));
            }
            if (to_gw2 && gw2_alive) {
                port.push_rx(make_pong(crypto, cfg.cluster_link_key, kGw2Addr, kNodeAddr, h.boot_id,
                                       h.seq, ping.path_version, ping.nonce_u32,
                                       kGwFlagHealthyMask | kGwFlagMains, 25));
            }
        } else if (h.type == FrameType::handover) {
            HandoverPayload ho{};
            assert(open_handover(crypto, kSystemId, cfg.cluster_link_key, tx.frame.data(),
                                 tx.frame.size(), h, ho) == WireError::ok);
            if (tx.target_addr == kGw2Addr) {
                handovers_to_gw2.push_back(ho);
            }
        }
    };

    // Healthy probe at t=8000 ms stays on GW1.
    node.poll(8000);
    node.poll(8100);
    assert(node.persisted_state().active_gw == kGw1Addr);
    assert(node.persisted_state().path_ver == 1);
    assert(node.stats().probe_pong_ok == 1);

    // GW1 dies right after healthy probe (t = 8100 ms).
    const std::uint64_t failure_start_ms = 8100;
    gw1_alive = false;

    std::uint64_t failover_done_ms = 0;
    for (std::uint64_t t = 9000; t <= 40000; t += 500) {
        node.poll(t);
        if (node.persisted_state().active_gw == kGw2Addr && failover_done_ms == 0) {
            failover_done_ms = t;
            break;
        }
    }

    assert(failover_done_ms > 0);
    const std::uint64_t elapsed_ms = failover_done_ms - failure_start_ms;
    assert(elapsed_ms <= 30000); // Control failover SLA <= 30 s!
    assert(node.persisted_state().active_gw == kGw2Addr);
    assert(node.persisted_state().backup_gw == kGw1Addr);
    assert(node.persisted_state().path_ver == 2);
    assert(node.stats().handovers_completed == 1);
    assert(handovers_to_gw2.size() == 1);
    assert(handovers_to_gw2[0].new_path_version == 2);
    assert(handovers_to_gw2[0].prev_gw_short == kGw1Addr);
    assert(handovers_to_gw2[0].reason == HandoverReason::control_failover);

    // Old GW1 comes back online with lower load: node MUST NOT auto-preempt!
    gw1_alive = true;
    const std::uint32_t handovers_before = node.stats().handovers_completed;
    for (std::uint64_t t = failover_done_ms + 500; t <= failover_done_ms + 30000; t += 1000) {
        // Even inject an unsolicited PONG from GW1 to try to tempt preemption.
        if (t % 5000 == 0) {
            port.push_rx(make_pong(crypto, cfg.cluster_link_key, kGw1Addr, kNodeAddr, 1, 999, 2,
                                   0x12345678u, kGwFlagHealthyMask | kGwFlagMains, 0));
        }
        node.poll(t);
    }
    assert(node.persisted_state().active_gw == kGw2Addr);
    assert(node.persisted_state().path_ver == 2);
    assert(node.stats().handovers_completed == handovers_before);

    // Unbound initial boot discovery -> initial_bind HANDOVER(path_ver=1, prev_gw=0).
    {
        MockEwmPort uport;
        Ewm22mDriver uradio(uport);
        MemoryStateStore ustore;
        NodeConfig ucfg = base_config(NodeRoleCode::mixed_mains, 0x0007);
        ucfg.primary_gw_short = kShortUnbound;
        ucfg.backup_gw_short = kShortUnbound;
        N3lNode unode(ucfg, uradio, crypto, ustore);
        assert(unode.begin(0) == NodeResult::ok);
        assert(unode.link_state() == LinkState::unbound);
        assert(unode.persisted_state().active_gw == kShortUnbound);

        bool saw_initial_handover = false;
        uport.on_tx = [&](const CapturedTx& tx) {
            FrameHeader h{};
            if (peek_header(tx.frame.data(), tx.frame.size(), h) != WireError::ok) return;
            if (h.type == FrameType::probe_ping) {
                assert(tx.target_addr == kShortBroadcast);
                ProbePingPayload ping{};
                assert(open_probe_ping(crypto, kSystemId, ucfg.cluster_link_key, tx.frame.data(),
                                       tx.frame.size(), h, ping) == WireError::ok);
                uport.push_rx(make_pong(crypto, ucfg.cluster_link_key, kGw1Addr, 0x0007, h.boot_id,
                                        h.seq, ping.path_version, ping.nonce_u32));
            } else if (h.type == FrameType::handover) {
                HandoverPayload ho{};
                assert(open_handover(crypto, kSystemId, ucfg.cluster_link_key, tx.frame.data(),
                                     tx.frame.size(), h, ho) == WireError::ok);
                assert(ho.new_path_version == 1);
                assert(ho.prev_gw_short == kShortUnbound);
                assert(ho.reason == HandoverReason::initial_bind);
                saw_initial_handover = true;
            }
        };
        unode.poll(0);
        unode.poll(100);
        assert(saw_initial_handover);
        assert(unode.persisted_state().active_gw == kGw1Addr);
        assert(unode.persisted_state().path_ver == 1);
    }
}

void test_m6_05_battery_failover_within_120s() {
    const auto& crypto = default_crypto_backend();
    MockEwmPort port;
    port.advance_clock_on_read_timeout = true;
    port.tx_air_time_ms = 250;
    Ewm22mDriver radio(port);
    MemoryStateStore store;
    NodeConfig cfg = base_config(NodeRoleCode::sensor_battery, kSensorAddr);
    N3lNode node(cfg, radio, crypto, store);
    assert(node.begin(0) == NodeResult::ok);

    // GW1 is dead from t=0; only GW2 answers broadcast discovery probes.
    bool saw_handover = false;
    std::uint64_t handover_ms = 0;
    std::uint64_t first_gw2_telem_ms = 0;
    std::uint32_t first_gw2_telem_seq = 0;
    std::uint32_t last_gw1_telem_seq = 0;
    port.on_tx = [&](const CapturedTx& tx) {
        FrameHeader h{};
        if (peek_header(tx.frame.data(), tx.frame.size(), h) != WireError::ok) return;
        if (h.type == FrameType::probe_ping && tx.target_addr == kShortBroadcast) {
            ProbePingPayload ping{};
            assert(open_probe_ping(crypto, kSystemId, cfg.cluster_link_key, tx.frame.data(),
                                   tx.frame.size(), h, ping) == WireError::ok);
            port.push_rx(make_pong(crypto, cfg.cluster_link_key, kGw2Addr, kSensorAddr, h.boot_id,
                                   h.seq, ping.path_version, ping.nonce_u32));
        } else if (h.type == FrameType::handover) {
            HandoverPayload ho{};
            assert(open_handover(crypto, kSystemId, cfg.cluster_link_key, tx.frame.data(),
                                 tx.frame.size(), h, ho) == WireError::ok);
            assert(tx.target_addr == kGw2Addr);
            assert(ho.new_path_version == 2);
            assert(ho.prev_gw_short == kGw1Addr);
            assert(ho.reason == HandoverReason::primary_timeout);
            saw_handover = true;
            handover_ms = port.now_ms();
        } else if (h.type == FrameType::telem) {
            TelemPayload tp{};
            assert(open_telem(crypto, kSystemId, cfg.node_root_key, tx.frame.data(),
                              tx.frame.size(), h, tp) == WireError::ok);
            if (tx.target_addr == kGw1Addr) {
                last_gw1_telem_seq = h.seq;
            } else if (tx.target_addr == kGw2Addr && first_gw2_telem_ms == 0) {
                first_gw2_telem_ms = port.now_ms();
                first_gw2_telem_seq = h.seq;
            }
        }
    };

    TelemetrySample sample{};
    sample.mains_powered = false;
    sample.vbat_mv = 3850;
    sample.battery_pct = 55;
    sample.metrics = {{0, QualityCode::ok, 2000}};

    // Wake 1 (~45 s): probe GW1 misses (#1), stays on GW1, returns to sleep_3.
    const std::uint64_t w1 = node.next_telemetry_due_ms();
    assert(w1 <= 50000);
    port.now_ = w1;
    assert(node.run_battery_cycle(port.now_ms(), sample, true) == NodeResult::ok);
    assert(node.radio_mode() == Mode::sleep_3);
    assert(node.persisted_state().active_gw == kGw1Addr);
    assert(first_gw2_telem_ms == 0);

    // Wake 2 (~90 s <= 120 s): probe GW1 misses (#2) -> immediate broadcast discovery
    // -> GW2 HANDOVER -> IMMEDIATE fresh TELEM to GW2 (KF-180) -> sleep_3!
    const std::uint64_t w2 = node.next_telemetry_due_ms();
    assert(w2 <= 105000);
    port.now_ = w2;
    assert(node.run_battery_cycle(port.now_ms(), sample, true) == NodeResult::ok);
    assert(node.radio_mode() == Mode::sleep_3);
    assert(saw_handover);
    assert(node.persisted_state().active_gw == kGw2Addr);
    assert(node.persisted_state().path_ver == 2);
    // KF-180 critical assertion: GW2 MUST receive the first new TELEM in Wake 2 itself <= 120 s!
    assert(first_gw2_telem_ms > 0);
    assert(first_gw2_telem_ms >= handover_ms);
    assert(first_gw2_telem_ms <= 120000);
    assert(first_gw2_telem_seq > last_gw1_telem_seq);
    assert(node.stats().telem_sent == 3); // Wake 1 GW1 + Wake 2 lost GW1 + Wake 2 fresh GW2
    assert(!port.ever_entered_wor);

    // Wake 3: telemetry continues flowing directly to GW2.
    const std::uint64_t w3 = node.next_telemetry_due_ms();
    port.tx_frames.clear();
    port.now_ = w3;
    assert(node.run_battery_cycle(port.now_ms(), sample, false) == NodeResult::ok);
    assert(node.radio_mode() == Mode::sleep_3);
    assert(port.tx_frames.size() == 1);
    assert(port.tx_frames[0].target_addr == kGw2Addr);

    // Handover RF failure: fails closed without claiming active_gw, returns to Mode 3 sleep.
    {
        MockEwmPort fport;
        fport.advance_clock_on_read_timeout = true;
        Ewm22mDriver fradio(fport);
        MemoryStateStore fstore;
        NodeConfig fcfg = base_config(NodeRoleCode::sensor_battery, kSensorAddr);
        fcfg.probe_miss_threshold = 1;
        N3lNode fnode(fcfg, fradio, crypto, fstore);
        assert(fnode.begin(0) == NodeResult::ok);
        fport.on_tx = [&](const CapturedTx& tx) {
            FrameHeader h{};
            if (peek_header(tx.frame.data(), tx.frame.size(), h) != WireError::ok) return;
            if (h.type == FrameType::probe_ping && tx.target_addr == kShortBroadcast) {
                ProbePingPayload ping{};
                assert(open_probe_ping(crypto, kSystemId, fcfg.cluster_link_key, tx.frame.data(),
                                       tx.frame.size(), h, ping) == WireError::ok);
                fport.push_rx(make_pong(crypto, fcfg.cluster_link_key, kGw2Addr, kSensorAddr,
                                        h.boot_id, h.seq, ping.path_version, ping.nonce_u32));
                // Fail the subsequent HANDOVER RF transmit.
                fport.fail_data_tx = true;
            }
        };
        const std::uint64_t fw1 = fnode.next_telemetry_due_ms();
        fport.now_ = fw1;
        assert(fnode.run_battery_cycle(fport.now_ms(), sample, true) == NodeResult::radio_error);
        assert(fnode.radio_mode() == Mode::sleep_3);
        assert(fnode.last_handover_result() == NodeResult::radio_error);
        assert(fnode.persisted_state().active_gw == kGw2Addr ||
               fnode.persisted_state().path_ver >= 2);
        // No post-failover TELEM was sent while TX failed.
        assert(fnode.stats().telem_sent == 1);
    }
}

void test_m6_06_ts1_and_cmd_security_matrix() {
    const auto& crypto = default_crypto_backend();
    MockEwmPort port;
    Ewm22mDriver radio(port);
    MemoryStateStore store;
    NodeConfig cfg = base_config(NodeRoleCode::control_mains, kNodeAddr);
    N3lNode node(cfg, radio, crypto, store);

    int callback_calls = 0;
    std::uint32_t observed_persisted_hw_inside_callback = 0;
    node.set_command_handler([&](std::uint32_t cmd_id, std::uint16_t action_code,
                                 const std::vector<std::uint8_t>& args) -> CmdStatusCode {
        ++callback_calls;
        // Verify cmd_hw was ALREADY durably committed to StateStore BEFORE physical side effect!
        PersistedState on_disk{};
        assert(store.load(on_disk));
        observed_persisted_hw_inside_callback = on_disk.cmd_hw;
        assert(on_disk.cmd_hw == cmd_id);
        assert(action_code == kActionRelaySet);
        assert(args.size() == 2);
        return CmdStatusCode::exec_ok;
    });

    assert(node.begin(1000) == NodeResult::ok);

    auto pop_last_ack = [&](FrameHeader& out_h, CmdAckPayload& out_p) {
        assert(!port.tx_frames.empty());
        const auto tx = port.tx_frames.back();
        port.tx_frames.pop_back();
        assert(tx.target_addr == kGw1Addr);
        assert(open_cmd_ack(crypto, kSystemId, cfg.node_root_key, tx.frame.data(), tx.frame.size(),
                            out_h, out_p) == WireError::ok);
    };

    // 1. Forged TS1 using cluster_link_key must be rejected.
    port.push_rx(make_ts1(crypto, cfg.cluster_link_key, kGw1Addr, kNodeAddr, 1, 1, 1, 1765980000ULL));
    node.poll(2000);
    assert(!node.clock().is_synced(2));
    assert(node.stats().rx_drop_invalid == 1);

    // 2. Cold boot unsynced: valid CMD_REQ MUST reply reject_clock_unsynced with 0 effects.
    port.push_rx(make_cmd_req(crypto, cfg.node_root_key, kGw1Addr, kNodeAddr, 1, 100, 1,
                              1765980000u, 1765980010u, kActionRelaySet));
    node.poll(2000);
    assert(callback_calls == 0);
    assert(node.effect_count() == 0);
    assert(node.persisted_state().cmd_hw == 0);
    {
        FrameHeader h{};
        CmdAckPayload ack{};
        pop_last_ack(h, ack);
        assert(h.seq == 100);
        assert(ack.status == CmdStatusCode::reject_clock_unsynced);
        assert(ack.executed_unix_s == 0);
        assert(ack.cmd_high_water == 0);
        assert(ack.effect_count == 0);
    }

    // 3. Valid TS1 syncs clock & persists sync_seq=1.
    port.push_rx(make_ts1(crypto, cfg.node_root_key, kGw1Addr, kNodeAddr, 1, 1, 1, 1765980000ULL, 1));
    node.poll(2000);
    assert(node.clock().is_synced(2));
    assert(node.persisted_state().sync_seq == 1);

    // 4. Valid CMD_REQ(100) executes callback ONCE, commits cmd_hw BEFORE callback, replies exec_ok.
    port.push_rx(make_cmd_req(crypto, cfg.node_root_key, kGw1Addr, kNodeAddr, 1, 100, 1,
                              1765980000u, 1765980010u, kActionRelaySet));
    node.poll(3000); // local_mono_s = 3 -> unix_s = 1765980001, err = 1 -> worst-case 1765980002 <= 1765980010
    assert(callback_calls == 1);
    assert(observed_persisted_hw_inside_callback == 100);
    assert(node.effect_count() == 1);
    assert(node.persisted_state().cmd_hw == 100);
    {
        FrameHeader h{};
        CmdAckPayload ack{};
        pop_last_ack(h, ack);
        assert(h.seq == 100);
        assert(ack.status == CmdStatusCode::exec_ok);
        assert(ack.executed_unix_s == 1765980001u);
        assert(ack.cmd_high_water == 100);
        assert(ack.effect_count == 1);
    }

    // 5. Replay CMD_REQ(100) and older CMD_REQ(99) -> reject_replay with 0 additional effects.
    for (std::uint32_t replay_id : {100u, 99u}) {
        port.push_rx(make_cmd_req(crypto, cfg.node_root_key, kGw1Addr, kNodeAddr, 1, replay_id, 1,
                                  1765980000u, 1765980010u, kActionRelaySet));
        node.poll(3000);
        assert(callback_calls == 1);
        FrameHeader h{};
        CmdAckPayload ack{};
        pop_last_ack(h, ack);
        assert(h.seq == replay_id);
        assert(ack.status == CmdStatusCode::reject_replay);
        assert(ack.cmd_high_water == 100);
        assert(ack.effect_count == 1);
    }

    // 6. Stale path_version (or wrong source gateway) -> reject_stale_path, 0 effects.
    port.push_rx(make_cmd_req(crypto, cfg.node_root_key, kGw1Addr, kNodeAddr, 1, 101, 2,
                              1765980000u, 1765980010u, kActionRelaySet));
    node.poll(3000);
    assert(callback_calls == 1);
    {
        FrameHeader h{};
        CmdAckPayload ack{};
        pop_last_ack(h, ack);
        assert(h.seq == 101);
        assert(ack.status == CmdStatusCode::reject_stale_path);
        assert(ack.cmd_high_water == 100);
    }
    port.push_rx(make_cmd_req(crypto, cfg.node_root_key, kGw2Addr, kNodeAddr, 1, 102, 1,
                              1765980000u, 1765980010u, kActionRelaySet));
    node.poll(3000);
    assert(callback_calls == 1);
    {
        FrameHeader h{};
        CmdAckPayload ack{};
        pop_last_ack(h, ack);
        assert(h.seq == 102);
        assert(ack.status == CmdStatusCode::reject_stale_path);
    }

    // 7. Expired window -> reject_expired, 0 effects, cmd_hw unchanged.
    port.push_rx(make_cmd_req(crypto, cfg.node_root_key, kGw1Addr, kNodeAddr, 1, 103, 1,
                              1765979980u, 1765979990u, kActionRelaySet));
    node.poll(3000);
    assert(callback_calls == 1);
    {
        FrameHeader h{};
        CmdAckPayload ack{};
        pop_last_ack(h, ack);
        assert(h.seq == 103);
        assert(ack.status == CmdStatusCode::reject_expired);
        assert(ack.cmd_high_water == 100);
    }

    // 8. Unknown action_code -> reject_invalid_action, 0 effects.
    port.push_rx(make_cmd_req(crypto, cfg.node_root_key, kGw1Addr, kNodeAddr, 1, 104, 1,
                              1765980000u, 1765980010u, 0x9999u));
    node.poll(3000);
    assert(callback_calls == 1);
    {
        FrameHeader h{};
        CmdAckPayload ack{};
        pop_last_ack(h, ack);
        assert(h.seq == 104);
        assert(ack.status == CmdStatusCode::reject_invalid_action);
        assert(ack.cmd_high_water == 100);
    }

    // 9. StateStore write failure -> fail-closed BEFORE executing callback, replies exec_failed.
    store.set_fail_writes(true);
    port.push_rx(make_cmd_req(crypto, cfg.node_root_key, kGw1Addr, kNodeAddr, 1, 105, 1,
                              1765980000u, 1765980010u, kActionRelaySet));
    node.poll(3000);
    assert(callback_calls == 1);
    assert(node.persisted_state().cmd_hw == 100);
    {
        FrameHeader h{};
        CmdAckPayload ack{};
        pop_last_ack(h, ack);
        assert(h.seq == 105);
        assert(ack.status == CmdStatusCode::exec_failed);
        assert(ack.cmd_high_water == 100);
        assert(ack.effect_count == 1);
    }
    store.set_fail_writes(false);

    // 10. Tampered/forged CMD_REQ -> silently dropped, 0 ACKs, 0 effects.
    auto bad_cmd = make_cmd_req(crypto, cfg.node_root_key, kGw1Addr, kNodeAddr, 1, 106, 1,
                                1765980000u, 1765980010u, kActionRelaySet);
    bad_cmd.back() ^= 0xFFu;
    port.tx_frames.clear();
    port.push_rx(bad_cmd);
    node.poll(3000);
    assert(callback_calls == 1);
    assert(port.tx_frames.empty());

    // 11. Battery sensor node receiving valid synced CMD_REQ -> reject_invalid_action, 0 effects.
    {
        MockEwmPort bport;
        Ewm22mDriver bradio(bport);
        MemoryStateStore bstore;
        NodeConfig bcfg = base_config(NodeRoleCode::sensor_battery, kSensorAddr);
        N3lNode bnode(bcfg, bradio, crypto, bstore);
        int bcalls = 0;
        bnode.set_command_handler([&](std::uint32_t, std::uint16_t, const std::vector<std::uint8_t>&) {
            ++bcalls;
            return CmdStatusCode::exec_ok;
        });
        assert(bnode.begin(1000) == NodeResult::ok);
        assert(bnode.begin_battery_wake() == NodeResult::ok);
        bport.push_rx(make_ts1(crypto, bcfg.node_root_key, kGw1Addr, kSensorAddr, 1, 1, 1,
                               1765980000ULL, 1));
        bport.push_rx(make_cmd_req(crypto, bcfg.node_root_key, kGw1Addr, kSensorAddr, 1, 10, 1,
                                   1765980000u, 1765980010u, kActionRelaySet));
        bnode.poll(2000);
        assert(bnode.end_battery_wake() == NodeResult::ok);
        assert(bnode.radio_mode() == Mode::sleep_3);
        assert(bcalls == 0);
        assert(!bport.tx_frames.empty());
        FrameHeader h{};
        CmdAckPayload ack{};
        assert(open_cmd_ack(crypto, kSystemId, bcfg.node_root_key, bport.tx_frames.back().frame.data(),
                            bport.tx_frames.back().frame.size(), h, ack) == WireError::ok);
        assert(ack.status == CmdStatusCode::reject_invalid_action);
        assert(ack.cmd_high_water == 0);
    }

    // 12. Active GW reporting MQTT down (unhealthy PONG) triggers immediate failover to GW2.
    {
        MockEwmPort uport;
        Ewm22mDriver uradio(uport);
        MemoryStateStore ustore;
        NodeConfig ucfg = base_config(NodeRoleCode::control_mains, kNodeAddr);
        N3lNode unode(ucfg, uradio, crypto, ustore);
        assert(unode.begin(0) == NodeResult::ok);
        uport.on_tx = [&](const CapturedTx& tx) {
            FrameHeader h{};
            if (peek_header(tx.frame.data(), tx.frame.size(), h) != WireError::ok) return;
            if (h.type == FrameType::probe_ping) {
                ProbePingPayload ping{};
                assert(open_probe_ping(crypto, kSystemId, ucfg.cluster_link_key, tx.frame.data(),
                                       tx.frame.size(), h, ping) == WireError::ok);
                if (tx.target_addr == kGw1Addr) {
                    // GW1 replies with mqtt_up=0 (unhealthy).
                    uport.push_rx(make_pong(crypto, ucfg.cluster_link_key, kGw1Addr, kNodeAddr,
                                            h.boot_id, h.seq, ping.path_version, ping.nonce_u32,
                                            kGwFlagAccepting | kGwFlagMains, 10));
                } else if (tx.target_addr == kShortBroadcast) {
                    uport.push_rx(make_pong(crypto, ucfg.cluster_link_key, kGw2Addr, kNodeAddr,
                                            h.boot_id, h.seq, ping.path_version, ping.nonce_u32,
                                            kGwFlagHealthyMask | kGwFlagMains, 20));
                }
            }
        };
        unode.poll(8000);
        unode.poll(8100);
        unode.poll(8200);
        assert(unode.persisted_state().active_gw == kGw2Addr);
        assert(unode.persisted_state().path_ver == 2);
    }
}

void test_m6_07_cold_reboot_recovery_and_stream_fragmentation() {
    const auto& crypto = default_crypto_backend();
    MemoryStateStore nvs_store;
    NodeConfig cfg = base_config(NodeRoleCode::control_mains, kNodeAddr);

    // --- Boot #1: failover to GW2 (path_ver=2), TS1 sync_seq=5, execute cmd_id=500 ---
    {
        MockEwmPort port;
        Ewm22mDriver radio(port);
        N3lNode node(cfg, radio, crypto, nvs_store);
        int effects = 0;
        node.set_command_handler([&](std::uint32_t, std::uint16_t, const std::vector<std::uint8_t>&) {
            ++effects;
            return CmdStatusCode::exec_ok;
        });
        assert(node.begin(0) == NodeResult::ok);

        // GW1 dead, GW2 answers discovery.
        port.on_tx = [&](const CapturedTx& tx) {
            FrameHeader h{};
            if (peek_header(tx.frame.data(), tx.frame.size(), h) == WireError::ok &&
                h.type == FrameType::probe_ping && tx.target_addr == kShortBroadcast) {
                ProbePingPayload ping{};
                assert(open_probe_ping(crypto, kSystemId, cfg.cluster_link_key, tx.frame.data(),
                                       tx.frame.size(), h, ping) == WireError::ok);
                port.push_rx(make_pong(crypto, cfg.cluster_link_key, kGw2Addr, kNodeAddr, h.boot_id,
                                       h.seq, ping.path_version, ping.nonce_u32));
            }
        };

        for (std::uint64_t t = 8000; t <= 25000 && node.persisted_state().active_gw != kGw2Addr;
             t += 500) {
            node.poll(t);
        }
        assert(node.persisted_state().active_gw == kGw2Addr);
        assert(node.persisted_state().path_ver == 2);

        // Send leading garbage + fragmented TS1 + CMD_REQ over UART stream.
        port.max_read_chunk = 7;
        port.push_rx({0xDE, 0xAD, 0xBE, 0xEF, 0x4E, 0x00}); // noise + false 'N'
        port.push_rx(make_ts1(crypto, cfg.node_root_key, kGw2Addr, kNodeAddr, 1, 5, 2,
                              1765980500ULL, 1));
        port.push_rx(make_cmd_req(crypto, cfg.node_root_key, kGw2Addr, kNodeAddr, 1, 500, 2,
                                  1765980500u, 1765980510u, kActionRelaySet));
        for (int i = 0; i < 4; ++i) {
            node.poll(26000);
        }
        assert(effects == 1);
        assert(node.persisted_state().boot_id == 1);
        assert(node.persisted_state().cmd_hw == 500);
        assert(node.persisted_state().sync_seq == 5);
        assert(node.persisted_state().path_ver == 2);
        assert(node.persisted_state().active_gw == kGw2Addr);
    }

    // --- Boot #2 (cold reboot): only nvs_store survives! ---
    {
        MockEwmPort port;
        Ewm22mDriver radio(port);
        N3lNode node(cfg, radio, crypto, nvs_store);
        int effects = 0;
        node.set_command_handler([&](std::uint32_t, std::uint16_t, const std::vector<std::uint8_t>&) {
            ++effects;
            return CmdStatusCode::exec_ok;
        });

        assert(node.begin(0) == NodeResult::ok);
        // Persisted state restored & boot_id incremented; active_gw stays GW2 (not reverted to GW1).
        assert(node.persisted_state().boot_id == 2);
        assert(node.persisted_state().cmd_hw == 500);
        assert(node.persisted_state().sync_seq == 5);
        assert(node.persisted_state().path_ver == 2);
        assert(node.persisted_state().active_gw == kGw2Addr);
        // Clock MUST be unsynced after cold reboot!
        assert(!node.clock().is_synced(0));

        // 1. Replay of pre-reboot cmd_id=500 -> reject_replay, 0 effects.
        port.push_rx(make_cmd_req(crypto, cfg.node_root_key, kGw2Addr, kNodeAddr, 1, 500, 2,
                                  1765980500u, 1765980510u, kActionRelaySet));
        node.poll(1000);
        assert(effects == 0);
        {
            FrameHeader h{};
            CmdAckPayload ack{};
            const auto tx = port.tx_frames.back();
            port.tx_frames.pop_back();
            assert(tx.target_addr == kGw2Addr);
            assert(open_cmd_ack(crypto, kSystemId, cfg.node_root_key, tx.frame.data(),
                                tx.frame.size(), h, ack) == WireError::ok);
            assert(h.boot_id == 2 && h.seq == 500);
            assert(ack.status == CmdStatusCode::reject_replay);
            assert(ack.cmd_high_water == 500);
        }

        // 2. Fresh cmd_id=501 before TS1 -> reject_clock_unsynced, 0 effects.
        port.push_rx(make_cmd_req(crypto, cfg.node_root_key, kGw2Addr, kNodeAddr, 2, 501, 2,
                                  1765980600u, 1765980610u, kActionRelaySet));
        node.poll(1000);
        assert(effects == 0);
        {
            FrameHeader h{};
            CmdAckPayload ack{};
            const auto tx = port.tx_frames.back();
            port.tx_frames.pop_back();
            assert(open_cmd_ack(crypto, kSystemId, cfg.node_root_key, tx.frame.data(),
                                tx.frame.size(), h, ack) == WireError::ok);
            assert(ack.status == CmdStatusCode::reject_clock_unsynced);
            assert(ack.cmd_high_water == 500);
        }

        // 3. Old boot_id TS1 and replayed sync_seq TS1 both rejected.
        port.push_rx(make_ts1(crypto, cfg.node_root_key, kGw2Addr, kNodeAddr, 1, 6, 2,
                              1765980600ULL, 1));
        port.push_rx(make_ts1(crypto, cfg.node_root_key, kGw2Addr, kNodeAddr, 2, 5, 2,
                              1765980600ULL, 1));
        node.poll(1000);
        assert(!node.clock().is_synced(1));
        assert(node.persisted_state().sync_seq == 5);

        // 4. Fresh TS1(boot_id=2, sync_seq=6, path_ver=2) syncs clock -> cmd_id=501 executes ONCE.
        port.push_rx(make_ts1(crypto, cfg.node_root_key, kGw2Addr, kNodeAddr, 2, 6, 2,
                              1765980600ULL, 1));
        port.push_rx(make_cmd_req(crypto, cfg.node_root_key, kGw2Addr, kNodeAddr, 2, 501, 2,
                                  1765980600u, 1765980610u, kActionRelaySet));
        node.poll(2000);
        assert(node.clock().is_synced(2));
        assert(node.persisted_state().sync_seq == 6);
        assert(node.persisted_state().cmd_hw == 501);
        assert(effects == 1);
        {
            FrameHeader h{};
            CmdAckPayload ack{};
            const auto tx = port.tx_frames.back();
            assert(tx.target_addr == kGw2Addr);
            assert(open_cmd_ack(crypto, kSystemId, cfg.node_root_key, tx.frame.data(),
                                tx.frame.size(), h, ack) == WireError::ok);
            assert(h.boot_id == 2 && h.seq == 501);
            assert(ack.status == CmdStatusCode::exec_ok);
            assert(ack.cmd_high_water == 501);
            assert(ack.effect_count == 1);
        }
    }
}

void test_kf181_kf182_kf184_node_regressions() {
    const auto& crypto = default_crypto_backend();

    // 1. KF-181: All-zero node_root_key or cluster_link_key MUST fail closed on begin().
    {
        MockEwmPort port;
        Ewm22mDriver radio(port);
        MemoryStateStore store;
        NodeConfig bad_root = base_config(NodeRoleCode::control_mains, kNodeAddr);
        bad_root.node_root_key = Key32{};
        N3lNode n1(bad_root, radio, crypto, store);
        assert(n1.begin(0) == NodeResult::invalid_config);
        assert(!n1.is_initialized());

        NodeConfig bad_link = base_config(NodeRoleCode::control_mains, kNodeAddr);
        bad_link.cluster_link_key = Key32{};
        N3lNode n2(bad_link, radio, crypto, store);
        assert(n2.begin(0) == NodeResult::invalid_config);
        assert(!n2.is_initialized());
    }

    // 2. KF-182: encode_env_metrics() scaling, signed negatives, and fault/NaN sanitization.
    {
        EnvSensorInputs in{};
        in.slots[0] = {true, QualityCode::ok, -2.50};   // air_temperature_c -> -250
        in.slots[1] = {true, QualityCode::ok, 61.25};   // air_humidity_pct -> 6125
        in.slots[2] = {true, QualityCode::ok, 820.4};   // co2_ppm -> 820
        in.slots[3] = {true, QualityCode::warming, 999.0}; // warming -> raw=0
        in.slots[4] = {true, QualityCode::ok, std::numeric_limits<double>::quiet_NaN()}; // NaN -> fault, raw=0
        in.slots[5] = {true, QualityCode::stale, 45.0}; // stale -> raw=0
        in.slots[6] = {false, QualityCode::ok, 1200.0}; // unconfigured -> omitted

        const auto metrics = encode_env_metrics(in);
        assert(metrics.size() == 6);
        assert(metrics[0].bit == 0 && metrics[0].quality == QualityCode::ok && metrics[0].raw == -250);
        assert(metrics[1].bit == 1 && metrics[1].quality == QualityCode::ok && metrics[1].raw == 6125);
        assert(metrics[2].bit == 2 && metrics[2].quality == QualityCode::ok && metrics[2].raw == 820);
        assert(metrics[3].bit == 3 && metrics[3].quality == QualityCode::warming && metrics[3].raw == 0);
        assert(metrics[4].bit == 4 && metrics[4].quality == QualityCode::fault && metrics[4].raw == 0);
        assert(metrics[5].bit == 5 && metrics[5].quality == QualityCode::stale && metrics[5].raw == 0);

        // Verify signed negative temperature survives wire seal + open round-trip.
        MockEwmPort port;
        Ewm22mDriver radio(port);
        MemoryStateStore store;
        NodeConfig cfg = base_config(NodeRoleCode::control_mains, kNodeAddr);
        N3lNode node(cfg, radio, crypto, store);
        assert(node.begin(0) == NodeResult::ok);
        TelemetrySample s{};
        s.mains_powered = true;
        s.vbat_mv = 4700;
        s.battery_pct = 100;
        s.metrics = metrics;
        assert(node.send_telemetry(1000, s) == NodeResult::ok);
        FrameHeader h{};
        TelemPayload p{};
        assert(open_telem(crypto, kSystemId, cfg.node_root_key, port.tx_frames.back().frame.data(),
                          port.tx_frames.back().frame.size(), h, p) == WireError::ok);
        assert(p.metrics.size() == 6);
        assert(p.metrics[0].raw == -250);
        assert(p.metrics[4].quality == QualityCode::fault && p.metrics[4].raw == 0);

        // KF-182 fail-closed: RELAY_SET without a bound handler MUST return reject_invalid_action (0 effects).
        port.push_rx(make_ts1(crypto, cfg.node_root_key, kGw1Addr, kNodeAddr, 1, 1, 1,
                              1765980100ULL, 1));
        port.push_rx(make_cmd_req(crypto, cfg.node_root_key, kGw1Addr, kNodeAddr, 1, 10, 1,
                                  1765980100u, 1765980110u, kActionRelaySet));
        node.poll(2000);
        assert(node.effect_count() == 0);
        assert(node.persisted_state().cmd_hw == 0);
        FrameHeader ack_h{};
        CmdAckPayload ack_p{};
        assert(open_cmd_ack(crypto, kSystemId, cfg.node_root_key,
                            port.tx_frames.back().frame.data(), port.tx_frames.back().frame.size(),
                            ack_h, ack_p) == WireError::ok);
        assert(ack_p.status == CmdStatusCode::reject_invalid_action);
    }

    // 3. KF-184: Corrupt or newer-version NVS MUST fail closed on node boot without erasing sentinel.
    {
        MemoryStateStore store;
        store.set_unrelated_sentinel("keep_wifi_creds_safe");
        MockEwmPort port1;
        Ewm22mDriver radio1(port1);
        NodeConfig cfg = base_config(NodeRoleCode::control_mains, kNodeAddr);
        {
            N3lNode n1(cfg, radio1, crypto, store);
            assert(n1.begin(0) == NodeResult::ok);
        }
        // Corrupt stored slot 0 CRC.
        store.corrupt_slot_byte(0, 12);
        MockEwmPort port2;
        Ewm22mDriver radio2(port2);
        N3lNode n2(cfg, radio2, crypto, store);
        assert(n2.begin(0) == NodeResult::storage_error);
        assert(!n2.is_initialized());
        assert(n2.last_state_load_status() == StateLoadStatus::corrupt);
        assert(store.unrelated_sentinel() == "keep_wifi_creds_safe");

        // Newer schema_ver=2 -> unsupported_version fail-closed.
        MemoryStateStore v2_store;
        v2_store.set_unrelated_sentinel("keep_wifi_creds_safe");
        PersistedState st_v2{};
        st_v2.schema_ver = 2;
        st_v2.boot_id = 9;
        st_v2.cmd_hw = 777;
        const auto blob = encode_state_blob(st_v2, 3);
        v2_store.inject_raw_slot(0, {blob.begin(), blob.end()});
        MockEwmPort port3;
        Ewm22mDriver radio3(port3);
        N3lNode n3(cfg, radio3, crypto, v2_store);
        assert(n3.begin(0) == NodeResult::storage_error);
        assert(!n3.is_initialized());
        assert(n3.last_state_load_status() == StateLoadStatus::unsupported_version);
        assert(v2_store.unrelated_sentinel() == "keep_wifi_creds_safe");
    }
}

void test_kf188_gateway_reboot_recovery_dual_and_single_gateway() {
    const auto& crypto = default_crypto_backend();

    // Case A: Single-gateway reboot recovery.
    // Node is bound to kGw2Addr (pv=1). kGw2Addr reboots (loses RAM child table), replies
    // !accepting on unicast PROBE_PING, then replies healthy on broadcast discovery PROBE_PING.
    // Because no backup gateway responds, discovery timeout MUST re-announce HANDOVER (pv 1->2)
    // to kGw2Addr so the rebooted gateway re-activates the child in RAM.
    {
        MemoryStateStore store;
        MockEwmPort port;
        Ewm22mDriver radio(port);
        NodeConfig cfg = base_config(NodeRoleCode::control_mains, kNodeAddr);
        cfg.primary_gw_short = kGw2Addr;
        cfg.backup_gw_short = kGw1Addr;
        cfg.probe_interval_ms = 5000;
        cfg.probe_timeout_ms = 2000;
        N3lNode node(cfg, radio, crypto, store);
        assert(node.begin(0) == NodeResult::ok);
        assert(node.persisted_state().active_gw == kGw2Addr);
        assert(node.persisted_state().path_ver == 1);

        // Trigger unicast PROBE_PING to kGw2Addr at t=5000ms.
        port.tx_frames.clear();
        node.poll(5000);
        assert(port.tx_frames.size() == 1);
        assert(port.tx_frames[0].target_addr == kGw2Addr);
        FrameHeader u_hdr{};
        ProbePingPayload u_body{};
        assert(open_probe_ping(crypto, kSystemId, cfg.cluster_link_key,
                               port.tx_frames[0].frame.data(), port.tx_frames[0].frame.size(),
                               u_hdr, u_body) == WireError::ok);

        // Rebooted kGw2Addr replies PROBE_PONG with accepting=0 (KF-188).
        port.tx_frames.clear();
        port.push_rx(make_pong(crypto, cfg.cluster_link_key, kGw2Addr, kNodeAddr, u_hdr.boot_id,
                               u_hdr.seq, u_body.path_version, u_body.nonce_u32,
                               static_cast<std::uint8_t>(kGwFlagMqttUp | kGwFlagMains)));
        node.poll(5200);
        // Node immediately sends broadcast discovery PROBE_PING!
        assert(port.tx_frames.size() == 1);
        assert(port.tx_frames[0].target_addr == kShortBroadcast);
        FrameHeader d_hdr{};
        ProbePingPayload d_body{};
        assert(open_probe_ping(crypto, kSystemId, cfg.cluster_link_key,
                               port.tx_frames[0].frame.data(), port.tx_frames[0].frame.size(),
                               d_hdr, d_body) == WireError::ok);

        // Only kGw2Addr replies healthy PROBE_PONG to broadcast discovery.
        port.tx_frames.clear();
        port.push_rx(make_pong(crypto, cfg.cluster_link_key, kGw2Addr, kNodeAddr, d_hdr.boot_id,
                               d_hdr.seq, d_body.path_version, d_body.nonce_u32,
                               static_cast<std::uint8_t>(kGwFlagHealthyMask | kGwFlagMains)));
        node.poll(5400);
        // Discovery timeout at t=7500ms -> MUST commit HANDOVER (pv 1 -> 2) to kGw2Addr!
        node.poll(7500);
        assert(node.persisted_state().active_gw == kGw2Addr);
        assert(node.persisted_state().path_ver == 2);
        assert(node.stats().handovers_completed == 1);
        assert(!port.tx_frames.empty());
        FrameHeader ho_h{};
        HandoverPayload ho_p{};
        assert(open_handover(crypto, kSystemId, cfg.cluster_link_key,
                             port.tx_frames.back().frame.data(),
                             port.tx_frames.back().frame.size(), ho_h, ho_p) == WireError::ok);
        assert(ho_h.dst_short == kGw2Addr);
        assert(ho_p.new_path_version == 2);
    }

    // Case B: Dual-gateway immediate failover when active gateway replies !accepting.
    {
        MemoryStateStore store;
        MockEwmPort port;
        Ewm22mDriver radio(port);
        NodeConfig cfg = base_config(NodeRoleCode::control_mains, kNodeAddr);
        cfg.primary_gw_short = kGw2Addr;
        cfg.backup_gw_short = kGw1Addr;
        cfg.probe_interval_ms = 5000;
        cfg.probe_timeout_ms = 2000;
        N3lNode node(cfg, radio, crypto, store);
        assert(node.begin(0) == NodeResult::ok);

        port.tx_frames.clear();
        node.poll(5000);
        FrameHeader u_hdr{};
        ProbePingPayload u_body{};
        assert(open_probe_ping(crypto, kSystemId, cfg.cluster_link_key,
                               port.tx_frames[0].frame.data(), port.tx_frames[0].frame.size(),
                               u_hdr, u_body) == WireError::ok);

        port.tx_frames.clear();
        port.push_rx(make_pong(crypto, cfg.cluster_link_key, kGw2Addr, kNodeAddr, u_hdr.boot_id,
                               u_hdr.seq, u_body.path_version, u_body.nonce_u32,
                               static_cast<std::uint8_t>(kGwFlagMqttUp)));
        node.poll(5200);
        assert(port.tx_frames.size() == 1 && port.tx_frames[0].target_addr == kShortBroadcast);
        FrameHeader d_hdr{};
        ProbePingPayload d_body{};
        assert(open_probe_ping(crypto, kSystemId, cfg.cluster_link_key,
                               port.tx_frames[0].frame.data(), port.tx_frames[0].frame.size(),
                               d_hdr, d_body) == WireError::ok);

        port.tx_frames.clear();
        port.push_rx(make_pong(crypto, cfg.cluster_link_key, kGw1Addr, kNodeAddr, d_hdr.boot_id,
                               d_hdr.seq, d_body.path_version, d_body.nonce_u32,
                               static_cast<std::uint8_t>(kGwFlagHealthyMask | kGwFlagMains)));
        node.poll(5400);
        assert(node.persisted_state().active_gw == kGw1Addr);
        assert(node.persisted_state().path_ver == 2);
        assert(node.stats().handovers_completed == 1);
    }
}

void test_kf188_battery_cycle_reboot_recovery() {
    const auto& crypto = default_crypto_backend();

    // Case A: Battery node dual-gateway single-wake KF-188 recovery.
    // Rebooted kGw2Addr replies !accepting on unicast PROBE_PING -> node immediately emits
    // broadcast discovery PROBE_PING on the SAME wake -> kGw2Addr replies first, then kGw1Addr
    // replies healthy -> node MUST hand over to kGw1Addr (pv 1->2) AND emit post-handover TELEM
    // in that exact same run_battery_cycle() wake!
    {
        MemoryStateStore store;
        MockEwmPort port;
        port.advance_clock_on_read_timeout = true;
        Ewm22mDriver radio(port);
        NodeConfig cfg = base_config(NodeRoleCode::sensor_battery, kSensorAddr);
        cfg.primary_gw_short = kGw2Addr;
        cfg.backup_gw_short = kGw1Addr;
        cfg.probe_interval_ms = 30000;
        cfg.probe_timeout_ms = 2000;
        N3lNode node(cfg, radio, crypto, store);
        assert(node.begin(0) == NodeResult::ok);
        assert(node.persisted_state().active_gw == kGw2Addr);
        assert(node.persisted_state().path_ver == 1);

        int bcast_reads = 0;
        std::vector<std::vector<std::uint8_t>> delayed_pongs;
        port.on_tx = [&](const CapturedTx& tx) {
            FrameHeader h{};
            if (peek_header(tx.frame.data(), tx.frame.size(), h) != WireError::ok) {
                return;
            }
            if (h.type == FrameType::probe_ping && tx.target_addr == kGw2Addr) {
                ProbePingPayload p{};
                assert(open_probe_ping(crypto, kSystemId, cfg.cluster_link_key, tx.frame.data(),
                                       tx.frame.size(), h, p) == WireError::ok);
                // Rebooted kGw2Addr replies accepting=0 (KF-188) on blocking RX wait.
                delayed_pongs.push_back(make_pong(
                    crypto, cfg.cluster_link_key, kGw2Addr, kSensorAddr, h.boot_id, h.seq,
                    p.path_version, p.nonce_u32,
                    static_cast<std::uint8_t>(kGwFlagMqttUp | kGwFlagMains)));
            } else if (h.type == FrameType::probe_ping && tx.target_addr == kShortBroadcast) {
                ++bcast_reads;
                ProbePingPayload p{};
                assert(open_probe_ping(crypto, kSystemId, cfg.cluster_link_key, tx.frame.data(),
                                       tx.frame.size(), h, p) == WireError::ok);
                // Simulate realistic RF stagger: kGw2Addr arrives first, then backup kGw1Addr
                // arrives ~150 ms later (requiring a non-zero blocking RX wait, NOT timeout=0!).
                delayed_pongs.push_back(make_pong(
                    crypto, cfg.cluster_link_key, kGw2Addr, kSensorAddr, h.boot_id, h.seq,
                    p.path_version, p.nonce_u32,
                    static_cast<std::uint8_t>(kGwFlagHealthyMask | kGwFlagMains)));
                delayed_pongs.push_back(make_pong(
                    crypto, cfg.cluster_link_key, kGw1Addr, kSensorAddr, h.boot_id, h.seq,
                    p.path_version, p.nonce_u32,
                    static_cast<std::uint8_t>(kGwFlagHealthyMask | kGwFlagMains)));
            }
        };
        port.on_read = [&](std::uint32_t timeout_ms) {
            if (timeout_ms > 0 && !delayed_pongs.empty()) {
                port.push_rx(delayed_pongs.front());
                delayed_pongs.erase(delayed_pongs.begin());
            }
        };

        TelemetrySample sample{};
        sample.vbat_mv = 4080;
        port.tx_frames.clear();
        assert(node.run_battery_cycle(45000, sample, /*allow_probe=*/true) == NodeResult::ok);
        assert(bcast_reads == 1);
        assert(node.persisted_state().active_gw == kGw1Addr);
        assert(node.persisted_state().path_ver == 2);
        assert(node.stats().handovers_completed == 1);
        assert(node.stats().telem_sent == 2); // Initial TELEM to gw2 + immediate recovery TELEM to gw1
        assert(port.tx_frames.back().target_addr == kGw1Addr);
    }

    // Case B: Battery node single-gateway single-wake KF-188 recovery.
    // Only rebooted kGw2Addr is alive: replies !accepting on unicast, healthy on broadcast.
    // Node MUST re-announce HANDOVER (pv 1->2) to kGw2Addr AND send immediate recovery TELEM
    // in that exact same wake!
    {
        MemoryStateStore store;
        MockEwmPort port;
        port.advance_clock_on_read_timeout = true;
        Ewm22mDriver radio(port);
        NodeConfig cfg = base_config(NodeRoleCode::sensor_battery, kSensorAddr);
        cfg.primary_gw_short = kGw2Addr;
        cfg.backup_gw_short = kGw1Addr;
        cfg.probe_interval_ms = 30000;
        cfg.probe_timeout_ms = 2000;
        N3lNode node(cfg, radio, crypto, store);
        assert(node.begin(0) == NodeResult::ok);

        port.on_tx = [&](const CapturedTx& tx) {
            FrameHeader h{};
            if (peek_header(tx.frame.data(), tx.frame.size(), h) != WireError::ok) {
                return;
            }
            if (h.type == FrameType::probe_ping && tx.target_addr == kGw2Addr) {
                ProbePingPayload p{};
                assert(open_probe_ping(crypto, kSystemId, cfg.cluster_link_key, tx.frame.data(),
                                       tx.frame.size(), h, p) == WireError::ok);
                port.push_rx(make_pong(crypto, cfg.cluster_link_key, kGw2Addr, kSensorAddr,
                                       h.boot_id, h.seq, p.path_version, p.nonce_u32,
                                       static_cast<std::uint8_t>(kGwFlagMqttUp | kGwFlagMains)));
            } else if (h.type == FrameType::probe_ping && tx.target_addr == kShortBroadcast) {
                ProbePingPayload p{};
                assert(open_probe_ping(crypto, kSystemId, cfg.cluster_link_key, tx.frame.data(),
                                       tx.frame.size(), h, p) == WireError::ok);
                port.push_rx(make_pong(
                    crypto, cfg.cluster_link_key, kGw2Addr, kSensorAddr, h.boot_id, h.seq,
                    p.path_version, p.nonce_u32,
                    static_cast<std::uint8_t>(kGwFlagHealthyMask | kGwFlagMains)));
            }
        };

        TelemetrySample sample{};
        sample.vbat_mv = 4080;
        port.tx_frames.clear();
        assert(node.run_battery_cycle(45000, sample, /*allow_probe=*/true) == NodeResult::ok);
        assert(node.persisted_state().active_gw == kGw2Addr);
        assert(node.persisted_state().path_ver == 2);
        assert(node.stats().handovers_completed == 1);
        assert(node.stats().telem_sent == 2); // Initial dropped TELEM + post-HANDOVER recovery TELEM
        assert(port.tx_frames.back().target_addr == kGw2Addr);
    }
}

} // namespace

int main() {
    test_m6_02_boot_and_iron_rules();
    test_m6_03_telem_jitter_and_battery_cycle();
    test_m6_05_control_failover_and_non_preemption();
    test_m6_05_battery_failover_within_120s();
    test_m6_06_ts1_and_cmd_security_matrix();
    test_m6_07_cold_reboot_recovery_and_stream_fragmentation();
    test_kf181_kf182_kf184_node_regressions();
    test_kf188_gateway_reboot_recovery_dual_and_single_gateway();
    test_kf188_battery_cycle_reboot_recovery();
    std::cout << "test_greenhouse_n3l_node: ALL 9 TEST SUITES PASSED\n";
    return 0;
}
