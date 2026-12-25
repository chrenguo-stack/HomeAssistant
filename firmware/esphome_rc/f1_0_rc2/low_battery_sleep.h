#pragma once

#include <cstdint>

#include "driver/gpio.h"
#include "esp_adc/adc_cali.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_attr.h"
#include "esp_err.h"
#include "esp_now.h"
#include "esp_sleep.h"
#include "esp_system.h"
#include "esp_wifi.h"
#include "esphome/components/i2c/i2c_bus.h"
#include "esphome/core/log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "solar_charge_guard.h"

namespace greenhouse {

inline constexpr const char *LOW_BATTERY_SLEEP_TAG = "low_battery_sleep";
inline constexpr gpio_num_t MAIN_POWER_WAKE_PIN = GPIO_NUM_0;
inline constexpr adc_channel_t BATTERY_ADC_CHANNEL = ADC_CHANNEL_1;  // ESP32-C6 GPIO1
inline constexpr uint8_t SCD30_I2C_ADDRESS = 0x61;
inline constexpr uint32_t LOW_BATTERY_SLEEP_MAGIC = 0x4C424154U;  // "LBAT"

// Persists across ESP32-C6 Deep Sleep; reset to 0 on cold power-on.
inline RTC_DATA_ATTR uint32_t g_low_battery_sleep_magic = 0U;

inline bool is_low_battery_timer_wakeup() {
  return g_low_battery_sleep_magic == LOW_BATTERY_SLEEP_MAGIC &&
         esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_TIMER;
}

inline void stop_scd30_continuous_measurement(esphome::i2c::I2CBus *i2c_bus) {
  if (i2c_bus == nullptr) {
    return;
  }
  static constexpr uint8_t kStopCmd[2] = {0x01, 0x04};
  const auto err = i2c_bus->write_readv(SCD30_I2C_ADDRESS, kStopCmd, sizeof(kStopCmd), nullptr, 0);
  if (err == esphome::i2c::ERROR_OK) {
    ESP_LOGI(LOW_BATTERY_SLEEP_TAG, "SCD30 continuous measurement stopped");
  } else {
    ESP_LOGW(LOW_BATTERY_SLEEP_TAG, "SCD30 stop command returned I2C error %d (continuing sleep)",
             static_cast<int>(err));
  }
}

inline void shutdown_wireless_for_low_battery() {
  const esp_err_t espnow_err = esp_now_deinit();
  if (espnow_err != ESP_OK && espnow_err != ESP_ERR_ESPNOW_NOT_INIT) {
    ESP_LOGW(LOW_BATTERY_SLEEP_TAG, "esp_now_deinit returned %s", esp_err_to_name(espnow_err));
  }

  const esp_err_t disc_err = esp_wifi_disconnect();
  if (disc_err != ESP_OK && disc_err != ESP_ERR_WIFI_NOT_INIT &&
      disc_err != ESP_ERR_WIFI_NOT_STARTED) {
    ESP_LOGW(LOW_BATTERY_SLEEP_TAG, "esp_wifi_disconnect returned %s", esp_err_to_name(disc_err));
  }

  const esp_err_t stop_err = esp_wifi_stop();
  if (stop_err != ESP_OK && stop_err != ESP_ERR_WIFI_NOT_INIT &&
      stop_err != ESP_ERR_WIFI_NOT_STARTED) {
    ESP_LOGW(LOW_BATTERY_SLEEP_TAG, "esp_wifi_stop returned %s", esp_err_to_name(stop_err));
  }
}

inline void arm_wakeup_and_deep_sleep(uint32_t sleep_duration_s) {
  const uint64_t sleep_us = static_cast<uint64_t>(sleep_duration_s) * 1000000ULL;
  const esp_err_t ext1_err = esp_sleep_enable_ext1_wakeup(
      1ULL << static_cast<uint32_t>(MAIN_POWER_WAKE_PIN), ESP_EXT1_WAKEUP_ANY_HIGH);
  if (ext1_err != ESP_OK) {
    ESP_LOGW(LOW_BATTERY_SLEEP_TAG, "esp_sleep_enable_ext1_wakeup failed: %s",
             esp_err_to_name(ext1_err));
  }
  const esp_err_t timer_err = esp_sleep_enable_timer_wakeup(sleep_us);
  if (timer_err != ESP_OK) {
    ESP_LOGW(LOW_BATTERY_SLEEP_TAG, "esp_sleep_enable_timer_wakeup failed: %s",
             esp_err_to_name(timer_err));
  }
  vTaskDelay(pdMS_TO_TICKS(50));
  esp_deep_sleep_start();
}

inline bool read_battery_voltage_early(float divider_ratio, float calibration_factor, float *out_vbat) {
  if (out_vbat == nullptr) {
    return false;
  }

  adc_oneshot_unit_handle_t adc_handle = nullptr;
  adc_oneshot_unit_init_cfg_t unit_cfg = {};
  unit_cfg.unit_id = ADC_UNIT_1;
  unit_cfg.ulp_mode = ADC_ULP_MODE_DISABLE;
  if (adc_oneshot_new_unit(&unit_cfg, &adc_handle) != ESP_OK) {
    return false;
  }

  adc_oneshot_chan_cfg_t chan_cfg = {};
  chan_cfg.atten = ADC_ATTEN_DB_12;
  chan_cfg.bitwidth = ADC_BITWIDTH_DEFAULT;
  if (adc_oneshot_config_channel(adc_handle, BATTERY_ADC_CHANNEL, &chan_cfg) != ESP_OK) {
    adc_oneshot_del_unit(adc_handle);
    return false;
  }

  adc_cali_handle_t cali_handle = nullptr;
  bool cali_ok = false;
#if ADC_CALI_SCHEME_CURVE_FITTING_SUPPORTED
  adc_cali_curve_fitting_config_t cali_cfg = {};
  cali_cfg.unit_id = ADC_UNIT_1;
  cali_cfg.chan = BATTERY_ADC_CHANNEL;
  cali_cfg.atten = ADC_ATTEN_DB_12;
  cali_cfg.bitwidth = ADC_BITWIDTH_DEFAULT;
  cali_ok = (adc_cali_create_scheme_curve_fitting(&cali_cfg, &cali_handle) == ESP_OK);
#endif

  int32_t sum_mv = 0;
  int valid_samples = 0;
  for (int i = 0; i < 16; ++i) {
    int raw = 0;
    if (adc_oneshot_read(adc_handle, BATTERY_ADC_CHANNEL, &raw) == ESP_OK) {
      int mv = 0;
      if (cali_ok && adc_cali_raw_to_voltage(cali_handle, raw, &mv) == ESP_OK) {
        sum_mv += mv;
      } else {
        sum_mv += (raw * 3300) / 4095;
      }
      valid_samples++;
    }
  }

#if ADC_CALI_SCHEME_CURVE_FITTING_SUPPORTED
  if (cali_ok && cali_handle != nullptr) {
    adc_cali_delete_scheme_curve_fitting(cali_handle);
  }
#endif
  adc_oneshot_del_unit(adc_handle);

  if (valid_samples == 0) {
    return false;
  }
  const float avg_v = (static_cast<float>(sum_mv) / static_cast<float>(valid_samples)) / 1000.0f;
  *out_vbat = avg_v * divider_ratio * calibration_factor;
  return true;
}

// Called very early during boot (before Wi-Fi / sensor polling starts) so a
// timer wakeup from low-battery deep sleep checks GPIO0/GPIO1/GPIO2 in < 50 ms,
// updates GPIO3 (SOLAR_INHIBIT) with pad hold, and goes straight back to sleep
// if the battery has not yet recovered.
inline void handle_low_battery_deep_sleep_wakeup(float divider_ratio,
                                                 float calibration_factor,
                                                 float recovery_threshold_v,
                                                 uint32_t sleep_duration_s) {
  const esp_sleep_wakeup_cause_t cause = esp_sleep_get_wakeup_cause();
  if (g_low_battery_sleep_magic != LOW_BATTERY_SLEEP_MAGIC) {
    g_low_battery_sleep_magic = 0U;
    return;
  }

  if (cause == ESP_SLEEP_WAKEUP_EXT1) {
    g_low_battery_sleep_magic = 0U;
    ESP_LOGI(LOW_BATTERY_SLEEP_TAG, "Woke from low-battery deep sleep on main power (GPIO0)");
    return;
  }

  if (cause != ESP_SLEEP_WAKEUP_TIMER) {
    g_low_battery_sleep_magic = 0U;
    return;
  }

  // Re-evaluate battery NTC temperature on GPIO2 (ADC1_CH2) and update GPIO3
  // (SOLAR_INHIBIT) before deciding whether to wake or return to deep sleep.
  float ntc_v = 0.0f;
  SolarNtcMeasurement ntc_m{};
  if (read_solar_ntc_voltage_early(&ntc_v)) {
    solar_charge_guard().evaluate_voltage(
        ntc_v,
        kSolarNtcDefaultVrefV,
        kSolarNtcDefaultPullupOhm,
        kSolarNtcDefaultR25Ohm,
        kSolarNtcDefaultBetaK,
        &ntc_m);
  } else {
    solar_charge_guard().reset_inhibited(SolarChargeReason::FAULT_INVALID);
  }
  const bool solar_inhibit = solar_charge_guard().inhibited();
  apply_solar_inhibit_gpio(solar_inhibit);

  gpio_config_t io_conf = {};
  io_conf.pin_bit_mask = 1ULL << static_cast<uint32_t>(MAIN_POWER_WAKE_PIN);
  io_conf.mode = GPIO_MODE_INPUT;
  io_conf.pull_up_en = GPIO_PULLUP_DISABLE;
  io_conf.pull_down_en = GPIO_PULLDOWN_DISABLE;
  gpio_config(&io_conf);

  if (gpio_get_level(MAIN_POWER_WAKE_PIN) != 0) {
    g_low_battery_sleep_magic = 0U;
    ESP_LOGI(LOW_BATTERY_SLEEP_TAG, "Main power detected on timer wakeup; resuming normal boot");
    return;
  }

  float vbat = 0.0f;
  if (read_battery_voltage_early(divider_ratio, calibration_factor, &vbat) &&
      vbat >= recovery_threshold_v) {
    g_low_battery_sleep_magic = 0U;
    ESP_LOGI(LOW_BATTERY_SLEEP_TAG, "Battery recovered (%.2f V >= %.2f V); resuming normal boot",
             vbat, recovery_threshold_v);
    return;
  }

  const uint32_t next_sleep_s =
      SolarChargeGuard::recommended_sleep_recheck_s(solar_inhibit, sleep_duration_s);
  ESP_LOGW(LOW_BATTERY_SLEEP_TAG,
           "Battery still below recovery threshold (%.2f V < %.2f V); solar=%s (reason=%s, temp=%.1fC); "
           "returning to deep sleep (%us)",
           vbat,
           recovery_threshold_v,
           solar_inhibit ? "INHIBITED" : "ALLOWED",
           solar_charge_reason_name(solar_charge_guard().reason()),
           ntc_m.valid ? ntc_m.temp_c : -999.0f,
           static_cast<unsigned>(next_sleep_s));
  hold_solar_inhibit_for_deep_sleep(solar_inhibit);
  arm_wakeup_and_deep_sleep(next_sleep_s);
}

inline bool enter_low_battery_deep_sleep(esphome::i2c::I2CBus *i2c_bus,
                                         bool main_power_present,
                                         uint32_t sleep_duration_s) {
  // Safety guard: never enter low-battery deep sleep while main power is present.
  if (main_power_present || gpio_get_level(MAIN_POWER_WAKE_PIN) != 0) {
    g_low_battery_sleep_magic = 0U;
    ESP_LOGW(LOW_BATTERY_SLEEP_TAG, "Main power present (GPIO0 HIGH); aborting low-battery deep sleep");
    return false;
  }

  stop_scd30_continuous_measurement(i2c_bus);
  shutdown_wireless_for_low_battery();

  // Re-check main power right before sleeping in case USB/main power was plugged in during shutdown.
  if (gpio_get_level(MAIN_POWER_WAKE_PIN) != 0) {
    g_low_battery_sleep_magic = 0U;
    ESP_LOGI(LOW_BATTERY_SLEEP_TAG, "Main power restored during shutdown; restarting node");
    esp_restart();
  }

  // V4.1.1 Section 4.1: only allow solar charging during sleep when a valid NTC
  // sample permits it, hold GPIO3 output across deep sleep, and bound the wakeup
  // interval so NTC temperature is periodically re-checked.
  const bool solar_inhibit =
      !(solar_charge_guard().has_valid_sample() && !solar_charge_guard().inhibited());
  const uint32_t actual_sleep_s =
      SolarChargeGuard::recommended_sleep_recheck_s(solar_inhibit, sleep_duration_s);

  g_low_battery_sleep_magic = LOW_BATTERY_SLEEP_MAGIC;
  ESP_LOGW(LOW_BATTERY_SLEEP_TAG,
           "Entering low-battery deep sleep (%us timer + GPIO0 wakeup; solar=%s)",
           static_cast<unsigned>(actual_sleep_s),
           solar_inhibit ? "INHIBITED" : "ALLOWED");
  hold_solar_inhibit_for_deep_sleep(solar_inhibit);
  arm_wakeup_and_deep_sleep(actual_sleep_s);
  return true;
}

}  // namespace greenhouse
