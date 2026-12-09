#include "n3w_node_ota_esp32.h"

#ifdef USE_ESP32

#include <algorithm>
#include <array>
#include <cstring>
#include <memory>
#include <utility>
#include <vector>

#include "esp_crt_bundle.h"
#include "esp_http_client.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esphome/core/log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"
#include "nvs_flash.h"

namespace esphome::greenhouse_n3w_core {
namespace {

static const char *const TAG = "n3w_node_ota";
constexpr char kNvsNamespace[] = "gh_n3w_ota";
constexpr char kNvsKeyMinIndexSeq[] = "min_idx_seq";
constexpr char kNvsKeyPendingSource[] = "pend_src";
constexpr char kNvsKeyPendingSeq[] = "pend_seq";
constexpr char kNvsKeyPendingJobId[] = "pend_job";
constexpr char kNvsKeyPendingVer[] = "pend_ver";

constexpr std::size_t kStreamChunkBytes = 4096U;
constexpr int kHttpTimeoutMs = 15000;
constexpr uint64_t kLocalUploadSessionTtlMs = 60000ULL;
constexpr uint32_t kWorkerTaskStackBytes = 10240U;
constexpr UBaseType_t kWorkerTaskPriority = 3U;

uint64_t monotonic_ms() {
  const int64_t now_us = esp_timer_get_time();
  return now_us <= 0 ? 0ULL : static_cast<uint64_t>(now_us / 1000);
}

void set_err(std::string *out, const char *code) {
  if (out != nullptr) *out = code;
}

std::string nvs_read_string(nvs_handle_t handle, const char *key) {
  std::size_t required = 0;
  if (nvs_get_str(handle, key, nullptr, &required) != ESP_OK || required <= 1U) {
    return {};
  }
  std::string out(required - 1U, '\0');
  if (nvs_get_str(handle, key, out.data(), &required) != ESP_OK) {
    return {};
  }
  return out;
}

}  // namespace

NodeOtaEsp32Engine::~NodeOtaEsp32Engine() {
  if (local_upload_active_.load(std::memory_order_acquire)) {
    abort_portal_firmware_stream("engine_shutdown");
  }
}

void NodeOtaEsp32Engine::configure(const NodeOtaIdentity &identity) {
  std::lock_guard<std::mutex> lock(mutex_);
  identity_ = identity;
}

bool NodeOtaEsp32Engine::is_low_battery_blocked_() const {
  return low_battery_guard_ ? low_battery_guard_() : false;
}

int64_t NodeOtaEsp32Engine::current_unix_time_() const {
  return unix_time_provider_ ? unix_time_provider_() : 0;
}

void NodeOtaEsp32Engine::run_pre_ota_safety_on_main_thread_() {
  if (pre_ota_safety_hook_) {
    pre_ota_safety_hook_();
  }
  pre_ota_safety_requested_.store(false, std::memory_order_release);
  pre_ota_safety_completed_.store(true, std::memory_order_release);
}

bool NodeOtaEsp32Engine::load_nvs_state_(
    PendingBootRecord *pending_out,
    bool *has_pending_out) {
  if (pending_out == nullptr || has_pending_out == nullptr) return false;
  *pending_out = PendingBootRecord{};
  *has_pending_out = false;

  nvs_handle_t handle = 0;
  if (nvs_open(kNvsNamespace, NVS_READONLY, &handle) != ESP_OK) {
    return false;
  }

  uint32_t seq = 1U;
  if (nvs_get_u32(handle, kNvsKeyMinIndexSeq, &seq) == ESP_OK && seq >= 1U) {
    min_index_sequence_ = seq;
  }

  uint8_t src = 0U;
  uint32_t target_seq = 0U;
  if (nvs_get_u8(handle, kNvsKeyPendingSource, &src) == ESP_OK &&
      src != 0U &&
      nvs_get_u32(handle, kNvsKeyPendingSeq, &target_seq) == ESP_OK &&
      target_seq > 0U) {
    pending_out->source = src;
    pending_out->target_fw_build_seq = target_seq;
    pending_out->job_id = nvs_read_string(handle, kNvsKeyPendingJobId);
    pending_out->target_fw_version = nvs_read_string(handle, kNvsKeyPendingVer);
    *has_pending_out = true;
  }

  nvs_close(handle);
  return true;
}

void NodeOtaEsp32Engine::save_pending_record_(const PendingBootRecord &record) {
  nvs_handle_t handle = 0;
  if (nvs_open(kNvsNamespace, NVS_READWRITE, &handle) != ESP_OK) return;
  nvs_set_u8(handle, kNvsKeyPendingSource, record.source);
  nvs_set_u32(handle, kNvsKeyPendingSeq, record.target_fw_build_seq);
  nvs_set_str(handle, kNvsKeyPendingJobId, record.job_id.c_str());
  nvs_set_str(handle, kNvsKeyPendingVer, record.target_fw_version.c_str());
  nvs_commit(handle);
  nvs_close(handle);
}

void NodeOtaEsp32Engine::clear_pending_record_() {
  nvs_handle_t handle = 0;
  if (nvs_open(kNvsNamespace, NVS_READWRITE, &handle) != ESP_OK) return;
  nvs_erase_key(handle, kNvsKeyPendingSource);
  nvs_erase_key(handle, kNvsKeyPendingSeq);
  nvs_erase_key(handle, kNvsKeyPendingJobId);
  nvs_erase_key(handle, kNvsKeyPendingVer);
  nvs_commit(handle);
  nvs_close(handle);
}

void NodeOtaEsp32Engine::save_min_index_sequence_(uint32_t sequence) {
  if (sequence <= min_index_sequence_) return;
  min_index_sequence_ = sequence;
  nvs_handle_t handle = 0;
  if (nvs_open(kNvsNamespace, NVS_READWRITE, &handle) != ESP_OK) return;
  nvs_set_u32(handle, kNvsKeyMinIndexSeq, sequence);
  nvs_commit(handle);
  nvs_close(handle);
}

void NodeOtaEsp32Engine::schedule_reboot_(uint64_t delay_ms) {
  const uint64_t now = monotonic_ms();
  std::lock_guard<std::mutex> lock(mutex_);
  reboot_at_ms_ = now + delay_ms;
  reboot_pending_.store(true, std::memory_order_release);
}

void NodeOtaEsp32Engine::on_boot_initialize(bool provisioned) {
  (void) provisioned;
  PendingBootRecord pending{};
  bool has_pending = false;
  load_nvs_state_(&pending, &has_pending);

  const esp_partition_t *running = esp_ota_get_running_partition();
  esp_ota_img_states_t ota_state = ESP_OTA_IMG_UNDEFINED;
  const bool pending_verify =
      running != nullptr &&
      esp_ota_get_state_partition(running, &ota_state) == ESP_OK &&
      ota_state == ESP_OTA_IMG_PENDING_VERIFY;

  {
    std::lock_guard<std::mutex> lock(mutex_);
    pending_boot_record_ = pending;
    has_pending_boot_record_ = has_pending;
    pending_boot_verify_.store(pending_verify, std::memory_order_release);

    if (pending_verify) {
      ESP_LOGI(
          TAG,
          "Booted pending-verify OTA image version=%s seq=%u (source=%u)",
          identity_.fw_version.c_str(),
          static_cast<unsigned>(identity_.fw_build_seq),
          static_cast<unsigned>(pending.source));
    } else if (has_pending &&
               pending.target_fw_build_seq != identity_.fw_build_seq) {
      rollback_detected_ = true;
      state_ = NodeOtaState::ROLLED_BACK;
      last_error_code_ = "boot_rollback";
      ESP_LOGW(
          TAG,
          "Detected bootloader OTA rollback: running seq=%u expected target seq=%u",
          static_cast<unsigned>(identity_.fw_build_seq),
          static_cast<unsigned>(pending.target_fw_build_seq));
    } else if (has_pending &&
               pending.target_fw_build_seq == identity_.fw_build_seq) {
      clear_pending_record_();
      has_pending_boot_record_ = false;
    }
  }
}

void NodeOtaEsp32Engine::enqueue_status_(
    NodeOtaState state,
    uint8_t progress_pct,
    const std::string &job_id,
    const std::string &error_code,
    const std::string &target_fw_version,
    uint32_t target_fw_build_seq,
    bool also_mqtt) {
  std::lock_guard<std::mutex> lock(mutex_);
  state_ = state;
  progress_pct_ = progress_pct > 100U ? 100U : progress_pct;
  last_error_code_ = error_code;
  if (!also_mqtt) return;

  NodeOtaStatusPayload payload;
  payload.node_id = current_node_id_;
  payload.hardware_model = identity_.hardware_model;
  payload.current_fw_version = identity_.fw_version;
  payload.current_fw_build_seq = identity_.fw_build_seq;
  payload.has_job_id = !job_id.empty();
  payload.job_id = job_id;
  payload.state = state;
  payload.progress_pct = progress_pct_;
  payload.has_error_code = !error_code.empty();
  payload.error_code = error_code;
  payload.has_target_fw_version = !target_fw_version.empty();
  payload.target_fw_version = target_fw_version;
  payload.has_target_fw_build_seq = target_fw_build_seq > 0U;
  payload.target_fw_build_seq = target_fw_build_seq;

  if (mqtt_status_queue_.size() >= 12U) {
    mqtt_status_queue_.pop_front();
  }
  mqtt_status_queue_.push_back(QueuedStatusReport{std::move(payload)});
}

void NodeOtaEsp32Engine::tick(
    bool provisioned,
    bool runtime_ready,
    bool wifi_connected,
    bool mqtt_connected,
    uint64_t now_ms,
    const std::string &system_id,
    const std::string &node_id,
    const std::function<bool(const std::string &, const std::string &)> &publish_mqtt) {
  (void) wifi_connected;

  // 1. Honor main-thread pre-OTA safety request (e.g. from local portal upload).
  if (pre_ota_safety_requested_.load(std::memory_order_acquire)) {
    run_pre_ota_safety_on_main_thread_();
  }

  // 2. Drain queued MQTT status messages before any pending reboot.
  if (provisioned && mqtt_connected && !system_id.empty() && !node_id.empty() &&
      publish_mqtt) {
    {
      std::lock_guard<std::mutex> lock(mutex_);
      current_node_id_ = node_id;
      if (rollback_detected_) {
        rollback_detected_ = false;
        const PendingBootRecord rec = pending_boot_record_;
        has_pending_boot_record_ = false;
        clear_pending_record_();
        NodeOtaStatusPayload rb;
        rb.node_id = node_id;
        rb.hardware_model = identity_.hardware_model;
        rb.current_fw_version = identity_.fw_version;
        rb.current_fw_build_seq = identity_.fw_build_seq;
        rb.has_job_id = !rec.job_id.empty();
        rb.job_id = rec.job_id;
        rb.state = NodeOtaState::ROLLED_BACK;
        rb.progress_pct = 0;
        rb.has_error_code = true;
        rb.error_code = "boot_rollback";
        rb.has_target_fw_version = !rec.target_fw_version.empty();
        rb.target_fw_version = rec.target_fw_version;
        rb.has_target_fw_build_seq = rec.target_fw_build_seq > 0U;
        rb.target_fw_build_seq = rec.target_fw_build_seq;
        mqtt_status_queue_.push_back(QueuedStatusReport{std::move(rb)});
        initial_idle_status_emitted_ = true;
      } else if (!initial_idle_status_emitted_ &&
                 !pending_boot_verify_.load(std::memory_order_acquire)) {
        initial_idle_status_emitted_ = true;
        NodeOtaStatusPayload idle;
        idle.node_id = node_id;
        idle.hardware_model = identity_.hardware_model;
        idle.current_fw_version = identity_.fw_version;
        idle.current_fw_build_seq = identity_.fw_build_seq;
        idle.state = NodeOtaState::IDLE;
        idle.progress_pct = 0;
        mqtt_status_queue_.push_back(QueuedStatusReport{std::move(idle)});
      }
    }

    const std::string topic = node_ota_status_topic(system_id, node_id);
    while (true) {
      QueuedStatusReport report;
      {
        std::lock_guard<std::mutex> lock(mutex_);
        if (mqtt_status_queue_.empty()) break;
        report = mqtt_status_queue_.front();
        if (report.payload.node_id.empty()) {
          report.payload.node_id = node_id;
        }
      }
      const std::string body = serialize_node_ota_status(report.payload);
      if (!publish_mqtt(topic, body)) {
        break;
      }
      std::lock_guard<std::mutex> lock(mutex_);
      if (!mqtt_status_queue_.empty()) {
        mqtt_status_queue_.pop_front();
      }
    }
  }

  // 3. Delayed reboot after OTA commit (allows MQTT / HTTP status flush).
  if (reboot_pending_.load(std::memory_order_acquire)) {
    uint64_t target_ms = 0;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      target_ms = reboot_at_ms_;
    }
    if (monotonic_ms() >= target_ms) {
      ESP_LOGI(TAG, "Restarting ESP32-C6 into newly flashed OTA slot");
      esp_restart();
    }
    return;
  }

