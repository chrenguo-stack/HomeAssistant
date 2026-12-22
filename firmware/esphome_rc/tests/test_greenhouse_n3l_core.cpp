#include "greenhouse_lora/ewm22m.hpp"
#include "n3l_clock.h"
#include "n3l_crypto.h"
#include "n3l_state_store.h"
#include "n3l_wire.h"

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

std::string to_hex(const std::vector<std::uint8_t>& bytes) {
    static constexpr char kHex[] = "0123456789abcdef";
    std::string out;
    out.reserve(bytes.size() * 2);
    for (std::uint8_t b : bytes) {
        out.push_back(kHex[(b >> 4u) & 0x0Fu]);
        out.push_back(kHex[b & 0x0Fu]);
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
    }
    bool read_aux() override { return true; }
    std::uint64_t now_ms() override { return now_; }
    void sleep_ms(std::uint32_t ms) override { now_ += ms; }
    bool set_baud(std::uint32_t baud) override {
        baud_ = baud;
        return true;
    }
    std::size_t write(const std::uint8_t* data, std::size_t len) override {
        writes.emplace_back(data, data + len);
        // Simulate EWM22M config write ACK (0xC1 + start + len + written bytes).
        if (m1_ && !m0_ && len >= 3 && (data[0] == 0xC2 || data[0] == 0xC0)) {
            rx_queue.clear();
            rx_queue.push_back(0xC1);
            rx_queue.insert(rx_queue.end(), data + 1, data + len);
        }
        return len;
    }
    std::size_t read(std::uint8_t* out, std::size_t max_len, std::uint32_t) override {
        const std::size_t n = std::min(max_len, rx_queue.size());
        std::memcpy(out, rx_queue.data(), n);
        rx_queue.erase(rx_queue.begin(), rx_queue.begin() + static_cast<std::ptrdiff_t>(n));
        return n;
    }
    void flush_rx() override { rx_queue.clear(); }

    bool m0_ = false;
    bool m1_ = false;
    std::uint32_t baud_ = 0;
    std::uint64_t now_ = 0;
    std::vector<std::vector<std::uint8_t>> writes;
    std::vector<std::uint8_t> rx_queue;
};

void test_ewm22m_iron_rules() {
    MockEwmPort port;
    Ewm22mDriver drv(port);
    assert(drv.begin(Mode::config_2) == EwmResult::ok);
    assert(port.m1_ && !port.m0_ && port.baud_ == 9600);

    EwmConfig cfg{};
    cfg.address = 0x0002;
    cfg.net_id = 0x42;
    cfg.baud = UartBaud::b38400;
    cfg.air_rate = AirRate::r2400;
    cfg.sub_packet = SubPacket::b240;
    cfg.power = TxPower::dbm10;
    cfg.channel = 23;
    cfg.fixed_transmission = true;
    cfg.enable_lbt = true;

    assert(drv.apply_config(cfg, false) == EwmResult::ok);
    // Verify C2 temp write cleared CRYPT_H/CRYPT_L (0x07..0x08 = 0x00, 0x00) and wrote zero C0.
    assert(drv.stats().persistent_writes == 0);
    assert(drv.stats().temp_writes == 1);
    bool saw_crypt_zero = false;
    for (const auto& w : port.writes) {
        if (w.size() == 5 && w[0] == 0xC2 && w[1] == 0x07 && w[2] == 0x02 && w[3] == 0x00 &&
            w[4] == 0x00) {
            saw_crypt_zero = true;
        }
    }
    assert(saw_crypt_zero);
    // Q-V1.2 forbids Mode 1 WOR.
    assert(drv.set_mode(Mode::wor_1) == EwmResult::unsupported_mode);
    assert(drv.set_mode(Mode::normal_0) == EwmResult::ok);
    assert(port.baud_ == 38400);
    assert(drv.set_mode(Mode::sleep_3) == EwmResult::ok);
}

