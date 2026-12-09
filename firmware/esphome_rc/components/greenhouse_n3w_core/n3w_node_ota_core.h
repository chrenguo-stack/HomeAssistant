#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <deque>
#include <string>
#include <vector>

#include "n3w_node_ota_ed25519.h"

namespace esphome::greenhouse_n3w_core {

inline constexpr char kNodeOtaDefaultChannelBaseUrl[] = "https://ota.hahub.top/node";
inline constexpr char kNodeOtaDefaultHardwareModel[] = "greenhouse-wifi-c6";
inline constexpr char kNodeOtaIndexSchema[] = "gh.node-ota.index/1";
inline constexpr char kNodeOtaReleaseSchema[] = "gh.node-ota.release/1";
inline constexpr char kNodeOtaCommandSchema[] = "gh.node-ota.command/1";
inline constexpr char kNodeOtaStatusSchema[] = "gh.node-ota.status/1";
inline constexpr char kNodeOtaFirmwareFormat[] = "esp32c6-app";

inline constexpr std::size_t kNodeOtaIndexMaxBytes = 16U * 1024U;
inline constexpr std::size_t kNodeOtaReleaseMaxBytes = 32U * 1024U;
inline constexpr std::size_t kNodeOtaCommandMaxBytes = 4U * 1024U;
inline constexpr uint32_t kNodeOtaMinFirmwareBytes = 65536U;
inline constexpr uint32_t kNodeOtaMaxFirmwareBytes = 4194304U;
inline constexpr uint8_t kNodeOtaEspAppMagic = 0xE9U;
inline constexpr uint64_t kNodeOtaOfflineMaintenanceDelayMs = 60000ULL;
inline constexpr uint64_t kNodeOtaMqttBootVerifyTimeoutMs = 120000ULL;
inline constexpr uint64_t kNodeOtaPortalBootVerifyUptimeMs = 15000ULL;

enum class NodeOtaState : uint8_t {
  IDLE = 0,
  ACCEPTED,
  DOWNLOADING,
  VERIFYING,
  FLASHING,
  REBOOTING,
  SUCCEEDED,
  ALREADY_INSTALLED,
  REJECTED,
  FAILED,
  ROLLED_BACK,
};

const char *node_ota_state_name(NodeOtaState state);

enum class NodeOtaEligibility : uint8_t {
  UPGRADE_AVAILABLE = 0,
  ALREADY_UP_TO_DATE,
  DOWNGRADE_REJECTED,
  INCOMPATIBLE_SOURCE_SEQ,
  HARDWARE_MODEL_MISMATCH,
};

struct NodeOtaIdentity {
  std::string hardware_model{kNodeOtaDefaultHardwareModel};
  std::string fw_version{};
  uint32_t fw_build_seq{0};
  std::array<uint8_t, kNodeOtaEd25519PublicKeyBytes> public_key{};
  bool public_key_configured{false};
  std::string channel_base_url{kNodeOtaDefaultChannelBaseUrl};

