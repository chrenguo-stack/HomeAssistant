#include "n3l_wire.h"

#include <algorithm>
#include <cstring>

namespace greenhouse::n3l {
namespace {

void put_be16(std::vector<std::uint8_t>& out, std::uint16_t v) {
    out.push_back(static_cast<std::uint8_t>((v >> 8u) & 0xFFu));
    out.push_back(static_cast<std::uint8_t>(v & 0xFFu));
}

void put_be32(std::vector<std::uint8_t>& out, std::uint32_t v) {
    out.push_back(static_cast<std::uint8_t>((v >> 24u) & 0xFFu));
    out.push_back(static_cast<std::uint8_t>((v >> 16u) & 0xFFu));
    out.push_back(static_cast<std::uint8_t>((v >> 8u) & 0xFFu));
    out.push_back(static_cast<std::uint8_t>(v & 0xFFu));
}

void put_be64(std::vector<std::uint8_t>& out, std::uint64_t v) {
    for (int i = 7; i >= 0; --i) {
        out.push_back(static_cast<std::uint8_t>((v >> (8u * static_cast<unsigned>(i))) & 0xFFu));
    }
}

std::uint16_t get_be16(const std::uint8_t* p) noexcept {
    return static_cast<std::uint16_t>((std::uint16_t(p[0]) << 8u) | std::uint16_t(p[1]));
}

std::uint32_t get_be32(const std::uint8_t* p) noexcept {
    return (std::uint32_t(p[0]) << 24u) | (std::uint32_t(p[1]) << 16u) |
           (std::uint32_t(p[2]) << 8u) | std::uint32_t(p[3]);
}

std::uint64_t get_be64(const std::uint8_t* p) noexcept {
    std::uint64_t v = 0;
    for (int i = 0; i < 8; ++i) {
        v = (v << 8u) | std::uint64_t(p[i]);
    }
    return v;
}

bool valid_system_id(std::string_view sid) noexcept {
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

bool valid_frame_type_byte(std::uint8_t raw) noexcept {
    return raw >= static_cast<std::uint8_t>(FrameType::telem) &&
           raw <= static_cast<std::uint8_t>(FrameType::handover);
}

WireError validate_header_for_type(const FrameHeader& h, FrameType expected) noexcept {
    if (h.type != expected) {
        return WireError::frame_type;
    }
    if (expected == FrameType::telem) {
        if ((h.flags & static_cast<std::uint8_t>(~(kTelemFlagClockValid | kTelemFlagMainsPowered))) != 0) {
            return WireError::flags;
        }
    } else if (h.flags != 0) {
        return WireError::flags;
    }
    if (!is_valid_unicast_short(h.src_short)) {
        return WireError::address;
    }
    if (expected == FrameType::probe_ping) {
        if (!is_valid_unicast_short(h.dst_short) && h.dst_short != kShortBroadcast) {
            return WireError::address;
        }
    } else if (!is_valid_unicast_short(h.dst_short)) {
        return WireError::address;
    }
    if (h.key_epoch == 0 || h.boot_id == 0) {
        return WireError::invalid_arg;
    }
    if ((expected == FrameType::cmd_req || expected == FrameType::cmd_ack ||
         expected == FrameType::time_sync) &&
        h.seq == 0) {
        return WireError::invalid_arg;
    }
    return WireError::ok;
}

void encode_header(const FrameHeader& h, std::uint8_t payload_len,
                   std::array<std::uint8_t, kHeaderSize>& out) noexcept {
    out[0] = kWireMagic0;
    out[1] = kWireMagic1;
    out[2] = kWireVersion;
    out[3] = static_cast<std::uint8_t>(h.type);
    out[4] = h.flags;
    out[5] = payload_len;
    out[6] = static_cast<std::uint8_t>((h.src_short >> 8u) & 0xFFu);
    out[7] = static_cast<std::uint8_t>(h.src_short & 0xFFu);
    out[8] = static_cast<std::uint8_t>((h.dst_short >> 8u) & 0xFFu);
    out[9] = static_cast<std::uint8_t>(h.dst_short & 0xFFu);
    out[10] = static_cast<std::uint8_t>((h.key_epoch >> 8u) & 0xFFu);
    out[11] = static_cast<std::uint8_t>(h.key_epoch & 0xFFu);
    out[12] = static_cast<std::uint8_t>((h.boot_id >> 24u) & 0xFFu);
    out[13] = static_cast<std::uint8_t>((h.boot_id >> 16u) & 0xFFu);
    out[14] = static_cast<std::uint8_t>((h.boot_id >> 8u) & 0xFFu);
    out[15] = static_cast<std::uint8_t>(h.boot_id & 0xFFu);
    out[16] = static_cast<std::uint8_t>((h.seq >> 24u) & 0xFFu);
    out[17] = static_cast<std::uint8_t>((h.seq >> 16u) & 0xFFu);
    out[18] = static_cast<std::uint8_t>((h.seq >> 8u) & 0xFFu);
    out[19] = static_cast<std::uint8_t>(h.seq & 0xFFu);
}

Nonce12 build_gcm_nonce(const FrameHeader& h) noexcept {
    Nonce12 n{};
    n[0] = static_cast<std::uint8_t>(h.type);
    n[1] = 0x00;
    n[2] = static_cast<std::uint8_t>((h.key_epoch >> 8u) & 0xFFu);
    n[3] = static_cast<std::uint8_t>(h.key_epoch & 0xFFu);
    n[4] = static_cast<std::uint8_t>((h.boot_id >> 24u) & 0xFFu);
    n[5] = static_cast<std::uint8_t>((h.boot_id >> 16u) & 0xFFu);
    n[6] = static_cast<std::uint8_t>((h.boot_id >> 8u) & 0xFFu);
    n[7] = static_cast<std::uint8_t>(h.boot_id & 0xFFu);
    n[8] = static_cast<std::uint8_t>((h.seq >> 24u) & 0xFFu);
    n[9] = static_cast<std::uint8_t>((h.seq >> 16u) & 0xFFu);
    n[10] = static_cast<std::uint8_t>((h.seq >> 8u) & 0xFFu);
    n[11] = static_cast<std::uint8_t>(h.seq & 0xFFu);
    return n;
}

WireError seal_gcm_frame(const CryptoBackend& crypto, std::string_view system_id,
                         const Key32& root_key, std::string_view purpose,
                         std::uint16_t scope_short, const FrameHeader& header,
                         const std::vector<std::uint8_t>& plaintext,
                         std::vector<std::uint8_t>& out_frame) {
    if (plaintext.size() > kMaxPayloadSize) {
        return WireError::bounds;
    }
    Key32 subkey{};
    const WireError kd =
        derive_subkey(crypto, root_key, purpose, system_id, scope_short, header.key_epoch, subkey);
    if (kd != WireError::ok) {
        return kd;
    }
    std::array<std::uint8_t, kHeaderSize> hdr_bytes{};
    encode_header(header, static_cast<std::uint8_t>(plaintext.size()), hdr_bytes);
    const Nonce12 nonce = build_gcm_nonce(header);
    std::vector<std::uint8_t> ciphertext;
    Tag16 tag{};
    if (!crypto.aes256_gcm_encrypt(subkey, nonce, hdr_bytes.data(), hdr_bytes.size(),
                                   plaintext.data(), plaintext.size(), ciphertext, tag)) {
        return WireError::auth;
    }
    std::vector<std::uint8_t> frame;
    frame.reserve(kHeaderSize + ciphertext.size() + kTagSize);
    frame.insert(frame.end(), hdr_bytes.begin(), hdr_bytes.end());
    frame.insert(frame.end(), ciphertext.begin(), ciphertext.end());
    frame.insert(frame.end(), tag.begin(), tag.end());
    out_frame = std::move(frame);
    return WireError::ok;
}

WireError open_gcm_frame(const CryptoBackend& crypto, std::string_view system_id,
                         const Key32& root_key, std::string_view purpose, FrameType expected,
                         bool scope_is_src, const std::uint8_t* frame, std::size_t len,
                         FrameHeader& out_header, std::vector<std::uint8_t>& out_plaintext) {
    FrameHeader h{};
    std::uint8_t payload_len = 0;
    const WireError pe = peek_header(frame, len, h, &payload_len);
    if (pe != WireError::ok) {
        return pe;
    }
    if (len != kHeaderSize + std::size_t(payload_len) + kTagSize) {
        return WireError::length;
    }
    const WireError vh = validate_header_for_type(h, expected);
    if (vh != WireError::ok) {
        return vh;
    }
    const std::uint16_t scope = scope_is_src ? h.src_short : h.dst_short;
    Key32 subkey{};
    const WireError kd =
        derive_subkey(crypto, root_key, purpose, system_id, scope, h.key_epoch, subkey);
    if (kd != WireError::ok) {
        return kd;
    }
    const Nonce12 nonce = build_gcm_nonce(h);
    Tag16 tag{};
    std::memcpy(tag.data(), frame + kHeaderSize + payload_len, kTagSize);
    std::vector<std::uint8_t> plain;
    if (!crypto.aes256_gcm_decrypt(subkey, nonce, frame, kHeaderSize, frame + kHeaderSize,
                                   payload_len, tag, plain)) {
        return WireError::auth;
    }
    out_header = h;
    out_plaintext = std::move(plain);
    return WireError::ok;
}

WireError seal_hmac_frame(const CryptoBackend& crypto, std::string_view system_id,
                          const Key32& root_key, std::string_view purpose,
                          std::uint16_t scope_short, const FrameHeader& header,
                          const std::vector<std::uint8_t>& payload,
                          std::vector<std::uint8_t>& out_frame) {
    if (payload.size() > kMaxPayloadSize) {
        return WireError::bounds;
    }
    Key32 subkey{};
    const WireError kd =
        derive_subkey(crypto, root_key, purpose, system_id, scope_short, header.key_epoch, subkey);
    if (kd != WireError::ok) {
        return kd;
    }
    std::array<std::uint8_t, kHeaderSize> hdr_bytes{};
    encode_header(header, static_cast<std::uint8_t>(payload.size()), hdr_bytes);
    std::vector<std::uint8_t> frame;
    frame.reserve(kHeaderSize + payload.size() + kTagSize);
    frame.insert(frame.end(), hdr_bytes.begin(), hdr_bytes.end());
    frame.insert(frame.end(), payload.begin(), payload.end());
    Key32 mac{};
    if (!crypto.hmac_sha256(subkey, frame.data(), frame.size(), mac)) {
        return WireError::auth;
    }
    frame.insert(frame.end(), mac.begin(), mac.begin() + kTagSize);
    out_frame = std::move(frame);
    return WireError::ok;
}

WireError open_hmac_frame(const CryptoBackend& crypto, std::string_view system_id,
                          const Key32& root_key, std::string_view purpose, FrameType expected,
                          std::uint16_t fixed_scope, bool scope_is_dst, const std::uint8_t* frame,
                          std::size_t len, FrameHeader& out_header,
                          std::vector<std::uint8_t>& out_payload) {
    FrameHeader h{};
    std::uint8_t payload_len = 0;
    const WireError pe = peek_header(frame, len, h, &payload_len);
    if (pe != WireError::ok) {
        return pe;
    }
    if (len != kHeaderSize + std::size_t(payload_len) + kTagSize) {
        return WireError::length;
    }
    const WireError vh = validate_header_for_type(h, expected);
    if (vh != WireError::ok) {
        return vh;
    }
    const std::uint16_t scope = scope_is_dst ? h.dst_short : fixed_scope;
    Key32 subkey{};
    const WireError kd =
        derive_subkey(crypto, root_key, purpose, system_id, scope, h.key_epoch, subkey);
    if (kd != WireError::ok) {
        return kd;
    }
    Key32 expected_mac{};
    if (!crypto.hmac_sha256(subkey, frame, kHeaderSize + payload_len, expected_mac)) {
        return WireError::auth;
    }
    if (!constant_time_eq(expected_mac.data(), frame + kHeaderSize + payload_len, kTagSize)) {
        return WireError::auth;
    }
    out_header = h;
    out_payload.assign(frame + kHeaderSize, frame + kHeaderSize + payload_len);
    return WireError::ok;
}

} // namespace

bool is_valid_unicast_short(std::uint16_t addr) noexcept {
    return addr >= 0x0001u && addr <= 0xFFFEu;
}

WireError derive_subkey(const CryptoBackend& crypto, const Key32& root_key,
                        std::string_view purpose, std::string_view system_id,
                        std::uint16_t scope_short, std::uint16_t key_epoch, Key32& out_subkey) {
    if (purpose.empty() || !valid_system_id(system_id) || key_epoch == 0) {
        return WireError::invalid_arg;
    }
    std::vector<std::uint8_t> info;
    info.reserve(7 + purpose.size() + 1 + system_id.size() + 1 + 4);
    const char prefix[] = "N3L-V1|";
    info.insert(info.end(), prefix, prefix + 7);
    info.insert(info.end(), purpose.begin(), purpose.end());
    info.push_back('|');
    info.insert(info.end(), system_id.begin(), system_id.end());
    info.push_back('|');
    put_be16(info, scope_short);
    put_be16(info, key_epoch);
    if (!crypto.hmac_sha256(root_key, info.data(), info.size(), out_subkey)) {
        return WireError::auth;
    }
    return WireError::ok;
}

WireError peek_header(const std::uint8_t* frame, std::size_t len, FrameHeader& out,
                      std::uint8_t* out_payload_len) noexcept {
    if (frame == nullptr || len < kHeaderSize + kTagSize || len > kMaxFrameSize) {
        return WireError::length;
    }
    if (frame[0] != kWireMagic0 || frame[1] != kWireMagic1) {
        return WireError::magic;
    }
    if (frame[2] != kWireVersion) {
        return WireError::version;
    }
    if (!valid_frame_type_byte(frame[3])) {
        return WireError::frame_type;
    }
    const std::uint8_t payload_len = frame[5];
    if (payload_len > kMaxPayloadSize) {
        return WireError::bounds;
    }
    FrameHeader parsed{};
    parsed.type = static_cast<FrameType>(frame[3]);
    parsed.flags = frame[4];
    parsed.src_short = get_be16(frame + 6);
    parsed.dst_short = get_be16(frame + 8);
    parsed.key_epoch = get_be16(frame + 10);
    parsed.boot_id = get_be32(frame + 12);
    parsed.seq = get_be32(frame + 16);
    out = parsed;
    if (out_payload_len != nullptr) {
        *out_payload_len = payload_len;
    }
    return WireError::ok;
}

WireError seal_telem(const CryptoBackend& crypto, std::string_view system_id,
                     const Key32& node_root_key, const FrameHeader& header,
                     const TelemPayload& body, std::vector<std::uint8_t>& out_frame) {
    const WireError vh = validate_header_for_type(header, FrameType::telem);
    if (vh != WireError::ok) {
        return vh;
    }
    const bool clock_valid = (header.flags & kTelemFlagClockValid) != 0;
    if (!clock_valid && body.sampled_unix_s != 0) {
        return WireError::payload;
    }
    if (body.battery_pct > 100 && body.battery_pct != 255) {
        return WireError::payload;
    }
    std::uint16_t mask = 0;
    std::vector<MetricValue> sorted = body.metrics;
    std::sort(sorted.begin(), sorted.end(),
              [](const MetricValue& a, const MetricValue& b) { return a.bit < b.bit; });
    for (std::size_t i = 0; i < sorted.size(); ++i) {
        const auto& m = sorted[i];
        if (m.bit > 6 || (i > 0 && sorted[i - 1].bit == m.bit)) {
            return WireError::payload;
        }
        const auto q = static_cast<std::uint8_t>(m.quality);
        if (q > static_cast<std::uint8_t>(QualityCode::not_present)) {
            return WireError::payload;
        }
        if (q != 0 && m.raw != 0) {
            return WireError::payload;
        }
        mask = static_cast<std::uint16_t>(mask | (1u << m.bit));
    }
    std::vector<std::uint8_t> plain;
    plain.reserve(13 + sorted.size() * 5);
    put_be32(plain, body.uptime_s);
    put_be32(plain, body.sampled_unix_s);
    put_be16(plain, body.vbat_mv);
    plain.push_back(body.battery_pct);
    put_be16(plain, mask);
    for (const auto& m : sorted) {
        plain.push_back(static_cast<std::uint8_t>(m.quality));
        put_be32(plain, static_cast<std::uint32_t>(m.raw));
    }
    return seal_gcm_frame(crypto, system_id, node_root_key, "telem", header.src_short, header,
                          plain, out_frame);
}

WireError open_telem(const CryptoBackend& crypto, std::string_view system_id,
                     const Key32& node_root_key, const std::uint8_t* frame, std::size_t len,
                     FrameHeader& out_header, TelemPayload& out_body) {
    FrameHeader h{};
    std::vector<std::uint8_t> plain;
    const WireError rc = open_gcm_frame(crypto, system_id, node_root_key, "telem", FrameType::telem,
                                        true, frame, len, h, plain);
    if (rc != WireError::ok) {
        return rc;
    }
    if (plain.size() < 13) {
        return WireError::payload;
    }
    TelemPayload body{};
    body.uptime_s = get_be32(plain.data());
    body.sampled_unix_s = get_be32(plain.data() + 4);
    body.vbat_mv = get_be16(plain.data() + 8);
    body.battery_pct = plain[10];
    const std::uint16_t mask = get_be16(plain.data() + 11);
    const bool clock_valid = (h.flags & kTelemFlagClockValid) != 0;
    if ((!clock_valid && body.sampled_unix_s != 0) ||
        (body.battery_pct > 100 && body.battery_pct != 255) ||
        (mask & static_cast<std::uint16_t>(~kTelemValidMetricMask)) != 0) {
        return WireError::payload;
    }
    std::size_t count = 0;
    for (std::uint8_t b = 0; b <= 6; ++b) {
        if ((mask & (1u << b)) != 0) {
            ++count;
        }
    }
    if (plain.size() != 13 + count * 5) {
        return WireError::payload;
    }
    std::size_t offset = 13;
    body.metrics.reserve(count);
    for (std::uint8_t b = 0; b <= 6; ++b) {
        if ((mask & (1u << b)) == 0) {
            continue;
        }
        const std::uint8_t q = plain[offset];
        const auto raw = static_cast<std::int32_t>(get_be32(plain.data() + offset + 1));
        offset += 5;
        if (q > static_cast<std::uint8_t>(QualityCode::not_present) || (q != 0 && raw != 0)) {
            return WireError::payload;
        }
        body.metrics.push_back(MetricValue{b, static_cast<QualityCode>(q), raw});
    }
    out_header = h;
    out_body = std::move(body);
    return WireError::ok;
}

WireError seal_cmd_req(const CryptoBackend& crypto, std::string_view system_id,
                       const Key32& node_root_key, const FrameHeader& header,
                       const CmdReqPayload& body, std::vector<std::uint8_t>& out_frame) {
    const WireError vh = validate_header_for_type(header, FrameType::cmd_req);
    if (vh != WireError::ok) {
        return vh;
    }
    if (body.path_version == 0 || body.expires_unix_s <= body.issued_unix_s ||
        (body.expires_unix_s - body.issued_unix_s) > kMaxCommandWindowS || body.args.size() > 32) {
        return WireError::payload;
    }
    std::vector<std::uint8_t> plain;
    plain.reserve(15 + body.args.size());
    put_be32(plain, body.path_version);
    put_be32(plain, body.issued_unix_s);
    put_be32(plain, body.expires_unix_s);
    put_be16(plain, body.action_code);
    plain.push_back(static_cast<std::uint8_t>(body.args.size()));
    plain.insert(plain.end(), body.args.begin(), body.args.end());
    return seal_gcm_frame(crypto, system_id, node_root_key, "cmd_req", header.dst_short, header,
                          plain, out_frame);
}

WireError open_cmd_req(const CryptoBackend& crypto, std::string_view system_id,
                       const Key32& node_root_key, const std::uint8_t* frame, std::size_t len,
                       FrameHeader& out_header, CmdReqPayload& out_body) {
    FrameHeader h{};
    std::vector<std::uint8_t> plain;
    const WireError rc = open_gcm_frame(crypto, system_id, node_root_key, "cmd_req",
                                        FrameType::cmd_req, false, frame, len, h, plain);
    if (rc != WireError::ok) {
        return rc;
    }
    if (plain.size() < 15) {
        return WireError::payload;
    }
    CmdReqPayload body{};
    body.path_version = get_be32(plain.data());
    body.issued_unix_s = get_be32(plain.data() + 4);
    body.expires_unix_s = get_be32(plain.data() + 8);
    body.action_code = get_be16(plain.data() + 12);
    const std::uint8_t arg_len = plain[14];
    if (body.path_version == 0 || body.expires_unix_s <= body.issued_unix_s ||
        (body.expires_unix_s - body.issued_unix_s) > kMaxCommandWindowS || arg_len > 32 ||
        plain.size() != 15u + arg_len) {
        return WireError::payload;
    }
    body.args.assign(plain.begin() + 15, plain.end());
    out_header = h;
    out_body = std::move(body);
    return WireError::ok;
}

WireError seal_cmd_ack(const CryptoBackend& crypto, std::string_view system_id,
                       const Key32& node_root_key, const FrameHeader& header,
                       const CmdAckPayload& body, std::vector<std::uint8_t>& out_frame) {
    const WireError vh = validate_header_for_type(header, FrameType::cmd_ack);
    if (vh != WireError::ok) {
        return vh;
    }
    if (body.path_version == 0 ||
        static_cast<std::uint8_t>(body.status) > static_cast<std::uint8_t>(CmdStatusCode::exec_failed)) {
        return WireError::payload;
    }
    std::vector<std::uint8_t> plain;
    plain.reserve(17);
    put_be32(plain, body.path_version);
    plain.push_back(static_cast<std::uint8_t>(body.status));
    put_be32(plain, body.executed_unix_s);
    put_be32(plain, body.cmd_high_water);
    put_be32(plain, body.effect_count);
    return seal_gcm_frame(crypto, system_id, node_root_key, "cmd_ack", header.src_short, header,
                          plain, out_frame);
}

WireError open_cmd_ack(const CryptoBackend& crypto, std::string_view system_id,
                       const Key32& node_root_key, const std::uint8_t* frame, std::size_t len,
                       FrameHeader& out_header, CmdAckPayload& out_body) {
    FrameHeader h{};
    std::vector<std::uint8_t> plain;
    const WireError rc = open_gcm_frame(crypto, system_id, node_root_key, "cmd_ack",
                                        FrameType::cmd_ack, true, frame, len, h, plain);
    if (rc != WireError::ok) {
        return rc;
    }
    if (plain.size() != 17) {
        return WireError::payload;
    }
    CmdAckPayload body{};
    body.path_version = get_be32(plain.data());
    const std::uint8_t st = plain[4];
    body.executed_unix_s = get_be32(plain.data() + 5);
    body.cmd_high_water = get_be32(plain.data() + 9);
    body.effect_count = get_be32(plain.data() + 13);
    if (body.path_version == 0 || st > static_cast<std::uint8_t>(CmdStatusCode::exec_failed)) {
        return WireError::payload;
    }
    body.status = static_cast<CmdStatusCode>(st);
    out_header = h;
    out_body = body;
    return WireError::ok;
}

WireError seal_time_sync(const CryptoBackend& crypto, std::string_view system_id,
                         const Key32& node_root_key, const FrameHeader& header,
                         const TimeSyncPayload& body, std::vector<std::uint8_t>& out_frame) {
    const WireError vh = validate_header_for_type(header, FrameType::time_sync);
    if (vh != WireError::ok) {
        return vh;
    }
    if (body.path_version == 0 || body.error_s > kMaxTimeSyncErrorS ||
        body.unix_s < body.error_s || body.max_age_s < kMinTimeSyncAgeS ||
        body.max_age_s > kMaxTimeSyncAgeS) {
        return WireError::payload;
    }
    std::vector<std::uint8_t> payload;
    payload.reserve(18);
    put_be32(payload, body.path_version);
    put_be64(payload, body.unix_s);
    put_be16(payload, body.error_s);
    put_be32(payload, body.max_age_s);
    return seal_hmac_frame(crypto, system_id, node_root_key, "ts1", header.dst_short, header,
                           payload, out_frame);
}

WireError open_time_sync(const CryptoBackend& crypto, std::string_view system_id,
                         const Key32& node_root_key, const std::uint8_t* frame, std::size_t len,
                         FrameHeader& out_header, TimeSyncPayload& out_body) {
    FrameHeader h{};
    std::vector<std::uint8_t> payload;
    const WireError rc = open_hmac_frame(crypto, system_id, node_root_key, "ts1",
                                         FrameType::time_sync, 0, true, frame, len, h, payload);
    if (rc != WireError::ok) {
        return rc;
    }
    if (payload.size() != 18) {
        return WireError::payload;
    }
    TimeSyncPayload body{};
    body.path_version = get_be32(payload.data());
    body.unix_s = get_be64(payload.data() + 4);
    body.error_s = get_be16(payload.data() + 12);
    body.max_age_s = get_be32(payload.data() + 14);
    if (body.path_version == 0 || body.error_s > kMaxTimeSyncErrorS ||
        body.unix_s < body.error_s || body.max_age_s < kMinTimeSyncAgeS ||
        body.max_age_s > kMaxTimeSyncAgeS) {
        return WireError::payload;
    }
    out_header = h;
    out_body = body;
    return WireError::ok;
}

WireError seal_probe_ping(const CryptoBackend& crypto, std::string_view system_id,
                          const Key32& cluster_link_key, const FrameHeader& header,
                          const ProbePingPayload& body, std::vector<std::uint8_t>& out_frame) {
    const WireError vh = validate_header_for_type(header, FrameType::probe_ping);
    if (vh != WireError::ok) {
        return vh;
    }
    const auto rc = static_cast<std::uint8_t>(body.role);
    if (rc < static_cast<std::uint8_t>(NodeRoleCode::sensor_battery) ||
        rc > static_cast<std::uint8_t>(NodeRoleCode::mixed_mains)) {
        return WireError::payload;
    }
    std::vector<std::uint8_t> payload;
    payload.reserve(9);
    put_be32(payload, body.path_version);
    put_be32(payload, body.nonce_u32);
    payload.push_back(rc);
    return seal_hmac_frame(crypto, system_id, cluster_link_key, "link", 0x0000, header, payload,
                           out_frame);
}

WireError open_probe_ping(const CryptoBackend& crypto, std::string_view system_id,
                          const Key32& cluster_link_key, const std::uint8_t* frame, std::size_t len,
                          FrameHeader& out_header, ProbePingPayload& out_body) {
    FrameHeader h{};
    std::vector<std::uint8_t> payload;
    const WireError rc = open_hmac_frame(crypto, system_id, cluster_link_key, "link",
                                         FrameType::probe_ping, 0x0000, false, frame, len, h,
                                         payload);
    if (rc != WireError::ok) {
        return rc;
    }
    if (payload.size() != 9) {
        return WireError::payload;
    }
    const std::uint8_t role_b = payload[8];
    if (role_b < static_cast<std::uint8_t>(NodeRoleCode::sensor_battery) ||
        role_b > static_cast<std::uint8_t>(NodeRoleCode::mixed_mains)) {
        return WireError::payload;
    }
    out_header = h;
    out_body = ProbePingPayload{get_be32(payload.data()), get_be32(payload.data() + 4),
                                static_cast<NodeRoleCode>(role_b)};
    return WireError::ok;
}

WireError seal_probe_pong(const CryptoBackend& crypto, std::string_view system_id,
                          const Key32& cluster_link_key, const FrameHeader& header,
                          const ProbePongPayload& body, std::vector<std::uint8_t>& out_frame) {
    const WireError vh = validate_header_for_type(header, FrameType::probe_pong);
    if (vh != WireError::ok) {
        return vh;
    }
    if (body.load_pct > 100 || (body.gw_status_flags & 0xF8u) != 0) {
        return WireError::payload;
    }
    std::vector<std::uint8_t> payload;
    payload.reserve(10);
    put_be32(payload, body.path_version);
    put_be32(payload, body.echo_nonce_u32);
    payload.push_back(body.gw_status_flags);
    payload.push_back(body.load_pct);
    return seal_hmac_frame(crypto, system_id, cluster_link_key, "link", 0x0000, header, payload,
                           out_frame);
}

WireError open_probe_pong(const CryptoBackend& crypto, std::string_view system_id,
                          const Key32& cluster_link_key, const std::uint8_t* frame, std::size_t len,
                          FrameHeader& out_header, ProbePongPayload& out_body) {
    FrameHeader h{};
    std::vector<std::uint8_t> payload;
    const WireError rc = open_hmac_frame(crypto, system_id, cluster_link_key, "link",
                                         FrameType::probe_pong, 0x0000, false, frame, len, h,
                                         payload);
    if (rc != WireError::ok) {
        return rc;
    }
    if (payload.size() != 10 || payload[9] > 100 || (payload[8] & 0xF8u) != 0) {
        return WireError::payload;
    }
    out_header = h;
    out_body = ProbePongPayload{get_be32(payload.data()), get_be32(payload.data() + 4), payload[8],
                                payload[9]};
    return WireError::ok;
}

WireError seal_handover(const CryptoBackend& crypto, std::string_view system_id,
                        const Key32& cluster_link_key, const FrameHeader& header,
                        const HandoverPayload& body, std::vector<std::uint8_t>& out_frame) {
    const WireError vh = validate_header_for_type(header, FrameType::handover);
    if (vh != WireError::ok) {
        return vh;
    }
    const auto r = static_cast<std::uint8_t>(body.reason);
    if (body.new_path_version == 0 ||
        (body.prev_gw_short != kShortUnbound && !is_valid_unicast_short(body.prev_gw_short)) ||
        r < static_cast<std::uint8_t>(HandoverReason::initial_bind) ||
        r > static_cast<std::uint8_t>(HandoverReason::t1_directed)) {
        return WireError::payload;
    }
    std::vector<std::uint8_t> payload;
    payload.reserve(7);
    put_be32(payload, body.new_path_version);
    put_be16(payload, body.prev_gw_short);
    payload.push_back(r);
    return seal_hmac_frame(crypto, system_id, cluster_link_key, "link", 0x0000, header, payload,
                           out_frame);
}

WireError open_handover(const CryptoBackend& crypto, std::string_view system_id,
                        const Key32& cluster_link_key, const std::uint8_t* frame, std::size_t len,
                        FrameHeader& out_header, HandoverPayload& out_body) {
    FrameHeader h{};
    std::vector<std::uint8_t> payload;
    const WireError rc = open_hmac_frame(crypto, system_id, cluster_link_key, "link",
                                         FrameType::handover, 0x0000, false, frame, len, h,
                                         payload);
    if (rc != WireError::ok) {
        return rc;
    }
    if (payload.size() != 7) {
        return WireError::payload;
    }
    const std::uint32_t new_pv = get_be32(payload.data());
    const std::uint16_t prev_gw = get_be16(payload.data() + 4);
    const std::uint8_t reason_b = payload[6];
    if (new_pv == 0 || (prev_gw != kShortUnbound && !is_valid_unicast_short(prev_gw)) ||
        reason_b < static_cast<std::uint8_t>(HandoverReason::initial_bind) ||
        reason_b > static_cast<std::uint8_t>(HandoverReason::t1_directed)) {
        return WireError::payload;
    }
    out_header = h;
    out_body = HandoverPayload{new_pv, prev_gw, static_cast<HandoverReason>(reason_b)};
    return WireError::ok;
}

StreamFrameExtractor::StreamFrameExtractor(std::size_t max_buffer) noexcept
    : max_buffer_(max_buffer < kMaxFrameSize ? kMaxFrameSize : max_buffer) {}

void StreamFrameExtractor::push(const std::uint8_t* data, std::size_t len) {
    if (data == nullptr || len == 0) {
        return;
    }
    if (len >= max_buffer_) {
        discarded_ += static_cast<std::uint32_t>(buf_.size() + (len - max_buffer_));
        buf_.assign(data + (len - max_buffer_), data + len);
        return;
    }
    if (buf_.size() + len > max_buffer_) {
        const std::size_t drop = (buf_.size() + len) - max_buffer_;
        buf_.erase(buf_.begin(), buf_.begin() + static_cast<std::ptrdiff_t>(drop));
        discarded_ += static_cast<std::uint32_t>(drop);
    }
    buf_.insert(buf_.end(), data, data + len);
}

bool StreamFrameExtractor::pop_frame(std::vector<std::uint8_t>& out_frame) {
    while (buf_.size() >= 6) {
        if (buf_[0] != kWireMagic0 || buf_[1] != kWireMagic1) {
            buf_.erase(buf_.begin());
            ++discarded_;
            continue;
        }
        const std::uint8_t ver = buf_[2];
        const std::uint8_t ftype = buf_[3];
        const std::uint8_t plen = buf_[5];
        if (ver != kWireVersion || !valid_frame_type_byte(ftype) || plen > kMaxPayloadSize) {
            buf_.erase(buf_.begin());
            ++discarded_;
            continue;
        }
        const std::size_t total = kHeaderSize + std::size_t(plen) + kTagSize;
        if (buf_.size() < total) {
            return false;
        }
        out_frame.assign(buf_.begin(), buf_.begin() + static_cast<std::ptrdiff_t>(total));
        buf_.erase(buf_.begin(), buf_.begin() + static_cast<std::ptrdiff_t>(total));
        return true;
    }
    return false;
}

} // namespace greenhouse::n3l