  // 4. Dual-slot bootloader health confirmation / automatic rollback watchdog.
  if (pending_boot_verify_.load(std::memory_order_acquire)) {
    bool is_mqtt_origin = false;
    PendingBootRecord rec{};
    {
      std::lock_guard<std::mutex> lock(mutex_);
      is_mqtt_origin = has_pending_boot_record_ &&
                       pending_boot_record_.source ==
                           static_cast<uint8_t>(OtaSource::MQTT);
      rec = pending_boot_record_;
    }

    bool should_confirm = false;
    if (is_mqtt_origin && provisioned) {
      if (runtime_ready && mqtt_connected) {
        should_confirm = true;
      } else if (now_ms >= kNodeOtaMqttBootVerifyTimeoutMs) {
        ESP_LOGE(
            TAG,
            "Post-OTA MQTT health check timed out after %u ms; rolling back",
            static_cast<unsigned>(kNodeOtaMqttBootVerifyTimeoutMs));
        esp_ota_mark_app_invalid_rollback_and_reboot();
        return;
      }
    } else {
      if (now_ms >= kNodeOtaPortalBootVerifyUptimeMs) {
        should_confirm = true;
      }
    }

    if (should_confirm) {
      const esp_err_t mark_err = esp_ota_mark_app_valid_cancel_rollback();
      if (mark_err == ESP_OK) {
        pending_boot_verify_.store(false, std::memory_order_release);
        clear_pending_record_();
        {
          std::lock_guard<std::mutex> lock(mutex_);
          has_pending_boot_record_ = false;
          initial_idle_status_emitted_ = true;
        }
        ESP_LOGI(
            TAG,
            "Confirmed OTA image valid and cancelled rollback (version=%s seq=%u)",
            identity_.fw_version.c_str(),
            static_cast<unsigned>(identity_.fw_build_seq));
        if (is_mqtt_origin && provisioned) {
          enqueue_status_(
              NodeOtaState::SUCCEEDED,
              100U,
              rec.job_id,
              "",
              identity_.fw_version,
              identity_.fw_build_seq,
              true);
        }
      } else {
        ESP_LOGE(TAG, "esp_ota_mark_app_valid_cancel_rollback failed err=%d", static_cast<int>(mark_err));
      }
    }
  }

