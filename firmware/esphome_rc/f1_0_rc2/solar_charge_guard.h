#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>

#ifdef ESP_PLATFORM
#include "driver/gpio.h"
#include "esp_adc/adc_cali.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_attr.h"
#include "esp_err.h"
#include "esphome/core/log.h"
#endif

namespace greenhouse {

inline constexpr const char *SOLAR_CHARGE_GUARD_TAG = "solar_charge_guard";

// Multi_V2026_V4.1.1 Section 4 / 4.1 parameters:
// 3V3 -> 100k +/-1% -> GPIO2 (ADC1_CH2) -> NTC_SOLAR (100k @ 25C, B4100) -> GND
inline constexpr float kSolarNtcDefaultVrefV = 3.300f;
inline constexpr float kSolarNtcDefaultPullupOhm = 100000.0f;
inline constexpr float kSolarNtcDefaultR25Ohm = 100000.0f;
inline constexpr float kSolarNtcDefaultBetaK = 4100.0f;

// Fail-closed open/short/saturation boundaries.
inline constexpr float kSolarNtcShortMaxV = 0.05f;
inline constexpr float kSolarNtcOpenMarginV = 0.10f;  // >= 3.20 V at 3.30 V ref
inline constexpr float kSolarNtcMinValidTempC = -40.0f;
inline constexpr float kSolarNtcMaxValidTempC = 125.0f;

// Initial prototype thermal thresholds (Section 4.1):
// Stop >= 40C, resume <= 37C; stop <= 3C, resume >= 6C;
// Initial release or fault recovery requires [6C, 37C].
inline constexpr float kSolarHighStopC = 40.0f;
inline constexpr float kSolarHighResumeC = 37.0f;
inline constexpr float kSolarLowStopC = 3.0f;
inline constexpr float kSolarLowResumeC = 6.0f;

// Maximum deep-sleep recheck interval while solar charging is allowed.
inline constexpr uint32_t kSolarSleepRecheckMaxS = 60U;

enum class SolarChargeReason : uint8_t {
  INIT_HOLD = 0,
  OK = 1,
  HIGH_TEMP = 2,
  LOW_TEMP = 3,
  FAULT_INVALID = 4,
  FAULT_SHORT = 5,
  FAULT_OPEN = 6,
  FAULT_OUT_OF_RANGE = 7,
};

inline const char *solar_charge_reason_name(SolarChargeReason reason) {
  switch (reason) {
    case SolarChargeReason::INIT_HOLD:
      return "init_hold";
    case SolarChargeReason::OK:
      return "ok";
    case SolarChargeReason::HIGH_TEMP:
      return "high_temp";
    case SolarChargeReason::LOW_TEMP:
      return "low_temp";
    case SolarChargeReason::FAULT_INVALID:
      return "fault_invalid";
    case SolarChargeReason::FAULT_SHORT:
      return "fault_short";
    case SolarChargeReason::FAULT_OPEN:
      return "fault_open";
    case SolarChargeReason::FAULT_OUT_OF_RANGE:
      return "fault_out_of_range";
  }
  return "unknown";
}

struct SolarNtcMeasurement {
  bool valid{false};
  float voltage_v{0.0f};
  float resistance_ohm{0.0f};
  float temp_c{NAN};
  SolarChargeReason reason{SolarChargeReason::FAULT_INVALID};
};

inline SolarNtcMeasurement compute_solar_ntc_temperature(
    float vadc_v,
    float vref_v = kSolarNtcDefaultVrefV,
    float pullup_ohm = kSolarNtcDefaultPullupOhm,
    float r25_ohm = kSolarNtcDefaultR25Ohm,
    float beta_k = kSolarNtcDefaultBetaK) {
  SolarNtcMeasurement out{};
  out.voltage_v = vadc_v;

  if (!std::isfinite(vadc_v) || !std::isfinite(vref_v) || vref_v <= 0.5f ||
      !std::isfinite(pullup_ohm) || pullup_ohm <= 0.0f ||
      !std::isfinite(r25_ohm) || r25_ohm <= 0.0f ||
      !std::isfinite(beta_k) || beta_k <= 0.0f) {
    out.reason = SolarChargeReason::FAULT_INVALID;
    return out;
  }

  if (vadc_v <= kSolarNtcShortMaxV) {
    out.reason = SolarChargeReason::FAULT_SHORT;
    return out;
  }

  if (vadc_v >= (vref_v - kSolarNtcOpenMarginV)) {
    out.reason = SolarChargeReason::FAULT_OPEN;
    return out;
  }

  const float denom = vref_v - vadc_v;
  if (denom <= 1e-6f) {
    out.reason = SolarChargeReason::FAULT_OPEN;
    return out;
  }

  const float r_ntc = pullup_ohm * (vadc_v / denom);
  out.resistance_ohm = r_ntc;
  if (!std::isfinite(r_ntc) || r_ntc <= 0.0f) {
    out.reason = SolarChargeReason::FAULT_INVALID;
    return out;
  }

  constexpr float kT25Kelvin = 298.15f;
  constexpr float kZeroCKelvin = 273.15f;
  const float inv_t = (1.0f / kT25Kelvin) + (std::log(r_ntc / r25_ohm) / beta_k);
  if (!std::isfinite(inv_t) || inv_t <= 0.0f) {
    out.reason = SolarChargeReason::FAULT_OUT_OF_RANGE;
    return out;
  }

  const float temp_c = (1.0f / inv_t) - kZeroCKelvin;
  if (!std::isfinite(temp_c) || temp_c < kSolarNtcMinValidTempC ||
      temp_c > kSolarNtcMaxValidTempC) {
    out.reason = SolarChargeReason::FAULT_OUT_OF_RANGE;
    return out;
  }

  out.valid = true;
  out.temp_c = temp_c;
  out.reason = SolarChargeReason::OK;
  return out;
}

class SolarChargeGuard {
 public:
  SolarChargeGuard() = default;

