#include "n3l_gateway.h"

#include <algorithm>
#include <array>
#include <cstdio>
#include <cstring>
#include <limits>
#include <utility>

namespace greenhouse::n3l {
namespace {

constexpr char kB64Table[] =
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

constexpr std::uint8_t kConsecutiveRadioErrorThreshold = 3;

int b64_val(char c) noexcept {
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return 26 + (c - 'a');
    if (c >= '0' && c <= '9') return 52 + (c - '0');
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

void append_json_escaped(std::string& out, std::string_view s) {
    out.push_back('"');
    for (char c : s) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (static_cast<unsigned char>(c) < 0x20u) {
                    char buf[7]{};
                    std::snprintf(buf, sizeof(buf), "\\u%04x",
                                  static_cast<unsigned>(static_cast<unsigned char>(c)));
                    out += buf;
                } else {
                    out.push_back(c);
                }
                break;
        }
    }
    out.push_back('"');
}

class JsonCursor final {
public:
    explicit JsonCursor(std::string_view src) noexcept : src_(src) {}

    void skip_ws() noexcept {
        while (pos_ < src_.size()) {
            const char c = src_[pos_];
            if (c == ' ' || c == '\t' || c == '\r' || c == '\n') {
                ++pos_;
            } else {
                break;
            }
        }
    }

    bool eof() const noexcept { return pos_ >= src_.size(); }

    bool consume(char expected) noexcept {
        skip_ws();
        if (pos_ < src_.size() && src_[pos_] == expected) {
            ++pos_;
            return true;
        }
        return false;
    }

    bool peek(char& out) noexcept {
        skip_ws();
        if (pos_ >= src_.size()) return false;
        out = src_[pos_];
        return true;
    }

    bool parse_string(std::string& out) {
        skip_ws();
        if (pos_ >= src_.size() || src_[pos_] != '"') {
            return false;
        }
        ++pos_;
        std::string tmp;
        while (pos_ < src_.size()) {
            const char c = src_[pos_++];
            if (c == '"') {
                out = std::move(tmp);
                return true;
            }
            if (static_cast<unsigned char>(c) < 0x20u) {
                return false;
            }
            if (c == '\\') {
                if (pos_ >= src_.size()) {
                    return false;
                }
                const char esc = src_[pos_++];
                switch (esc) {
                    case '"': tmp.push_back('"'); break;
                    case '\\': tmp.push_back('\\'); break;
                    case '/': tmp.push_back('/'); break;
                    case 'b': tmp.push_back('\b'); break;
                    case 'f': tmp.push_back('\f'); break;
                    case 'n': tmp.push_back('\n'); break;
                    case 'r': tmp.push_back('\r'); break;
                    case 't': tmp.push_back('\t'); break;
                    default: return false;
                }
            } else {
                tmp.push_back(c);
            }
        }
        return false;
    }

    bool parse_uint64(std::uint64_t& out) noexcept {
        skip_ws();
        if (pos_ >= src_.size()) {
            return false;
        }
        const char first = src_[pos_];
        if (first < '0' || first > '9') {
            return false;
        }
        std::uint64_t val = 0;
        if (first == '0') {
            ++pos_;
            // Reject RFC 8259 invalid leading zeros like 01 and non-integers like 0.5 or 0e1.
            if (pos_ < src_.size()) {
                const char next = src_[pos_];
                if ((next >= '0' && next <= '9') || next == '.' || next == 'e' || next == 'E') {
                    return false;
                }
            }
            out = 0;
            return true;
        }
        while (pos_ < src_.size() && src_[pos_] >= '0' && src_[pos_] <= '9') {
            const auto digit = static_cast<std::uint64_t>(src_[pos_] - '0');
            if (val > (std::numeric_limits<std::uint64_t>::max() - digit) / 10ULL) {
                return false;
            }
            val = val * 10ULL + digit;
            ++pos_;
        }
        if (pos_ < src_.size()) {
            const char next = src_[pos_];
            if (next == '.' || next == 'e' || next == 'E') {
                return false;
            }
        }
        out = val;
        return true;
    }

private:
    std::string_view src_;
    std::size_t pos_ = 0;
};

bool kind_matches_frame_type(TxKind kind, FrameType type) noexcept {
    switch (kind) {
        case TxKind::cmd_req: return type == FrameType::cmd_req;
        case TxKind::time_sync: return type == FrameType::time_sync;
        case TxKind::handover: return type == FrameType::handover;
    }
    return false;
}

} // namespace

std::string base64_encode(const std::uint8_t* data, std::size_t len) {
    if (len == 0 || data == nullptr) {
        return {};
    }
    std::string out;
    out.reserve(((len + 2u) / 3u) * 4u);
    std::size_t i = 0;
    while (i + 3u <= len) {
        const std::uint32_t v = (std::uint32_t(data[i]) << 16u) |
                                (std::uint32_t(data[i + 1u]) << 8u) |
                                std::uint32_t(data[i + 2u]);
        out.push_back(kB64Table[(v >> 18u) & 0x3Fu]);
        out.push_back(kB64Table[(v >> 12u) & 0x3Fu]);
        out.push_back(kB64Table[(v >> 6u) & 0x3Fu]);
        out.push_back(kB64Table[v & 0x3Fu]);
        i += 3u;
    }
    const std::size_t rem = len - i;
    if (rem == 1u) {
        const std::uint32_t v = std::uint32_t(data[i]) << 16u;
        out.push_back(kB64Table[(v >> 18u) & 0x3Fu]);
        out.push_back(kB64Table[(v >> 12u) & 0x3Fu]);
        out.push_back('=');
        out.push_back('=');
    } else if (rem == 2u) {
        const std::uint32_t v =
            (std::uint32_t(data[i]) << 16u) | (std::uint32_t(data[i + 1u]) << 8u);
        out.push_back(kB64Table[(v >> 18u) & 0x3Fu]);
        out.push_back(kB64Table[(v >> 12u) & 0x3Fu]);
        out.push_back(kB64Table[(v >> 6u) & 0x3Fu]);
        out.push_back('=');
    }
    return out;
}