  // 5. Launch background tasks requested by local 47113 portal (safe on main thread).
  if (portal_check_requested_.exchange(false, std::memory_order_acq_rel)) {
    if (!ota_in_progress()) {
      busy_.store(true, std::memory_order_release);
      auto *job = new WorkerJob{};
      job->kind = WorkerJob::Kind::PORTAL_CHECK;
      auto *ctx = new std::pair<NodeOtaEsp32Engine *, WorkerJob *>(this, job);
      if (xTaskCreate(
              &NodeOtaEsp32Engine::worker_task_entry_,
              "n3w_ota_chk",
              kWorkerTaskStackBytes,
              ctx,
              kWorkerTaskPriority,
              nullptr) != pdPASS) {
        delete job;
        delete ctx;
        busy_.store(false, std::memory_order_release);
        enqueue_status_(NodeOtaState::FAILED, 0, "", "worker_spawn_failed", "", 0, false);
      }
    }
  }

  if (portal_install_requested_.exchange(false, std::memory_order_acq_rel)) {
    if (!ota_in_progress()) {
      if (is_low_battery_blocked_()) {
        enqueue_status_(NodeOtaState::REJECTED, 0, "", "low_battery", "", 0, false);
      } else {
        NodeOtaReleaseDocument rel{};
        bool have_rel = false;
        {
          std::lock_guard<std::mutex> lock(mutex_);
          have_rel = update_available_;
          rel = available_release_;
        }
        if (!have_rel) {
          enqueue_status_(NodeOtaState::FAILED, 0, "", "no_update_checked", "", 0, false);
        } else {
          run_pre_ota_safety_on_main_thread_();
          busy_.store(true, std::memory_order_release);
          auto *job = new WorkerJob{};
          job->kind = WorkerJob::Kind::PORTAL_ONLINE_INSTALL;
          job->target_release = rel;
          auto *ctx = new std::pair<NodeOtaEsp32Engine *, WorkerJob *>(this, job);
          if (xTaskCreate(
                  &NodeOtaEsp32Engine::worker_task_entry_,
                  "n3w_ota_ins",
                  kWorkerTaskStackBytes,
                  ctx,
                  kWorkerTaskPriority,
                  nullptr) != pdPASS) {
            delete job;
            delete ctx;
            busy_.store(false, std::memory_order_release);
            enqueue_status_(NodeOtaState::FAILED, 0, "", "worker_spawn_failed", "", 0, false);
          }
        }
      }
    }
  }
}