  bool inhibited() const { return inhibited_; }
  SolarChargeReason reason() const { return reason_; }
  bool has_valid_sample() const { return has_valid_sample_; }
  float last_temp_c() const { return last_temp_c_; }

  void reset_inhibited(SolarChargeReason reason = SolarChargeReason::INIT_HOLD) {
    inhibited_ = true;
    reason_ = reason;
    has_valid_sample_ = false;
    last_temp_c_ = NAN;
  }

  void restore_sleep_state(bool was_inhibited) {
    inhibited_ = was_inhibited;
    reason_ = was_inhibited ? SolarChargeReason::INIT_HOLD : SolarChargeReason::OK;
    has_valid_sample_ = false;
    last_temp_c_ = NAN;
  }

  bool evaluate_measurement(const SolarNtcMeasurement &m) {
    if (!m.valid || !std::isfinite(m.temp_c)) {
      inhibited_ = true;
      reason_ = (m.reason == SolarChargeReason::OK)
                    ? SolarChargeReason::FAULT_INVALID
                    : m.reason;
      has_valid_sample_ = false;
      last_temp_c_ = NAN;
      return inhibited_;
    }

    has_valid_sample_ = true;
    last_temp_c_ = m.temp_c;

    if (inhibited_) {
      if (m.temp_c >= kSolarLowResumeC && m.temp_c <= kSolarHighResumeC) {
        inhibited_ = false;
        reason_ = SolarChargeReason::OK;
      } else if (m.temp_c > kSolarHighResumeC) {
        inhibited_ = true;
        reason_ = SolarChargeReason::HIGH_TEMP;
      } else {
        inhibited_ = true;
        reason_ = SolarChargeReason::LOW_TEMP;
      }
    } else {
      if (m.temp_c >= kSolarHighStopC) {
        inhibited_ = true;
        reason_ = SolarChargeReason::HIGH_TEMP;
      } else if (m.temp_c <= kSolarLowStopC) {
        inhibited_ = true;
        reason_ = SolarChargeReason::LOW_TEMP;
      } else {
        inhibited_ = false;
        reason_ = SolarChargeReason::OK;
      }
    }
    return inhibited_;
  }

  bool evaluate_voltage(
      float vadc_v,
      float vref_v = kSolarNtcDefaultVrefV,
      float pullup_ohm = kSolarNtcDefaultPullupOhm,
      float r25_ohm = kSolarNtcDefaultR25Ohm,
      float beta_k = kSolarNtcDefaultBetaK,
      SolarNtcMeasurement *out_measurement = nullptr) {
    const SolarNtcMeasurement m =
        compute_solar_ntc_temperature(vadc_v, vref_v, pullup_ohm, r25_ohm, beta_k);
    if (out_measurement != nullptr) {
      *out_measurement = m;
    }
    return evaluate_measurement(m);
  }

  static uint32_t recommended_sleep_recheck_s(bool inhibited, uint32_t default_sleep_s) {
    if (!inhibited) {
      return std::min<uint32_t>(default_sleep_s, kSolarSleepRecheckMaxS);
    }
    return default_sleep_s;
  }