bool base64_decode(std::string_view b64, std::vector<std::uint8_t>& out) {
    if (b64.empty()) {
        out.clear();
        return true;
    }
    if ((b64.size() % 4u) != 0u) {
        return false;
    }
    std::vector<std::uint8_t> tmp;
    tmp.reserve((b64.size() / 4u) * 3u);

    for (std::size_t i = 0; i < b64.size(); i += 4u) {
        const bool is_last = (i + 4u == b64.size());
        const char c0 = b64[i];
        const char c1 = b64[i + 1u];
        const char c2 = b64[i + 2u];
        const char c3 = b64[i + 3u];

        const int v0 = b64_val(c0);
        const int v1 = b64_val(c1);
        if (v0 < 0 || v1 < 0) {
            return false;
        }
        if (c2 == '=') {
            if (!is_last || c3 != '=') {
                return false;
            }
            // Enforce canonical zero padding bits.
            if ((v1 & 0x0F) != 0) {
                return false;
            }
            const std::uint32_t triple =
                (static_cast<std::uint32_t>(v0) << 18u) | (static_cast<std::uint32_t>(v1) << 12u);
            tmp.push_back(static_cast<std::uint8_t>((triple >> 16u) & 0xFFu));
        } else if (c3 == '=') {
            if (!is_last) {
                return false;
            }
            const int v2 = b64_val(c2);
            if (v2 < 0 || (v2 & 0x03) != 0) {
                return false;
            }
            const std::uint32_t triple = (static_cast<std::uint32_t>(v0) << 18u) |
                                         (static_cast<std::uint32_t>(v1) << 12u) |
                                         (static_cast<std::uint32_t>(v2) << 6u);
            tmp.push_back(static_cast<std::uint8_t>((triple >> 16u) & 0xFFu));
            tmp.push_back(static_cast<std::uint8_t>((triple >> 8u) & 0xFFu));
        } else {
            const int v2 = b64_val(c2);
            const int v3 = b64_val(c3);
            if (v2 < 0 || v3 < 0) {
                return false;
            }
            const std::uint32_t triple = (static_cast<std::uint32_t>(v0) << 18u) |
                                         (static_cast<std::uint32_t>(v1) << 12u) |
                                         (static_cast<std::uint32_t>(v2) << 6u) |
                                         static_cast<std::uint32_t>(v3);
            tmp.push_back(static_cast<std::uint8_t>((triple >> 16u) & 0xFFu));
            tmp.push_back(static_cast<std::uint8_t>((triple >> 8u) & 0xFFu));
            tmp.push_back(static_cast<std::uint8_t>(triple & 0xFFu));
        }
    }

    out = std::move(tmp);
    return true;
}

bool is_valid_n3l_identifier(std::string_view id) noexcept {
    if (id.size() < 3 || id.size() > 64) {
        return false;
    }
    for (char c : id) {
        const bool ok = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
                        (c >= '0' && c <= '9') || c == '_' || c == '-';
        if (!ok) {
            return false;
        }
    }
    return true;
}

bool serialize_lora_frame_json(const LoraFrameEnvelope& env, std::string& out_json) {
    if (!is_valid_n3l_identifier(env.gateway_id) || !is_valid_n3l_identifier(env.node_id)) {
        return false;
    }
    if (env.channel > 83) {
        return false;
    }
    if (env.rssi_dbm.has_value() && (*env.rssi_dbm < -150 || *env.rssi_dbm > 20)) {
        return false;
    }
    if (env.frame.size() < kHeaderSize + kTagSize || env.frame.size() > kMaxFrameSize) {
        return false;
    }
    const std::string b64 = base64_encode(env.frame.data(), env.frame.size());
    if (b64.size() < 48 || b64.size() > 176) {
        return false;
    }

    std::string json;
    json.reserve(160 + b64.size());
    json += "{\"schema\":\"gh.lora.frame/1\",\"gateway_id\":\"";
    json += env.gateway_id;
    json += "\",\"node_id\":\"";
    json += env.node_id;
    json += "\",\"rx_ts_ms\":";
    json += std::to_string(env.rx_ts_ms);
    json += ",\"rssi_dbm\":";
    if (env.rssi_dbm.has_value()) {
        json += std::to_string(*env.rssi_dbm);
    } else {
        json += "null";
    }
    json += ",\"channel\":";
    json += std::to_string(static_cast<unsigned>(env.channel));
    json += ",\"frame_b64\":\"";
    json += b64;
    json += "\"}";

    out_json = std::move(json);
    return true;
}

bool serialize_gw_status_json(const GwStatusReport& report, std::string& out_json) {
    if (!is_valid_n3l_identifier(report.gateway_id) ||
        !is_valid_unicast_short(report.short_addr)) {
        return false;
    }
    if (report.active_children.size() > kGatewayMaxChildrenLimit ||
        report.tx_queue_depth > kGatewayMaxTxQueueLimit || report.fw_version.size() > 64) {
        return false;
    }
    for (const auto& cid : report.active_children) {
        if (!is_valid_n3l_identifier(cid)) {
            return false;
        }
    }

    std::string json;
    json.reserve(256 + report.active_children.size() * 24u);
    json += "{\"schema\":\"gh.lora.gw-status/1\",\"gateway_id\":\"";
    json += report.gateway_id;
    json += "\",\"short_addr\":";
    json += std::to_string(static_cast<unsigned>(report.short_addr));
    json += ",\"uptime_s\":";
    json += std::to_string(report.uptime_s);
    json += ",\"accepting_nodes\":";
    json += report.accepting_nodes ? "true" : "false";
    json += ",\"mains_powered\":";
    json += report.mains_powered ? "true" : "false";
    json += ",\"radio_healthy\":";
    json += report.radio_healthy ? "true" : "false";
    json += ",\"active_children\":[";
    for (std::size_t i = 0; i < report.active_children.size(); ++i) {
        if (i > 0) json.push_back(',');
        json.push_back('"');
        json += report.active_children[i];
        json.push_back('"');
    }
    json += "],\"tx_queue_depth\":";
    json += std::to_string(report.tx_queue_depth);
    json += ",\"dropped_frames\":";
    json += std::to_string(report.dropped_frames);
    if (!report.fw_version.empty()) {
        json += ",\"fw_version\":";
        append_json_escaped(json, report.fw_version);
    }
    json.push_back('}');

    out_json = std::move(json);
    return true;
}