void NodeOtaEsp32Engine::handle_mqtt_command(
    const std::string &raw_json,
    const std::string &system_id,
    const std::string &node_id,
    const std::string &ca_pem,
    const std::string &tls_server_name) {
  (void) system_id;
  {
    std::lock_guard<std::mutex> lock(mutex_);
    current_node_id_ = node_id;
  }

  NodeOtaCommandDocument cmd;
  std::string parse_err;
  if (!parse_node_ota_command(raw_json, &cmd, &parse_err)) {
    ESP_LOGW(TAG, "Rejected malformed OTA command: %s", parse_err.c_str());
    enqueue_status_(NodeOtaState::REJECTED, 0, "", parse_err, "", 0, true);
    return;
  }

  NodeOtaCommandAdmission admission;
  {
    std::lock_guard<std::mutex> lock(mutex_);
    admission = evaluate_node_ota_command_admission(
        cmd,
        identity_,
        node_id,
        current_unix_time_(),
        is_low_battery_blocked_(),
        ota_in_progress(),
        deduplicator_);
    if (admission.accepted) {
      deduplicator_.record(cmd.job_id);
    }
  }

  if (!admission.accepted) {
    ESP_LOGI(
        TAG,
        "OTA command job=%s disposition=%s err=%s",
        cmd.job_id.c_str(),
        node_ota_state_name(admission.response_state),
        admission.error_code.c_str());
    enqueue_status_(
        admission.response_state,
        admission.response_state == NodeOtaState::ALREADY_INSTALLED ? 100U : 0U,
        cmd.job_id,
        admission.error_code,
        cmd.fw_version,
        cmd.fw_build_seq,
        true);
    return;
  }

  // Run hardware pre-OTA safety (LED OFF + RS485 high-Z) on main loop before worker starts.
  run_pre_ota_safety_on_main_thread_();
  busy_.store(true, std::memory_order_release);
  enqueue_status_(
      NodeOtaState::ACCEPTED,
      0U,
      cmd.job_id,
      "",
      cmd.fw_version,
      cmd.fw_build_seq,
      true);

  auto *job = new WorkerJob{};
  job->kind = WorkerJob::Kind::MQTT_INSTALL;
  job->command = std::move(cmd);
  job->ca_pem = ca_pem;
  job->tls_server_name = tls_server_name;
  auto *ctx = new std::pair<NodeOtaEsp32Engine *, WorkerJob *>(this, job);
  if (xTaskCreate(
          &NodeOtaEsp32Engine::worker_task_entry_,
          "n3w_ota_mqtt",
          kWorkerTaskStackBytes,
          ctx,
          kWorkerTaskPriority,
          nullptr) != pdPASS) {
    const std::string job_id = job->command.job_id;
    const std::string fw_ver = job->command.fw_version;
    const uint32_t fw_seq = job->command.fw_build_seq;
    delete job;
    delete ctx;
    busy_.store(false, std::memory_order_release);
    enqueue_status_(
        NodeOtaState::FAILED, 0, job_id, "worker_spawn_failed", fw_ver, fw_seq, true);
  }
}

void NodeOtaEsp32Engine::worker_task_entry_(void *arg) {
  auto *pair_ptr = static_cast<std::pair<NodeOtaEsp32Engine *, WorkerJob *> *>(arg);
  if (pair_ptr != nullptr) {
    NodeOtaEsp32Engine *engine = pair_ptr->first;
    std::unique_ptr<WorkerJob> job(pair_ptr->second);
    delete pair_ptr;
    if (engine != nullptr && job != nullptr) {
      engine->run_worker_job_(*job);
    }
  }
  vTaskDelete(nullptr);
}

void NodeOtaEsp32Engine::run_worker_job_(const WorkerJob &job) {
  switch (job.kind) {
    case WorkerJob::Kind::MQTT_INSTALL:
      run_mqtt_install_job_(job);
      break;
    case WorkerJob::Kind::PORTAL_CHECK:
      run_portal_check_job_();
      break;
    case WorkerJob::Kind::PORTAL_ONLINE_INSTALL:
      run_portal_online_install_job_(job);
      break;
  }
  busy_.store(false, std::memory_order_release);
}

bool NodeOtaEsp32Engine::http_fetch_buffer_(
    const std::string &url,
    const std::string &ca_pem,
    const std::string &tls_server_name,
    const std::string &bearer_token,
    bool use_public_crt_bundle,
    std::size_t max_bytes,
    std::string *out_body,
    std::string *error_code) const {
  if (out_body == nullptr) {
    set_err(error_code, "invalid_argument");
    return false;
  }
  out_body->clear();

  esp_http_client_config_t cfg{};
  cfg.url = url.c_str();
  cfg.method = HTTP_METHOD_GET;
  cfg.timeout_ms = kHttpTimeoutMs;
  cfg.buffer_size = 4096;
  cfg.buffer_size_tx = 1024;
  if (use_public_crt_bundle) {
    cfg.crt_bundle_attach = esp_crt_bundle_attach;
  } else {
    cfg.cert_pem = ca_pem.empty() ? nullptr : ca_pem.c_str();
    cfg.common_name = tls_server_name.empty() ? nullptr : tls_server_name.c_str();
  }

  esp_http_client_handle_t client = esp_http_client_init(&cfg);
  if (client == nullptr) {
    set_err(error_code, "http_init_failed");
    return false;
  }
  if (!bearer_token.empty()) {
    const std::string auth = "Bearer " + bearer_token;
    esp_http_client_set_header(client, "Authorization", auth.c_str());
  }

  esp_err_t err = esp_http_client_open(client, 0);
  if (err != ESP_OK) {
    esp_http_client_cleanup(client);
    set_err(error_code, "http_connect_failed");
    return false;
  }
  const int64_t content_len = esp_http_client_fetch_headers(client);
  const int status = esp_http_client_get_status_code(client);
  if (status != 200) {
    esp_http_client_close(client);
    esp_http_client_cleanup(client);
    set_err(error_code, "http_status_error");
    return false;
  }
  if (content_len > 0 && static_cast<std::size_t>(content_len) > max_bytes) {
    esp_http_client_close(client);
    esp_http_client_cleanup(client);
    set_err(error_code, "http_body_too_large");
    return false;
  }

  std::array<char, 1024> buf{};
  while (true) {
    const int n = esp_http_client_read(client, buf.data(), buf.size());
    if (n < 0) {
      esp_http_client_close(client);
      esp_http_client_cleanup(client);
      set_err(error_code, "http_read_failed");
      return false;
    }
    if (n == 0) break;
    if (out_body->size() + static_cast<std::size_t>(n) > max_bytes) {
      esp_http_client_close(client);
      esp_http_client_cleanup(client);
      set_err(error_code, "http_body_too_large");
      return false;
    }
    out_body->append(buf.data(), static_cast<std::size_t>(n));
  }

  esp_http_client_close(client);
  esp_http_client_cleanup(client);
  return true;
}