 private:
  bool inhibited_{true};
  SolarChargeReason reason_{SolarChargeReason::INIT_HOLD};
  bool has_valid_sample_{false};
  float last_temp_c_{NAN};
};

#ifdef ESP_PLATFORM

inline constexpr adc_channel_t SOLAR_NTC_ADC_CHANNEL = ADC_CHANNEL_2;  // ESP32-C6 GPIO2
inline constexpr gpio_num_t SOLAR_INHIBIT_PIN = GPIO_NUM_3;            // HIGH = inhibit (Q_TEMP ON)
inline constexpr gpio_num_t LCD_CS_INIT_PIN = GPIO_NUM_4;              // Active-HIGH, idle LOW

// Persists solar inhibit level across ESP32-C6 deep sleep (1 = inhibited, 0 = allowed).
inline RTC_DATA_ATTR uint8_t g_solar_inhibit_sleep_state = 1U;

inline SolarChargeGuard &solar_charge_guard() {
  static SolarChargeGuard instance;
  return instance;
}

inline void apply_solar_inhibit_gpio(bool inhibit) {
  gpio_set_level(SOLAR_INHIBIT_PIN, inhibit ? 1 : 0);
  g_solar_inhibit_sleep_state = inhibit ? 1U : 0U;
}

// Called at earliest boot (before SPI/display init):
// 1. Force LCD CS (GPIO4) LOW before SPI CLK/MOSI (GPIO16/17) initialize.
// 2. Latch GPIO3 (SOLAR_INHIBIT) to desired level BEFORE releasing deep-sleep pad hold.
//    Cold boot always starts inhibited (HIGH) until calibrated ADC confirms [6C, 37C].
inline void init_v411_boot_pins_early(bool preserve_sleep_solar_state) {
  // 1. Keep ST7920 LCD deselected (CS active-HIGH -> idle LOW).
  gpio_set_level(LCD_CS_INIT_PIN, 0);
  gpio_config_t lcd_cs_cfg = {};
  lcd_cs_cfg.pin_bit_mask = 1ULL << static_cast<uint32_t>(LCD_CS_INIT_PIN);
  lcd_cs_cfg.mode = GPIO_MODE_OUTPUT;
  lcd_cs_cfg.pull_up_en = GPIO_PULLUP_DISABLE;
  lcd_cs_cfg.pull_down_en = GPIO_PULLDOWN_ENABLE;
  lcd_cs_cfg.intr_type = GPIO_INTR_DISABLE;
  gpio_config(&lcd_cs_cfg);
  gpio_set_level(LCD_CS_INIT_PIN, 0);

  // 2. Latch GPIO3 output first, then release any deep-sleep hold (zero glitch).
  const bool initial_inhibit =
      preserve_sleep_solar_state ? (g_solar_inhibit_sleep_state != 0U) : true;
  gpio_set_level(SOLAR_INHIBIT_PIN, initial_inhibit ? 1 : 0);
  gpio_config_t solar_cfg = {};
  solar_cfg.pin_bit_mask = 1ULL << static_cast<uint32_t>(SOLAR_INHIBIT_PIN);
  solar_cfg.mode = GPIO_MODE_OUTPUT;
  solar_cfg.pull_up_en = GPIO_PULLUP_DISABLE;
  solar_cfg.pull_down_en = GPIO_PULLDOWN_DISABLE;
  solar_cfg.intr_type = GPIO_INTR_DISABLE;
  gpio_config(&solar_cfg);
  gpio_set_level(SOLAR_INHIBIT_PIN, initial_inhibit ? 1 : 0);
  gpio_hold_dis(SOLAR_INHIBIT_PIN);

  if (preserve_sleep_solar_state) {
    solar_charge_guard().restore_sleep_state(initial_inhibit);
  } else {
    solar_charge_guard().reset_inhibited(SolarChargeReason::INIT_HOLD);
    g_solar_inhibit_sleep_state = 1U;
  }
}

inline void hold_solar_inhibit_for_deep_sleep(bool inhibit) {
  apply_solar_inhibit_gpio(inhibit);
  const esp_err_t err = gpio_hold_en(SOLAR_INHIBIT_PIN);
  if (err != ESP_OK) {
    ESP_LOGW(SOLAR_CHARGE_GUARD_TAG, "gpio_hold_en(GPIO3) failed: %s",
             esp_err_to_name(err));
  }
}

inline bool read_solar_ntc_voltage_early(float *out_vadc_v) {
  if (out_vadc_v == nullptr) {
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
  if (adc_oneshot_config_channel(adc_handle, SOLAR_NTC_ADC_CHANNEL, &chan_cfg) != ESP_OK) {
    adc_oneshot_del_unit(adc_handle);
    return false;
  }

  adc_cali_handle_t cali_handle = nullptr;
  bool cali_ok = false;
#if ADC_CALI_SCHEME_CURVE_FITTING_SUPPORTED
  adc_cali_curve_fitting_config_t cali_cfg = {};
  cali_cfg.unit_id = ADC_UNIT_1;
  cali_cfg.chan = SOLAR_NTC_ADC_CHANNEL;
  cali_cfg.atten = ADC_ATTEN_DB_12;
  cali_cfg.bitwidth = ADC_BITWIDTH_DEFAULT;
  cali_ok = (adc_cali_create_scheme_curve_fitting(&cali_cfg, &cali_handle) == ESP_OK);
#endif

  int32_t sum_mv = 0;
  int valid_samples = 0;
  for (int i = 0; i < 16; ++i) {
    int raw = 0;
    if (adc_oneshot_read(adc_handle, SOLAR_NTC_ADC_CHANNEL, &raw) == ESP_OK) {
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
  *out_vadc_v = (static_cast<float>(sum_mv) / static_cast<float>(valid_samples)) / 1000.0f;
  return true;
}

#endif  // ESP_PLATFORM

}  // namespace greenhouse