  bool set_public_key_hex(const std::string &hex);
};

struct NodeOtaIndexEntry {
  std::string hardware_model;
  std::string fw_version;
  uint32_t fw_build_seq{0};
  std::string release_path;
  std::string release_sha256;
};

struct NodeOtaIndexDocument {
  uint32_t sequence{0};
  int64_t expires_at_unix{0};
  std::vector<NodeOtaIndexEntry> entries;
};

struct NodeOtaReleaseDocument {
  std::string hardware_model;
  std::string fw_version;
  uint32_t fw_build_seq{0};
  uint32_t minimum_from_seq{0};
  int64_t expires_at_unix{0};
  std::string source_commit_sha;
  std::string release_notes;
  std::string firmware_path;
  std::string firmware_format;
  uint32_t firmware_size_bytes{0};
  std::string firmware_sha256;
};

struct NodeOtaCommandDocument {
  std::string job_id;
  std::string node_id;
  std::string hardware_model;
  std::string fw_version;
  uint32_t fw_build_seq{0};
  int64_t expires_at_unix{0};
  std::string release_url;
  std::string release_sig_url;
  std::string firmware_url;
  std::string firmware_sha256;
  uint32_t firmware_size_bytes{0};
  std::string download_token;
};

struct NodeOtaStatusPayload {
  std::string node_id;
  std::string hardware_model;
  std::string current_fw_version;
  uint32_t current_fw_build_seq{0};
  bool has_job_id{false};
  std::string job_id;
  NodeOtaState state{NodeOtaState::IDLE};
  uint8_t progress_pct{0};
  bool has_error_code{false};
  std::string error_code;
  bool has_target_fw_version{false};
  std::string target_fw_version;
  bool has_target_fw_build_seq{false};
  uint32_t target_fw_build_seq{0};
};

struct NodeOtaEligibilityDecision {
  NodeOtaEligibility result{NodeOtaEligibility::HARDWARE_MODEL_MISMATCH};
  std::string error_code;
};

struct NodeOtaCommandAdmission {
  bool accepted{false};
  NodeOtaState response_state{NodeOtaState::REJECTED};
  std::string error_code;
};

// Pure-C++ verification & strict parsing (duplicate keys and unknown fields rejected).
bool verify_and_parse_node_ota_index(
    const std::string &raw_json,
    const uint8_t *signature,
    std::size_t signature_len,
    const NodeOtaIdentity &identity,
    int64_t now_unix,
    uint32_t min_sequence,
    NodeOtaIndexDocument *out,
    std::string *error_code);

bool verify_and_parse_node_ota_release(
    const std::string &raw_json,
    const uint8_t *signature,
    std::size_t signature_len,
    const NodeOtaIdentity &identity,
    int64_t now_unix,
    const std::string &expected_release_sha256,
    NodeOtaReleaseDocument *out,
    std::string *error_code);

bool parse_node_ota_command(
    const std::string &raw_json,
    NodeOtaCommandDocument *out,
    std::string *error_code);

NodeOtaEligibilityDecision evaluate_node_ota_eligibility(
    const std::string &node_hardware_model,
    const std::string &node_fw_version,
    uint32_t node_fw_build_seq,
    const std::string &target_hardware_model,
    const std::string &target_fw_version,
    uint32_t target_fw_build_seq,
    uint32_t minimum_from_seq);

std::string serialize_node_ota_status(const NodeOtaStatusPayload &payload);

std::string node_ota_command_topic(
    const std::string &system_id,
    const std::string &node_id);

std::string node_ota_status_topic(
    const std::string &system_id,
    const std::string &node_id);

std::string node_ota_join_channel_url(
    const std::string &base_url,
    const std::string &relative_path);

bool node_ota_is_safe_relative_path(const std::string &path);

bool node_ota_base64_decode(
    const std::string &encoded,
    std::vector<uint8_t> *out);

// Bounded recent job_id deduplicator to prevent duplicate install execution.
class NodeOtaJobDeduplicator {
 public:
  explicit NodeOtaJobDeduplicator(std::size_t capacity = 8U)
      : capacity_(capacity == 0 ? 1U : capacity) {}

  bool seen(const std::string &job_id) const;
  void record(const std::string &job_id);
  void clear() { recent_.clear(); }

 private:
  std::size_t capacity_;
  std::deque<std::string> recent_;
};

NodeOtaCommandAdmission evaluate_node_ota_command_admission(
    const NodeOtaCommandDocument &command,
    const NodeOtaIdentity &identity,
    const std::string &local_node_id,
    int64_t now_unix,
    bool low_battery_blocked,
    bool ota_busy,
    const NodeOtaJobDeduplicator &deduplicator);

// Streaming firmware image verifier (checks ESP32 0xE9 magic, exact byte size, and SHA-256).
class NodeOtaStreamVerifier {
 public:
  bool begin(uint32_t expected_size_bytes, const std::string &expected_sha256);
  bool update(const uint8_t *chunk, std::size_t len, std::string *error_code);
  bool finish(std::string *error_code);

  uint32_t bytes_received() const { return bytes_received_; }
  uint32_t expected_size() const { return expected_size_bytes_; }
  uint8_t progress_pct() const;

 private:
  bool active_{false};
  uint32_t expected_size_bytes_{0};
  uint32_t bytes_received_{0};
  std::array<uint8_t, kNodeOtaSha256Bytes> expected_digest_{};
  NodeOtaSha256Context sha_ctx_{};
};

// Offline maintenance portal policy for provisioned nodes detached from T1 >= 60s.
class NodeOtaOfflineMaintenancePolicy {
 public:
  explicit NodeOtaOfflineMaintenancePolicy(
      uint64_t detach_delay_ms = kNodeOtaOfflineMaintenanceDelayMs)
      : detach_delay_ms_(detach_delay_ms) {}

  bool observe(
      bool provisioned,
      bool wifi_connected,
      bool mqtt_connected,
      bool relay_active,
      bool ota_in_progress,
      uint64_t now_ms);

  bool active() const { return active_; }
  void reset();

 private:
  uint64_t detach_delay_ms_;
  bool detached_tracking_{false};
  uint64_t detached_since_ms_{0};
  bool active_{false};
};

}  // namespace esphome::greenhouse_n3w_core