bool NodeOtaEsp32Engine::http_stream_firmware_to_ota_(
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
    std::string *error_code) {
  const esp_partition_t *update_partition = esp_ota_get_next_update_partition(nullptr);
  if (update_partition == nullptr) {
    set_err(error_code, "ota_partition_missing");
    return false;
  }
  if (expected_size_bytes > update_partition->size) {
    set_err(error_code, "firmware_exceeds_partition");
    return false;
  }

  NodeOtaStreamVerifier verifier;
  if (!verifier.begin(expected_size_bytes, expected_sha256)) {
    set_err(error_code, "verifier_init_failed");
    return false;
  }

  esp_http_client_config_t cfg{};
  cfg.url = url.c_str();
  cfg.method = HTTP_METHOD_GET;
  cfg.timeout_ms = kHttpTimeoutMs;
  cfg.buffer_size = kStreamChunkBytes;
  cfg.buffer_size_tx = 1024;
  if (use_public_crt_bundle) {
    cfg.crt_bundle_attach = esp_crt_bundle_attach;
  } else {
    cfg.cert_pem = ca_pem.empty() ? nullptr : ca_pem.c_str();
    cfg.common_name = tls_server_name.empty() ? nullptr : tls_server_name.c_str();
  }

  esp_http_client_handle_t client = esp_http_client_init(&cfg);
  if (client == nullptr) {
    set_err(error_code, "http_init_failed");
    return false;
  }
  if (!bearer_token.empty()) {
    const std::string auth = "Bearer " + bearer_token;
    esp_http_client_set_header(client, "Authorization", auth.c_str());
  }

  if (esp_http_client_open(client, 0) != ESP_OK) {
    esp_http_client_cleanup(client);
    set_err(error_code, "http_connect_failed");
    return false;
  }
  const int64_t content_len = esp_http_client_fetch_headers(client);
  const int status = esp_http_client_get_status_code(client);
  if (status != 200) {
    esp_http_client_close(client);
    esp_http_client_cleanup(client);
    set_err(error_code, "http_status_error");
    return false;
  }
  if (content_len > 0 && static_cast<uint64_t>(content_len) != expected_size_bytes) {
    esp_http_client_close(client);
    esp_http_client_cleanup(client);
    set_err(error_code, "firmware_size_mismatch");
    return false;
  }

  // Wait briefly so main-thread soil_power_down completes GPIO15 pull-low.
  vTaskDelay(pdMS_TO_TICKS(50));

  esp_ota_handle_t ota_handle = 0;
  if (esp_ota_begin(update_partition, OTA_WITH_SEQUENTIAL_WRITES, &ota_handle) != ESP_OK) {
    esp_http_client_close(client);
    esp_http_client_cleanup(client);
    set_err(error_code, "ota_begin_failed");
    return false;
  }

  std::vector<uint8_t> chunk(kStreamChunkBytes);
  uint8_t last_reported_bucket = 0;
  enqueue_status_(
      NodeOtaState::DOWNLOADING,
      0U,
      job_id,
      "",
      target_fw_version,
      target_fw_build_seq,
      emit_mqtt_progress);

  while (true) {
    const int n = esp_http_client_read(
        client, reinterpret_cast<char *>(chunk.data()), chunk.size());
    if (n < 0) {
      esp_ota_abort(ota_handle);
      esp_http_client_close(client);
      esp_http_client_cleanup(client);
      set_err(error_code, "http_read_failed");
      return false;
    }
    if (n == 0) break;

    std::string ver_err;
    if (!verifier.update(chunk.data(), static_cast<std::size_t>(n), &ver_err)) {
      esp_ota_abort(ota_handle);
      esp_http_client_close(client);
      esp_http_client_cleanup(client);
      if (error_code != nullptr) *error_code = ver_err;
      return false;
    }
    if (esp_ota_write(ota_handle, chunk.data(), static_cast<std::size_t>(n)) != ESP_OK) {
      esp_ota_abort(ota_handle);
      esp_http_client_close(client);
      esp_http_client_cleanup(client);
      set_err(error_code, "ota_write_failed");
      return false;
    }

    const uint8_t pct = verifier.progress_pct();
    const uint8_t bucket = static_cast<uint8_t>(pct / 25U);
    if (bucket > last_reported_bucket && pct < 100U) {
      last_reported_bucket = bucket;
      enqueue_status_(
          NodeOtaState::DOWNLOADING,
          pct,
          job_id,
          "",
          target_fw_version,
          target_fw_build_seq,
          emit_mqtt_progress);
    } else {
      std::lock_guard<std::mutex> lock(mutex_);
      progress_pct_ = pct;
    }
  }

  esp_http_client_close(client);
  esp_http_client_cleanup(client);

  enqueue_status_(
      NodeOtaState::VERIFYING,
      100U,
      job_id,
      "",
      target_fw_version,
      target_fw_build_seq,
      emit_mqtt_progress);

  std::string finish_err;
  if (!verifier.finish(&finish_err)) {
    esp_ota_abort(ota_handle);
    if (error_code != nullptr) *error_code = finish_err;
    return false;
  }

  enqueue_status_(
      NodeOtaState::FLASHING,
      100U,
      job_id,
      "",
      target_fw_version,
      target_fw_build_seq,
      emit_mqtt_progress);

  if (esp_ota_end(ota_handle) != ESP_OK) {
    set_err(error_code, "ota_end_failed");
    return false;
  }
  if (esp_ota_set_boot_partition(update_partition) != ESP_OK) {
    set_err(error_code, "ota_set_boot_failed");
    return false;
  }
  return true;
}

