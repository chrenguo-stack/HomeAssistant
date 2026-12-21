#include "greenhouse_lora/ewm22m.hpp"
#include "n3l_crypto.h"
#include "n3l_gateway.h"
#include "n3l_node.h"
#include "n3l_state_store.h"
#include "n3l_wire.h"

#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <memory>
#include <sstream>
#include <string>
#include <vector>

namespace {

using namespace greenhouse::n3l;
using namespace greenhouse_lora::radio;

constexpr const char* kSystemId = "gh_lab_01";
constexpr std::uint16_t kPrimaryGwShort = 0x0001;
constexpr std::uint16_t kNodeShort = 0x0002;
constexpr std::uint16_t kBackupGwShort = 0x0003;
constexpr std::uint8_t kChannel = 23;

Key32 make_key(std::uint8_t start) {
    Key32 k{};
    for (std::size_t i = 0; i < kKeySize; ++i) {
        k[i] = static_cast<std::uint8_t>(start + i);
    }
    return k;
}

struct AirMedium;

class SimEwmPort final : public EwmPort {
public:
    SimEwmPort(AirMedium* medium, std::uint16_t addr) : medium_(medium), addr_(addr) {}

    void set_mode_pins(bool m0, bool m1) override {
        m0_ = m0;
        m1_ = m1;
    }
    bool read_aux() override { return true; }
    std::uint64_t now_ms() override { return now_ms_; }
    void sleep_ms(std::uint32_t ms) override { now_ms_ += ms; }
    bool set_baud(std::uint32_t baud) override {
        baud_ = baud;
        return true;
    }
    std::size_t write(const std::uint8_t* data, std::size_t len) override;
    std::size_t read(std::uint8_t* out, std::size_t max_len, std::uint32_t) override {
        const std::size_t n = std::min(max_len, rx_.size());
        if (n > 0) {
            std::memcpy(out, rx_.data(), n);
            rx_.erase(rx_.begin(), rx_.begin() + static_cast<std::ptrdiff_t>(n));
        }
        return n;
    }
    void flush_rx() override { rx_.clear(); }

    void deliver_rf(const std::uint8_t* data, std::size_t len) {
        // Only Mode 0 receives RF frames (Mode 3 sleeps).
        if (!m0_ && !m1_) {
            rx_.insert(rx_.end(), data, data + len);
        }
    }

    AirMedium* medium_;
    std::uint16_t addr_;
    bool m0_ = false;
    bool m1_ = false;
    std::uint32_t baud_ = 9600;
    std::uint64_t now_ms_ = 0;
    bool powered_ = true;
    std::vector<std::uint8_t> rx_;
};

struct AirMedium {
    std::vector<SimEwmPort*> ports;

    void transmit(SimEwmPort* sender, std::uint16_t target_addr, std::uint8_t ch,
                  const std::uint8_t* payload, std::size_t len) {
        if (!sender->powered_ || ch != kChannel) {
            return;
        }
        for (SimEwmPort* p : ports) {
            if (p == sender || !p->powered_) {
                continue;
            }
            if (target_addr == kShortBroadcast || p->addr_ == target_addr) {
                p->deliver_rf(payload, len);
            } else if (p->addr_ == kBackupGwShort && target_addr == kPrimaryGwShort) {
                // Also let backup GW overhear primary-addressed frames to prove standby silence.
                p->deliver_rf(payload, len);
            }
        }
    }
};

std::size_t SimEwmPort::write(const std::uint8_t* data, std::size_t len) {
    if (m1_ && !m0_ && len >= 3 && (data[0] == 0xC2 || data[0] == 0xC0)) {
        rx_.clear();
        rx_.push_back(0xC1);
        rx_.insert(rx_.end(), data + 1, data + len);
        return len;
    }
    if (!m1_ && !m0_ && len > 3) {
        const std::uint16_t target =
            static_cast<std::uint16_t>((std::uint16_t(data[0]) << 8u) | std::uint16_t(data[1]));
        const std::uint8_t ch = data[2];
        medium_->transmit(this, target, ch, data + 3, len - 3);
    }
    return len;
}

class CaptureMqttBridge final : public MqttBridge {
public:
    explicit CaptureMqttBridge(std::string gw_tag) : tag_(std::move(gw_tag)) {}
    bool is_connected() const override { return connected_; }
    bool publish_frame(const std::string& topic, const std::string& payload_json) override {
        if (!connected_) return false;
        events_.push_back("MQTT_FRAME " + tag_ + " " + topic + " " + payload_json);
        return true;
    }
    bool publish_gw_status(const std::string& topic, const std::string& payload_json) override {
        if (!connected_) return false;
        events_.push_back("MQTT_STATUS " + tag_ + " " + topic + " " + payload_json);
        return true;
    }

