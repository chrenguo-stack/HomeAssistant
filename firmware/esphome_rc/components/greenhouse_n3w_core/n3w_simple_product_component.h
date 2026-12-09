#pragma once

#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <deque>
#include <string>
#include <vector>

#include "esphome/core/component.h"

#include "n3w_broker_relocation_policy.h"
#include "n3w_esp32_manager_discovery.h"
#include "n3w_esp32_manager_discovery_session.h"
#include "n3w_esp32_pairing_nvs.h"
#include "n3w_esp32_runtime_nvs.h"
#include "n3w_espnow_driver.h"
#ifdef GH_N3W_PRODUCTION_DEHARNESS
#include "n3w_product_diagnostics_stub.h"
#else
#include "n3w_lab_diagnostics.h"
#endif
#include "n3w_direct_recovery_policy.h"
#include "n3w_node_ota_esp32.h"
#include "n3w_recovery_exit_policy.h"
#include "n3w_registration_bootstrap_client.h"
#include "n3w_registration_bootstrap_transport.h"
#include "n3w_registration_discovery.h"
#include "n3w_registration_display.h"
#include "n3w_registration_portal.h"
#include "n3w_simple_pairing_client.h"
#include "n3w_simple_product_runtime.h"

namespace esphome::greenhouse_n3w_core {

#ifdef GH_N3W_PRODUCTION_DEHARNESS
using ActiveN3wDiagnostics = N3wProductDiagnosticsStub;
#else
using ActiveN3wDiagnostics = N3wLabDiagnostics;
#endif

enum class TelemetrySubmitDisposition : uint8_t {
  REJECTED = 0,
  SUBMITTED,
  BUFFERED,
};

const char *telemetry_submit_disposition_name(
    TelemetrySubmitDisposition disposition);

class SimpleProductComponent : public Component,
                               public EspNowEventSink,
                               public SimpleProductPort,
                               public SimpleProductClock,
                               public SimpleProductRandom,
                               public SimplePairingClientNetwork,
                               public SimplePairingClientRandom,
                               public RegistrationPortalRandom,
                               public RegistrationPortalState,
                               public RegistrationPortalOtaHandler {
  enum class RadioOwnership : uint8_t {
    DIRECT_WIFI = 0,
    RELAY_ESPNOW,
    DIRECT_PROBE,
    RELAY_RESTORE,
  };

 public:
  SimpleProductComponent();

  void set_activation_enabled(bool enabled) { activation_enabled_ = enabled; }
  void set_pairing_firmware_version(const std::string &value) {
    pairing_client_.set_firmware_version(value);
    node_ota_identity_.fw_version = value;
  }
  void set_ota_hardware_model(const std::string &value) {
    node_ota_identity_.hardware_model = value;
  }
  void set_ota_fw_build_seq(uint32_t value) {
    node_ota_identity_.fw_build_seq = value;
  }
  void set_ota_public_key_hex(const std::string &hex) {
    (void) node_ota_identity_.set_public_key_hex(hex);
  }
  void set_ota_channel_base_url(const std::string &url) {
    if (!url.empty()) node_ota_identity_.channel_base_url = url;
  }
  void set_ota_low_battery_guard(std::function<bool()> cb) {
    node_ota_engine_.set_low_battery_guard(std::move(cb));
  }
  void set_ota_pre_ota_safety_hook(std::function<void()> cb) {
    node_ota_engine_.set_pre_ota_safety_hook(std::move(cb));
  }
  void set_ota_unix_time_provider(std::function<int64_t()> cb) {
    node_ota_engine_.set_unix_time_provider(std::move(cb));
  }
  void set_boot_session_store(BootSessionStore *store) {
    pairing_client_.set_boot_session_store(store);
  }
  void set_lab_diagnostics_enabled(bool enabled) {
#ifdef GH_N3W_PRODUCTION_DEHARNESS
    (void) enabled;
    diagnostics_.set_enabled(false);
    runtime_.set_diagnostic_sink(nullptr);
#else
    diagnostics_.set_enabled(enabled);
    runtime_.set_diagnostic_sink(enabled ? &diagnostics_ : nullptr);
#endif
  }
  void setup() override;
  void loop() override;
  float get_setup_priority() const override;

  TelemetrySubmitDisposition submit_telemetry_json(
      const std::string &telemetry_json,
      const std::string &boot_id,
      uint32_t seq);
  bool send_telemetry_json(
      const std::string &telemetry_json,
      const std::string &boot_id,
      uint32_t seq);

  bool provisioned() const { return pairing_client_.provisioned(); }
  bool pairing_handoff_ready() const {
    return pairing_client_.pairing_handoff_ready();
  }
  std::string pairing_qr_payload() const {
    return pairing_client_.pairing_qr_payload();
  }
  bool registration_display_ready() const {
    return registration_portal_.running() &&
           !registration_portal_.qr_payload().empty();
  }
  std::string registration_qr_payload() const {
    return registration_portal_.qr_payload();
  }
  RegistrationDisplayState registration_display_state() const;
  RegistrationDisplayError registration_display_error() const;
  uint8_t registration_display_state_code() const {
    return static_cast<uint8_t>(registration_display_state());
  }
  uint8_t registration_display_error_code() const {
    return static_cast<uint8_t>(registration_display_error());
  }
  bool registration_scan_trigger_pending() const {
    return registration_portal_.scan_trigger_pending();
  }
  bool take_registration_scan_trigger() {
    return registration_portal_.take_scan_trigger();
  }
  bool runtime_ready() const { return runtime_ready_; }
  LocalPathState path_state() const { return runtime_.path_state(); }
  const ActiveN3wDiagnostics::LatencySnapshot &latency_diagnostics() const {
    return diagnostics_.latency_snapshot();
  }
  const std::string &hardware_id() const { return pairing_client_.hardware_id(); }
  const std::string &pairing_id() const { return pairing_client_.pairing_id(); }
  const std::string &node_id() const { return peer_state_.node_id; }

  // EspNowEventSink. Receive and unicast-send completion work is copied into
  // bounded SPSC rings and processed from loop(), never from the high-priority
  // Wi-Fi callback.
  void on_espnow_receive(
      const MacAddress &source,
      const uint8_t *data,
      std::size_t size) override;
  void on_espnow_receive_with_metadata(
      const MacAddress &source,
      const uint8_t *data,
      std::size_t size,
      const EspNowReceiveMetadata &metadata) override;
  void on_espnow_send_result(
      const MacAddress &destination,
      bool success) override;

  // SimpleProductPort.
  bool set_radio_channel(uint8_t channel) override;
  bool current_legal_channels(std::vector<uint8_t> *channels) override;
  bool broadcast_control(const uint8_t *data, std::size_t size) override;
  bool broadcast_control_on_channel(
      uint8_t channel,
      const uint8_t *data,
      std::size_t size,
      uint32_t wait_time_ms) override {
    return radio_ownership_ == RadioOwnership::RELAY_ESPNOW &&
           radio_.send_broadcast_on_channel(
               channel, data, size, wait_time_ms) == DriverError::NONE;
  }
  bool install_encrypted_peer(
      const MacAddress &peer_mac,
      const LinkKey &lmk,
      uint8_t channel) override;
  bool remove_peer(const MacAddress &peer_mac) override;
  bool send_encrypted_peer(
      const MacAddress &peer_mac,
      const uint8_t *data,
      std::size_t size) override;
  void on_direct_recovery_probe_tick(bool success) override;
  void on_direct_recovery_commit_result(bool committed) override;
  void on_discovery_candidate_event(
      bool accepted,
      DiscoveryRejectReason reject_reason,
      const std::string &relay_node_id,
      uint8_t packet_channel,
      uint8_t rx_channel,
      int16_t rssi_dbm,
      uint32_t sample_count,
      DiscoveryScanStage stage) override;
  void on_fast_discovery_weak_rssi_escalate(
      int16_t best_avg_rssi_dbm,
      int16_t threshold_dbm,
      std::size_t candidate_count) override;
  void on_gateway_selection_candidate(
      std::size_t index,
      std::size_t candidate_count,
      const std::string &relay_node_id,
      uint8_t channel,
      int16_t avg_rssi_dbm,
      uint32_t sample_count,
      bool attempted,
      bool selected) override;
  void on_gateway_challenge_timeout(
      const std::string &relay_node_id,
      uint8_t channel) override;
  uint8_t last_channel_observed() const override { return last_channel_observed_; }
  int32_t last_channel_error_raw() const override { return last_channel_error_raw_; }
  uint8_t last_broadcast_send_error_code() const override {
    return static_cast<uint8_t>(radio_.last_broadcast_send_error());
  }
  int32_t last_broadcast_send_error_raw() const override {
    return radio_.last_broadcast_send_error_raw();
  }
  bool publish_direct(const std::string &topic, const std::string &payload) override;
  bool publish_relay(const std::string &topic, const std::string &payload) override;

  // Clocks/randomness.
  uint64_t now_ms() const override;
  bool fill(uint8_t *data, std::size_t size) override;
  bool fill_pairing_random(uint8_t *data, std::size_t size) override;
  bool fill_registration_random(uint8_t *data, std::size_t size) override {
    return fill(data, size);
  }
  bool registration_portal_allowed() const override {
    return registration_portal_allowed_.load(std::memory_order_acquire);
  }

  // Simplified bootstrap network.
  bool discover_manager(
      const std::string &request_json,
      std::string *response_json) override;
  bool post_json(
      const SimpleManagerCandidateV2 &candidate,
      const std::string &path,
      const std::string &request_json,
      int *status_code,
      std::string *response_json) override;
  bool post_json(
      const PendingPairingAckV2 &pending,
      const std::string &path,
      const std::string &request_json,
      int *status_code,
      std::string *response_json) override;
  bool post_registration_status(
      PendingPairingAckV2 *pending,
      const std::string &request_json,
      int *status_code,
      std::string *response_json) override;

  // Node OTA status & RegistrationPortalOtaHandler.
  bool maintenance_display_ready() const {
    return provisioned() &&
           maintenance_portal_active_ &&
           registration_portal_.running() &&
           !registration_portal_.qr_payload().empty();
  }
  std::string maintenance_qr_payload() const {
    return maintenance_display_ready() ? registration_portal_.qr_payload() : std::string{};
  }
  bool node_ota_in_progress() const {
    return node_ota_engine_.ota_in_progress();
  }
  RegistrationPortalOtaStatusView portal_ota_status() const override;
  bool portal_ota_request_check(std::string *error_code) override;
  bool portal_ota_request_online_install(std::string *error_code) override;
  bool portal_ota_arm_local_upload(
      const std::string &release_json_b64,
      const std::string &release_sig_b64,
      std::string *session_id,
      uint32_t *expected_size_bytes,
      std::string *error_code) override;
  bool portal_ota_begin_firmware_upload(
      const std::string &session_id,
      uint32_t content_len,
      std::string *error_code) override;
  bool portal_ota_write_firmware_chunk(
      const uint8_t *data,
      std::size_t len,
      std::string *error_code) override;
  bool portal_ota_finish_firmware_upload(std::string *error_code) override;
  void portal_ota_abort_firmware_upload(const std::string &error_code) override;

 protected:
  struct RxSlot {
    MacAddress source{};
    uint16_t size{0};
    int16_t rssi_dbm{-127};
    uint8_t channel{0};
    std::array<uint8_t, kEspNowPhysicalDatagramLimit> data{};
  };

  struct TxCompletionSlot {
    MacAddress destination{};
    bool success{false};
  };

  enum class DirectPresenceProbeResult : uint8_t {
    FOUND = 0,
    NOT_FOUND,
    ERROR,
    RESTORE_FAILED,
  };

  enum class DirectFullVerifyTrigger : uint8_t {
    BACKOFF = 0,
    AP_BECAME_VISIBLE,
    NO_RELAY,
    HINT_RELEASED,
  };

  enum class RelayRestoreCause : uint8_t {
    NONE = 0,
    PRESENCE_SCAN,
    FULL_DIRECT_VERIFY,
    GATEWAY_SELECTION_LOCAL_FAULT,
  };

  enum class PendingTelemetryState : uint8_t {
    QUEUED = 0,
    RELAY_IN_FLIGHT,
  };

  struct PendingTelemetry {
    std::string telemetry_json;
    std::string boot_id;
    uint32_t seq{0};
    PendingTelemetryState state{PendingTelemetryState::QUEUED};
    MacAddress relay_destination{};
    TelemetryPathAccounting in_flight_accounting{
        TelemetryPathAccounting::TRANSPORT_ONLY};
    uint32_t submit_count{0};
  };

  bool read_local_mac_();
  bool load_runtime_state_();
  bool configure_mqtt_();
  bool start_runtime_if_ready_();
  bool derive_pmk_(LinkKey *pmk) const;
  void drain_send_completions_();
  bool drain_radio_();
  void clear_rx_ring_();
  bool consume_gateway_selection_runtime_result_(
      SimpleProductError result,
      bool selection_busy_before);
  bool check_pending_unicast_timeout_();
  void handle_pending_unicast_timeout_(uint64_t now_ms);
  void clear_tx_completion_ring_();
  void request_safe_reboot_(const char *reason);
  void advance_registration_portal_();
  void advance_registration_discovery_();
  void advance_registration_bootstrap_();
  void clear_registration_discovery_();
  RegistrationDisplayState registration_display_base_state_() const;
  void show_registration_error_(RegistrationDisplayError error);
  void show_registration_success_();
  void advance_pairing_();
  void advance_recovery_();
  bool claim_relay_radio_();
  bool begin_direct_probe_(DirectFullVerifyTrigger trigger);
  void begin_direct_probe_after_restore_exit_(uint64_t now_ms);
  bool prepare_direct_probe_radio_();
  void refresh_direct_ap_hint_();
  bool explicit_bssid_lock_active_() const;
  void release_direct_ap_hint_authority_();
  DirectPresenceProbeResult probe_direct_ap_presence_();
  void schedule_full_direct_verify_(bool increase_backoff);
  void begin_relay_restore_(
      RelayRestoreCause cause,
      uint32_t initial_delay_ms = 0);
  void advance_relay_restore_();
  void exit_relay_restore_failure_(uint64_t now_ms);
  bool restore_relay_radio_();
  bool read_current_legal_channels_(std::vector<uint8_t> *channels);
  bool current_country_allows_channel_(uint8_t channel);
  bool enqueue_telemetry_(
      const std::string &telemetry_json,
      const std::string &boot_id,
      uint32_t seq);
  TelemetrySubmitDisposition flush_telemetry_queue_(
      TelemetryPathAccounting accounting =
          TelemetryPathAccounting::TRANSPORT_ONLY);
  void reset_broker_relocation_attempt_();
  void advance_broker_relocation_();
  bool start_broker_discovery_();
  bool finish_broker_discovery_();
  bool start_next_broker_candidate_();
  bool retarget_runtime_broker_(const std::string &host, bool reconnect);
  void rollback_broker_candidate_();
  bool current_wifi_ipv4_(
      std::string *local_ipv4,
      std::string *subnet_mask) const;
  uint64_t direct_broker_deadline_(uint64_t base, uint64_t delta) const;
  void reset_direct_broker_relocation_(bool rollback);
  bool start_next_direct_broker_candidate_();
  void advance_direct_mqtt_broker_relocation_();
  bool http_post_(
      const std::string &host,
      uint16_t port,
      const std::string &path,
      const std::string &request_json,
      int *status_code,
      std::string *response_json);
  bool registration_bootstrap_post_(
      const std::string &host,
      uint16_t port,
      const std::string &tls_sha256,
      const std::string &path,
      const std::string &request_json,
      int *status_code,
      std::string *response_json,
      RegistrationBootstrapTransportError *transport_error);

  void begin_lab_diagnostic_boot_session_() {
    diagnostics_.begin_boot_session();
  }

  void bind_lab_diagnostic_boot_session_(uint64_t session, uint64_t uptime_ms) {
    diagnostics_.bind_boot_session(session, uptime_ms);
  }

  static constexpr std::size_t kRxRingSlots = 4;
  static constexpr std::size_t kTxCompletionRingSlots = 8;
  static constexpr uint32_t kPairingRetryMs = 5000;
  static constexpr uint32_t kRegistrationPortalRetryMs = 5000;
  static constexpr uint32_t kRegistrationPortalSuccessGraceMs = 15000;
  static constexpr uint32_t kRecoveryProbeMs = 2000;
  static constexpr uint32_t kRecoveryProbeIntervalMs = 60000;
  static constexpr uint32_t kRecoveryProbeBackoffMaxMs = 480000;
  static constexpr uint32_t kDirectPresenceProbeIntervalMs = 60000;
  static constexpr uint32_t kDirectFullVerifyMinSpacingMs = 60000;
  static constexpr uint32_t kDirectFullVerifyBacklogRetryMs = 100;
  // ESPHome 2026.4.3 can spend up to 31 s in scan fallback and then
  // up to 46 s in a connection-attempt fallback. Keep enough NO_RELAY Wi-Fi
  // ownership time for that sequential path plus loop/scheduler margin.
  static constexpr uint32_t kDirectRecoveryWifiBudgetMs = 85000;
  static constexpr uint32_t kDirectRecoveryMqttBudgetMs = 25000;
  static constexpr uint32_t kDirectRecoveryConfirmBudgetMs = 5000;
  // NO_RELAY has no working alternate transport, so allow the full upstream
  // reconnect lifecycle to complete. HEALTHY_RELAY retains the pre-existing
  // 30 s hard ownership ceiling so a failback probe cannot monopolize the
  // single radio for a long interval while Relay is already carrying data.
  static constexpr uint32_t kNoRelayDirectRecoveryAbsoluteMs = 120000;
  static constexpr uint32_t kHealthyRelayDirectRecoveryAbsoluteMs = 30000;
  static constexpr uint8_t kDirectRecoveryConfirmSuccesses = 2;
  static constexpr uint8_t kDirectApHintScanErrorLimit = 3;
  static constexpr uint32_t kDirectPresenceProbeQuietGuardMs = 500;
  static constexpr uint16_t kDirectPresenceProbePassiveMs = 120;
  static constexpr uint32_t kPendingUnicastDrainRetryMs = 25;
  static constexpr uint32_t kRelayRestoreRetryFastMs = 1000;
  static constexpr uint32_t kRelayRestoreRetrySlowMs = 5000;
  static constexpr uint8_t kRelayRestoreFastAttempts = 5;
  static constexpr std::size_t kTelemetryQueueCapacity = 24;
  static constexpr uint32_t kTelemetryFlushSpacingMs = 100;
  static constexpr uint32_t kTelemetryHoldPollMs = 500;
  static constexpr uint32_t kInitialDirectGraceMs = 15000;
  static constexpr uint16_t kDiscoveryPort = 47111;

  bool activation_enabled_{false};
  bool runtime_state_loaded_{false};
  bool mqtt_configured_{false};
  bool runtime_ready_{false};
  bool radio_attempted_{false};
  bool runtime_start_grace_started_{false};
  bool safe_reboot_requested_{false};
  bool pairing_ack_pending_{false};
  std::atomic<bool> registration_portal_allowed_{false};
  uint64_t next_pairing_attempt_ms_{0};
  uint64_t next_registration_portal_retry_ms_{0};
  uint64_t registration_portal_success_until_ms_{0};
  uint64_t next_registration_bootstrap_attempt_ms_{0};
  uint64_t next_recovery_probe_ms_{0};
  uint64_t next_relay_restore_attempt_ms_{0};
  uint64_t next_telemetry_flush_ms_{0};
  uint64_t last_relay_telemetry_ms_{0};
  uint64_t last_radio_attempt_ms_{0};
  uint64_t runtime_start_grace_started_ms_{0};
  uint32_t telemetry_queue_dropped_{0};
  uint32_t telemetry_attempt_failed_dropped_{0};
  uint32_t telemetry_completion_failures_{0};
  uint32_t telemetry_invariant_failures_{0};
  uint32_t pending_unicast_timeout_count_{0};
  uint32_t relay_restore_exhausted_count_{0};
  MacAddress local_mac_{};
  MacAddress direct_ap_bssid_{};
  bool direct_ap_bssid_valid_{false};
  uint8_t direct_ap_channel_{0};
  DirectApHintLease direct_ap_hint_lease_{};
  DirectApHintPolicy direct_ap_hint_policy_;
  RelayDirectRecoverySchedule recovery_schedule_{
      RelayDirectRecoveryScheduleConfig{
          kDirectPresenceProbeIntervalMs,
          kRecoveryProbeIntervalMs,
          kDirectFullVerifyMinSpacingMs,
          kRecoveryProbeBackoffMaxMs,
      }};
  DirectRecoveryAttempt direct_recovery_attempt_;
  PendingUnicastDeadline pending_unicast_deadline_{};
  RelayRestoreBudget relay_restore_budget_{};
  RelayRestoreCause relay_restore_cause_{RelayRestoreCause::NONE};
  DirectFullVerifyTrigger active_full_verify_trigger_{
      DirectFullVerifyTrigger::BACKOFF};
  bool pending_ap_visible_acceleration_{false};
  bool pending_hint_release_acceleration_{false};
  ProvisionedPeerStateV2 peer_state_{};
  ProvisionedBrokerStateV2 broker_state_{};
  bool broker_relocation_initialized_{false};
  bool broker_discovery_attempted_{false};
  bool broker_discovery_ever_started_{false};
  bool broker_candidate_active_{false};
  bool broker_candidate_verified_{false};
  bool direct_broker_relocation_owned_{false};
  uint64_t broker_mqtt_failure_started_ms_{0};
  uint64_t direct_mqtt_failure_started_ms_{0};
  uint64_t broker_candidate_started_ms_{0};
  uint64_t broker_candidate_deadline_ms_{0};
  uint64_t broker_discovery_completed_ms_{0};
  uint64_t last_broker_discovery_started_ms_{0};
  std::string stable_runtime_broker_host_{};
  std::string pending_broker_candidate_host_{};
  std::string broker_discovery_request_id_{};
  std::string broker_discovery_nonce_{};
  std::string broker_discovery_local_ipv4_{};
  std::string broker_discovery_subnet_mask_{};
  std::vector<SimpleBrokerRecoveryTarget> broker_relocation_targets_{};
  std::size_t broker_relocation_target_index_{0};
  Esp32ManagerDiscoverySession broker_discovery_session_{};
  Esp32ManagerDiscoveryRandom broker_discovery_random_{};
  EspNowDriver radio_{};
  RadioOwnership radio_ownership_{RadioOwnership::DIRECT_WIFI};
  uint8_t last_channel_observed_{0};
  int32_t last_channel_error_raw_{0};
  ActiveN3wDiagnostics diagnostics_{};
  RegistrationPortal registration_portal_;
  RegistrationDiscovery registration_discovery_{};
  Esp32RegistrationBootstrapTransport registration_bootstrap_transport_{};
  RegistrationDisplayController registration_display_controller_{};
  std::vector<RegistrationCandidateV1> registration_candidates_{};
  RegistrationCandidateV1 selected_registration_candidate_{};
  RegistrationBootstrapConfirmResult registration_bootstrap_result_{};
  std::string registration_session_pairing_id_{};
  bool registration_candidate_selected_{false};
  bool registration_bootstrap_accepted_{false};
  bool registration_wifi_loss_reported_{false};
  SimpleProductRuntime runtime_;
  NvsSetupSecretStore setup_secret_store_{};
  NvsProvisionedPeerStoreV2 peer_store_{};
  NvsProvisionedBrokerStoreV2 broker_store_{};
  NvsPendingPairingAckStoreV2 ack_store_{};
  SimplePairingClient pairing_client_;
  std::deque<PendingTelemetry> telemetry_queue_{};
  std::array<TxCompletionSlot, kTxCompletionRingSlots> tx_completion_ring_{};
  std::atomic<uint8_t> tx_completion_write_{0};
  std::atomic<uint8_t> tx_completion_read_{0};
  std::atomic<uint32_t> tx_completion_dropped_{0};
  void init_node_ota_();
  void subscribe_node_ota_mqtt_();
  void advance_node_ota_();
  void advance_maintenance_portal_();

  std::array<RxSlot, kRxRingSlots> rx_ring_{};
  std::atomic<uint8_t> rx_write_{0};
  std::atomic<uint8_t> rx_read_{0};
  std::atomic<uint32_t> rx_dropped_{0};
  NodeOtaIdentity node_ota_identity_{};
  NodeOtaEsp32Engine node_ota_engine_{};
  NodeOtaOfflineMaintenancePolicy offline_maintenance_policy_{};
  bool node_ota_mqtt_subscribed_{false};
  bool maintenance_portal_active_{false};
  uint64_t next_maintenance_portal_retry_ms_{0};
};

}  // namespace esphome::greenhouse_n3w_core
