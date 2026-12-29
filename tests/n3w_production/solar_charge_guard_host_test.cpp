#include <cmath>
#include <cstdio>
#include <cstdlib>

#include "solar_charge_guard.h"

namespace {

void expect(bool cond, const char *msg) {
  if (!cond) {
    std::fprintf(stderr, "FAIL: %s\n", msg);
    std::exit(1);
  }
}

void expect_near(float actual, float expected, float tol, const char *msg) {
  if (!std::isfinite(actual) || std::fabs(actual - expected) > tol) {
    std::fprintf(stderr, "FAIL: %s (actual=%.4f expected=%.4f tol=%.4f)\n",
                 msg, actual, expected, tol);
    std::exit(1);
  }
}

// Verify all 6 calibration reference points from Multi_V2026_V4.1.1 Section 4.1
// (3.300 V ref, 100 kOhm pullup, 100 kOhm @ 25C B4100 NTC).
void test_v411_reference_table() {
  struct RefPoint {
    float vadc_v;
    float expected_r_kohm;
    float expected_temp_c;
  };
  constexpr RefPoint kPoints[] = {
      {2.570f, 352.05f, 0.0f},
      {2.473f, 299.08f, 3.0f},
      {2.370f, 254.97f, 6.0f},
      {1.650f, 100.00f, 25.0f},
      {1.221f, 58.74f, 37.0f},
      {1.125f, 51.75f, 40.0f},
  };

  for (const auto &pt : kPoints) {
    const auto m = greenhouse::compute_solar_ntc_temperature(pt.vadc_v);
    expect(m.valid, "reference point must be valid");
    expect_near(m.resistance_ohm / 1000.0f, pt.expected_r_kohm, 0.5f,
                "NTC resistance matches V4.1.1 table");
    expect_near(m.temp_c, pt.expected_temp_c, 0.15f,
                "NTC temperature matches V4.1.1 table");
  }
}

void test_boot_hold_and_initial_release_window() {
  greenhouse::SolarChargeGuard guard;
  expect(guard.inhibited(), "must boot inhibited (fail-closed)");
  expect(guard.reason() == greenhouse::SolarChargeReason::INIT_HOLD,
         "initial reason must be INIT_HOLD");

  // Initial release requires [6C, 37C]: 38.5C (~1.17V) must stay inhibited.
  expect(guard.evaluate_voltage(1.170f), "38.5C must not release initial boot hold");
  expect(guard.reason() == greenhouse::SolarChargeReason::HIGH_TEMP,
         "above 37C during boot hold reports HIGH_TEMP");

  // 4.5C (~2.42V) must stay inhibited.
  expect(guard.evaluate_voltage(2.420f), "4.5C must not release initial boot hold");
  expect(guard.reason() == greenhouse::SolarChargeReason::LOW_TEMP,
         "below 6C during boot hold reports LOW_TEMP");

  // 25C (1.650V) inside [6C, 37C] releases solar charging.
  expect(!guard.evaluate_voltage(1.650f), "25C must release solar charging");
  expect(guard.reason() == greenhouse::SolarChargeReason::OK, "reason must be OK");
  expect(guard.has_valid_sample(), "has_valid_sample must be true");
}

void test_high_and_low_hysteresis() {
  greenhouse::SolarChargeGuard guard;
  expect(!guard.evaluate_voltage(1.650f), "25C releases charging");

  // Warm up to 39C (~1.156V): still below 40C stop -> remain allowed.
  expect(!guard.evaluate_voltage(1.156f), "39C stays allowed while charging");

  // Reach >= 40C (1.120V): must inhibit.
  expect(guard.evaluate_voltage(1.120f), ">=40C must inhibit charging");
  expect(guard.reason() == greenhouse::SolarChargeReason::HIGH_TEMP,
         "high temp stop sets HIGH_TEMP");

  // Cool to 38.5C (1.170V): above 37C resume -> stay inhibited.
  expect(guard.evaluate_voltage(1.170f), "38.5C stays inhibited until <=37C");

  // Cool to <= 37C (1.225V): must resume.
  expect(!guard.evaluate_voltage(1.225f), "<=37C resumes charging");
  expect(guard.reason() == greenhouse::SolarChargeReason::OK, "resumed OK");

  // Cool to 4.5C (2.420V): above 3C stop -> remain allowed.
  expect(!guard.evaluate_voltage(2.420f), "4.5C stays allowed while charging");

  // Drop to <= 3C (2.480V): must inhibit.
  expect(guard.evaluate_voltage(2.480f), "<=3C must inhibit charging");
  expect(guard.reason() == greenhouse::SolarChargeReason::LOW_TEMP,
         "low temp stop sets LOW_TEMP");

  // Warm to 4.5C (2.420V): below 6C resume -> stay inhibited.
  expect(guard.evaluate_voltage(2.420f), "4.5C stays inhibited until >=6C");

  // Warm to >= 6C (2.365V): must resume.
  expect(!guard.evaluate_voltage(2.365f), ">=6C resumes charging");
}

void test_faults_fail_closed_and_require_safe_window_recovery() {
  greenhouse::SolarChargeGuard guard;
  expect(!guard.evaluate_voltage(1.650f), "25C allows charging");

  // Short circuit to GND.
  expect(guard.evaluate_voltage(0.010f), "shorted NTC must inhibit");
  expect(guard.reason() == greenhouse::SolarChargeReason::FAULT_SHORT,
         "short reports FAULT_SHORT");
  expect(!guard.has_valid_sample(), "fault clears valid sample");

  // Fault recovery must enter [6C, 37C]; 38.5C must remain inhibited.
  expect(guard.evaluate_voltage(1.170f), "38.5C cannot recover from fault");
  expect(!guard.evaluate_voltage(1.650f), "25C recovers from fault");

  // Open circuit / high saturation.
  expect(guard.evaluate_voltage(3.250f), "open NTC must inhibit");
  expect(guard.reason() == greenhouse::SolarChargeReason::FAULT_OPEN,
         "open reports FAULT_OPEN");

  // NaN input.
  expect(guard.evaluate_voltage(NAN), "NaN voltage must inhibit");
  expect(guard.reason() == greenhouse::SolarChargeReason::FAULT_INVALID,
         "NaN reports FAULT_INVALID");
}

void test_sleep_recheck_interval_and_restore() {
  expect(greenhouse::SolarChargeGuard::recommended_sleep_recheck_s(false, 300U) == 60U,
         "allowed solar charging during sleep caps recheck to 60s");
  expect(greenhouse::SolarChargeGuard::recommended_sleep_recheck_s(false, 30U) == 30U,
         "shorter default sleep is preserved");
  expect(greenhouse::SolarChargeGuard::recommended_sleep_recheck_s(true, 300U) == 300U,
         "inhibited solar charging uses full sleep duration");

  greenhouse::SolarChargeGuard guard;
  guard.restore_sleep_state(false);
  expect(!guard.inhibited(), "restore_sleep_state(false) restores allowed state");
  expect(!guard.evaluate_voltage(1.156f), "39C stays allowed after restoring allowed sleep state");
  expect(guard.evaluate_voltage(1.120f), "40C inhibits after wakeup recheck");
}

}  // namespace

int main() {
  test_v411_reference_table();
  test_boot_hold_and_initial_release_window();
  test_high_and_low_hysteresis();
  test_faults_fail_closed_and_require_safe_window_recovery();
  test_sleep_recheck_interval_and_restore();
  std::printf("SOLAR_CHARGE_GUARD_HOST_TEST_PASS\n");
  return 0;
}