void test_cross_language_vectors(const std::string& vectors_path) {
    const std::string json = read_file(vectors_path);
    const std::string sid = extract_json_string_after(json, "\"schema\"", "system_id");
    const Key32 node_key = key_from_hex(extract_json_string_after(json, "\"schema\"", "node_root_key_hex"));
    const Key32 link_key = key_from_hex(extract_json_string_after(json, "\"schema\"", "cluster_link_key_hex"));
    const auto& crypto = default_crypto_backend();

    // 1. TELEM
    {
        const std::string expected_hex =
            extract_json_string_after(json, "telem_v1_four_metrics", "frame_hex");
        FrameHeader h{FrameType::telem, kTelemFlagClockValid | kTelemFlagMainsPowered,
                      0x0002, 0x0001, 1, 7, 42};
        TelemPayload p{};
        p.uptime_s = 3600;
        p.sampled_unix_s = 1765980000;
        p.vbat_mv = 4680;
        p.battery_pct = 92;
        p.metrics = {
            {0, QualityCode::ok, 2345},
            {1, QualityCode::ok, 6120},
            {2, QualityCode::ok, 820},
            {4, QualityCode::warming, 0},
        };
        std::vector<std::uint8_t> wire;
        assert(seal_telem(crypto, sid, node_key, h, p, wire) == WireError::ok);
        assert(wire.size() <= kMaxFrameSize);
        assert(to_hex(wire) == expected_hex);

        FrameHeader out_h{};
        TelemPayload out_p{};
        assert(open_telem(crypto, sid, node_key, wire.data(), wire.size(), out_h, out_p) == WireError::ok);
        assert(out_h.boot_id == 7 && out_h.seq == 42 && out_p.metrics.size() == 4);
        assert(out_p.metrics[0].raw == 2345 && out_p.metrics[3].quality == QualityCode::warming);
        // Gateway link key must fail to open node TELEM.
        assert(open_telem(crypto, sid, link_key, wire.data(), wire.size(), out_h, out_p) == WireError::auth);
    }

    // 2. CMD_REQ
    {
        const std::string expected_hex =
            extract_json_string_after(json, "cmd_req_v1_relay_set", "frame_hex");
        FrameHeader h{FrameType::cmd_req, 0, 0x0001, 0x0002, 1, 7, 8003};
        CmdReqPayload p{3, 1765980100, 1765980110, 0x0010, {0x01, 0x01}};
        std::vector<std::uint8_t> wire;
        assert(seal_cmd_req(crypto, sid, node_key, h, p, wire) == WireError::ok);
        assert(to_hex(wire) == expected_hex);
        FrameHeader out_h{};
        CmdReqPayload out_p{};
        assert(open_cmd_req(crypto, sid, node_key, wire.data(), wire.size(), out_h, out_p) == WireError::ok);
        assert(out_h.seq == 8003 && out_p.path_version == 3 && out_p.args.size() == 2);
    }

    // 3. CMD_ACK
    {
        const std::string expected_hex =
            extract_json_string_after(json, "cmd_ack_v1_exec_ok", "frame_hex");
        FrameHeader h{FrameType::cmd_ack, 0, 0x0002, 0x0001, 1, 7, 8003};
        CmdAckPayload p{3, CmdStatusCode::exec_ok, 1765980101, 8003, 12};
        std::vector<std::uint8_t> wire;
        assert(seal_cmd_ack(crypto, sid, node_key, h, p, wire) == WireError::ok);
        assert(to_hex(wire) == expected_hex);
        FrameHeader out_h{};
        CmdAckPayload out_p{};
        assert(open_cmd_ack(crypto, sid, node_key, wire.data(), wire.size(), out_h, out_p) == WireError::ok);
        assert(out_p.status == CmdStatusCode::exec_ok && out_p.cmd_high_water == 8003);
    }

    // 4. TIME_SYNC (TS1)
    {
        const std::string expected_hex =
            extract_json_string_after(json, "time_sync_v1_ts1", "frame_hex");
        FrameHeader h{FrameType::time_sync, 0, 0x0001, 0x0002, 1, 7, 5};
        TimeSyncPayload p{3, 1765980095ULL, 2, 21600};
        std::vector<std::uint8_t> wire;
        assert(seal_time_sync(crypto, sid, node_key, h, p, wire) == WireError::ok);
        assert(to_hex(wire) == expected_hex);
        FrameHeader out_h{};
        TimeSyncPayload out_p{};
        assert(open_time_sync(crypto, sid, node_key, wire.data(), wire.size(), out_h, out_p) == WireError::ok);
        assert(out_p.unix_s == 1765980095ULL && out_p.error_s == 2);
    }

    // 5. PROBE_PING, 6. PROBE_PONG, 7. HANDOVER
    {
        const std::string ping_hex =
            extract_json_string_after(json, "probe_ping_v1_broadcast", "frame_hex");
        FrameHeader h{FrameType::probe_ping, 0, 0x0002, kShortBroadcast, 1, 7, 19};
        ProbePingPayload p{2, 0x11223344u, NodeRoleCode::control_mains};
        std::vector<std::uint8_t> wire;
        assert(seal_probe_ping(crypto, sid, link_key, h, p, wire) == WireError::ok);
        assert(to_hex(wire) == ping_hex);
        FrameHeader out_h{};
        ProbePingPayload out_p{};
        assert(open_probe_ping(crypto, sid, link_key, wire.data(), wire.size(), out_h, out_p) == WireError::ok);
        assert(out_p.nonce_u32 == 0x11223344u);
    }
    {
        const std::string pong_hex =
            extract_json_string_after(json, "probe_pong_v1_backup_gw", "frame_hex");
        FrameHeader h{FrameType::probe_pong, 0, 0x0003, 0x0002, 1, 7, 19};
        ProbePongPayload p{2, 0x11223344u, 0x07, 25};
        std::vector<std::uint8_t> wire;
        assert(seal_probe_pong(crypto, sid, link_key, h, p, wire) == WireError::ok);
        assert(to_hex(wire) == pong_hex);
        FrameHeader out_h{};
        ProbePongPayload out_p{};
        assert(open_probe_pong(crypto, sid, link_key, wire.data(), wire.size(), out_h, out_p) == WireError::ok);
        assert(out_p.load_pct == 25);
    }
    {
        const std::string ho_hex =
            extract_json_string_after(json, "handover_v1_control_failover", "frame_hex");
        FrameHeader h{FrameType::handover, 0, 0x0002, 0x0003, 1, 7, 20};
        HandoverPayload p{3, 0x0001, HandoverReason::control_failover};
        std::vector<std::uint8_t> wire;
        assert(seal_handover(crypto, sid, link_key, h, p, wire) == WireError::ok);
        assert(to_hex(wire) == ho_hex);
        FrameHeader out_h{};
        HandoverPayload out_p{};
        assert(open_handover(crypto, sid, link_key, wire.data(), wire.size(), out_h, out_p) == WireError::ok);
        assert(out_p.new_path_version == 3 && out_p.prev_gw_short == 1);
    }

    // Negative vectors
    {
        const auto bad_tag = from_hex(extract_json_string_after(json, "telem_tampered_tag", "frame_hex"));
        FrameHeader out_h{};
        TelemPayload out_p{};
        assert(open_telem(crypto, sid, node_key, bad_tag.data(), bad_tag.size(), out_h, out_p) == WireError::auth);

        const auto forged_ts1 =
            from_hex(extract_json_string_after(json, "ts1_forged_with_cluster_link_key", "frame_hex"));
        TimeSyncPayload out_ts{};
        assert(open_time_sync(crypto, sid, node_key, forged_ts1.data(), forged_ts1.size(), out_h, out_ts) ==
               WireError::auth);

        const auto bad_win =
            from_hex(extract_json_string_after(json, "cmd_req_window_exceeds_10s", "frame_hex"));
        CmdReqPayload out_cmd{};
        assert(open_cmd_req(crypto, sid, node_key, bad_win.data(), bad_win.size(), out_h, out_cmd) ==
               WireError::payload);

        const auto bad_q =
            from_hex(extract_json_string_after(json, "telem_fault_quality_with_nonzero_raw", "frame_hex"));
        assert(open_telem(crypto, sid, node_key, bad_q.data(), bad_q.size(), out_h, out_p) ==
               WireError::payload);
    }

    // StreamFrameExtractor with noise + fragmentation + two back-to-back frames
    {
        const auto f1 = from_hex(extract_json_string_after(json, "telem_v1_four_metrics", "frame_hex"));
        const auto f2 = from_hex(extract_json_string_after(json, "handover_v1_control_failover", "frame_hex"));
        StreamFrameExtractor ex;
        const std::uint8_t noise[] = {0xFF, 0x00, 'N', '3', 0x99, 0x01, 0x00, 0x00};
        ex.push(noise, sizeof(noise));
        ex.push(f1.data(), 11);
        std::vector<std::uint8_t> popped;
        assert(!ex.pop_frame(popped));
        ex.push(f1.data() + 11, f1.size() - 11);
        ex.push(f2.data(), f2.size());
        assert(ex.pop_frame(popped) && popped == f1);
        assert(ex.pop_frame(popped) && popped == f2);
        assert(!ex.pop_frame(popped));
    }
}