bool parse_lora_tx_json(std::string_view json, LoraTxCommand& out_cmd) {
    JsonCursor cur(json);
    if (!cur.consume('{')) {
        return false;
    }

    constexpr std::uint16_t kBitSchema = 1u << 0;
    constexpr std::uint16_t kBitTxId = 1u << 1;
    constexpr std::uint16_t kBitTargetNodeId = 1u << 2;
    constexpr std::uint16_t kBitTargetShort = 1u << 3;
    constexpr std::uint16_t kBitChannel = 1u << 4;
    constexpr std::uint16_t kBitPathVersion = 1u << 5;
    constexpr std::uint16_t kBitExpiresAt = 1u << 6;
    constexpr std::uint16_t kBitKind = 1u << 7;
    constexpr std::uint16_t kBitFrameB64 = 1u << 8;
    constexpr std::uint16_t kAllRequired = (1u << 9) - 1u;

    std::uint16_t seen = 0;
    std::string schema;
    std::string kind_str;
    std::string frame_b64;
    LoraTxCommand parsed{};

    char ch = 0;
    if (!cur.peek(ch) || ch == '}') {
        return false;
    }

    while (true) {
        std::string key;
        if (!cur.parse_string(key) || !cur.consume(':')) {
            return false;
        }
        if (key == "schema") {
            if ((seen & kBitSchema) != 0 || !cur.parse_string(schema)) return false;
            seen |= kBitSchema;
        } else if (key == "tx_id") {
            if ((seen & kBitTxId) != 0 || !cur.parse_string(parsed.tx_id)) return false;
            seen |= kBitTxId;
        } else if (key == "target_node_id") {
            if ((seen & kBitTargetNodeId) != 0 || !cur.parse_string(parsed.target_node_id)) {
                return false;
            }
            seen |= kBitTargetNodeId;
        } else if (key == "target_short_addr") {
            std::uint64_t v = 0;
            if ((seen & kBitTargetShort) != 0 || !cur.parse_uint64(v) || v < 1 || v > 65534) {
                return false;
            }
            parsed.target_short_addr = static_cast<std::uint16_t>(v);
            seen |= kBitTargetShort;
        } else if (key == "channel") {
            std::uint64_t v = 0;
            if ((seen & kBitChannel) != 0 || !cur.parse_uint64(v) || v > 83) {
                return false;
            }
            parsed.channel = static_cast<std::uint8_t>(v);
            seen |= kBitChannel;
        } else if (key == "path_version") {
            std::uint64_t v = 0;
            if ((seen & kBitPathVersion) != 0 || !cur.parse_uint64(v) || v < 1 ||
                v > std::numeric_limits<std::uint32_t>::max()) {
                return false;
            }
            parsed.path_version = static_cast<std::uint32_t>(v);
            seen |= kBitPathVersion;
        } else if (key == "expires_at_s") {
            std::uint64_t v = 0;
            if ((seen & kBitExpiresAt) != 0 || !cur.parse_uint64(v) || v < 1) {
                return false;
            }
            parsed.expires_at_s = v;
            seen |= kBitExpiresAt;
        } else if (key == "kind") {
            if ((seen & kBitKind) != 0 || !cur.parse_string(kind_str)) return false;
            seen |= kBitKind;
        } else if (key == "frame_b64") {
            if ((seen & kBitFrameB64) != 0 || !cur.parse_string(frame_b64)) return false;
            seen |= kBitFrameB64;
        } else {
            // additionalProperties: false
            return false;
        }

        if (cur.consume(',')) {
            continue;
        }
        if (cur.consume('}')) {
            break;
        }
        return false;
    }

    cur.skip_ws();
    if (!cur.eof() || seen != kAllRequired) {
        return false;
    }
    if (schema != "gh.lora.tx/1") {
        return false;
    }
    if (parsed.tx_id.empty() || parsed.tx_id.size() > 64) {
        return false;
    }
    if (!is_valid_n3l_identifier(parsed.target_node_id)) {
        return false;
    }
    if (kind_str == "cmd_req") {
        parsed.kind = TxKind::cmd_req;
    } else if (kind_str == "time_sync") {
        parsed.kind = TxKind::time_sync;
    } else if (kind_str == "handover") {
        parsed.kind = TxKind::handover;
    } else {
        return false;
    }
    if (frame_b64.size() < 48 || frame_b64.size() > 176) {
        return false;
    }
    if (!base64_decode(frame_b64, parsed.frame)) {
        return false;
    }
    if (parsed.frame.size() < kHeaderSize + kTagSize || parsed.frame.size() > kMaxFrameSize) {
        return false;
    }

    // Header sanity check only (gateway NEVER holds node_root_key).
    FrameHeader hdr{};
    std::uint8_t payload_len = 0;
    if (peek_header(parsed.frame.data(), parsed.frame.size(), hdr, &payload_len) != WireError::ok) {
        return false;
    }
    if (parsed.frame.size() != kHeaderSize + std::size_t(payload_len) + kTagSize) {
        return false;
    }
    if (!kind_matches_frame_type(parsed.kind, hdr.type)) {
        return false;
    }
    if (hdr.dst_short != parsed.target_short_addr) {
        return false;
    }

    out_cmd = std::move(parsed);
    return true;
}

N3lGateway::N3lGateway(greenhouse_lora::radio::Ewm22mDriver& radio, const CryptoBackend& crypto,
                       MqttBridge& mqtt, N3lGatewayConfig config)
    : radio_(radio),
      crypto_(crypto),
      mqtt_(mqtt),
      cfg_(std::move(config)),
      accepting_nodes_(cfg_.accepting_nodes) {}

bool N3lGateway::begin(std::uint64_t now_ms) {
    using namespace greenhouse_lora::radio;

    initialized_ = false;
    radio_healthy_ = false;
    consecutive_radio_errors_ = 0;

    std::uint8_t key_acc = 0;
    for (std::uint8_t b : cfg_.cluster_link_key) {
        key_acc = static_cast<std::uint8_t>(key_acc | b);
    }
    if (key_acc == 0) {
        return false;
    }

    if (!is_valid_n3l_identifier(cfg_.system_id) || !is_valid_n3l_identifier(cfg_.gateway_id) ||
        !is_valid_unicast_short(cfg_.local_short_addr) || cfg_.channel > 83 ||
        cfg_.fw_version.size() > 64) {
        return false;
    }
    if (cfg_.heartbeat_interval_ms == 0) {
        cfg_.heartbeat_interval_ms = kGatewayHeartbeatIntervalMs;
    }
    if (cfg_.max_children == 0 || cfg_.max_children > kGatewayMaxChildrenLimit) {
        cfg_.max_children = kGatewayMaxChildrenLimit;
    }
    if (cfg_.max_tx_queue == 0 || cfg_.max_tx_queue > kGatewayMaxTxQueueLimit) {
        cfg_.max_tx_queue = kGatewayMaxTxQueueLimit;
    }
    if (cfg_.max_tx_queue_per_child == 0 || cfg_.max_tx_queue_per_child > cfg_.max_tx_queue) {
        cfg_.max_tx_queue_per_child = std::min<std::size_t>(4, cfg_.max_tx_queue);
    }

    // M5 iron rules:
    // 1. Always enter Mode 2 (config @ 9600 8N1) on boot.
    // 2. Apply temporary C2 config (clears CRYPT_H/L 0x07..0x08 = 0x00, 0x00; default 10 dBm).
    // 3. Transition to Mode 0 continuous RX/TX (NEVER Mode 1 WOR).
    if (radio_.begin(Mode::config_2) != EwmResult::ok) {
        return false;
    }

    EwmConfig ewm_cfg{};
    ewm_cfg.address = cfg_.local_short_addr;
    ewm_cfg.net_id = cfg_.net_id;
    ewm_cfg.baud = cfg_.uart_baud;
    ewm_cfg.air_rate = cfg_.air_rate;
    ewm_cfg.sub_packet = SubPacket::b240;
    ewm_cfg.power = cfg_.tx_power;
    ewm_cfg.channel = cfg_.channel;
    ewm_cfg.fixed_transmission = true;
    ewm_cfg.enable_rssi_byte = false;
    ewm_cfg.enable_lbt = true;

    if (radio_.apply_config(ewm_cfg, /*persist=*/false) != EwmResult::ok) {
        return false;
    }
    if (radio_.set_mode(Mode::normal_0) != EwmResult::ok) {
        return false;
    }

    extractor_.clear();
    boot_ms_ = now_ms;
    heartbeat_sent_ = false;
    last_heartbeat_ms_ = now_ms;
    radio_healthy_ = true;
    initialized_ = true;
    return true;
}