void NodeOtaEsp32Engine::run_mqtt_install_job_(const WorkerJob &job) {
  const auto &cmd = job.command;
  NodeOtaIdentity identity_copy;
  {
    std::lock_guard<std::mutex> lock(mutex_);
    identity_copy = identity_;
  }

  std::string release_json;
  std::string release_sig;
  std::string err;
  if (!http_fetch_buffer_(
          cmd.release_url,
          job.ca_pem,
          job.tls_server_name,
          cmd.download_token,
          false,
          kNodeOtaReleaseMaxBytes,
          &release_json,
          &err) ||
      !http_fetch_buffer_(
          cmd.release_sig_url,
          job.ca_pem,
          job.tls_server_name,
          cmd.download_token,
          false,
          kNodeOtaEd25519SignatureBytes,
          &release_sig,
          &err)) {
    enqueue_status_(
        NodeOtaState::FAILED, 0, cmd.job_id, err, cmd.fw_version, cmd.fw_build_seq, true);
    return;
  }

  NodeOtaReleaseDocument release;
  if (!verify_and_parse_node_ota_release(
          release_json,
          reinterpret_cast<const uint8_t *>(release_sig.data()),
          release_sig.size(),
          identity_copy,
          current_unix_time_(),
          "",
          &release,
          &err)) {
    enqueue_status_(
        NodeOtaState::FAILED, 0, cmd.job_id, err, cmd.fw_version, cmd.fw_build_seq, true);
    return;
  }

  // Cross-bind command fields against the Ed25519-signed release manifest.
  if (release.hardware_model != cmd.hardware_model ||
      release.fw_version != cmd.fw_version ||
      release.fw_build_seq != cmd.fw_build_seq ||
      release.firmware_sha256 != cmd.firmware_sha256 ||
      release.firmware_size_bytes != cmd.firmware_size_bytes) {
    enqueue_status_(
        NodeOtaState::FAILED,
        0,
        cmd.job_id,
        "command_release_mismatch",
        cmd.fw_version,
        cmd.fw_build_seq,
        true);
    return;
  }

  const auto elig = evaluate_node_ota_eligibility(
      identity_copy.hardware_model,
      identity_copy.fw_version,
      identity_copy.fw_build_seq,
      release.hardware_model,
      release.fw_version,
      release.fw_build_seq,
      release.minimum_from_seq);
  if (elig.result == NodeOtaEligibility::ALREADY_UP_TO_DATE) {
    enqueue_status_(
        NodeOtaState::ALREADY_INSTALLED,
        100U,
        cmd.job_id,
        "",
        cmd.fw_version,
        cmd.fw_build_seq,
        true);
    return;
  }
  if (elig.result != NodeOtaEligibility::UPGRADE_AVAILABLE) {
    enqueue_status_(
        NodeOtaState::REJECTED,
        0,
        cmd.job_id,
        elig.error_code,
        cmd.fw_version,
        cmd.fw_build_seq,
        true);
    return;
  }

  if (!http_stream_firmware_to_ota_(
          cmd.firmware_url,
          job.ca_pem,
          job.tls_server_name,
          cmd.download_token,
          false,
          release.firmware_size_bytes,
          release.firmware_sha256,
          cmd.job_id,
          release.fw_version,
          release.fw_build_seq,
          true,
          &err)) {
    enqueue_status_(
        NodeOtaState::FAILED, 0, cmd.job_id, err, cmd.fw_version, cmd.fw_build_seq, true);
    return;
  }

  PendingBootRecord rec;
  rec.source = static_cast<uint8_t>(OtaSource::MQTT);
  rec.target_fw_build_seq = release.fw_build_seq;
  rec.job_id = cmd.job_id;
  rec.target_fw_version = release.fw_version;
  save_pending_record_(rec);

  enqueue_status_(
      NodeOtaState::REBOOTING,
      100U,
      cmd.job_id,
      "",
      release.fw_version,
      release.fw_build_seq,
      true);
  schedule_reboot_(1500ULL);
}

void NodeOtaEsp32Engine::run_portal_check_job_() {
  NodeOtaIdentity identity_copy;
  uint32_t min_seq = 1U;
  {
    std::lock_guard<std::mutex> lock(mutex_);
    identity_copy = identity_;
    min_seq = min_index_sequence_;
    state_ = NodeOtaState::VERIFYING;
    progress_pct_ = 0U;
    last_error_code_.clear();
  }

  const std::string index_url =
      node_ota_join_channel_url(identity_copy.channel_base_url, "index.json");
  const std::string index_sig_url =
      node_ota_join_channel_url(identity_copy.channel_base_url, "index.json.sig");

  std::string index_json;
  std::string index_sig;
  std::string err;
  if (!http_fetch_buffer_(
          index_url, "", "", "", true, kNodeOtaIndexMaxBytes, &index_json, &err) ||
      !http_fetch_buffer_(
          index_sig_url,
          "",
          "",
          "",
          true,
          kNodeOtaEd25519SignatureBytes,
          &index_sig,
          &err)) {
    enqueue_status_(NodeOtaState::FAILED, 0, "", err, "", 0, false);
    return;
  }

  NodeOtaIndexDocument idx;
  if (!verify_and_parse_node_ota_index(
          index_json,
          reinterpret_cast<const uint8_t *>(index_sig.data()),
          index_sig.size(),
          identity_copy,
          current_unix_time_(),
          min_seq,
          &idx,
          &err)) {
    enqueue_status_(NodeOtaState::FAILED, 0, "", err, "", 0, false);
    return;
  }
  save_min_index_sequence_(idx.sequence);

  const NodeOtaIndexEntry *matched = nullptr;
  for (const auto &entry : idx.entries) {
    if (entry.hardware_model == identity_copy.hardware_model) {
      matched = &entry;
      break;
    }
  }
  if (matched == nullptr) {
    enqueue_status_(NodeOtaState::FAILED, 0, "", "hardware_model_not_in_index", "", 0, false);
    return;
  }

  const std::string rel_url =
      node_ota_join_channel_url(identity_copy.channel_base_url, matched->release_path);
  const std::string rel_sig_url = rel_url + ".sig";
  std::string rel_json;
  std::string rel_sig;
  if (!http_fetch_buffer_(
          rel_url, "", "", "", true, kNodeOtaReleaseMaxBytes, &rel_json, &err) ||
      !http_fetch_buffer_(
          rel_sig_url,
          "",
          "",
          "",
          true,
          kNodeOtaEd25519SignatureBytes,
          &rel_sig,
          &err)) {
    enqueue_status_(NodeOtaState::FAILED, 0, "", err, "", 0, false);
    return;
  }

  NodeOtaReleaseDocument rel;
  if (!verify_and_parse_node_ota_release(
          rel_json,
          reinterpret_cast<const uint8_t *>(rel_sig.data()),
          rel_sig.size(),
          identity_copy,
          current_unix_time_(),
          matched->release_sha256,
          &rel,
          &err)) {
    enqueue_status_(NodeOtaState::FAILED, 0, "", err, "", 0, false);
    return;
  }

  const auto elig = evaluate_node_ota_eligibility(
      identity_copy.hardware_model,
      identity_copy.fw_version,
      identity_copy.fw_build_seq,
      rel.hardware_model,
      rel.fw_version,
      rel.fw_build_seq,
      rel.minimum_from_seq);

  std::lock_guard<std::mutex> lock(mutex_);
  if (elig.result == NodeOtaEligibility::UPGRADE_AVAILABLE) {
    update_available_ = true;
    available_release_ = std::move(rel);
    state_ = NodeOtaState::IDLE;
    progress_pct_ = 0U;
    last_error_code_.clear();
  } else if (elig.result == NodeOtaEligibility::ALREADY_UP_TO_DATE) {
    update_available_ = false;
    available_release_ = NodeOtaReleaseDocument{};
    state_ = NodeOtaState::ALREADY_INSTALLED;
    progress_pct_ = 100U;
    last_error_code_.clear();
  } else {
    update_available_ = false;
    available_release_ = NodeOtaReleaseDocument{};
    state_ = NodeOtaState::REJECTED;
    progress_pct_ = 0U;
    last_error_code_ = elig.error_code;
  }
}