void test_clock_and_state_store() {
    // Cold boot: fail-closed unsynchronized
    NodeClock clock(7, 0);
    assert(!clock.is_synced(100));
    assert(clock.check_command_window(1765980100, 1765980110, 100) ==
           CommandWindowResult::clock_unsynced);

    TimeSyncPayload ts{3, 1765980095ULL, 2, 21600};
    assert(clock.apply(6, 5, 3, ts, 100) == TimeSyncApplyResult::boot_mismatch);
    assert(clock.apply(7, 5, 4, ts, 100) == TimeSyncApplyResult::stale_path);
    assert(clock.apply(7, 5, 3, ts, 100) == TimeSyncApplyResult::ok);
    assert(clock.apply(7, 5, 3, ts, 105) == TimeSyncApplyResult::replay);

    // At mono=105 -> unix_s=1765980100, err=3 (2 + ceil(5*50/1e6)=1) -> +err = 1765980103 <= 1765980110 -> ok
    assert(clock.check_command_window(1765980100, 1765980110, 105) == CommandWindowResult::ok);
    // At mono=113 -> unix_s=1765980108, err=3 -> +err = 1765980111 > 1765980110 -> fail-closed expired
    assert(clock.check_command_window(1765980100, 1765980110, 113) == CommandWindowResult::expired);
    // Past 6h max_age -> fail-closed unsynced
    assert(!clock.is_synced(100 + 21601));
    assert(clock.check_command_window(1766001695, 1766001705, 100 + 21601) ==
           CommandWindowResult::clock_unsynced);

    // Monotonic NVS StateStore
    MemoryStateStore store;
    PersistedState st{};
    assert(advance_boot_id(store, st) && st.boot_id == 1);
    PersistedState next = st;
    next.cmd_hw = 8003;
    next.sync_seq = 5;
    next.path_ver = 3;
    next.active_gw = 0x0003;
    assert(commit_monotonic_state(store, st, next));
    // Rollback cmd_hw must be rejected
    PersistedState regressed = next;
    regressed.cmd_hw = 8002;
    assert(!commit_monotonic_state(store, next, regressed));
    // Reboot preserves high water and increments boot_id
    PersistedState after_reboot{};
    assert(advance_boot_id(store, after_reboot));
    assert(after_reboot.boot_id == 2 && after_reboot.cmd_hw == 8003 && after_reboot.sync_seq == 5);
}