void N3lGateway::tick(std::uint64_t now_ms, std::uint64_t now_unix_s) {
    if (!initialized_) {
        return;
    }
    last_rx_unix_s_ = now_unix_s;
    poll_radio(now_ms);
    drain_tx_queue(now_unix_s);
    maybe_emit_heartbeat(now_ms);
}

TxAcceptResult N3lGateway::handle_mqtt_tx(std::string_view payload_json,
                                          std::uint64_t now_unix_s) {
    if (!initialized_) {
        ++stats_.dropped_frames;
        return TxAcceptResult::not_initialized;
    }
    if (!mqtt_.is_connected()) {
        ++stats_.dropped_frames;
        return TxAcceptResult::mqtt_disconnected;
    }

    LoraTxCommand cmd{};
    if (!parse_lora_tx_json(payload_json, cmd)) {
        ++stats_.dropped_frames;
        return TxAcceptResult::invalid_payload;
    }

    // P2-1: Refuse absolute-expiry control downlinks while gateway clock is unsynced (< 2023-11).
    if (cmd.kind == TxKind::cmd_req && now_unix_s < kMinValidUnixTimeS) {
        ++stats_.dropped_frames;
        return TxAcceptResult::clock_unsynced;
    }

    if (now_unix_s > cmd.expires_at_s) {
        ++stats_.dropped_frames;
        return TxAcceptResult::expired;
    }

    ChildEntry* child = find_child_mut(cmd.target_short_addr);
    if (child != nullptr) {
        if (cmd.path_version < child->path_version) {
            ++stats_.dropped_frames;
            return TxAcceptResult::stale_path_version;
        }
        if (!child->active) {
            if (cmd.kind == TxKind::handover && cmd.path_version > child->path_version) {
                // T1-directed handover towards a standby entry is permitted.
            } else {
                ++stats_.dropped_frames;
                return TxAcceptResult::not_active_child;
            }
        } else {
            if (child->node_id.rfind("n3l_", 0) == 0 && child->node_id != cmd.target_node_id) {
                child->node_id = cmd.target_node_id;
            }
            if (cmd.path_version > child->path_version) {
                child->path_version = cmd.path_version;
                purge_stale_tx_for_child(child->short_addr, child->path_version);
            }
        }
    } else {
        if (cfg_.standby_mode) {
            ++stats_.dropped_frames;
            return TxAcceptResult::not_active_child;
        }
        if (active_child_count() >= cfg_.max_children) {
            ++stats_.dropped_frames;
            return TxAcceptResult::queue_full;
        }
        ChildEntry entry{};
        entry.short_addr = cmd.target_short_addr;
        entry.node_id = cmd.target_node_id;
        entry.active = true;
        entry.path_version = cmd.path_version;
        children_.push_back(std::move(entry));
    }

    for (const auto& existing : tx_queue_) {
        if (existing.tx_id == cmd.tx_id) {
            ++stats_.dropped_frames;
            return TxAcceptResult::duplicate_tx_id;
        }
    }

    if (tx_queue_.size() >= cfg_.max_tx_queue ||
        queued_count_for_child(cmd.target_short_addr) >= cfg_.max_tx_queue_per_child) {
        ++stats_.dropped_frames;
        return TxAcceptResult::queue_full;
    }

    tx_queue_.push_back(std::move(cmd));
    return TxAcceptResult::accepted;
}

bool N3lGateway::register_child(std::uint16_t short_addr, std::string_view node_id, bool active,
                                std::uint32_t path_version) {
    if (!is_valid_unicast_short(short_addr) || !is_valid_n3l_identifier(node_id)) {
        return false;
    }
    if (ChildEntry* existing = find_child_mut(short_addr); existing != nullptr) {
        if (active && !existing->active && active_child_count() >= cfg_.max_children) {
            return false;
        }
        existing->node_id.assign(node_id.begin(), node_id.end());
        existing->active = active;
        if (path_version > existing->path_version) {
            existing->path_version = path_version;
        }
        if (!active) {
            purge_all_tx_for_child(short_addr);
        }
        return true;
    }
    if (active && active_child_count() >= cfg_.max_children) {
        return false;
    }
    ChildEntry entry{};
    entry.short_addr = short_addr;
    entry.node_id.assign(node_id.begin(), node_id.end());
    entry.active = active;
    entry.path_version = path_version;
    children_.push_back(std::move(entry));
    return true;
}

bool N3lGateway::deactivate_child(std::uint16_t short_addr) {
    ChildEntry* existing = find_child_mut(short_addr);
    if (existing == nullptr) {
        return false;
    }
    existing->active = false;
    purge_all_tx_for_child(short_addr);
    return true;
}

const ChildEntry* N3lGateway::find_child(std::uint16_t short_addr) const noexcept {
    for (const auto& c : children_) {
        if (c.short_addr == short_addr) {
            return &c;
        }
    }
    return nullptr;
}

ChildEntry* N3lGateway::find_child_mut(std::uint16_t short_addr) noexcept {
    for (auto& c : children_) {
        if (c.short_addr == short_addr) {
            return &c;
        }
    }
    return nullptr;
}

std::size_t N3lGateway::active_child_count() const noexcept {
    std::size_t n = 0;
    for (const auto& c : children_) {
        if (c.active) ++n;
    }
    return n;
}

std::string N3lGateway::tx_subscribe_topic() const {
    return "gh/v1/" + cfg_.system_id + "/out/gateway/" + cfg_.gateway_id + "/tx";
}

std::string N3lGateway::gw_status_topic() const {
    return "gh/v1/" + cfg_.system_id + "/ingress/gateway/" + cfg_.gateway_id + "/status";
}

std::string N3lGateway::frame_ingress_topic(std::string_view node_id) const {
    std::string topic;
    topic.reserve(cfg_.system_id.size() + cfg_.gateway_id.size() + node_id.size() + 32u);
    topic += "gh/v1/";
    topic += cfg_.system_id;
    topic += "/ingress/gateway/";
    topic += cfg_.gateway_id;
    topic += "/";
    topic += node_id;
    topic += "/frame";
    return topic;
}