void NodeOtaEsp32Engine::run_portal_online_install_job_(const WorkerJob &job) {
  NodeOtaIdentity identity_copy;
  {
    std::lock_guard<std::mutex> lock(mutex_);
    identity_copy = identity_;
  }
  const auto &rel = job.target_release;
  const std::string fw_url =
      node_ota_join_channel_url(identity_copy.channel_base_url, rel.firmware_path);
  if (fw_url.empty()) {
    enqueue_status_(NodeOtaState::FAILED, 0, "", "invalid_firmware_url", "", 0, false);
    return;
  }

  std::string err;
  if (!http_stream_firmware_to_ota_(
          fw_url,
          "",
          "",
          "",
          true,
          rel.firmware_size_bytes,
          rel.firmware_sha256,
          "",
          rel.fw_version,
          rel.fw_build_seq,
          false,
          &err)) {
    enqueue_status_(NodeOtaState::FAILED, 0, "", err, rel.fw_version, rel.fw_build_seq, false);
    return;
  }

  PendingBootRecord rec;
  rec.source = static_cast<uint8_t>(OtaSource::PORTAL);
  rec.target_fw_build_seq = rel.fw_build_seq;
  rec.target_fw_version = rel.fw_version;
  save_pending_record_(rec);

  enqueue_status_(NodeOtaState::REBOOTING, 100U, "", "", rel.fw_version, rel.fw_build_seq, false);
  schedule_reboot_(1500ULL);
}

NodeOtaPortalStatusSnapshot NodeOtaEsp32Engine::portal_status(
    bool maintenance_mode) const {
  std::lock_guard<std::mutex> lock(mutex_);
  NodeOtaPortalStatusSnapshot snap;
  snap.hardware_model = identity_.hardware_model;
  snap.fw_version = identity_.fw_version;
  snap.fw_build_seq = identity_.fw_build_seq;
  snap.public_key_configured = identity_.public_key_configured;
  snap.maintenance_mode = maintenance_mode;
  snap.busy = ota_in_progress();
  snap.state = state_;
  snap.progress_pct = progress_pct_;
  snap.error_code = last_error_code_;
  snap.update_available = update_available_;
  if (update_available_) {
    snap.available_fw_version = available_release_.fw_version;
    snap.available_fw_build_seq = available_release_.fw_build_seq;
    snap.available_release_notes = available_release_.release_notes;
  }
  snap.pending_boot_verify = pending_boot_verify_.load(std::memory_order_acquire);
  snap.reboot_pending = reboot_pending_.load(std::memory_order_acquire);
  return snap;
}

bool NodeOtaEsp32Engine::request_portal_online_check(std::string *error_code) {
  {
    std::lock_guard<std::mutex> lock(mutex_);
    if (!identity_.public_key_configured) {
      set_err(error_code, "public_key_unconfigured");
      return false;
    }
  }
  if (ota_in_progress()) {
    set_err(error_code, "ota_busy");
    return false;
  }
  portal_check_requested_.store(true, std::memory_order_release);
  return true;
}

bool NodeOtaEsp32Engine::request_portal_online_install(std::string *error_code) {
  {
    std::lock_guard<std::mutex> lock(mutex_);
    if (!identity_.public_key_configured) {
      set_err(error_code, "public_key_unconfigured");
      return false;
    }
    if (!update_available_) {
      set_err(error_code, "no_update_checked");
      return false;
    }
  }
  if (is_low_battery_blocked_()) {
    set_err(error_code, "low_battery");
    return false;
  }
  if (ota_in_progress()) {
    set_err(error_code, "ota_busy");
    return false;
  }
  portal_install_requested_.store(true, std::memory_order_release);
  return true;
}

bool NodeOtaEsp32Engine::arm_portal_local_upload(
    const std::string &release_json_b64,
    const std::string &release_sig_b64,
    uint64_t now_ms,
    std::string *session_id,
    uint32_t *expected_size_bytes,
    std::string *error_code) {
  if (session_id == nullptr || expected_size_bytes == nullptr) {
    set_err(error_code, "invalid_argument");
    return false;
  }
  if (is_low_battery_blocked_()) {
    set_err(error_code, "low_battery");
    return false;
  }
  if (ota_in_progress()) {
    set_err(error_code, "ota_busy");
    return false;
  }

  std::vector<uint8_t> rel_bytes;
  std::vector<uint8_t> sig_bytes;
  if (!node_ota_base64_decode(release_json_b64, &rel_bytes) ||
      !node_ota_base64_decode(release_sig_b64, &sig_bytes)) {
    set_err(error_code, "base64_invalid");
    return false;
  }
  const std::string rel_json(
      reinterpret_cast<const char *>(rel_bytes.data()), rel_bytes.size());

  NodeOtaIdentity identity_copy;
  {
    std::lock_guard<std::mutex> lock(mutex_);
    identity_copy = identity_;
  }
  NodeOtaReleaseDocument rel;
  if (!verify_and_parse_node_ota_release(
          rel_json,
          sig_bytes.data(),
          sig_bytes.size(),
          identity_copy,
          current_unix_time_(),
          "",
          &rel,
          error_code)) {
    return false;
  }

  const auto elig = evaluate_node_ota_eligibility(
      identity_copy.hardware_model,
      identity_copy.fw_version,
      identity_copy.fw_build_seq,
      rel.hardware_model,
      rel.fw_version,
      rel.fw_build_seq,
      rel.minimum_from_seq);
  if (elig.result == NodeOtaEligibility::ALREADY_UP_TO_DATE) {
    set_err(error_code, "already_installed");
    return false;
  }
  if (elig.result != NodeOtaEligibility::UPGRADE_AVAILABLE) {
    if (error_code != nullptr) *error_code = elig.error_code;
    return false;
  }

  std::array<uint8_t, 12> rand_bytes{};
  if (!random_provider_ || !random_provider_(rand_bytes.data(), rand_bytes.size())) {
    set_err(error_code, "random_unavailable");
    return false;
  }
  const std::string sid = node_ota_hex_lower(rand_bytes.data(), rand_bytes.size());

  {
    std::lock_guard<std::mutex> lock(mutex_);
    local_upload_session_id_ = sid;
    local_upload_expires_at_ms_ = now_ms + kLocalUploadSessionTtlMs;
    local_upload_release_ = rel;
    state_ = NodeOtaState::ACCEPTED;
    progress_pct_ = 0U;
    last_error_code_.clear();
  }
  // Request main loop to execute LED OFF + RS485 high-Z before firmware upload begins.
  pre_ota_safety_completed_.store(false, std::memory_order_release);
  pre_ota_safety_requested_.store(true, std::memory_order_release);

  *session_id = sid;
  *expected_size_bytes = rel.firmware_size_bytes;
  return true;
}

