#include "greenhouse_lora/ewm22m.hpp"
#include "n3l_crypto.h"
#include "n3l_gateway.h"
#include "n3l_wire.h"

#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

namespace {

using namespace greenhouse::n3l;
using namespace greenhouse_lora::radio;

std::string read_file(const std::string& path) {
    std::ifstream in(path, std::ios::binary);
    assert(in.good());
    std::ostringstream ss;
    ss << in.rdbuf();
    return ss.str();
}

std::string extract_json_string_after(const std::string& json, const std::string& anchor,
                                      const std::string& key) {
    const std::size_t pos = json.find(anchor);
    assert(pos != std::string::npos);
    const std::string needle = "\"" + key + "\": \"";
    const std::size_t kpos = json.find(needle, pos);
    assert(kpos != std::string::npos);
    const std::size_t start = kpos + needle.size();
    const std::size_t end = json.find('"', start);
    assert(end != std::string::npos);
    return json.substr(start, end - start);
}

std::vector<std::uint8_t> from_hex(const std::string& hex) {
    assert(hex.size() % 2 == 0);
    auto nibble = [](char c) -> std::uint8_t {
        if (c >= '0' && c <= '9') return static_cast<std::uint8_t>(c - '0');
        if (c >= 'a' && c <= 'f') return static_cast<std::uint8_t>(10 + (c - 'a'));
        if (c >= 'A' && c <= 'F') return static_cast<std::uint8_t>(10 + (c - 'A'));
        assert(false);
        return 0;
    };
    std::vector<std::uint8_t> out(hex.size() / 2);
    for (std::size_t i = 0; i < out.size(); ++i) {
        out[i] = static_cast<std::uint8_t>((nibble(hex[2 * i]) << 4u) | nibble(hex[2 * i + 1]));
    }
    return out;
}

Key32 key_from_hex(const std::string& hex) {
    const auto v = from_hex(hex);
    assert(v.size() == kKeySize);
    Key32 out{};
    std::memcpy(out.data(), v.data(), kKeySize);
    return out;
}

class MockEwmPort final : public EwmPort {
public:
    void set_mode_pins(bool m0, bool m1) override {
        m0_ = m0;
        m1_ = m1;
        mode_history.push_back(static_cast<std::uint8_t>((m1 ? 2u : 0u) | (m0 ? 1u : 0u)));
    }
    bool read_aux() override { return aux_high; }
    std::uint64_t now_ms() override { return now_; }
    void sleep_ms(std::uint32_t ms) override { now_ += ms; }
    bool set_baud(std::uint32_t baud) override {
        baud_ = baud;
        baud_history.push_back(baud);
        return true;
    }
    std::size_t write(const std::uint8_t* data, std::size_t len) override {
        if (fail_writes) return 0;
        writes.emplace_back(data, data + len);
        if (m1_ && !m0_ && len >= 3 && (data[0] == 0xC2 || data[0] == 0xC0)) {
            rx_queue.clear();
            rx_queue.push_back(0xC1);
            rx_queue.insert(rx_queue.end(), data + 1, data + len);
        } else if (!m1_ && !m0_) {
            rf_tx_frames.emplace_back(data, data + len);
        }
        return len;
    }
    std::size_t read(std::uint8_t* out, std::size_t max_len, std::uint32_t) override {
        const std::size_t limit =
            (max_read_chunk > 0) ? std::min(max_len, max_read_chunk) : max_len;
        const std::size_t n = std::min(limit, rx_queue.size());
        if (n > 0) {
            std::memcpy(out, rx_queue.data(), n);
            rx_queue.erase(rx_queue.begin(), rx_queue.begin() + static_cast<std::ptrdiff_t>(n));
        }
        return n;
    }
    void flush_rx() override { rx_queue.clear(); }

    void inject_rx(const std::vector<std::uint8_t>& bytes) {
        rx_queue.insert(rx_queue.end(), bytes.begin(), bytes.end());
    }

    bool m0_ = false;
    bool m1_ = false;
    bool aux_high = true;
    bool fail_writes = false;
    std::size_t max_read_chunk = 0;
    std::uint32_t baud_ = 0;
    std::uint64_t now_ = 0;
    std::vector<std::uint8_t> mode_history;
    std::vector<std::uint32_t> baud_history;
    std::vector<std::vector<std::uint8_t>> writes;
    std::vector<std::vector<std::uint8_t>> rf_tx_frames;
    std::vector<std::uint8_t> rx_queue;
};

struct PublishedMsg {
    std::string topic;
    std::string payload;
};

class MockMqttBridge final : public MqttBridge {
public:
    bool is_connected() const override { return connected; }

    bool publish_frame(const std::string& topic, const std::string& payload_json) override {
        if (!connected || fail_publish) return false;
        frame_msgs.push_back({topic, payload_json});
        return true;
    }

    bool publish_gw_status(const std::string& topic, const std::string& payload_json) override {
        if (!connected || fail_publish) return false;
        status_msgs.push_back({topic, payload_json});
        return true;
    }