    void flush_stdout() {
        for (const auto& e : events_) {
            std::cout << e << "\n";
        }
        events_.clear();
    }

    std::string tag_;
    bool connected_ = true;
    std::vector<std::string> events_;
};

} // namespace

int main() {
    const auto& crypto = default_crypto_backend();
    const Key32 node_key = make_key(0x00);
    const Key32 link_key = make_key(0xA0);

    AirMedium air;
    SimEwmPort node_port(&air, kNodeShort);
    SimEwmPort gw1_port(&air, kPrimaryGwShort);
    SimEwmPort gw2_port(&air, kBackupGwShort);
    air.ports = {&node_port, &gw1_port, &gw2_port};

    Ewm22mDriver node_radio(node_port);
    Ewm22mDriver gw1_radio(gw1_port);
    Ewm22mDriver gw2_radio(gw2_port);

    CaptureMqttBridge gw1_mqtt("gw_lab_01");
    CaptureMqttBridge gw2_mqtt("gw_lab_02");

    N3lGatewayConfig gw1_cfg{};
    gw1_cfg.system_id = kSystemId;
    gw1_cfg.gateway_id = "gw_lab_01";
    gw1_cfg.local_short_addr = kPrimaryGwShort;
    gw1_cfg.channel = kChannel;
    gw1_cfg.cluster_link_key = link_key;
    gw1_cfg.standby_mode = false;

    N3lGatewayConfig gw2_cfg = gw1_cfg;
    gw2_cfg.gateway_id = "gw_lab_02";
    gw2_cfg.local_short_addr = kBackupGwShort;
    gw2_cfg.standby_mode = true;

    N3lGateway gw1(gw1_radio, crypto, gw1_mqtt, gw1_cfg);
    N3lGateway gw2(gw2_radio, crypto, gw2_mqtt, gw2_cfg);
    assert(gw1.begin(0));
    assert(gw2.begin(0));
    assert(gw1.register_child(kNodeShort, "node_lab_02", true, 1));
    assert(gw2.register_child(kNodeShort, "node_lab_02", false, 1));

    MemoryStateStore node_store;
    NodeConfig node_cfg{};
    node_cfg.system_id = kSystemId;
    node_cfg.short_addr = kNodeShort;
    node_cfg.role = NodeRoleCode::control_mains;
    node_cfg.node_root_key = node_key;
    node_cfg.cluster_link_key = link_key;
    node_cfg.primary_gw_short = kPrimaryGwShort;
    node_cfg.backup_gw_short = kBackupGwShort;
    node_cfg.channel = kChannel;

    std::uint32_t total_effects = 0;
    auto make_node = [&](std::uint64_t boot_ms) {
        auto n = std::make_unique<N3lNode>(node_cfg, node_radio, crypto, node_store);
        n->set_command_handler([&](std::uint32_t, std::uint16_t action,
                                   const std::vector<std::uint8_t>&) {
            if (action == kActionRelaySet || action == kActionNoopPing) {
                ++total_effects;
                return CmdStatusCode::exec_ok;
            }
            return CmdStatusCode::reject_invalid_action;
        });
        assert(n->begin(boot_ms) == NodeResult::ok);
        return n;
    };

    auto node = make_node(1000);

    auto pump_all = [&](std::uint64_t now_ms, std::uint64_t now_unix_s) {
        node_port.now_ms_ = now_ms;
        gw1_port.now_ms_ = now_ms;
        gw2_port.now_ms_ = now_ms;
        for (int i = 0; i < 4; ++i) {
            node->poll(now_ms);
            gw1.tick(now_ms, now_unix_s);
            gw2.tick(now_ms, now_unix_s);
        }
        gw1_mqtt.flush_stdout();
        gw2_mqtt.flush_stdout();
    };

    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.empty()) continue;
        std::istringstream iss(line);
        std::string cmd;
        iss >> cmd;
        if (cmd == "QUIT") {
            std::cout << "END\n" << std::flush;
            break;
        } else if (cmd == "TELEM") {
            std::uint64_t now_ms = 0, now_unix_s = 0;
            std::int32_t temp_x100 = 2345;
            iss >> now_ms >> now_unix_s >> temp_x100;
            TelemetrySample s{};
            s.mains_powered = true;
            s.vbat_mv = 4680;
            s.battery_pct = 95;
            s.metrics = {{0, QualityCode::ok, temp_x100}, {1, QualityCode::ok, 6100}};
            assert(node->send_telemetry(now_ms, s) == NodeResult::ok);
            pump_all(now_ms, now_unix_s);
            std::cout << "OK\n" << std::flush;
        } else if (cmd == "POLL") {
            std::uint64_t now_ms = 0, now_unix_s = 0;
            iss >> now_ms >> now_unix_s;
            pump_all(now_ms, now_unix_s);
            std::cout << "OK\n" << std::flush;
        } else if (cmd == "MQTT_TX") {
            std::string gw_id;
            std::uint64_t now_ms = 0, now_unix_s = 0;
            iss >> gw_id >> now_ms >> now_unix_s;
            std::string payload;
            std::getline(iss, payload);
            if (!payload.empty() && payload[0] == ' ') payload.erase(payload.begin());
            N3lGateway& gw = (gw_id == "gw_lab_01") ? gw1 : gw2;
            const auto res = gw.handle_mqtt_tx(payload, now_unix_s);
            pump_all(now_ms, now_unix_s);
            std::cout << "TX_RESULT " << static_cast<int>(res) << "\nOK\n" << std::flush;
        } else if (cmd == "SET_GW_ONLINE") {
            std::string gw_id;
            int online = 0;
            iss >> gw_id >> online;
            if (gw_id == "gw_lab_01") {
                gw1_mqtt.connected_ = (online != 0);
                gw1_port.powered_ = (online != 0);
            } else {
                gw2_mqtt.connected_ = (online != 0);
                gw2_port.powered_ = (online != 0);
            }
            std::cout << "OK\n" << std::flush;
        } else if (cmd == "REBOOT_NODE") {
            std::uint64_t now_ms = 0;
            iss >> now_ms;
            node_port.now_ms_ = now_ms;
            node = make_node(now_ms);
            std::cout << "OK\n" << std::flush;
        } else if (cmd == "STATUS") {
            const auto& st = node->persisted_state();
            std::cout << "NODE_STATUS boot_id=" << st.boot_id
                      << " cmd_hw=" << st.cmd_hw
                      << " path_ver=" << st.path_ver
                      << " active_gw=" << st.active_gw
                      << " effects=" << total_effects
                      << " gw1_up=" << gw1.stats().uplink_forwarded
                      << " gw2_up=" << gw2.stats().uplink_forwarded
                      << " gw2_standby_ignored=" << gw2.stats().standby_ignored_frames
                      << "\nOK\n"
                      << std::flush;
        }
    }
    return 0;
}