bool NodeOtaEsp32Engine::begin_portal_firmware_stream(
    const std::string &session_id,
    uint64_t now_ms,
    uint32_t content_len,
    std::string *error_code) {
  if (is_low_battery_blocked_()) {
    set_err(error_code, "low_battery");
    return false;
  }
  if (busy_.load(std::memory_order_acquire) ||
      local_upload_active_.load(std::memory_order_acquire)) {
    set_err(error_code, "ota_busy");
    return false;
  }

  NodeOtaReleaseDocument rel;
  {
    std::lock_guard<std::mutex> lock(mutex_);
    if (local_upload_session_id_.empty() ||
        session_id.size() != local_upload_session_id_.size() ||
        !node_ota_constant_time_equal(
            reinterpret_cast<const uint8_t *>(session_id.data()),
            reinterpret_cast<const uint8_t *>(local_upload_session_id_.data()),
            session_id.size()) ||
        now_ms > local_upload_expires_at_ms_) {
      set_err(error_code, "upload_session_invalid");
      return false;
    }
    rel = local_upload_release_;
    // Single-use session ID.
    local_upload_session_id_.clear();
  }

  if (content_len != rel.firmware_size_bytes) {
    set_err(error_code, "firmware_size_mismatch");
    return false;
  }

  // Wait up to 500 ms for main loop to finish pre-OTA hardware safety hook.
  for (int i = 0; i < 25 && !pre_ota_safety_completed_.load(std::memory_order_acquire); ++i) {
    vTaskDelay(pdMS_TO_TICKS(20));
  }
  vTaskDelay(pdMS_TO_TICKS(30));

  const esp_partition_t *update_partition = esp_ota_get_next_update_partition(nullptr);
  if (update_partition == nullptr || rel.firmware_size_bytes > update_partition->size) {
    set_err(error_code, "ota_partition_missing");
    return false;
  }

  if (!local_upload_verifier_.begin(rel.firmware_size_bytes, rel.firmware_sha256)) {
    set_err(error_code, "verifier_init_failed");
    return false;
  }

  esp_ota_handle_t handle = 0;
  if (esp_ota_begin(update_partition, OTA_WITH_SEQUENTIAL_WRITES, &handle) != ESP_OK) {
    set_err(error_code, "ota_begin_failed");
    return false;
  }

  {
    std::lock_guard<std::mutex> lock(mutex_);
    local_upload_ota_handle_ = static_cast<uint32_t>(handle);
    local_upload_partition_ = update_partition;
    state_ = NodeOtaState::DOWNLOADING;
    progress_pct_ = 0U;
    last_error_code_.clear();
  }
  local_upload_active_.store(true, std::memory_order_release);
  return true;
}

bool NodeOtaEsp32Engine::write_portal_firmware_chunk(
    const uint8_t *data,
    std::size_t len,
    std::string *error_code) {
  if (!local_upload_active_.load(std::memory_order_acquire)) {
    set_err(error_code, "upload_not_active");
    return false;
  }
  if (!local_upload_verifier_.update(data, len, error_code)) {
    abort_portal_firmware_stream(error_code != nullptr ? *error_code : "verify_failed");
    return false;
  }
  const esp_ota_handle_t handle =
      static_cast<esp_ota_handle_t>(local_upload_ota_handle_);
  if (esp_ota_write(handle, data, len) != ESP_OK) {
    set_err(error_code, "ota_write_failed");
    abort_portal_firmware_stream("ota_write_failed");
    return false;
  }
  std::lock_guard<std::mutex> lock(mutex_);
  progress_pct_ = local_upload_verifier_.progress_pct();
  return true;
}

bool NodeOtaEsp32Engine::finish_portal_firmware_stream(std::string *error_code) {
  if (!local_upload_active_.load(std::memory_order_acquire)) {
    set_err(error_code, "upload_not_active");
    return false;
  }
  const esp_ota_handle_t handle =
      static_cast<esp_ota_handle_t>(local_upload_ota_handle_);
  const auto *partition =
      static_cast<const esp_partition_t *>(local_upload_partition_);

  if (!local_upload_verifier_.finish(error_code)) {
    abort_portal_firmware_stream(error_code != nullptr ? *error_code : "firmware_sha256_mismatch");
    return false;
  }
  if (esp_ota_end(handle) != ESP_OK) {
    local_upload_active_.store(false, std::memory_order_release);
    enqueue_status_(NodeOtaState::FAILED, 0, "", "ota_end_failed", "", 0, false);
    set_err(error_code, "ota_end_failed");
    return false;
  }
  if (partition == nullptr || esp_ota_set_boot_partition(partition) != ESP_OK) {
    local_upload_active_.store(false, std::memory_order_release);
    enqueue_status_(NodeOtaState::FAILED, 0, "", "ota_set_boot_failed", "", 0, false);
    set_err(error_code, "ota_set_boot_failed");
    return false;
  }

  local_upload_active_.store(false, std::memory_order_release);
  local_upload_ota_handle_ = 0U;
  local_upload_partition_ = nullptr;

  NodeOtaReleaseDocument rel;
  {
    std::lock_guard<std::mutex> lock(mutex_);
    rel = local_upload_release_;
  }
  PendingBootRecord rec;
  rec.source = static_cast<uint8_t>(OtaSource::PORTAL);
  rec.target_fw_build_seq = rel.fw_build_seq;
  rec.target_fw_version = rel.fw_version;
  save_pending_record_(rec);

  enqueue_status_(NodeOtaState::REBOOTING, 100U, "", "", rel.fw_version, rel.fw_build_seq, false);
  schedule_reboot_(1500ULL);
  return true;
}

void NodeOtaEsp32Engine::abort_portal_firmware_stream(
    const std::string &error_code) {
  if (local_upload_active_.exchange(false, std::memory_order_acq_rel)) {
    const esp_ota_handle_t handle =
        static_cast<esp_ota_handle_t>(local_upload_ota_handle_);
    if (handle != 0U) {
      esp_ota_abort(handle);
    }
    local_upload_ota_handle_ = 0U;
    local_upload_partition_ = nullptr;
  }
  enqueue_status_(NodeOtaState::FAILED, 0, "", error_code, "", 0, false);
}

}  // namespace esphome::greenhouse_n3w_core

#endif  // USE_ESP32
