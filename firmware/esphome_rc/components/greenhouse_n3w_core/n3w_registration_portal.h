#pragma once

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <mutex>
#include <string>
#include <vector>

#include "esp_http_server.h"

namespace esphome::greenhouse_n3w_core {

inline constexpr uint64_t kRegistrationUserConfirmMs = 60000ULL;

class RegistrationPortalRandom {
 public:
  virtual ~RegistrationPortalRandom() = default;
  virtual bool fill_registration_random(uint8_t *data, std::size_t size) = 0;
};

class RegistrationPortalState {
 public:
  virtual ~RegistrationPortalState() = default;
  virtual bool registration_portal_allowed() const = 0;
};

enum class RegistrationPortalStage : uint8_t {
  IDLE = 0,
  DISCOVERING,
  WAIT_CONFIRM,
  CANDIDATE_SELECTED,
  SELECTED_PENDING_BOOTSTRAP,
  SUCCESS,
  ERROR_NO_CANDIDATE,
  ERROR,
};

struct RegistrationPortalCandidateView {
  std::string id;
  std::string label;
  uint64_t expires_at_ms{0};
};

struct RegistrationPortalOtaStatusView {
  std::string hardware_model;
  std::string fw_version;
  uint32_t fw_build_seq{0};
  bool public_key_configured{false};
  bool maintenance_mode{false};
  bool busy{false};
  std::string state;
  uint8_t progress_pct{0};
  std::string error_code;
  bool update_available{false};
  std::string available_fw_version;
  uint32_t available_fw_build_seq{0};
  std::string available_release_notes;
  bool reboot_pending{false};
};

class RegistrationPortalOtaHandler {
 public:
  virtual ~RegistrationPortalOtaHandler() = default;
  virtual RegistrationPortalOtaStatusView portal_ota_status() const = 0;
  virtual bool portal_ota_request_check(std::string *error_code) = 0;
  virtual bool portal_ota_request_online_install(std::string *error_code) = 0;
  virtual bool portal_ota_arm_local_upload(
      const std::string &release_json_b64,
      const std::string &release_sig_b64,
      std::string *session_id,
      uint32_t *expected_size_bytes,
      std::string *error_code) = 0;
  virtual bool portal_ota_begin_firmware_upload(
      const std::string &session_id,
      uint32_t content_len,
      std::string *error_code) = 0;
  virtual bool portal_ota_write_firmware_chunk(
      const uint8_t *data,
      std::size_t len,
      std::string *error_code) = 0;
  virtual bool portal_ota_finish_firmware_upload(std::string *error_code) = 0;
  virtual void portal_ota_abort_firmware_upload(const std::string &error_code) = 0;
};

class RegistrationPortal {
 public:
  RegistrationPortal(
      RegistrationPortalRandom *random,
      RegistrationPortalState *state);
  ~RegistrationPortal();

  void set_ota_handler(RegistrationPortalOtaHandler *handler) {
    ota_handler_ = handler;
  }
  void set_maintenance_only(bool enabled) {
    maintenance_only_.store(enabled, std::memory_order_release);
  }
  bool maintenance_only() const {
    return maintenance_only_.load(std::memory_order_acquire);
  }

  bool ensure_running(
      const std::string &local_ipv4,
      const std::string &subnet_mask);
  void stop();

  bool running() const { return server_ != nullptr; }
  const std::string &qr_payload() const { return qr_payload_; }
  bool scan_trigger_pending() const {
    return scan_trigger_pending_.load(std::memory_order_acquire);
  }
  bool take_scan_trigger() {
    return scan_trigger_pending_.exchange(false, std::memory_order_acq_rel);
  }

