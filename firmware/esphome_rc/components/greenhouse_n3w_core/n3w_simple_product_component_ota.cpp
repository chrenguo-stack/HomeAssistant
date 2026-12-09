#include "n3w_simple_product_component.h"

#include <algorithm>
#include <string>

#ifdef USE_MQTT
#include "esphome/components/mqtt/mqtt_client.h"
#endif
#ifdef USE_WIFI
#include "esphome/components/wifi/wifi_component.h"
#endif
#include "esphome/core/log.h"

namespace esphome::greenhouse_n3w_core {
namespace {

static const char *const TAG = "n3w_node_ota";

bool ota_mqtt_connected() {
#ifdef USE_MQTT
  return mqtt::global_mqtt_client != nullptr &&
         mqtt::global_mqtt_client->is_connected();
#else
  return false;
#endif
}

bool ota_wifi_connected() {
#ifdef USE_WIFI
  return wifi::global_wifi_component != nullptr &&
         wifi::global_wifi_component->is_connected();
#else
  return false;
#endif
}

}  // namespace

void SimpleProductComponent::init_node_ota_() {
  node_ota_engine_.configure(node_ota_identity_);
  node_ota_engine_.set_random_provider(
      [this](uint8_t *data, std::size_t size) { return this->fill(data, size); });
  node_ota_engine_.on_boot_initialize(pairing_client_.provisioned());
}

void SimpleProductComponent::subscribe_node_ota_mqtt_() {
#ifdef USE_MQTT
  if (node_ota_mqtt_subscribed_ || !runtime_state_loaded_ ||
      mqtt::global_mqtt_client == nullptr || peer_state_.system_id.empty() ||
      peer_state_.node_id.empty()) {
    return;
  }
  const std::string topic =
      node_ota_command_topic(peer_state_.system_id, peer_state_.node_id);
  mqtt::global_mqtt_client->subscribe(
      topic,
      [this](const std::string &, const std::string &payload) {
        this->node_ota_engine_.handle_mqtt_command(
            payload,
            this->peer_state_.system_id,
            this->peer_state_.node_id,
            this->broker_state_.ca_pem,
            this->broker_state_.broker_tls_server_name);
      },
      1);
  node_ota_mqtt_subscribed_ = true;
  ESP_LOGI(TAG, "Subscribed to Node OTA command topic: %s", topic.c_str());
#endif
}

void SimpleProductComponent::advance_maintenance_portal_() {
  if (!pairing_client_.provisioned() || !maintenance_portal_active_) {
    next_maintenance_portal_retry_ms_ = 0;
    return;
  }
  if (!ota_wifi_connected()) {
    registration_portal_.stop();
    next_maintenance_portal_retry_ms_ = 0;
    return;
  }

  std::string local_ipv4;
  std::string subnet_mask;
  if (!current_wifi_ipv4_(&local_ipv4, &subnet_mask)) {
    registration_portal_.stop();
    return;
  }

  const uint64_t now = now_ms();
  if (!registration_portal_.running() && now < next_maintenance_portal_retry_ms_) {
    return;
  }
  registration_portal_.set_maintenance_only(true);
  if (!registration_portal_.ensure_running(local_ipv4, subnet_mask)) {
    next_maintenance_portal_retry_ms_ = now + kRegistrationPortalRetryMs;
    ESP_LOGW(TAG, "Offline maintenance portal unavailable; retrying");
    return;
  }
  const std::string &id_text =
      !peer_state_.node_id.empty() ? peer_state_.node_id : pairing_client_.hardware_id();
  if (!id_text.empty()) {
    const std::size_t suffix = std::min<std::size_t>(6U, id_text.size());
    registration_portal_.set_node_label(
        std::string("维护节点 ") + id_text.substr(id_text.size() - suffix));
  }
  next_maintenance_portal_retry_ms_ = 0;
}

void SimpleProductComponent::advance_node_ota_() {
  const bool provisioned_now = pairing_client_.provisioned();
  const bool wifi_now = ota_wifi_connected();
  const bool mqtt_now = ota_mqtt_connected();

  if (provisioned_now && runtime_state_loaded_ && mqtt_configured_ &&
      !node_ota_mqtt_subscribed_) {
    subscribe_node_ota_mqtt_();
  }

  if (provisioned_now && maintenance_portal_active_) {
    advance_maintenance_portal_();
  } else if (!provisioned_now) {
    registration_portal_.set_maintenance_only(false);
  }

  node_ota_engine_.tick(
      provisioned_now,
      runtime_ready_,
      wifi_now,
      mqtt_now,
      now_ms(),
      peer_state_.system_id,
      peer_state_.node_id,
      [this](const std::string &topic, const std::string &payload) {
        return this->publish_direct(topic, payload);
      });
}

RegistrationPortalOtaStatusView SimpleProductComponent::portal_ota_status() const {
  const NodeOtaPortalStatusSnapshot snap =
      node_ota_engine_.portal_status(maintenance_portal_active_);
  RegistrationPortalOtaStatusView view;
  view.hardware_model = snap.hardware_model;
  view.fw_version = snap.fw_version;
  view.fw_build_seq = snap.fw_build_seq;
  view.public_key_configured = snap.public_key_configured;
  view.maintenance_mode = snap.maintenance_mode;
  view.busy = snap.busy;
  view.state = node_ota_state_name(snap.state);
  view.progress_pct = snap.progress_pct;
  view.error_code = snap.error_code;
  view.update_available = snap.update_available;
  view.available_fw_version = snap.available_fw_version;
  view.available_fw_build_seq = snap.available_fw_build_seq;
  view.available_release_notes = snap.available_release_notes;
  view.reboot_pending = snap.reboot_pending;
  return view;
}

bool SimpleProductComponent::portal_ota_request_check(std::string *error_code) {
  return node_ota_engine_.request_portal_online_check(error_code);
}

bool SimpleProductComponent::portal_ota_request_online_install(
    std::string *error_code) {
  return node_ota_engine_.request_portal_online_install(error_code);
}

bool SimpleProductComponent::portal_ota_arm_local_upload(
    const std::string &release_json_b64,
    const std::string &release_sig_b64,
    std::string *session_id,
    uint32_t *expected_size_bytes,
    std::string *error_code) {
  return node_ota_engine_.arm_portal_local_upload(
      release_json_b64,
      release_sig_b64,
      now_ms(),
      session_id,
      expected_size_bytes,
      error_code);
}

bool SimpleProductComponent::portal_ota_begin_firmware_upload(
    const std::string &session_id,
    uint32_t content_len,
    std::string *error_code) {
  return node_ota_engine_.begin_portal_firmware_stream(
      session_id, now_ms(), content_len, error_code);
}

bool SimpleProductComponent::portal_ota_write_firmware_chunk(
    const uint8_t *data,
    std::size_t len,
    std::string *error_code) {
  return node_ota_engine_.write_portal_firmware_chunk(data, len, error_code);
}

bool SimpleProductComponent::portal_ota_finish_firmware_upload(
    std::string *error_code) {
  return node_ota_engine_.finish_portal_firmware_stream(error_code);
}

void SimpleProductComponent::portal_ota_abort_firmware_upload(
    const std::string &error_code) {
  node_ota_engine_.abort_portal_firmware_stream(error_code);
}

}  // namespace esphome::greenhouse_n3w_core