bool N3lGateway::build_gw_status_json(std::uint64_t now_ms, std::string& out_json) const {
    GwStatusReport report{};
    report.gateway_id = cfg_.gateway_id;
    report.short_addr = cfg_.local_short_addr;
    report.uptime_s = (now_ms >= boot_ms_) ? ((now_ms - boot_ms_) / 1000ULL) : 0ULL;
    report.accepting_nodes = accepting_nodes_ && radio_healthy_;
    report.mains_powered = cfg_.mains_powered;
    report.radio_healthy = radio_healthy_;
    report.tx_queue_depth = static_cast<std::uint32_t>(tx_queue_.size());
    report.dropped_frames = stats_.dropped_frames;
    report.fw_version = cfg_.fw_version;

    for (const auto& c : children_) {
        if (c.active && report.active_children.size() < kGatewayMaxChildrenLimit) {
            report.active_children.push_back(c.node_id);
        }
    }
    std::sort(report.active_children.begin(), report.active_children.end());
    return serialize_gw_status_json(report, out_json);
}

void N3lGateway::poll_radio(std::uint64_t now_ms) {
    if (!radio_healthy_) {
        return;
    }
    std::array<std::uint8_t, 128> buf{};
    for (int chunk = 0; chunk < 8; ++chunk) {
        const std::size_t n = radio_.read_bytes(buf.data(), buf.size(), 0);
        if (n == 0) {
            break;
        }
        extractor_.push(buf.data(), n);
    }

    std::vector<std::uint8_t> frame;
    for (int i = 0; i < 16 && extractor_.pop_frame(frame); ++i) {
        handle_rx_frame(frame, now_ms);
    }
}

void N3lGateway::handle_rx_frame(const std::vector<std::uint8_t>& frame, std::uint64_t now_ms) {
    FrameHeader hdr{};
    std::uint8_t payload_len = 0;
    if (peek_header(frame.data(), frame.size(), hdr, &payload_len) != WireError::ok ||
        frame.size() != kHeaderSize + std::size_t(payload_len) + kTagSize) {
        ++stats_.dropped_frames;
        return;
    }

    switch (hdr.type) {
        case FrameType::probe_ping:
            handle_probe_ping(frame);
            break;
        case FrameType::handover:
            handle_handover(frame, hdr, now_ms);
            break;
        case FrameType::telem:
        case FrameType::cmd_ack:
            handle_transparent_uplink(frame, hdr, now_ms);
            break;
        case FrameType::cmd_req:
        case FrameType::time_sync:
        case FrameType::probe_pong:
            if (hdr.dst_short != cfg_.local_short_addr) {
                ++stats_.standby_ignored_frames;
            } else {
                ++stats_.dropped_frames;
            }
            break;
    }
}

void N3lGateway::handle_probe_ping(const std::vector<std::uint8_t>& frame) {
    FrameHeader ping_hdr{};
    ProbePingPayload ping_body{};
    if (open_probe_ping(crypto_, cfg_.system_id, cfg_.cluster_link_key, frame.data(), frame.size(),
                        ping_hdr, ping_body) != WireError::ok) {
        ++stats_.dropped_frames;
        return;
    }

    if (ping_hdr.dst_short != kShortBroadcast && ping_hdr.dst_short != cfg_.local_short_addr) {
        ++stats_.standby_ignored_frames;
        return;
    }

    // Strict silence when MQTT is disconnected or gateway is not accepting nodes.
    if (!mqtt_.is_connected() || !accepting_nodes_ || !radio_healthy_) {
        return;
    }

    const ChildEntry* existing = find_child(ping_hdr.src_short);
    const bool already_active = (existing != nullptr && existing->active);
    if (!already_active && active_child_count() >= cfg_.max_children) {
        return;
    }

    // KF-188: A unicast PROBE_PING means the node believes this gateway is its active
    // path. If this gateway rebooted (or is in standby) and no longer holds the child
    // as active in RAM, do NOT spoof kProbePongFlagAccepting; clearing it forces the
    // node into immediate broadcast discovery + HANDOVER re-activation instead of
    // silently blackholing subsequent TELEM/CMD frames.
    const bool unicast_inactive =
        (ping_hdr.dst_short == cfg_.local_short_addr) && !already_active;

    FrameHeader pong_hdr{};
    pong_hdr.type = FrameType::probe_pong;
    pong_hdr.flags = 0;
    pong_hdr.src_short = cfg_.local_short_addr;
    pong_hdr.dst_short = ping_hdr.src_short;
    pong_hdr.key_epoch = ping_hdr.key_epoch;
    pong_hdr.boot_id = ping_hdr.boot_id;
    pong_hdr.seq = ping_hdr.seq;

    ProbePongPayload pong_body{};
    pong_body.path_version = ping_body.path_version;
    pong_body.echo_nonce_u32 = ping_body.nonce_u32;
    pong_body.gw_status_flags = static_cast<std::uint8_t>(
        kProbePongFlagMqttUp | (unicast_inactive ? 0u : kProbePongFlagAccepting) |
        (cfg_.mains_powered ? kProbePongFlagMains : 0u));
    pong_body.load_pct = compute_load_pct();

    std::vector<std::uint8_t> wire;
    if (seal_probe_pong(crypto_, cfg_.system_id, cfg_.cluster_link_key, pong_hdr, pong_body,
                        wire) != WireError::ok) {
        ++stats_.dropped_frames;
        return;
    }

    const auto res = radio_.send_fixed(ping_hdr.src_short, cfg_.channel, wire.data(), wire.size());
    if (res == greenhouse_lora::radio::EwmResult::ok) {
        consecutive_radio_errors_ = 0;
        ++stats_.probe_pongs_sent;
    } else {
        ++stats_.radio_tx_errors;
        ++stats_.dropped_frames;
        if (++consecutive_radio_errors_ >= kConsecutiveRadioErrorThreshold) {
            radio_healthy_ = false;
        }
    }
}

void N3lGateway::handle_handover(const std::vector<std::uint8_t>& frame, const FrameHeader& hdr,
                                 std::uint64_t now_ms) {
    FrameHeader ho_hdr{};
    HandoverPayload ho_body{};
    if (open_handover(crypto_, cfg_.system_id, cfg_.cluster_link_key, frame.data(), frame.size(),
                      ho_hdr, ho_body) != WireError::ok) {
        if (hdr.dst_short == cfg_.local_short_addr) {
            ++stats_.dropped_frames;
        } else {
            ++stats_.standby_ignored_frames;
        }
        return;
    }

    // If handover targets another gateway: remain strictly silent (zero RF, zero MQTT).
    // If it explicitly hands away from this gateway with a newer path_version, silently demote.
    if (ho_hdr.dst_short != cfg_.local_short_addr) {
        if (ho_body.prev_gw_short == cfg_.local_short_addr) {
            if (ChildEntry* existing = find_child_mut(ho_hdr.src_short);
                existing != nullptr && ho_body.new_path_version > existing->path_version) {
                existing->active = false;
                existing->path_version = ho_body.new_path_version;
                purge_all_tx_for_child(existing->short_addr);
            }
        }
        ++stats_.standby_ignored_frames;
        return;
    }

    ChildEntry* existing = find_child_mut(ho_hdr.src_short);
    const std::uint32_t known_pv = existing != nullptr ? existing->path_version : 0u;
    if (ho_body.new_path_version <= known_pv) {
        ++stats_.dropped_frames;
        return;
    }

    const bool was_active = (existing != nullptr && existing->active);
    if (!was_active && active_child_count() >= cfg_.max_children) {
        ++stats_.dropped_frames;
        return;
    }

    std::string node_id;
    if (existing != nullptr) {
        existing->active = true;
        existing->path_version = ho_body.new_path_version;
        existing->last_rx_ms = now_ms;
        node_id = existing->node_id;
    } else {
        ChildEntry entry{};
        entry.short_addr = ho_hdr.src_short;
        entry.node_id = fallback_node_id(ho_hdr.src_short);
        entry.active = true;
        entry.path_version = ho_body.new_path_version;
        entry.last_rx_ms = now_ms;
        node_id = entry.node_id;
        children_.push_back(std::move(entry));
    }

    purge_stale_tx_for_child(ho_hdr.src_short, ho_body.new_path_version);
    ++stats_.handovers_activated;

    // Forward raw HANDOVER frame to T1 via gh.lora.frame/1 so T1 commits new routing state.
    forward_raw_frame(node_id, frame, now_ms);
}