    bool connected = true;
    bool fail_publish = false;
    std::vector<PublishedMsg> frame_msgs;
    std::vector<PublishedMsg> status_msgs;
};

std::string make_tx_json(const std::string& tx_id, const std::string& target_node_id,
                         std::uint16_t target_short, std::uint8_t channel,
                         std::uint32_t path_version, std::uint64_t expires_at_s,
                         const std::string& kind, const std::vector<std::uint8_t>& frame) {
    std::ostringstream ss;
    ss << "{\"schema\":\"gh.lora.tx/1\""
       << ",\"tx_id\":\"" << tx_id << "\""
       << ",\"target_node_id\":\"" << target_node_id << "\""
       << ",\"target_short_addr\":" << static_cast<unsigned>(target_short)
       << ",\"channel\":" << static_cast<unsigned>(channel)
       << ",\"path_version\":" << path_version
       << ",\"expires_at_s\":" << expires_at_s
       << ",\"kind\":\"" << kind << "\""
       << ",\"frame_b64\":\"" << base64_encode(frame.data(), frame.size()) << "\"}";
    return ss.str();
}

void test_base64_and_vectors(const std::string& vectors_path) {
    // Round-trip edge lengths.
    for (std::size_t len = 0; len <= 128; ++len) {
        std::vector<std::uint8_t> src(len);
        for (std::size_t i = 0; i < len; ++i) {
            src[i] = static_cast<std::uint8_t>((i * 37u + 13u) & 0xFFu);
        }
        const std::string b64 = base64_encode(src.data(), src.size());
        std::vector<std::uint8_t> dec;
        assert(base64_decode(b64, dec));
        assert(dec == src);
    }

    // Strict negative base64 checks (fail-closed).
    std::vector<std::uint8_t> sentinel = {0xAA, 0xBB};
    assert(!base64_decode("ABC", sentinel));      // length not multiple of 4
    assert(!base64_decode("AB=C", sentinel));     // misplaced padding
    assert(!base64_decode("AB$D", sentinel));     // illegal char
    assert(!base64_decode("AB==", sentinel));     // non-zero trailing pad bits (v1=1, 1&0x0F!=0)
    assert(!base64_decode("AAB=", sentinel));     // non-zero trailing pad bits (v2=1, 1&0x03!=0)
    assert(sentinel == (std::vector<std::uint8_t>{0xAA, 0xBB}));

    // Verify all 7 cross-language wire vectors from protocols/lora/n3l-v1-test-vectors.json.
    const std::string json = read_file(vectors_path);
    const char* anchors[] = {
        "telem_v1_four_metrics",    "cmd_req_v1_relay_set",    "cmd_ack_v1_exec_ok",
        "time_sync_v1_ts1",         "probe_ping_v1_broadcast", "probe_pong_v1_backup_gw",
        "handover_v1_control_failover",
    };
    for (const char* anchor : anchors) {
        const auto raw = from_hex(extract_json_string_after(json, anchor, "frame_hex"));
        const std::string expected_b64 = extract_json_string_after(json, anchor, "frame_b64");
        assert(base64_encode(raw.data(), raw.size()) == expected_b64);
        std::vector<std::uint8_t> decoded;
        assert(base64_decode(expected_b64, decoded));
        assert(decoded == raw);
    }

    // Parse frozen gh_lora_tx_1 example from test vectors JSON.
    const std::string tx_b64 = extract_json_string_after(json, "gh_lora_tx_1", "frame_b64");
    const std::string tx_json =
        "{\n"
        "  \"schema\": \"gh.lora.tx/1\",\n"
        "  \"tx_id\": \"tx-8003-01\",\n"
        "  \"target_node_id\": \"node_lab_02\",\n"
        "  \"target_short_addr\": 2,\n"
        "  \"channel\": 23,\n"
        "  \"path_version\": 3,\n"
        "  \"expires_at_s\": 1765980110,\n"
        "  \"kind\": \"cmd_req\",\n"
        "  \"frame_b64\": \"" +
        tx_b64 + "\"\n}";
    LoraTxCommand cmd{};
    assert(parse_lora_tx_json(tx_json, cmd));
    assert(cmd.tx_id == "tx-8003-01");
    assert(cmd.target_node_id == "node_lab_02");
    assert(cmd.target_short_addr == 2);
    assert(cmd.channel == 23);
    assert(cmd.path_version == 3);
    assert(cmd.expires_at_s == 1765980110ULL);
    assert(cmd.kind == TxKind::cmd_req);
    assert(cmd.frame.size() == 53);

    // Negative gh.lora.tx/1 JSON validation checks.
    LoraTxCommand untouched = cmd;
    // Unknown field (additionalProperties: false).
    assert(!parse_lora_tx_json(
        "{\"schema\":\"gh.lora.tx/1\",\"tx_id\":\"t1\",\"target_node_id\":\"node_lab_02\","
        "\"target_short_addr\":2,\"channel\":23,\"path_version\":3,\"expires_at_s\":10,"
        "\"kind\":\"cmd_req\",\"frame_b64\":\"" +
            tx_b64 + "\",\"extra\":1}",
        untouched));
    // Wrong kind vs wire header type.
    assert(!parse_lora_tx_json(
        "{\"schema\":\"gh.lora.tx/1\",\"tx_id\":\"t1\",\"target_node_id\":\"node_lab_02\","
        "\"target_short_addr\":2,\"channel\":23,\"path_version\":3,\"expires_at_s\":10,"
        "\"kind\":\"time_sync\",\"frame_b64\":\"" +
            tx_b64 + "\"}",
        untouched));
    // Mismatched target_short_addr vs wire header dst_short.
    assert(!parse_lora_tx_json(
        "{\"schema\":\"gh.lora.tx/1\",\"tx_id\":\"t1\",\"target_node_id\":\"node_lab_02\","
        "\"target_short_addr\":9,\"channel\":23,\"path_version\":3,\"expires_at_s\":10,"
        "\"kind\":\"cmd_req\",\"frame_b64\":\"" +
            tx_b64 + "\"}",
        untouched));
    // Missing required field.
    assert(!parse_lora_tx_json(
        "{\"schema\":\"gh.lora.tx/1\",\"target_node_id\":\"node_lab_02\","
        "\"target_short_addr\":2,\"channel\":23,\"path_version\":3,\"expires_at_s\":10,"
        "\"kind\":\"cmd_req\",\"frame_b64\":\"" +
            tx_b64 + "\"}",
        untouched));
    // Invalid leading zero in integer.
    assert(!parse_lora_tx_json(
        "{\"schema\":\"gh.lora.tx/1\",\"tx_id\":\"t1\",\"target_node_id\":\"node_lab_02\","
        "\"target_short_addr\":02,\"channel\":23,\"path_version\":3,\"expires_at_s\":10,"
        "\"kind\":\"cmd_req\",\"frame_b64\":\"" +
            tx_b64 + "\"}",
        untouched));
    // Trailing garbage.
    assert(!parse_lora_tx_json(tx_json + " trailing", untouched));
    assert(untouched.tx_id == cmd.tx_id);
}

void test_boot_iron_rules() {
    MockEwmPort port;
    Ewm22mDriver radio(port);
    MockMqttBridge mqtt;

    N3lGatewayConfig cfg{};
    cfg.system_id = "gh_lab_01";
    cfg.gateway_id = "gw_lab_01";
    cfg.local_short_addr = 0x0001;
    cfg.net_id = 0x42;
    cfg.channel = 23;
    // Default tx_power must be 10 dBm per M5 iron rule.
    assert(cfg.tx_power == TxPower::dbm10);

    // KF-181: All-zero cluster_link_key MUST fail closed on begin().
    {
        N3lGateway zero_key_gw(radio, default_crypto_backend(), mqtt, cfg);
        assert(!zero_key_gw.begin(1000));
        assert(!zero_key_gw.initialized());
    }

    cfg.cluster_link_key.fill(0xA5);
    N3lGateway gw(radio, default_crypto_backend(), mqtt, cfg);
    assert(gw.begin(1000));
    assert(gw.initialized());
    assert(gw.radio_healthy());

    // Must enter Mode 2 first, then Mode 0, NEVER Mode 1 WOR.
    assert(port.mode_history.size() == 2);
    assert(port.mode_history[0] == static_cast<std::uint8_t>(Mode::config_2));
    assert(port.mode_history[1] == static_cast<std::uint8_t>(Mode::normal_0));
    assert(radio.mode() == Mode::normal_0);
    for (std::uint8_t m : port.mode_history) {
        assert(m != static_cast<std::uint8_t>(Mode::wor_1));
    }

    // Must configure @ 9600 then switch to 38400 normal baud.
    assert(port.baud_history.size() == 2);
    assert(port.baud_history[0] == 9600);
    assert(port.baud_history[1] == 38400);

    // Must apply temporary C2 write (0 persistent C0 writes) and clear CRYPT_H/L (0x07..0x08 = 0).
    assert(radio.stats().persistent_writes == 0);
    assert(radio.stats().temp_writes == 1);
    bool saw_reg0_c2 = false;
    bool saw_crypt_zero_c2 = false;
    for (const auto& w : port.writes) {
        assert(w[0] != 0xC0); // never persistent C0 write on boot
        if (w.size() == 10 && w[0] == 0xC2 && w[1] == 0x00 && w[2] == 0x07) {
            saw_reg0_c2 = true;
            // Verify REG1 lower 2 bits == dbm10 (3) and REG2 == channel 23.
            assert((w[7] & 0x03u) == static_cast<std::uint8_t>(TxPower::dbm10));
            assert(w[8] == 23);
        }
        if (w.size() == 5 && w[0] == 0xC2 && w[1] == 0x07 && w[2] == 0x02 && w[3] == 0x00 &&
            w[4] == 0x00) {
            saw_crypt_zero_c2 = true;
        }
    }
    assert(saw_reg0_c2);
    assert(saw_crypt_zero_c2);

    // Boot fails cleanly if radio AUX is stuck low.
    MockEwmPort bad_port;
    bad_port.aux_high = false;
    Ewm22mDriver bad_radio(bad_port, EwmTiming{10, 2, 20});
    N3lGateway bad_gw(bad_radio, default_crypto_backend(), mqtt, cfg);
    assert(!bad_gw.begin(0));
    assert(!bad_gw.initialized());
    assert(!bad_gw.radio_healthy());
}

void test_standby_silence_probe_handover_and_transparent_uplink(const std::string& vectors_path) {
    const std::string json = read_file(vectors_path);
    const std::string sid = extract_json_string_after(json, "\"schema\"", "system_id");
    const Key32 node_key =
        key_from_hex(extract_json_string_after(json, "\"schema\"", "node_root_key_hex"));
    const Key32 link_key =
        key_from_hex(extract_json_string_after(json, "\"schema\"", "cluster_link_key_hex"));
    const auto& crypto = default_crypto_backend();

    // Primary gateway (0x0001) with active child node_lab_02 (0x0002, path_version=2).
    MockEwmPort primary_port;
    primary_port.max_read_chunk = 11; // Exercise fragmented UART stream reassembly.
    Ewm22mDriver primary_radio(primary_port);
    MockMqttBridge primary_mqtt;
    N3lGatewayConfig primary_cfg{};
    primary_cfg.system_id = sid;
    primary_cfg.gateway_id = "gw_lab_01";
    primary_cfg.local_short_addr = 0x0001;
    primary_cfg.channel = 23;
    primary_cfg.cluster_link_key = link_key; // NOTE: NO node_root_key!
    N3lGateway primary_gw(primary_radio, crypto, primary_mqtt, primary_cfg);
    assert(primary_gw.begin(1000));
    assert(primary_gw.register_child(0x0002, "node_lab_02", /*active=*/true, /*path_version=*/2));

    // Backup gateway (0x0003) starting in standby for node_lab_02 (active=false, path_version=2).
    MockEwmPort backup_port;
    Ewm22mDriver backup_radio(backup_port);
    MockMqttBridge backup_mqtt;
    N3lGatewayConfig backup_cfg{};
    backup_cfg.system_id = sid;
    backup_cfg.gateway_id = "gw_lab_03";
    backup_cfg.local_short_addr = 0x0003;
    backup_cfg.channel = 23;
    backup_cfg.cluster_link_key = link_key; // NOTE: NO node_root_key!
    backup_cfg.standby_mode = true;
    N3lGateway backup_gw(backup_radio, crypto, backup_mqtt, backup_cfg);
    assert(backup_gw.begin(1000));
    assert(backup_gw.register_child(0x0002, "node_lab_02", /*active=*/false, /*path_version=*/2));

    // 1. Node sends TELEM and CMD_ACK addressed to primary (0x0001), sealed with node_root_key.
    const auto telem_to_p1 = from_hex(extract_json_string_after(json, "telem_v1_four_metrics", "frame_hex"));
    const auto ack_to_p1 = from_hex(extract_json_string_after(json, "cmd_ack_v1_exec_ok", "frame_hex"));

    // Inject noise + fragmented frames into primary; inject same frames into standby backup.
    primary_port.inject_rx({0xDE, 0xAD, 0x00});
    primary_port.inject_rx(telem_to_p1);
    primary_port.inject_rx(ack_to_p1);
    backup_port.inject_rx(telem_to_p1);
    backup_port.inject_rx(ack_to_p1);

    // Tick enough times to drain chunked reads.
    for (int i = 0; i < 4; ++i) {
        primary_gw.tick(2000 + static_cast<std::uint64_t>(i * 10), 1765980000ULL);
    }
    backup_gw.tick(2000, 1765980000ULL);

    // Primary transparently forwarded both frames without ever touching node_root_key.
    assert(primary_mqtt.frame_msgs.size() == 2);
    assert(primary_mqtt.frame_msgs[0].topic == "gh/v1/gh_lab_01/ingress/gateway/gw_lab_01/node_lab_02/frame");
    assert(primary_mqtt.frame_msgs[0].payload.find(
               extract_json_string_after(json, "telem_v1_four_metrics", "frame_b64")) !=
           std::string::npos);
    assert(primary_mqtt.frame_msgs[1].payload.find(
               extract_json_string_after(json, "cmd_ack_v1_exec_ok", "frame_b64")) !=
           std::string::npos);

    // Standby backup MUST stay strictly silent: 0 RF TX, 0 forwarded frames.
    assert(backup_port.rf_tx_frames.empty());
    assert(backup_mqtt.frame_msgs.empty());
    assert(backup_gw.stats().standby_ignored_frames == 2);

    // 2. Even a TELEM addressed to backup (0x0003) BEFORE handover must remain silent while inactive.
    {
        FrameHeader h{FrameType::telem, kTelemFlagClockValid, 0x0002, 0x0003, 1, 7, 43};
        TelemPayload p{};
        p.uptime_s = 3610;
        p.sampled_unix_s = 1765980010;
        std::vector<std::uint8_t> telem_early;
        assert(seal_telem(crypto, sid, node_key, h, p, telem_early) == WireError::ok);
        backup_port.inject_rx(telem_early);
        backup_gw.tick(2500, 1765980010ULL);
        assert(backup_port.rf_tx_frames.empty());
        assert(backup_mqtt.frame_msgs.empty());
        assert(backup_gw.stats().standby_ignored_frames == 3);
    }

    // 3. PROBE_PING behavior: silent when MQTT disconnected, silent when accepting_nodes=false,
    //    silent on bad key, replies signed PROBE_PONG when connected + accepting.
    const auto ping_wire =
        from_hex(extract_json_string_after(json, "probe_ping_v1_broadcast", "frame_hex"));

    // 3a. MQTT disconnected -> silent.
    backup_mqtt.connected = false;
    backup_port.inject_rx(ping_wire);
    backup_gw.tick(3000, 1765980020ULL);
    assert(backup_port.rf_tx_frames.empty());

    // 3b. MQTT connected, accepting_nodes=false -> silent.
    backup_mqtt.connected = true;
    backup_gw.set_accepting_nodes(false);
    backup_port.inject_rx(ping_wire);
    backup_gw.tick(3100, 1765980021ULL);
    assert(backup_port.rf_tx_frames.empty());

    // 3c. Tampered / wrong-key PROBE_PING -> rejected & silent.
    backup_gw.set_accepting_nodes(true);
    {
        std::vector<std::uint8_t> bad_ping = ping_wire;
        bad_ping.back() ^= 0x01u;
        backup_port.inject_rx(bad_ping);
        backup_gw.tick(3200, 1765980022ULL);
        assert(backup_port.rf_tx_frames.empty());
        assert(backup_gw.stats().dropped_frames == 1);
    }

    // 3d. Valid PROBE_PING with MQTT connected & accepting_nodes=true -> replies PROBE_PONG!
    backup_port.inject_rx(ping_wire);
    backup_gw.tick(3300, 1765980023ULL);
    assert(backup_port.rf_tx_frames.size() == 1);
    assert(backup_gw.stats().probe_pongs_sent == 1);
    {
        const auto& tx = backup_port.rf_tx_frames[0];
        assert(tx.size() > 3);
        // EWM22M fixed header: target 0x0002, channel 23.
        assert(tx[0] == 0x00 && tx[1] == 0x02 && tx[2] == 23);
        FrameHeader pong_h{};
        ProbePongPayload pong_p{};
        assert(open_probe_pong(crypto, sid, link_key, tx.data() + 3, tx.size() - 3, pong_h,
                               pong_p) == WireError::ok);
        assert(pong_h.src_short == 0x0003);
        assert(pong_h.dst_short == 0x0002);
        assert(pong_h.seq == 19);
        assert(pong_p.path_version == 2);
        assert(pong_p.echo_nonce_u32 == 0x11223344u);
        assert(pong_p.gw_status_flags ==
               (kProbePongFlagMqttUp | kProbePongFlagAccepting | kProbePongFlagMains));
        assert(pong_p.load_pct == 0);
    }

    // 4. HANDOVER validation & activation.
    // 4a. Stale new_path_version (2 <= 2) must be rejected.
    {
        FrameHeader h{FrameType::handover, 0, 0x0002, 0x0003, 1, 7, 19};
        HandoverPayload p{2, 0x0001, HandoverReason::control_failover};
        std::vector<std::uint8_t> stale_ho;
        assert(seal_handover(crypto, sid, link_key, h, p, stale_ho) == WireError::ok);
        backup_port.inject_rx(stale_ho);
        backup_gw.tick(3400, 1765980024ULL);
        assert(backup_gw.active_child_count() == 0);
        assert(backup_mqtt.frame_msgs.empty());
        assert(backup_gw.stats().dropped_frames == 2);
    }

    // 4b. Forged HANDOVER (wrong key) must be rejected.
    {
        FrameHeader h{FrameType::handover, 0, 0x0002, 0x0003, 1, 7, 20};
        HandoverPayload p{3, 0x0001, HandoverReason::control_failover};
        std::vector<std::uint8_t> forged_ho;
        assert(seal_handover(crypto, sid, node_key, h, p, forged_ho) == WireError::ok);
        backup_port.inject_rx(forged_ho);
        backup_gw.tick(3500, 1765980025ULL);
        assert(backup_gw.active_child_count() == 0);
        assert(backup_mqtt.frame_msgs.empty());
        assert(backup_gw.stats().dropped_frames == 3);
    }

    // 4c. Valid HANDOVER (new_path_version=3 > 2) promotes backup GW AND forwards to T1!
    const auto ho_wire =
        from_hex(extract_json_string_after(json, "handover_v1_control_failover", "frame_hex"));
    backup_port.inject_rx(ho_wire);
    backup_gw.tick(4000, 1765980030ULL);
    assert(backup_gw.active_child_count() == 1);
    const ChildEntry* child = backup_gw.find_child(0x0002);
    assert(child != nullptr && child->active && child->path_version == 3 &&
           child->node_id == "node_lab_02");
    assert(backup_gw.stats().handovers_activated == 1);
    assert(backup_mqtt.frame_msgs.size() == 1);
    assert(backup_mqtt.frame_msgs[0].topic ==
           "gh/v1/gh_lab_01/ingress/gateway/gw_lab_03/node_lab_02/frame");
    assert(backup_mqtt.frame_msgs[0].payload.find(
               extract_json_string_after(json, "handover_v1_control_failover", "frame_b64")) !=
           std::string::npos);

    // 4d. Primary GW overhearing that valid HANDOVER silently demotes child (0 RF, 0 MQTT).
    const std::size_t primary_frames_before = primary_mqtt.frame_msgs.size();
    primary_port.inject_rx(ho_wire);
    for (int i = 0; i < 4; ++i) {
        primary_gw.tick(4000 + static_cast<std::uint64_t>(i * 10), 1765980030ULL);
    }
    assert(primary_gw.active_child_count() == 0);
    assert(primary_port.rf_tx_frames.empty());
    assert(primary_mqtt.frame_msgs.size() == primary_frames_before);

    // 5. After promotion, backup GW forwards node_lab_02 TELEM addressed to 0x0003.
    {
        FrameHeader h{FrameType::telem, kTelemFlagClockValid, 0x0002, 0x0003, 1, 7, 44};
        TelemPayload p{};
        p.uptime_s = 3620;
        p.sampled_unix_s = 1765980035;
        std::vector<std::uint8_t> telem_to_p3;
        assert(seal_telem(crypto, sid, node_key, h, p, telem_to_p3) == WireError::ok);
        backup_port.inject_rx(telem_to_p3);
        backup_gw.tick(4500, 1765980035ULL);
        assert(backup_mqtt.frame_msgs.size() == 2);
        assert(backup_mqtt.frame_msgs[1].payload.find(
                   base64_encode(telem_to_p3.data(), telem_to_p3.size())) != std::string::npos);
    }
}

void test_downlink_tx_guards_and_queue_bounds(const std::string& vectors_path) {
    const std::string json = read_file(vectors_path);
    const std::string sid = extract_json_string_after(json, "\"schema\"", "system_id");
    const Key32 node_key =
        key_from_hex(extract_json_string_after(json, "\"schema\"", "node_root_key_hex"));
    const Key32 link_key =
        key_from_hex(extract_json_string_after(json, "\"schema\"", "cluster_link_key_hex"));
    const auto& crypto = default_crypto_backend();

    MockEwmPort port;
    Ewm22mDriver radio(port);
    MockMqttBridge mqtt;

    N3lGatewayConfig cfg{};
    cfg.system_id = sid;
    cfg.gateway_id = "gw_lab_01";
    cfg.local_short_addr = 0x0001;
    cfg.channel = 23;
    cfg.cluster_link_key = link_key;
    cfg.max_tx_queue = 3;
    cfg.max_tx_queue_per_child = 2;

    N3lGateway gw(radio, crypto, mqtt, cfg);
    assert(gw.begin(1000));
    assert(gw.register_child(0x0002, "node_lab_02", true, 3));
    assert(gw.register_child(0x0004, "node_lab_04", true, 1));
    assert(gw.register_child(0x0005, "node_standby", false, 2));

    const auto cmd_wire =
        from_hex(extract_json_string_after(json, "cmd_req_v1_relay_set", "frame_hex"));
    const auto ts1_wire =
        from_hex(extract_json_string_after(json, "time_sync_v1_ts1", "frame_hex"));

    // 1. Reject expired frame (now_unix_s > expires_at_s).
    assert(gw.handle_mqtt_tx(
               make_tx_json("tx-exp", "node_lab_02", 0x0002, 23, 3, 1765980100ULL, "cmd_req",
                            cmd_wire),
               1765980101ULL) == TxAcceptResult::expired);
    assert(gw.tx_queue_depth() == 0);

    // 2. Reject stale path_version (< child.path_version = 3).
    assert(gw.handle_mqtt_tx(
               make_tx_json("tx-stale", "node_lab_02", 0x0002, 23, 2, 1765980110ULL, "cmd_req",
                            cmd_wire),
               1765980105ULL) == TxAcceptResult::stale_path_version);
    assert(gw.tx_queue_depth() == 0);

    // 3. Reject inactive (standby) child TX.
    {
        FrameHeader h{FrameType::time_sync, 0, 0x0001, 0x0005, 1, 1, 1};
        TimeSyncPayload p{2, 1765980100ULL, 1, 21600};
        std::vector<std::uint8_t> ts_standby;
        assert(seal_time_sync(crypto, sid, node_key, h, p, ts_standby) == WireError::ok);
        assert(gw.handle_mqtt_tx(
                   make_tx_json("tx-sby", "node_standby", 0x0005, 23, 2, 1765980110ULL,
                                "time_sync", ts_standby),
                   1765980105ULL) == TxAcceptResult::not_active_child);
    }

    // 4. Reject new TX when MQTT is disconnected.
    mqtt.connected = false;
    assert(gw.handle_mqtt_tx(
               make_tx_json("tx-nomqtt", "node_lab_02", 0x0002, 23, 3, 1765980110ULL, "cmd_req",
                            cmd_wire),
               1765980105ULL) == TxAcceptResult::mqtt_disconnected);
    mqtt.connected = true;

    // 5. Per-child queue bound (max_tx_queue_per_child=2) & duplicate tx_id rejection.
    assert(gw.handle_mqtt_tx(
               make_tx_json("tx-1", "node_lab_02", 0x0002, 23, 3, 1765980110ULL, "cmd_req",
                            cmd_wire),
               1765980105ULL) == TxAcceptResult::accepted);
    assert(gw.handle_mqtt_tx(
               make_tx_json("tx-1", "node_lab_02", 0x0002, 23, 3, 1765980110ULL, "cmd_req",
                            cmd_wire),
               1765980105ULL) == TxAcceptResult::duplicate_tx_id);
    assert(gw.handle_mqtt_tx(
               make_tx_json("tx-2", "node_lab_02", 0x0002, 23, 3, 1765980110ULL, "time_sync",
                            ts1_wire),
               1765980105ULL) == TxAcceptResult::accepted);
    assert(gw.handle_mqtt_tx(
               make_tx_json("tx-3", "node_lab_02", 0x0002, 23, 3, 1765980110ULL, "cmd_req",
                            cmd_wire),
               1765980105ULL) == TxAcceptResult::queue_full);
    assert(gw.tx_queue_depth() == 2);

    // 6. Global queue bound (max_tx_queue=3) with second child 0x0004.
    FrameHeader h4{FrameType::time_sync, 0, 0x0001, 0x0004, 1, 1, 1};
    TimeSyncPayload p4{1, 1765980105ULL, 1, 21600};
    std::vector<std::uint8_t> ts4;
    assert(seal_time_sync(crypto, sid, node_key, h4, p4, ts4) == WireError::ok);
    assert(gw.handle_mqtt_tx(
               make_tx_json("tx-4a", "node_lab_04", 0x0004, 23, 1, 1765980110ULL, "time_sync", ts4),
               1765980105ULL) == TxAcceptResult::accepted);
    assert(gw.tx_queue_depth() == 3);
    assert(gw.handle_mqtt_tx(
               make_tx_json("tx-4b", "node_lab_04", 0x0004, 23, 1, 1765980110ULL, "time_sync", ts4),
               1765980105ULL) == TxAcceptResult::queue_full);

    // 7. If MQTT disconnects before tick, queued TX is NOT transmitted; if it expires while
    //    disconnected, it is dropped and never transmitted even after reconnect.
    mqtt.connected = false;
    gw.tick(2000, 1765980109ULL);
    assert(port.rf_tx_frames.empty());
    assert(gw.tx_queue_depth() == 3);

    // Advance past expires_at_s=1765980110 while still disconnected -> all 3 pruned.
    gw.tick(4000, 1765980111ULL);
    assert(port.rf_tx_frames.empty());
    assert(gw.tx_queue_depth() == 0);

    // 8. Reconnect and send valid frame at exact expiry boundary (now_unix_s == expires_at_s).
    mqtt.connected = true;
    assert(gw.handle_mqtt_tx(
               make_tx_json("tx-ok", "node_lab_02", 0x0002, 23, 3, 1765980120ULL, "cmd_req",
                            cmd_wire),
               1765980120ULL) == TxAcceptResult::accepted);
    gw.tick(5000, 1765980120ULL);
    assert(gw.tx_queue_depth() == 0);
    assert(gw.stats().tx_sent_frames == 1);
    assert(port.rf_tx_frames.size() == 1);
    const auto& sent = port.rf_tx_frames[0];
    assert(sent.size() == 3 + cmd_wire.size());
    assert(sent[0] == 0x00 && sent[1] == 0x02 && sent[2] == 23);
    assert(std::equal(cmd_wire.begin(), cmd_wire.end(), sent.begin() + 3));
    // 8b. P2-1: Unsynced gateway clock (< kMinValidUnixTimeS) MUST reject cmd_req fail-closed,
    //     while still allowing time_sync once synced/before sync as configured.
    assert(gw.handle_mqtt_tx(
               make_tx_json("tx-unsynced-cmd", "node_lab_02", 0x0002, 23, 3, 1765980130ULL,
                            "cmd_req", cmd_wire),
               120ULL) == TxAcceptResult::clock_unsynced);
    assert(gw.tx_queue_depth() == 0);
}

void test_heartbeat_interval_and_schema_fields() {
    MockEwmPort port;
    Ewm22mDriver radio(port);
    MockMqttBridge mqtt;

    N3lGatewayConfig cfg{};
    cfg.system_id = "gh_lab_01";
    cfg.gateway_id = "gw_lab_01";
    cfg.fw_version = "n3l-m6-dev";
    cfg.local_short_addr = 0x0001;
    cfg.channel = 23;
    cfg.cluster_link_key.fill(0x5A);
    cfg.heartbeat_interval_ms = 15000;

    N3lGateway gw(radio, default_crypto_backend(), mqtt, cfg);
    assert(gw.begin(10000));
    assert(gw.register_child(0x0002, "node_lab_02", true, 3));
    assert(gw.register_child(0x0004, "node_lab_04", false, 1)); // inactive -> excluded

    // Disconnected MQTT -> no heartbeat emitted.
    mqtt.connected = false;
    gw.tick(10000, 1765980000ULL);
    assert(mqtt.status_msgs.empty());

    // Connected -> initial heartbeat emitted immediately on tick.
    mqtt.connected = true;
    gw.tick(15000, 1765980005ULL);
    assert(mqtt.status_msgs.size() == 1);
    assert(mqtt.status_msgs[0].topic == "gh/v1/gh_lab_01/ingress/gateway/gw_lab_01/status");
    const std::string& hb1 = mqtt.status_msgs[0].payload;
    assert(hb1.find("\"schema\":\"gh.lora.gw-status/1\"") != std::string::npos);
    assert(hb1.find("\"gateway_id\":\"gw_lab_01\"") != std::string::npos);
    assert(hb1.find("\"short_addr\":1") != std::string::npos);
    assert(hb1.find("\"uptime_s\":5") != std::string::npos);
    assert(hb1.find("\"accepting_nodes\":true") != std::string::npos);
    assert(hb1.find("\"mains_powered\":true") != std::string::npos);
    assert(hb1.find("\"radio_healthy\":true") != std::string::npos);
    assert(hb1.find("\"active_children\":[\"node_lab_02\"]") != std::string::npos);
    assert(hb1.find("\"tx_queue_depth\":0") != std::string::npos);
    assert(hb1.find("\"dropped_frames\":0") != std::string::npos);
    assert(hb1.find("\"fw_version\":\"n3l-m6-dev\"") != std::string::npos);

    // Before 15 s elapsed -> no second heartbeat.
    gw.tick(29999, 1765980019ULL);
    assert(mqtt.status_msgs.size() == 1);

    // At exactly +15 s -> second heartbeat emitted.
    gw.tick(30000, 1765980020ULL);
    assert(mqtt.status_msgs.size() == 2);
    assert(mqtt.status_msgs[1].payload.find("\"uptime_s\":20") != std::string::npos);
    assert(gw.stats().heartbeats_sent == 2);
}

void test_dynamic_handover_and_radio_fault_isolation(const std::string& vectors_path) {
    const std::string json = read_file(vectors_path);
    const std::string sid = extract_json_string_after(json, "\"schema\"", "system_id");
    const Key32 node_key =
        key_from_hex(extract_json_string_after(json, "\"schema\"", "node_root_key_hex"));
    const Key32 link_key =
        key_from_hex(extract_json_string_after(json, "\"schema\"", "cluster_link_key_hex"));
    const auto& crypto = default_crypto_backend();

    MockEwmPort port;
    Ewm22mDriver radio(port);
    MockMqttBridge mqtt;

    N3lGatewayConfig cfg{};
    cfg.system_id = sid;
    cfg.gateway_id = "gw_lab_03";
    cfg.local_short_addr = 0x0003;
    cfg.channel = 23;
    cfg.cluster_link_key = link_key;
    cfg.standby_mode = true;

    N3lGateway gw(radio, crypto, mqtt, cfg);
    assert(gw.begin(1000));

    // Unregistered standby gateway rejects downlink TX before handover.
    const auto ts1_wire =
        from_hex(extract_json_string_after(json, "time_sync_v1_ts1", "frame_hex"));
    assert(gw.handle_mqtt_tx(
               make_tx_json("tx-before-ho", "node_lab_02", 0x0002, 23, 3, 1765980200ULL,
                            "time_sync", ts1_wire),
               1765980100ULL) == TxAcceptResult::not_active_child);

    // Dynamic HANDOVER from previously unseen child 0x0002 activates with fallback ID "n3l_0002".
    const auto ho_wire =
        from_hex(extract_json_string_after(json, "handover_v1_control_failover", "frame_hex"));
    port.inject_rx(ho_wire);
    gw.tick(2000, 1765980100ULL);
    const ChildEntry* c = gw.find_child(0x0002);
    assert(c != nullptr && c->active && c->node_id == "n3l_0002" && c->path_version == 3);
    assert(mqtt.frame_msgs.size() == 1);
    assert(mqtt.frame_msgs[0].topic ==
           "gh/v1/gh_lab_01/ingress/gateway/gw_lab_03/n3l_0002/frame");

    // Subsequent valid downlink TX refines fallback node_id -> canonical "node_lab_02".
    assert(gw.handle_mqtt_tx(
               make_tx_json("tx-after-ho", "node_lab_02", 0x0002, 23, 3, 1765980200ULL,
                            "time_sync", ts1_wire),
               1765980105ULL) == TxAcceptResult::accepted);
    assert(gw.find_child(0x0002)->node_id == "node_lab_02");

    // deactivate_child purges queued TX for that child immediately.
    assert(gw.tx_queue_depth() == 1);
    assert(gw.deactivate_child(0x0002));
    assert(gw.tx_queue_depth() == 0);
    assert(gw.active_child_count() == 0);

    // Re-activate child and induce 3 consecutive radio TX write failures -> radio_healthy=false.
    assert(gw.register_child(0x0002, "node_lab_02", true, 4));
    port.fail_writes = true;
    for (int i = 0; i < 3; ++i) {
        FrameHeader h{FrameType::time_sync, 0, 0x0003, 0x0002, 1, 7,
                      static_cast<std::uint32_t>(10 + i)};
        TimeSyncPayload p{4, 1765980110ULL, 1, 21600};
        std::vector<std::uint8_t> ts_err;
        assert(seal_time_sync(crypto, sid, node_key, h, p, ts_err) == WireError::ok);
        assert(gw.handle_mqtt_tx(
                   make_tx_json("tx-err-" + std::to_string(i), "node_lab_02", 0x0002, 23, 4,
                                1765980200ULL, "time_sync", ts_err),
                   1765980110ULL) == TxAcceptResult::accepted);
        gw.tick(3000 + static_cast<std::uint64_t>(i * 100), 1765980110ULL);
    }
    assert(!gw.radio_healthy());
    assert(gw.stats().radio_tx_errors == 3);
    std::string hb_json;
    assert(gw.build_gw_status_json(4000, hb_json));
    assert(hb_json.find("\"radio_healthy\":false") != std::string::npos);
    assert(hb_json.find("\"accepting_nodes\":false") != std::string::npos);
}

void test_kf188_unicast_probe_to_rebooted_inactive_gateway(const std::string& vectors_path) {
    const std::string json = read_file(vectors_path);
    const std::string sid = extract_json_string_after(json, "\"schema\"", "system_id");
    const Key32 node_key =
        key_from_hex(extract_json_string_after(json, "\"schema\"", "node_root_key_hex"));
    const Key32 link_key =
        key_from_hex(extract_json_string_after(json, "\"schema\"", "cluster_link_key_hex"));
    const auto& crypto = default_crypto_backend();

    // Simulate standby gateway gw_n3l_02 (0x0003) freshly rebooted with empty/inactive child table.
    MockEwmPort port;
    Ewm22mDriver radio(port);
    MockMqttBridge mqtt;
    N3lGatewayConfig cfg{};
    cfg.system_id = sid;
    cfg.gateway_id = "gw_lab_03";
    cfg.local_short_addr = 0x0003;
    cfg.channel = 23;
    cfg.cluster_link_key = link_key;
    cfg.standby_mode = true;
    cfg.accepting_nodes = true;

    N3lGateway gw(radio, crypto, mqtt, cfg);
    assert(gw.begin(1000));
    assert(gw.register_child(0x0002, "node_lab_02", /*active=*/false, /*path_version=*/0));

    // 1. Node bound to 0x0003 sends UNICAST PROBE_PING -> gateway MUST NOT spoof accepting=1
    //    while child is inactive (prevents KF-188 silent blackhole).
    {
        FrameHeader h{FrameType::probe_ping, 0, 0x0002, 0x0003, 1, 14, 1};
        ProbePingPayload p{8, 0xCAFEBABEu, NodeRoleCode::control_mains};
        std::vector<std::uint8_t> ping;
        assert(seal_probe_ping(crypto, sid, link_key, h, p, ping) == WireError::ok);
        port.inject_rx(ping);
        gw.tick(2000, 1765980100ULL);
        assert(port.rf_tx_frames.size() == 1);
        const auto& tx = port.rf_tx_frames.back();
        FrameHeader pong_h{};
        ProbePongPayload pong_p{};
        assert(open_probe_pong(crypto, sid, link_key, tx.data() + 3, tx.size() - 3, pong_h,
                               pong_p) == WireError::ok);
        assert((pong_p.gw_status_flags & kProbePongFlagMqttUp) != 0);
        assert((pong_p.gw_status_flags & kProbePongFlagAccepting) == 0);
        assert(pong_p.echo_nonce_u32 == 0xCAFEBABEu);
    }

    // 2. Broadcast discovery PROBE_PING MUST still receive full healthy PROBE_PONG.
    {
        port.rf_tx_frames.clear();
        FrameHeader h{FrameType::probe_ping, 0, 0x0002, kShortBroadcast, 1, 14, 2};
        ProbePingPayload p{8, 0x12345678u, NodeRoleCode::control_mains};
        std::vector<std::uint8_t> bcast_ping;
        assert(seal_probe_ping(crypto, sid, link_key, h, p, bcast_ping) == WireError::ok);
        port.inject_rx(bcast_ping);
        gw.tick(2500, 1765980101ULL);
        assert(port.rf_tx_frames.size() == 1);
        const auto& tx = port.rf_tx_frames.back();
        FrameHeader pong_h{};
        ProbePongPayload pong_p{};
        assert(open_probe_pong(crypto, sid, link_key, tx.data() + 3, tx.size() - 3, pong_h,
                               pong_p) == WireError::ok);
        assert((pong_p.gw_status_flags & kProbePongFlagMqttUp) != 0);
        assert((pong_p.gw_status_flags & kProbePongFlagAccepting) != 0);
    }

    // 3. After HANDOVER re-activates child 0x0002 (pv=9), unicast PROBE_PING returns healthy
    //    PROBE_PONG and subsequent TELEM forwards cleanly.
    {
        port.rf_tx_frames.clear();
        FrameHeader ho_h{FrameType::handover, 0, 0x0002, 0x0003, 1, 14, 3};
        HandoverPayload ho_p{9, 0x0003, HandoverReason::control_failover};
        std::vector<std::uint8_t> ho;
        assert(seal_handover(crypto, sid, link_key, ho_h, ho_p, ho) == WireError::ok);
        port.inject_rx(ho);
        gw.tick(3000, 1765980102ULL);
        assert(gw.active_child_count() == 1);

        FrameHeader ping_h{FrameType::probe_ping, 0, 0x0002, 0x0003, 1, 14, 4};
        ProbePingPayload ping_p{9, 0x87654321u, NodeRoleCode::control_mains};
        std::vector<std::uint8_t> ping;
        assert(seal_probe_ping(crypto, sid, link_key, ping_h, ping_p, ping) == WireError::ok);
        port.inject_rx(ping);
        gw.tick(3500, 1765980103ULL);
        assert(port.rf_tx_frames.size() == 1);
        const auto& tx = port.rf_tx_frames.back();
        FrameHeader pong_h{};
        ProbePongPayload pong_p{};
        assert(open_probe_pong(crypto, sid, link_key, tx.data() + 3, tx.size() - 3, pong_h,
                               pong_p) == WireError::ok);
        assert((pong_p.gw_status_flags & kProbePongFlagAccepting) != 0);

        FrameHeader th{FrameType::telem, 0, 0x0002, 0x0003, 1, 14, 1};
        TelemPayload tp{};
        tp.uptime_s = 10;
        std::vector<std::uint8_t> telem;
        assert(seal_telem(crypto, sid, node_key, th, tp, telem) == WireError::ok);
        port.inject_rx(telem);
        gw.tick(4000, 1765980104ULL);
        assert(mqtt.frame_msgs.size() == 2); // HANDOVER + TELEM
    }
}

} // namespace

int main(int argc, char** argv) {
    const std::string vectors_path =
        argc > 1 ? argv[1] : "protocols/lora/n3l-v1-test-vectors.json";
    test_base64_and_vectors(vectors_path);
    test_boot_iron_rules();
    test_standby_silence_probe_handover_and_transparent_uplink(vectors_path);
    test_downlink_tx_guards_and_queue_bounds(vectors_path);
    test_heartbeat_interval_and_schema_fields();
    test_dynamic_handover_and_radio_fault_isolation(vectors_path);
    test_kf188_unicast_probe_to_rebooted_inactive_gateway(vectors_path);
    std::cout << "ALL greenhouse_n3l_gateway C++17 TESTS PASSED\n";
    return 0;
}
