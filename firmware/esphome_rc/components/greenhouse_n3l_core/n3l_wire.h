#pragma once

#include "n3l_crypto.h"

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

namespace greenhouse::n3l {

inline constexpr std::uint8_t kWireMagic0 = 0x4E; // 'N'
inline constexpr std::uint8_t kWireMagic1 = 0x33; // '3'
inline constexpr std::uint8_t kWireVersion = 0x01;
inline constexpr std::size_t kHeaderSize = 20;
inline constexpr std::size_t kMaxFrameSize = 128;
inline constexpr std::size_t kMaxPayloadSize = kMaxFrameSize - kHeaderSize - kTagSize; // 92
inline constexpr std::uint16_t kShortBroadcast = 0xFFFF;
inline constexpr std::uint16_t kShortUnbound = 0x0000;

inline constexpr std::uint8_t kTelemFlagClockValid = 0x01;
inline constexpr std::uint8_t kTelemFlagMainsPowered = 0x02;
inline constexpr std::uint16_t kTelemValidMetricMask = 0x007F; // bits 0..6

inline constexpr std::uint32_t kMaxCommandWindowS = 10;
inline constexpr std::uint16_t kMaxTimeSyncErrorS = 5;
inline constexpr std::uint32_t kMinTimeSyncAgeS = 60;
inline constexpr std::uint32_t kMaxTimeSyncAgeS = 21600; // 6 hours

enum class FrameType : std::uint8_t {
    telem = 0x01,
    cmd_req = 0x02,
    cmd_ack = 0x03,
    time_sync = 0x04,
    probe_ping = 0x05,
    probe_pong = 0x06,
    handover = 0x07,
};

enum class WireError : std::uint8_t {
    ok = 0,
    invalid_arg,
    length,
    magic,
    version,
    frame_type,
    flags,
    address,
    auth,
    payload,
    bounds,
};

enum class QualityCode : std::uint8_t {
    ok = 0,
    warming = 1,
    stale = 2,
    fault = 3,
    not_present = 4,
};

enum class CmdStatusCode : std::uint8_t {
    exec_ok = 0,
    reject_clock_unsynced = 1,
    reject_replay = 2,
    reject_expired = 3,
    reject_stale_path = 4,
    reject_invalid_action = 5,
    exec_failed = 6,
};

enum class NodeRoleCode : std::uint8_t {
    sensor_battery = 1,
    control_mains = 2,
    mixed_mains = 3,
};

enum class HandoverReason : std::uint8_t {
    initial_bind = 1,
    primary_timeout = 2,
    control_failover = 3,
    t1_directed = 4,
};

struct FrameHeader {
    FrameType type = FrameType::telem;
    std::uint8_t flags = 0;
    std::uint16_t src_short = 0;
    std::uint16_t dst_short = 0;
    std::uint16_t key_epoch = 1;
    std::uint32_t boot_id = 1;
    std::uint32_t seq = 0;
};

struct MetricValue {
    std::uint8_t bit = 0; // 0..6
    QualityCode quality = QualityCode::ok;
    std::int32_t raw = 0;
};

struct TelemPayload {
    std::uint32_t uptime_s = 0;
    std::uint32_t sampled_unix_s = 0;
    std::uint16_t vbat_mv = 0;
    std::uint8_t battery_pct = 255;
    std::vector<MetricValue> metrics;
};

struct CmdReqPayload {
    std::uint32_t path_version = 1;
    std::uint32_t issued_unix_s = 0;
    std::uint32_t expires_unix_s = 0;
    std::uint16_t action_code = 0;
    std::vector<std::uint8_t> args;
};

struct CmdAckPayload {
    std::uint32_t path_version = 1;
    CmdStatusCode status = CmdStatusCode::exec_ok;
    std::uint32_t executed_unix_s = 0;
    std::uint32_t cmd_high_water = 0;
    std::uint32_t effect_count = 0;
};

struct TimeSyncPayload {
    std::uint32_t path_version = 1;
    std::uint64_t unix_s = 0;
    std::uint16_t error_s = 0;
    std::uint32_t max_age_s = kMaxTimeSyncAgeS;
};

struct ProbePingPayload {
    std::uint32_t path_version = 0;
    std::uint32_t nonce_u32 = 0;
    NodeRoleCode role = NodeRoleCode::sensor_battery;
};

struct ProbePongPayload {
    std::uint32_t path_version = 0;
    std::uint32_t echo_nonce_u32 = 0;
    std::uint8_t gw_status_flags = 0;
    std::uint8_t load_pct = 0;
};

struct HandoverPayload {
    std::uint32_t new_path_version = 1;
    std::uint16_t prev_gw_short = 0;
    HandoverReason reason = HandoverReason::initial_bind;
};

[[nodiscard]] bool is_valid_unicast_short(std::uint16_t addr) noexcept;

[[nodiscard]] WireError derive_subkey(const CryptoBackend& crypto, const Key32& root_key,
                                      std::string_view purpose, std::string_view system_id,
                                      std::uint16_t scope_short, std::uint16_t key_epoch,
                                      Key32& out_subkey);

[[nodiscard]] WireError peek_header(const std::uint8_t* frame, std::size_t len, FrameHeader& out,
                                    std::uint8_t* out_payload_len = nullptr) noexcept;

[[nodiscard]] WireError seal_telem(const CryptoBackend& crypto, std::string_view system_id,
                                   const Key32& node_root_key, const FrameHeader& header,
                                   const TelemPayload& body, std::vector<std::uint8_t>& out_frame);

[[nodiscard]] WireError open_telem(const CryptoBackend& crypto, std::string_view system_id,
                                   const Key32& node_root_key, const std::uint8_t* frame,
                                   std::size_t len, FrameHeader& out_header,
                                   TelemPayload& out_body);

[[nodiscard]] WireError seal_cmd_req(const CryptoBackend& crypto, std::string_view system_id,
                                     const Key32& node_root_key, const FrameHeader& header,
                                     const CmdReqPayload& body,
                                     std::vector<std::uint8_t>& out_frame);

[[nodiscard]] WireError open_cmd_req(const CryptoBackend& crypto, std::string_view system_id,
                                     const Key32& node_root_key, const std::uint8_t* frame,
                                     std::size_t len, FrameHeader& out_header,
                                     CmdReqPayload& out_body);

[[nodiscard]] WireError seal_cmd_ack(const CryptoBackend& crypto, std::string_view system_id,
                                     const Key32& node_root_key, const FrameHeader& header,
                                     const CmdAckPayload& body,
                                     std::vector<std::uint8_t>& out_frame);

[[nodiscard]] WireError open_cmd_ack(const CryptoBackend& crypto, std::string_view system_id,
                                     const Key32& node_root_key, const std::uint8_t* frame,
                                     std::size_t len, FrameHeader& out_header,
                                     CmdAckPayload& out_body);

[[nodiscard]] WireError seal_time_sync(const CryptoBackend& crypto, std::string_view system_id,
                                       const Key32& node_root_key, const FrameHeader& header,
                                       const TimeSyncPayload& body,
                                       std::vector<std::uint8_t>& out_frame);

[[nodiscard]] WireError open_time_sync(const CryptoBackend& crypto, std::string_view system_id,
                                       const Key32& node_root_key, const std::uint8_t* frame,
                                       std::size_t len, FrameHeader& out_header,
                                       TimeSyncPayload& out_body);

[[nodiscard]] WireError seal_probe_ping(const CryptoBackend& crypto, std::string_view system_id,
                                        const Key32& cluster_link_key, const FrameHeader& header,
                                        const ProbePingPayload& body,
                                        std::vector<std::uint8_t>& out_frame);

[[nodiscard]] WireError open_probe_ping(const CryptoBackend& crypto, std::string_view system_id,
                                        const Key32& cluster_link_key, const std::uint8_t* frame,
                                        std::size_t len, FrameHeader& out_header,
                                        ProbePingPayload& out_body);

[[nodiscard]] WireError seal_probe_pong(const CryptoBackend& crypto, std::string_view system_id,
                                        const Key32& cluster_link_key, const FrameHeader& header,
                                        const ProbePongPayload& body,
                                        std::vector<std::uint8_t>& out_frame);

[[nodiscard]] WireError open_probe_pong(const CryptoBackend& crypto, std::string_view system_id,
                                        const Key32& cluster_link_key, const std::uint8_t* frame,
                                        std::size_t len, FrameHeader& out_header,
                                        ProbePongPayload& out_body);

[[nodiscard]] WireError seal_handover(const CryptoBackend& crypto, std::string_view system_id,
                                      const Key32& cluster_link_key, const FrameHeader& header,
                                      const HandoverPayload& body,
                                      std::vector<std::uint8_t>& out_frame);

[[nodiscard]] WireError open_handover(const CryptoBackend& crypto, std::string_view system_id,
                                      const Key32& cluster_link_key, const std::uint8_t* frame,
                                      std::size_t len, FrameHeader& out_header,
                                      HandoverPayload& out_body);

// Bounded UART byte-stream frame extractor for gh-n3l-wire-v1 frames.
class StreamFrameExtractor final {
public:
    explicit StreamFrameExtractor(std::size_t max_buffer = 512) noexcept;
    void push(const std::uint8_t* data, std::size_t len);
    [[nodiscard]] bool pop_frame(std::vector<std::uint8_t>& out_frame);
    void clear() noexcept { buf_.clear(); }
    [[nodiscard]] std::size_t buffered_bytes() const noexcept { return buf_.size(); }
    [[nodiscard]] std::uint32_t discarded_bytes() const noexcept { return discarded_; }

private:
    std::size_t max_buffer_;
    std::vector<std::uint8_t> buf_;
    std::uint32_t discarded_ = 0;
};

} // namespace greenhouse::n3l