void N3lGateway::handle_transparent_uplink(const std::vector<std::uint8_t>& frame,
                                           const FrameHeader& hdr, std::uint64_t now_ms) {
    // Standby silence enforcement:
    // Forward ONLY if addressed to this gateway AND sender is in this gateway's active child table.
    if (hdr.dst_short != cfg_.local_short_addr) {
        ++stats_.standby_ignored_frames;
        return;
    }

    ChildEntry* child = find_child_mut(hdr.src_short);
    if (child == nullptr || !child->active) {
        ++stats_.standby_ignored_frames;
        return;
    }

    child->last_rx_ms = now_ms;
    // Transparent forward without ever holding or touching node_root_key.
    forward_raw_frame(child->node_id, frame, now_ms);
}

void N3lGateway::forward_raw_frame(const std::string& node_id,
                                   const std::vector<std::uint8_t>& frame, std::uint64_t now_ms) {
    if (!mqtt_.is_connected()) {
        ++stats_.dropped_frames;
        return;
    }

    LoraFrameEnvelope env{};
    env.gateway_id = cfg_.gateway_id;
    env.node_id = node_id;
    env.rx_ts_ms =
        (last_rx_unix_s_ > 0ULL) ? (last_rx_unix_s_ * 1000ULL + (now_ms % 1000ULL)) : now_ms;
    env.rssi_dbm = std::nullopt;
    env.channel = cfg_.channel;
    env.frame = frame;

    std::string payload_json;
    if (!serialize_lora_frame_json(env, payload_json)) {
        ++stats_.dropped_frames;
        return;
    }

    const std::string topic = frame_ingress_topic(node_id);
    if (mqtt_.publish_frame(topic, payload_json)) {
        ++stats_.uplink_forwarded;
    } else {
        ++stats_.dropped_frames;
    }
}

void N3lGateway::drain_tx_queue(std::uint64_t now_unix_s) {
    if (!radio_healthy_ || tx_queue_.empty()) {
        return;
    }

    // Even when MQTT is disconnected, prune expired/stale items so they cannot fire later.
    while (!tx_queue_.empty()) {
        const LoraTxCommand& front = tx_queue_.front();
        if (front.kind == TxKind::cmd_req && now_unix_s < kMinValidUnixTimeS) {
            return;
        }
        if (now_unix_s > front.expires_at_s) {
            tx_queue_.pop_front();
            ++stats_.dropped_frames;
            continue;
        }
        const ChildEntry* child = find_child(front.target_short_addr);
        if (child != nullptr && front.path_version < child->path_version) {
            tx_queue_.pop_front();
            ++stats_.dropped_frames;
            continue;
        }
        if (child != nullptr && !child->active && front.kind != TxKind::handover) {
            tx_queue_.pop_front();
            ++stats_.dropped_frames;
            continue;
        }
        // Stop transmitting while MQTT is disconnected (fail-closed).
        if (!mqtt_.is_connected()) {
            return;
        }

        const LoraTxCommand item = std::move(tx_queue_.front());
        tx_queue_.pop_front();

        const auto res = radio_.send_fixed(item.target_short_addr, item.channel, item.frame.data(),
                                           item.frame.size());
        if (res == greenhouse_lora::radio::EwmResult::ok) {
            consecutive_radio_errors_ = 0;
            ++stats_.tx_sent_frames;
        } else {
            ++stats_.radio_tx_errors;
            ++stats_.dropped_frames;
            if (++consecutive_radio_errors_ >= kConsecutiveRadioErrorThreshold) {
                radio_healthy_ = false;
                return;
            }
        }
    }
}

void N3lGateway::maybe_emit_heartbeat(std::uint64_t now_ms) {
    if (!mqtt_.is_connected()) {
        return;
    }
    if (heartbeat_sent_ && now_ms >= last_heartbeat_ms_ &&
        (now_ms - last_heartbeat_ms_) < cfg_.heartbeat_interval_ms) {
        return;
    }

    std::string json;
    if (!build_gw_status_json(now_ms, json)) {
        return;
    }
    if (mqtt_.publish_gw_status(gw_status_topic(), json)) {
        heartbeat_sent_ = true;
        last_heartbeat_ms_ = now_ms;
        ++stats_.heartbeats_sent;
    }
}

void N3lGateway::purge_stale_tx_for_child(std::uint16_t short_addr, std::uint32_t min_path_version) {
    auto it = tx_queue_.begin();
    while (it != tx_queue_.end()) {
        if (it->target_short_addr == short_addr && it->path_version < min_path_version) {
            it = tx_queue_.erase(it);
            ++stats_.dropped_frames;
        } else {
            ++it;
        }
    }
}

void N3lGateway::purge_all_tx_for_child(std::uint16_t short_addr) {
    auto it = tx_queue_.begin();
    while (it != tx_queue_.end()) {
        if (it->target_short_addr == short_addr) {
            it = tx_queue_.erase(it);
            ++stats_.dropped_frames;
        } else {
            ++it;
        }
    }
}

std::size_t N3lGateway::queued_count_for_child(std::uint16_t short_addr) const noexcept {
    std::size_t n = 0;
    for (const auto& item : tx_queue_) {
        if (item.target_short_addr == short_addr) ++n;
    }
    return n;
}

std::uint8_t N3lGateway::compute_load_pct() const noexcept {
    if (cfg_.max_children == 0) {
        return 100;
    }
    const std::size_t pct = (active_child_count() * 100u) / cfg_.max_children;
    return static_cast<std::uint8_t>(std::min<std::size_t>(pct, 100u));
}

std::string N3lGateway::fallback_node_id(std::uint16_t short_addr) {
    char buf[16]{};
    std::snprintf(buf, sizeof(buf), "n3l_%04x", static_cast<unsigned>(short_addr));
    return std::string(buf);
}

} // namespace greenhouse::n3l

#if defined(ESP_PLATFORM)
#include "esphome/core/log.h"