  RegistrationPortalStage discovery_stage() const;
  void set_discovery_in_progress();
  void set_node_label(const std::string &node_label);
  void set_candidates(
      const std::vector<RegistrationPortalCandidateView> &candidates);
  void set_no_candidates();
  void set_registration_success();
  void set_registration_error(
      const std::string &error_code,
      const std::string &message);
  void clear_discovery_session();
  bool take_selected_candidate_id(std::string *candidate_id);
  bool take_candidate_stale_event() {
    return candidate_stale_event_pending_.exchange(
        false, std::memory_order_acq_rel);
  }
  bool take_candidate_list_expired_event() {
    return candidate_list_expired_event_pending_.exchange(
        false, std::memory_order_acq_rel);
  }

 private:
  static esp_err_t register_page_handler_(httpd_req_t *request);
  static esp_err_t start_handler_(httpd_req_t *request);
  static esp_err_t status_handler_(httpd_req_t *request);
  static esp_err_t confirm_handler_(httpd_req_t *request);
  static esp_err_t begin_handler_(httpd_req_t *request);
  static esp_err_t retry_handler_(httpd_req_t *request);
  static esp_err_t ota_status_handler_(httpd_req_t *request);
  static esp_err_t ota_check_handler_(httpd_req_t *request);
  static esp_err_t ota_install_online_handler_(httpd_req_t *request);
  static esp_err_t ota_upload_manifest_handler_(httpd_req_t *request);
  static esp_err_t ota_upload_firmware_handler_(httpd_req_t *request);

  esp_err_t handle_register_page_(httpd_req_t *request);
  esp_err_t handle_start_(httpd_req_t *request);
  esp_err_t handle_status_(httpd_req_t *request);
  esp_err_t handle_confirm_(httpd_req_t *request);
  esp_err_t handle_begin_(httpd_req_t *request);
  esp_err_t handle_retry_(httpd_req_t *request);
  esp_err_t handle_ota_status_(httpd_req_t *request);
  esp_err_t handle_ota_check_(httpd_req_t *request);
  esp_err_t handle_ota_install_online_(httpd_req_t *request);
  esp_err_t handle_ota_upload_manifest_(httpd_req_t *request);
  esp_err_t handle_ota_upload_firmware_(httpd_req_t *request);

  bool start_(
      const std::string &local_ipv4,
      const std::string &subnet_mask);
  bool rotate_token_();
  bool request_is_local_(httpd_req_t *request) const;
  bool read_action_request_(
      httpd_req_t *request,
      bool require_candidate_id,
      std::string *candidate_id);
  bool read_header_value_(
      httpd_req_t *request,
      const char *name,
      std::string *out) const;
  bool request_rate_allowed_();
  esp_err_t send_json_(
      httpd_req_t *request,
      const char *status,
      const char *body) const;
  esp_err_t send_json_(
      httpd_req_t *request,
      const char *status,
      const std::string &body) const;
  static uint64_t monotonic_ms_();

  RegistrationPortalRandom *random_{nullptr};
  RegistrationPortalState *state_{nullptr};
  RegistrationPortalOtaHandler *ota_handler_{nullptr};
  httpd_handle_t server_{nullptr};
  std::string local_ipv4_{};
  std::string subnet_mask_{};
  uint32_t local_addr_{0};
  uint32_t mask_addr_{0};
  std::string scan_token_{};
  std::string qr_payload_{};
  std::atomic<bool> maintenance_only_{false};
  std::atomic<bool> scan_trigger_pending_{false};
  std::atomic<uint32_t> last_dynamic_request_ms_{0};
  std::atomic<bool> candidate_stale_event_pending_{false};
  std::atomic<bool> candidate_list_expired_event_pending_{false};

  mutable std::mutex discovery_mutex_{};
  RegistrationPortalStage discovery_stage_{RegistrationPortalStage::IDLE};
  std::string node_label_{};
  std::vector<RegistrationPortalCandidateView> candidates_{};
  std::string selected_candidate_id_{};
  std::string error_code_{};
  std::string error_message_{};
};

}  // namespace esphome::greenhouse_n3w_core