void test_state_store_fail_closed_dual_slot_kf184() {
    MemoryStateStore store;
    const std::string sentinel = "n3w_wifi_creds_untouched_v1";
    store.set_unrelated_sentinel(sentinel);

    // 1. Fresh store refuses init when allow_fresh_init=false (provisioned node guard).
    {
        PersistedState st{};
        StateLoadStatus status = StateLoadStatus::ok;
        assert(!advance_boot_id(store, st, /*allow_fresh_init=*/false, &status));
        assert(status == StateLoadStatus::not_found_fresh);
        assert(store.save_count() == 0);
        assert(store.unrelated_sentinel() == sentinel);
    }

    // 2. Dual-slot alternating writes preserve monotonic high-water marks across boots.
    PersistedState st{};
    StateLoadStatus status = StateLoadStatus::io_error;
    assert(advance_boot_id(store, st, /*allow_fresh_init=*/true, &status));
    assert(status == StateLoadStatus::not_found_fresh);
    assert(st.boot_id == 1 && store.last_commit_seq() == 1);
    assert(!store.raw_slot(0).empty() && store.raw_slot(1).empty());

    PersistedState next = st;
    next.cmd_hw = 500;
    next.sync_seq = 9;
    next.path_ver = 4;
    next.active_gw = 0x0003;
    next.backup_gw = 0x0001;
    assert(commit_monotonic_state(store, st, next));
    assert(store.last_commit_seq() == 2);
    assert(!store.raw_slot(0).empty() && !store.raw_slot(1).empty());

    // 3rd commit overwrites slot 0 (commit_seq=3) while slot 1 stays at commit_seq=2.
    PersistedState next2 = next;
    next2.cmd_hw = 501;
    assert(commit_monotonic_state(store, next, next2));
    assert(store.last_commit_seq() == 3);

    PersistedState loaded{};
    assert(store.load_checked(loaded) == StateLoadStatus::ok);
    assert(loaded.boot_id == 1 && loaded.cmd_hw == 501 && loaded.sync_seq == 9 &&
           loaded.path_ver == 4 && loaded.active_gw == 0x0003);

    // 2b. Missing latest or older slot once commit_seq >= 2 MUST fail closed (KF-184).
    {
        MemoryStateStore missing_latest = store;
        missing_latest.inject_raw_slot(0, {});
        PersistedState out{};
        assert(missing_latest.load_checked(out) == StateLoadStatus::corrupt);
        assert(!advance_boot_id(missing_latest, out, /*allow_fresh_init=*/true, &status));
        assert(status == StateLoadStatus::corrupt);

        MemoryStateStore missing_older = store;
        missing_older.inject_raw_slot(1, {});
        assert(missing_older.load_checked(out) == StateLoadStatus::corrupt);
        assert(!advance_boot_id(missing_older, out, /*allow_fresh_init=*/true, &status));
        assert(status == StateLoadStatus::corrupt);
    }

    // 3. Readback verification failure fails closed without advancing state.
    store.set_fail_readback(true);
    PersistedState next3 = next2;
    next3.cmd_hw = 502;
    assert(!commit_monotonic_state(store, next2, next3));
    store.set_fail_readback(false);

    // 4. Read I/O failure returns io_error and refuses boot init.
    store.set_fail_reads(true);
    assert(store.load_checked(loaded) == StateLoadStatus::io_error);
    assert(!advance_boot_id(store, loaded, true, &status));
    assert(status == StateLoadStatus::io_error);
    store.set_fail_reads(false);

    // 5. Corrupt CRC in one slot MUST fail closed (never silently fall back or erase NVS).
    {
        MemoryStateStore corrupt_store = store;
        const auto slot0_before = corrupt_store.raw_slot(0);
        corrupt_store.corrupt_slot_byte(1, 15);
        const auto slot1_corrupted = corrupt_store.raw_slot(1);
        PersistedState out{};
        assert(corrupt_store.load_checked(out) == StateLoadStatus::corrupt);
        assert(!advance_boot_id(corrupt_store, out, true, &status));
        assert(status == StateLoadStatus::corrupt);
        assert(!corrupt_store.save(next2));
        // Raw slots & unrelated namespace sentinel remain completely untouched.
        assert(corrupt_store.raw_slot(0) == slot0_before);
        assert(corrupt_store.raw_slot(1) == slot1_corrupted);
        assert(corrupt_store.unrelated_sentinel() == sentinel);
    }

    // 6. Newer schema_ver (A9 upgrade/rollback) MUST return unsupported_version and refuse overwrite.
    {
        MemoryStateStore future_store;
        future_store.set_unrelated_sentinel(sentinel);
        PersistedState v2 = next2;
        v2.schema_ver = 2;
        const auto blob = encode_state_blob(v2, 7);
        std::vector<std::uint8_t> raw(blob.begin(), blob.end());
        future_store.inject_raw_slot(0, raw);
        PersistedState out{};
        assert(future_store.load_checked(out) == StateLoadStatus::unsupported_version);
        assert(!advance_boot_id(future_store, out, true, &status));
        assert(status == StateLoadStatus::unsupported_version);
        assert(!future_store.save(next2));
        assert(future_store.raw_slot(0) == raw);
        assert(future_store.unrelated_sentinel() == sentinel);
    }

    // 7. Equal commit_seq or regressed counter between slots -> corrupt fail-closed.
    {
        MemoryStateStore bad_pair;
        const auto b0 = encode_state_blob(next2, 5);
        PersistedState regressed = next2;
        regressed.cmd_hw = 400; // regressed below 501 despite higher commit_seq
        const auto b1 = encode_state_blob(regressed, 6);
        bad_pair.inject_raw_slot(0, {b0.begin(), b0.end()});
        bad_pair.inject_raw_slot(1, {b1.begin(), b1.end()});
        PersistedState out{};
        assert(bad_pair.load_checked(out) == StateLoadStatus::corrupt);
    }

    // 8. A9 compatible upgrade + rollback (schema_ver=1) strictly preserves all high-water marks.
    {
        MemoryStateStore upgrade_store = store; // holds boot_id=1, cmd_hw=501, sync_seq=9, path_ver=4
        // Simulated upgrade boot (v1.0 -> v1.1, schema_ver stays 1)
        PersistedState upgraded{};
        assert(advance_boot_id(upgrade_store, upgraded, /*allow_fresh_init=*/false, &status));
        assert(status == StateLoadStatus::ok);
        assert(upgraded.boot_id == 2 && upgraded.cmd_hw == 501 && upgraded.sync_seq == 9 &&
               upgraded.path_ver == 4 && upgraded.active_gw == 0x0003);
        PersistedState post_upgrade = upgraded;
        post_upgrade.cmd_hw = 510;
        post_upgrade.sync_seq = 12;
        assert(commit_monotonic_state(upgrade_store, upgraded, post_upgrade));

        // Simulated rollback boot (v1.1 -> v1.0, schema_ver=1): high-water MUST NOT regress!
        PersistedState rolled_back{};
        assert(advance_boot_id(upgrade_store, rolled_back, /*allow_fresh_init=*/false, &status));
        assert(status == StateLoadStatus::ok);
        assert(rolled_back.boot_id == 3 && rolled_back.cmd_hw == 510 &&
               rolled_back.sync_seq == 12 && rolled_back.path_ver == 4 &&
               rolled_back.active_gw == 0x0003);
        assert(upgrade_store.unrelated_sentinel() == sentinel);
    }
}

} // namespace

int main(int argc, char** argv) {
    const std::string vectors_path =
        argc > 1 ? argv[1] : "protocols/lora/n3l-v1-test-vectors.json";
    test_ewm22m_iron_rules();
    test_cross_language_vectors(vectors_path);
    test_clock_and_state_store();
    test_state_store_fail_closed_dual_slot_kf184();
    std::cout << "PASS: greenhouse_n3l_core host tests + cross-language vectors verified\n";
    return 0;
}