#ifdef USE_MQTT
#include "esphome/components/mqtt/mqtt_client.h"
#endif

#include <ctime>
#include <driver/gpio.h>
#include <driver/uart.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

namespace esphome::greenhouse_n3l_gateway {
namespace {

static const char* const TAG = "greenhouse_n3l_gateway";

bool parse_hex_key32(const std::string& hex, greenhouse::n3l::Key32& out) {
    if (hex.size() != 64u) {
        return false;
    }
    auto nibble = [](char c) -> int {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return 10 + (c - 'a');
        if (c >= 'A' && c <= 'F') return 10 + (c - 'A');
        return -1;
    };
    greenhouse::n3l::Key32 tmp{};
    for (std::size_t i = 0; i < tmp.size(); ++i) {
        const int hi = nibble(hex[2u * i]);
        const int lo = nibble(hex[2u * i + 1u]);
        if (hi < 0 || lo < 0) return false;
        tmp[i] = static_cast<std::uint8_t>((hi << 4) | lo);
    }
    out = tmp;
    return true;
}

std::uint64_t current_unix_s() {
    const std::time_t t = std::time(nullptr);
    return t > 0 ? static_cast<std::uint64_t>(t) : 0ULL;
}

greenhouse_lora::radio::TxPower dbm_to_tx_power(int dbm) {
    switch (dbm) {
        case 22: return greenhouse_lora::radio::TxPower::dbm22;
        case 17: return greenhouse_lora::radio::TxPower::dbm17;
        case 13: return greenhouse_lora::radio::TxPower::dbm13;
        default: return greenhouse_lora::radio::TxPower::dbm10;
    }
}

} // namespace

class EspIdfEwmPort final : public greenhouse_lora::radio::EwmPort {
public:
    EspIdfEwmPort(int uart_num, int tx_pin, int rx_pin, int m0_pin, int m1_pin, int aux_pin)
        : uart_(static_cast<uart_port_t>(uart_num)),
          m0_(static_cast<gpio_num_t>(m0_pin)),
          m1_(static_cast<gpio_num_t>(m1_pin)),
          aux_(static_cast<gpio_num_t>(aux_pin)) {
        gpio_config_t out_cfg{};
        out_cfg.pin_bit_mask = (1ULL << m0_pin) | (1ULL << m1_pin);
        out_cfg.mode = GPIO_MODE_OUTPUT;
        out_cfg.pull_up_en = GPIO_PULLUP_DISABLE;
        out_cfg.pull_down_en = GPIO_PULLDOWN_DISABLE;
        out_cfg.intr_type = GPIO_INTR_DISABLE;
        gpio_config(&out_cfg);

        gpio_config_t in_cfg{};
        in_cfg.pin_bit_mask = (1ULL << aux_pin);
        in_cfg.mode = GPIO_MODE_INPUT;
        in_cfg.pull_up_en = GPIO_PULLUP_DISABLE;
        in_cfg.pull_down_en = GPIO_PULLDOWN_DISABLE;
        in_cfg.intr_type = GPIO_INTR_DISABLE;
        gpio_config(&in_cfg);

        uart_config_t ucfg{};
        ucfg.baud_rate = 9600;
        ucfg.data_bits = UART_DATA_8_BITS;
        ucfg.parity = UART_PARITY_DISABLE;
        ucfg.stop_bits = UART_STOP_BITS_1;
        ucfg.flow_ctrl = UART_HW_FLOWCTRL_DISABLE;
        ucfg.source_clk = UART_SCLK_DEFAULT;
        uart_driver_install(uart_, 1024, 512, 0, nullptr, 0);
        uart_param_config(uart_, &ucfg);
        uart_set_pin(uart_, tx_pin, rx_pin, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE);
    }

    void set_mode_pins(bool m0, bool m1) override {
        gpio_set_level(m0_, m0 ? 1 : 0);
        gpio_set_level(m1_, m1 ? 1 : 0);
    }

    bool read_aux() override { return gpio_get_level(aux_) != 0; }

    std::uint64_t now_ms() override {
        return static_cast<std::uint64_t>(esp_timer_get_time() / 1000LL);
    }

    void sleep_ms(std::uint32_t ms) override {
        vTaskDelay(pdMS_TO_TICKS(ms == 0 ? 1 : ms));
    }

    bool set_baud(std::uint32_t baud) override {
        if (uart_set_baudrate(uart_, baud) != ESP_OK) return false;
        uart_flush_input(uart_);
        return true;
    }

    std::size_t write(const std::uint8_t* data, std::size_t len) override {
        const int n = uart_write_bytes(uart_, data, len);
        if (n > 0) uart_wait_tx_done(uart_, pdMS_TO_TICKS(200));
        return n > 0 ? static_cast<std::size_t>(n) : 0;
    }

    std::size_t read(std::uint8_t* out, std::size_t max_len, std::uint32_t timeout_ms) override {
        const std::uint64_t deadline = now_ms() + timeout_ms;
        std::size_t got = 0;
        while (got < max_len) {
            const std::uint64_t now = now_ms();
            const std::uint32_t rem =
                now < deadline ? static_cast<std::uint32_t>(deadline - now) : 0;
            const int n = uart_read_bytes(uart_, out + got, max_len - got,
                                          rem == 0 ? 0 : pdMS_TO_TICKS(rem));
            if (n > 0) got += static_cast<std::size_t>(n);
            if (rem == 0 || (timeout_ms == 0 && n <= 0)) break;
        }
        return got;
    }

    void flush_rx() override { uart_flush_input(uart_); }

private:
    uart_port_t uart_;
    gpio_num_t m0_;
    gpio_num_t m1_;
    gpio_num_t aux_;
};

#ifdef USE_MQTT
class EspHomeMqttBridge final : public greenhouse::n3l::MqttBridge {
public:
    void attach_gateway(greenhouse::n3l::N3lGateway* gw) {
        gw_ = gw;
        subscribed_ = false;
        ensure_subscribed();
    }

    void ensure_subscribed() {
        if (subscribed_ || gw_ == nullptr || mqtt::global_mqtt_client == nullptr) {
            return;
        }
        mqtt::global_mqtt_client->subscribe(
            gw_->tx_subscribe_topic(),
            [this](const std::string& /*topic*/, const std::string& payload) {
                if (gw_ != nullptr) {
                    (void) gw_->handle_mqtt_tx(payload, current_unix_s());
                }
            },
            1);
        subscribed_ = true;
    }

    bool is_connected() const override {
        return mqtt::global_mqtt_client != nullptr && mqtt::global_mqtt_client->is_connected();
    }

    bool publish_frame(const std::string& topic, const std::string& payload_json) override {
        if (!is_connected()) return false;
        return mqtt::global_mqtt_client->publish(topic, payload_json, 1, false);
    }

