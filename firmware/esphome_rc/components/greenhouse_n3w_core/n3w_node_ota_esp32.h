#pragma once

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <deque>
#include <functional>
#include <mutex>
#include <string>

#include "n3w_node_ota_core.h"

namespace esphome::greenhouse_n3w_core {

struct NodeOtaPortalStatusSnapshot {
  std::string hardware_model;
  std::string fw_version;
  uint32_t fw_build_seq{0};
  bool public_key_configured{false};
  bool maintenance_mode{false};
  bool busy{false};
  NodeOtaState state{NodeOtaState::IDLE};
  uint8_t progress_pct{0};
  std::string error_code;
  bool update_available{false};
  std::string available_fw_version;
  uint32_t available_fw_build_seq{0};
  std::string available_release_notes;
  bool pending_boot_verify{false};
  bool reboot_pending{false};
};

class NodeOtaEsp32Engine {
 public:
  NodeOtaEsp32Engine() = default;
  ~NodeOtaEsp32Engine();

  void configure(const NodeOtaIdentity &identity);
  const NodeOtaIdentity &identity() const { return identity_; }

  void set_low_battery_guard(std::function<bool()> cb) {
    low_battery_guard_ = std::move(cb);
  }
  void set_pre_ota_safety_hook(std::function<void()> cb) {
    pre_ota_safety_hook_ = std::move(cb);
  }
  void set_unix_time_provider(std::function<int64_t()> cb) {
    unix_time_provider_ = std::move(cb);
  }
  void set_random_provider(std::function<bool(uint8_t *, std::size_t)> cb) {
    random_provider_ = std::move(cb);
  }

  void on_boot_initialize(bool provisioned);

  void tick(
      bool provisioned,
      bool runtime_ready,
      bool wifi_connected,
      bool mqtt_connected,
      uint64_t now_ms,
      const std::string &system_id,
      const std::string &node_id,
      const std::function<bool(const std::string &, const std::string &)> &publish_mqtt);

  void handle_mqtt_command(
      const std::string &raw_json,
      const std::string &system_id,
      const std::string &node_id,
      const std::string &ca_pem,
      const std::string &tls_server_name);

  NodeOtaPortalStatusSnapshot portal_status(bool maintenance_mode) const;
  bool request_portal_online_check(std::string *error_code);
  bool request_portal_online_install(std::string *error_code);

  bool arm_portal_local_upload(
      const std::string &release_json_b64,
      const std::string &release_sig_b64,
      uint64_t now_ms,
      std::string *session_id,
      uint32_t *expected_size_bytes,
      std::string *error_code);
  bool begin_portal_firmware_stream(
      const std::string &session_id,
      uint64_t now_ms,
      uint32_t content_len,
      std::string *error_code);
  bool write_portal_firmware_chunk(
      const uint8_t *data,
      std::size_t len,
      std::string *error_code);
  bool finish_portal_firmware_stream(std::string *error_code);
  void abort_portal_firmware_stream(const std::string &error_code);

  bool ota_in_progress() const {
    return busy_.load(std::memory_order_acquire) ||
           local_upload_active_.load(std::memory_order_acquire) ||
           reboot_pending_.load(std::memory_order_acquire);
  }
  bool pending_boot_verify() const {
    return pending_boot_verify_.load(std::memory_order_acquire);
  }

 private:
  enum class OtaSource : uint8_t {
    NONE = 0,
    MQTT = 1,
    PORTAL = 2,
  };

  struct PendingBootRecord {
    uint8_t source{0};
    uint32_t target_fw_build_seq{0};
    std::string job_id;
    std::string target_fw_version;
  };

  struct QueuedStatusReport {
    NodeOtaStatusPayload payload;
  };

  struct WorkerJob {
    enum class Kind : uint8_t {
      MQTT_INSTALL = 0,
      PORTAL_CHECK,
      PORTAL_ONLINE_INSTALL,
    };
    Kind kind{Kind::PORTAL_CHECK};
    NodeOtaCommandDocument command{};
    std::string ca_pem;
    std::string tls_server_name;
    NodeOtaReleaseDocument target_release{};
  };

  static void worker_task_entry_(void *arg);
  void run_worker_job_(const WorkerJob &job);
  void run_mqtt_install_job_(const WorkerJob &job);
  void run_portal_check_job_();
  void run_portal_online_install_job_(const WorkerJob &job);

  bool http_fetch_buffer_(
      const std::string &url,
      const std::string &ca_pem,
      const std::string &tls_server_name,
      const std::string &bearer_token,
      bool use_public_crt_bundle,
      std::size_t max_bytes,
      std::string *out_body,
      std::string *error_code) const;

  bool http_stream_firmware_to_ota_(
      const std::string &url,
      const std::string &ca_pem,
      const std::string &tls_server_name,
      const std::string &bearer_token,
      bool use_public_crt_bundle,
      uint32_t expected_size_bytes,
      const std::string &expected_sha256,
      const std::string &job_id,
      const std::string &target_fw_version,
      uint32_t target_fw_build_seq,
      bool emit_mqtt_progress,
      std::string *error_code);

  void enqueue_status_(
      NodeOtaState state,
      uint8_t progress_pct,
      const std::string &job_id,
      const std::string &error_code,
      const std::string &target_fw_version,
      uint32_t target_fw_build_seq,
      bool also_mqtt);

  void run_pre_ota_safety_on_main_thread_();
  bool is_low_battery_blocked_() const;
  int64_t current_unix_time_() const;

  bool load_nvs_state_(PendingBootRecord *pending_out, bool *has_pending_out);
  void save_pending_record_(const PendingBootRecord &record);
  void clear_pending_record_();
  void save_min_index_sequence_(uint32_t sequence);
  void schedule_reboot_(uint64_t delay_ms = 1500ULL);

  mutable std::mutex mutex_{};
  NodeOtaIdentity identity_{};
  std::function<bool()> low_battery_guard_{};
  std::function<void()> pre_ota_safety_hook_{};
  std::function<int64_t()> unix_time_provider_{};
  std::function<bool(uint8_t *, std::size_t)> random_provider_{};

  std::string current_node_id_{};
  NodeOtaJobDeduplicator deduplicator_{8U};
  uint32_t min_index_sequence_{1U};

  NodeOtaState state_{NodeOtaState::IDLE};
  uint8_t progress_pct_{0};
  std::string last_error_code_{};
  bool update_available_{false};
  NodeOtaReleaseDocument available_release_{};

  std::deque<QueuedStatusReport> mqtt_status_queue_{};
  bool initial_idle_status_emitted_{false};
  bool rollback_detected_{false};
  PendingBootRecord pending_boot_record_{};
  bool has_pending_boot_record_{false};
  std::atomic<bool> pending_boot_verify_{false};
  std::atomic<bool> busy_{false};
  std::atomic<bool> reboot_pending_{false};
  uint64_t reboot_at_ms_{0};

  // Main-loop handoff flags from HTTP portal task.
  std::atomic<bool> portal_check_requested_{false};
  std::atomic<bool> portal_install_requested_{false};
  std::atomic<bool> pre_ota_safety_requested_{false};
  std::atomic<bool> pre_ota_safety_completed_{false};

  // Bounded local signed package upload state.
  std::atomic<bool> local_upload_active_{false};
  std::string local_upload_session_id_{};
  uint64_t local_upload_expires_at_ms_{0};
  NodeOtaReleaseDocument local_upload_release_{};
  NodeOtaStreamVerifier local_upload_verifier_{};
  uint32_t local_upload_ota_handle_{0};
  const void *local_upload_partition_{nullptr};
};

}  // namespace esphome::greenhouse_n3w_core