    bool publish_gw_status(const std::string& topic, const std::string& payload_json) override {
        if (!is_connected()) return false;
        return mqtt::global_mqtt_client->publish(topic, payload_json, 1, false);
    }

private:
    greenhouse::n3l::N3lGateway* gw_ = nullptr;
    bool subscribed_ = false;
};
#else
class EspHomeMqttBridge final : public greenhouse::n3l::MqttBridge {
public:
    void attach_gateway(greenhouse::n3l::N3lGateway*) {}
    void ensure_subscribed() {}
    bool is_connected() const override { return false; }
    bool publish_frame(const std::string&, const std::string&) override { return false; }
    bool publish_gw_status(const std::string&, const std::string&) override { return false; }
};
#endif

GreenhouseN3lGatewayComponent::GreenhouseN3lGatewayComponent() = default;
GreenhouseN3lGatewayComponent::~GreenhouseN3lGatewayComponent() = default;

void GreenhouseN3lGatewayComponent::set_identity(const std::string& system_id,
                                                 const std::string& gateway_id,
                                                 const std::string& fw_version) {
    cfg_.system_id = system_id;
    cfg_.gateway_id = gateway_id;
    cfg_.fw_version = fw_version;
}

void GreenhouseN3lGatewayComponent::set_radio_pins(int uart_num, int tx_pin, int rx_pin,
                                                   int m0_pin, int m1_pin, int aux_pin) {
    uart_num_ = uart_num;
    tx_pin_ = tx_pin;
    rx_pin_ = rx_pin;
    m0_pin_ = m0_pin;
    m1_pin_ = m1_pin;
    aux_pin_ = aux_pin;
}

void GreenhouseN3lGatewayComponent::set_radio_params(std::uint16_t local_short_addr,
                                                     std::uint8_t net_id, std::uint8_t channel,
                                                     int tx_power_dbm) {
    cfg_.local_short_addr = local_short_addr;
    cfg_.net_id = net_id;
    cfg_.channel = channel;
    cfg_.tx_power = dbm_to_tx_power(tx_power_dbm);
}

void GreenhouseN3lGatewayComponent::set_gateway_options(bool standby_mode, bool accepting_nodes,
                                                        bool mains_powered,
                                                        std::uint32_t heartbeat_interval_ms,
                                                        std::size_t max_children,
                                                        std::size_t max_tx_queue,
                                                        std::size_t max_tx_queue_per_child) {
    cfg_.standby_mode = standby_mode;
    cfg_.accepting_nodes = accepting_nodes;
    cfg_.mains_powered = mains_powered;
    cfg_.heartbeat_interval_ms = heartbeat_interval_ms;
    cfg_.max_children = max_children;
    cfg_.max_tx_queue = max_tx_queue;
    cfg_.max_tx_queue_per_child = max_tx_queue_per_child;
}

void GreenhouseN3lGatewayComponent::set_cluster_link_key_hex(const std::string& hex) {
    cluster_link_key_hex_ = hex;
}

void GreenhouseN3lGatewayComponent::add_authorized_child(std::uint16_t short_addr,
                                                         const std::string& node_id, bool active,
                                                         std::uint32_t path_version) {
    initial_children_.push_back(InitialChild{short_addr, node_id, active, path_version});
}

float GreenhouseN3lGatewayComponent::get_setup_priority() const {
    return esphome::setup_priority::LATE;
}

void GreenhouseN3lGatewayComponent::setup() {
    if (!parse_hex_key32(cluster_link_key_hex_, cfg_.cluster_link_key)) {
        ESP_LOGE(TAG, "Missing or invalid 64-hex cluster_link_key (fail-closed)");
        this->mark_failed();
        return;
    }
    // Clear raw hex string from RAM once parsed.
    std::fill(cluster_link_key_hex_.begin(), cluster_link_key_hex_.end(), '\0');
    cluster_link_key_hex_.clear();

    port_ = std::make_unique<EspIdfEwmPort>(uart_num_, tx_pin_, rx_pin_, m0_pin_, m1_pin_, aux_pin_);
    radio_ = std::make_unique<greenhouse_lora::radio::Ewm22mDriver>(*port_);
    mqtt_bridge_ = std::make_unique<EspHomeMqttBridge>();
    gateway_ = std::make_unique<greenhouse::n3l::N3lGateway>(
        *radio_, greenhouse::n3l::default_crypto_backend(), *mqtt_bridge_, cfg_);

    if (!gateway_->begin(port_->now_ms())) {
        ESP_LOGE(TAG, "EWM22M Mode 2 C2 config or Mode 0 transition failed (or all-zero key)");
        this->mark_failed();
        return;
    }
    for (const auto& c : initial_children_) {
        const bool child_active = cfg_.standby_mode ? false : c.active;
        if (!gateway_->register_child(c.short_addr, c.node_id, child_active, c.path_version)) {
            ESP_LOGW(TAG, "Failed to register authorized child short=0x%04x node=%s",
                     static_cast<unsigned>(c.short_addr), c.node_id.c_str());
        }
    }
    mqtt_bridge_->attach_gateway(gateway_.get());
    ESP_LOGI(TAG, "N3-L gateway ready: gw=%s short=0x%04x ch=%u standby=%s",
             cfg_.gateway_id.c_str(), static_cast<unsigned>(cfg_.local_short_addr),
             static_cast<unsigned>(cfg_.channel), cfg_.standby_mode ? "true" : "false");
}

void GreenhouseN3lGatewayComponent::loop() {
    if (gateway_ == nullptr || port_ == nullptr) {
        return;
    }
    if (mqtt_bridge_ != nullptr) {
        mqtt_bridge_->ensure_subscribed();
    }
    gateway_->tick(port_->now_ms(), current_unix_s());
}

void GreenhouseN3lGatewayComponent::dump_config() {
    ESP_LOGCONFIG(TAG, "Greenhouse N3-L Gateway:");
    ESP_LOGCONFIG(TAG, "  System ID: %s", cfg_.system_id.c_str());
    ESP_LOGCONFIG(TAG, "  Gateway ID: %s", cfg_.gateway_id.c_str());
    ESP_LOGCONFIG(TAG, "  Short Addr: 0x%04x  Net ID: 0x%02x  Channel: %u",
                  static_cast<unsigned>(cfg_.local_short_addr),
                  static_cast<unsigned>(cfg_.net_id), static_cast<unsigned>(cfg_.channel));
    ESP_LOGCONFIG(TAG, "  UART%d TX=GPIO%d RX=GPIO%d M0=GPIO%d M1=GPIO%d AUX=GPIO%d", uart_num_,
                  tx_pin_, rx_pin_, m0_pin_, m1_pin_, aux_pin_);
    ESP_LOGCONFIG(TAG, "  Standby: %s  Accepting: %s  Mains: %s",
                  cfg_.standby_mode ? "true" : "false", cfg_.accepting_nodes ? "true" : "false",
                  cfg_.mains_powered ? "true" : "false");
}

} // namespace esphome::greenhouse_n3l_gateway
#endif // defined(ESP_PLATFORM)
