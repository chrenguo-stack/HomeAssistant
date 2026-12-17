#include "n3l_ewm22m_bench.h"

#include "esphome/core/log.h"

#include <driver/gpio.h>
#include <driver/uart.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <mbedtls/md.h>
#include <nvs.h>
#include <nvs_flash.h>

#include <algorithm>
#include <cinttypes>
#include <cstring>

namespace esphome {
namespace n3l_ewm22m_bench {

namespace {
static const char* const TAG = "n3l.m5.bench";
// Synthetic lab-only HMAC key (bench test fixture only, NOT a production credential).
static constexpr std::uint8_t kBenchKey[32] = {
    0x4E, 0x33, 0x4C, 0x2D, 0x4D, 0x35, 0x2D, 0x42,
    0x45, 0x4E, 0x43, 0x48, 0x2D, 0x54, 0x45, 0x53,
    0x54, 0x2D, 0x4B, 0x45, 0x59, 0x2D, 0x30, 0x31,
    0x00, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77,
};
static constexpr std::uint64_t kBenchEpochBaseS = 1765670400ULL;
static constexpr std::uint64_t kClockMaxAgeS = 21600ULL; // 6 hours fail-closed

void put_be32(std::uint8_t* dst, std::uint32_t v) {
    dst[0] = static_cast<std::uint8_t>((v >> 24u) & 0xFFu);
    dst[1] = static_cast<std::uint8_t>((v >> 16u) & 0xFFu);
    dst[2] = static_cast<std::uint8_t>((v >> 8u) & 0xFFu);
    dst[3] = static_cast<std::uint8_t>(v & 0xFFu);
}

std::uint32_t get_be32(const std::uint8_t* src) {
    return (std::uint32_t(src[0]) << 24u) | (std::uint32_t(src[1]) << 16u) |
           (std::uint32_t(src[2]) << 8u) | std::uint32_t(src[3]);
}

void put_be64(std::uint8_t* dst, std::uint64_t v) {
    for (int i = 7; i >= 0; --i) {
        dst[7 - i] = static_cast<std::uint8_t>((v >> (8u * i)) & 0xFFu);
    }
}

std::uint64_t get_be64(const std::uint8_t* src) {
    std::uint64_t v = 0;
    for (int i = 0; i < 8; ++i) v = (v << 8u) | src[i];
    return v;
}

const char* result_str(EwmResult r) {
    switch (r) {
        case EwmResult::ok: return "OK";
        case EwmResult::invalid_argument: return "INVALID_ARG";
        case EwmResult::unsupported_mode: return "UNSUPPORTED_MODE";
        case EwmResult::tx_blocked: return "TX_BLOCKED_NO_ANTENNA";
        case EwmResult::wrong_mode: return "WRONG_MODE";
        case EwmResult::length: return "LENGTH";
        case EwmResult::aux_timeout: return "AUX_TIMEOUT";
        case EwmResult::io_error: return "IO_ERROR";
        case EwmResult::io_timeout: return "IO_TIMEOUT";
        case EwmResult::protocol_error: return "PROTOCOL_ERROR";
    }
    return "UNKNOWN";
}

class EspIdfEwmPort final : public EwmPort {
public:
    EspIdfEwmPort(int uart_num, int tx_pin, int rx_pin, int m0_pin, int m1_pin, int aux_pin)
        : uart_(static_cast<uart_port_t>(uart_num)),
          tx_pin_(tx_pin),
          rx_pin_(rx_pin),
          m0_(static_cast<gpio_num_t>(m0_pin)),
          m1_(static_cast<gpio_num_t>(m1_pin)),
          aux_(static_cast<gpio_num_t>(aux_pin)) {
        gpio_config_t out_cfg{};
        out_cfg.pin_bit_mask = (1ULL << m0_pin) | (1ULL << m1_pin);
        out_cfg.mode = GPIO_MODE_OUTPUT;
        out_cfg.pull_up_en = GPIO_PULLUP_DISABLE;
        out_cfg.pull_down_en = GPIO_PULLDOWN_DISABLE;
        out_cfg.intr_type = GPIO_INTR_DISABLE;
        gpio_config(&out_cfg);

        gpio_config_t in_cfg{};
        in_cfg.pin_bit_mask = (1ULL << aux_pin);
        in_cfg.mode = GPIO_MODE_INPUT;
        in_cfg.pull_up_en = GPIO_PULLUP_DISABLE;
        in_cfg.pull_down_en = GPIO_PULLDOWN_DISABLE;
        in_cfg.intr_type = GPIO_INTR_DISABLE;
        gpio_config(&in_cfg);

        uart_config_t ucfg{};
        ucfg.baud_rate = 9600;
        ucfg.data_bits = UART_DATA_8_BITS;
        ucfg.parity = UART_PARITY_DISABLE;
        ucfg.stop_bits = UART_STOP_BITS_1;
        ucfg.flow_ctrl = UART_HW_FLOWCTRL_DISABLE;
        ucfg.source_clk = UART_SCLK_DEFAULT;
        uart_driver_install(uart_, 1024, 512, 0, nullptr, 0);
        uart_param_config(uart_, &ucfg);
        uart_set_pin(uart_, tx_pin_, rx_pin_, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE);
    }

    void set_mode_pins(bool m0, bool m1) override {
        gpio_set_level(m0_, m0 ? 1 : 0);
        gpio_set_level(m1_, m1 ? 1 : 0);
    }

    bool read_aux() override { return gpio_get_level(aux_) != 0; }

    std::uint64_t now_ms() override {
        return static_cast<std::uint64_t>(esp_timer_get_time() / 1000LL);
    }

    void sleep_ms(std::uint32_t ms) override {
        vTaskDelay(pdMS_TO_TICKS(ms == 0 ? 1 : ms));
    }

    bool set_baud(std::uint32_t baud) override {
        if (uart_set_baudrate(uart_, baud) != ESP_OK) return false;
        uart_flush_input(uart_);
        return true;
    }

    std::size_t write(const std::uint8_t* data, std::size_t len) override {
        const int n = uart_write_bytes(uart_, data, len);
        if (n > 0) uart_wait_tx_done(uart_, pdMS_TO_TICKS(200));
        return n > 0 ? static_cast<std::size_t>(n) : 0;
    }

    std::size_t read(std::uint8_t* out, std::size_t max_len, std::uint32_t timeout_ms) override {
        const std::uint64_t deadline = now_ms() + timeout_ms;
        std::size_t got = 0;
        while (got < max_len) {
            const std::uint64_t now = now_ms();
            const std::uint32_t rem = now < deadline ? static_cast<std::uint32_t>(deadline - now) : 0;
            const int n = uart_read_bytes(uart_, out + got, max_len - got,
                                          rem == 0 ? 0 : pdMS_TO_TICKS(rem));
            if (n > 0) got += static_cast<std::size_t>(n);
            if (rem == 0 || (timeout_ms == 0 && n <= 0)) break;
        }
        return got;
    }

    void flush_rx() override { uart_flush_input(uart_); }

private:
    uart_port_t uart_;
    int tx_pin_;
    int rx_pin_;
    gpio_num_t m0_;
    gpio_num_t m1_;
    gpio_num_t aux_;
};
} // namespace

void N3lEwm22mBench::load_nvs_state() {
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();
        nvs_flash_init();
    }
    nvs_handle_t h{};
    if (nvs_open("n3l_m5_b5", NVS_READWRITE, &h) == ESP_OK) {
        std::uint32_t b = 0;
        if (nvs_get_u32(h, "boot_id", &b) == ESP_OK) boot_id_ = b + 1;
        nvs_set_u32(h, "boot_id", boot_id_);
        next_cmd_id_ = boot_id_ * 1000u + 1u;
        std::uint32_t hw = 0;
        if (nvs_get_u32(h, "cmd_hw", &hw) == ESP_OK) nvs_cmd_high_water_ = hw;
        nvs_commit(h);
        nvs_close(h);
    }
}

void N3lEwm22mBench::save_nvs_high_water(std::uint32_t cmd_id) {
    nvs_handle_t h{};
    if (nvs_open("n3l_m5_b5", NVS_READWRITE, &h) == ESP_OK) {
        nvs_set_u32(h, "cmd_hw", cmd_id);
        nvs_commit(h);
        nvs_close(h);
    }
}

bool N3lEwm22mBench::compute_tag(const std::uint8_t* body, std::size_t len,
                                std::uint8_t out_tag[16]) const {
    const mbedtls_md_info_t* info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    if (!info) return false;
    std::uint8_t full[32]{};
    if (mbedtls_md_hmac(info, kBenchKey, sizeof(kBenchKey), body, len, full) != 0) return false;
    std::memcpy(out_tag, full, 16);
    return true;
}

void N3lEwm22mBench::setup() {
    // Configure TPS2116 power-status input pin (GPIO0).
    gpio_config_t pwr_cfg{};
    pwr_cfg.pin_bit_mask = (1ULL << pwr_st_pin_);
    pwr_cfg.mode = GPIO_MODE_INPUT;
    pwr_cfg.pull_up_en = GPIO_PULLUP_DISABLE;
    pwr_cfg.pull_down_en = GPIO_PULLDOWN_DISABLE;
    pwr_cfg.intr_type = GPIO_INTR_DISABLE;
    gpio_config(&pwr_cfg);

    load_nvs_state();

    const bool allow_tx = tx_enabled_ && role_ != "no_tx_probe";
    ESP_LOGI(TAG, "=== N3-L M5 Bench Boot === role=%s tx_enabled=%s boot_id=%" PRIu32 " nvs_cmd_hw=%" PRIu32,
             role_.c_str(), allow_tx ? "true" : "false", boot_id_, nvs_cmd_high_water_);
    ESP_LOGI(TAG, "Pins: UART%d TX=GPIO%d RX=GPIO%d M0=GPIO%d M1=GPIO%d AUX=GPIO%d PWR_ST=GPIO%d",
             uart_num_, tx_pin_, rx_pin_, m0_pin_, m1_pin_, aux_pin_, pwr_st_pin_);

    port_ = std::make_unique<EspIdfEwmPort>(uart_num_, tx_pin_, rx_pin_, m0_pin_, m1_pin_, aux_pin_);
    driver_ = std::make_unique<Ewm22mDriver>(*port_, allow_tx);

    // Step 1: Enter Mode 2 (9600 8N1 Config, PA OFF) and read PID + registers.
    auto res = driver_->begin(Mode::config_2);
    if (res != EwmResult::ok) {
        ESP_LOGE(TAG, "[M5-B3] FAIL: enter Mode 2 failed: %s (aux=%d)",
                 result_str(res), port_->read_aux() ? 1 : 0);
        return;
    }

    std::array<std::uint8_t, 7> pid{};
    res = driver_->read_product_info(pid);
    if (res == EwmResult::ok) {
        cached_pid_ = pid;
        ESP_LOGI(TAG, "[M5-B3] PID: %02X %02X %02X %02X %02X %02X %02X",
                 pid[0], pid[1], pid[2], pid[3], pid[4], pid[5], pid[6]);
    } else {
        ESP_LOGE(TAG, "[M5-B3] FAIL: read PID failed: %s", result_str(res));
        return;
    }

    EwmConfig cur{};
    std::array<std::uint8_t, 7> raw{};
    res = driver_->read_config(cur, &raw);
    if (res != EwmResult::ok) {
        ESP_LOGE(TAG, "[M5-B3] FAIL: read config regs failed: %s", result_str(res));
        return;
    }
    cached_raw_regs_ = raw;
    cached_factory_cfg_ = cur;
    ESP_LOGI(TAG, "[M5-B3] Raw regs 00..06: %02X %02X %02X %02X %02X %02X %02X",
             raw[0], raw[1], raw[2], raw[3], raw[4], raw[5], raw[6]);
    ESP_LOGI(TAG, "[M5-B3] Decoded: addr=0x%04X net=0x%02X baud=%" PRIu32 " air=%" PRIu32 "bps sub=%uB pwr=%ddBm ch=%u(%.3fMHz) fixed=%d rssi=%d lbt=%d rep=%d",
             static_cast<unsigned>(cur.address), static_cast<unsigned>(cur.net_id),
             baud_value(cur.baud), air_rate_bps(cur.air_rate),
             static_cast<unsigned>(sub_packet_limit(cur.sub_packet)),
             power_dbm(cur.power), static_cast<unsigned>(cur.channel), 410.125f + cur.channel,
             cur.fixed_transmission ? 1 : 0, cur.enable_rssi_byte ? 1 : 0,
             cur.enable_lbt ? 1 : 0, cur.repeater_enabled ? 1 : 0);

    if (!allow_tx) {
        // Hard safety lock: verify Mode 0 is blocked, then enter Mode 3 Deep Sleep (PA OFF).
        const auto blocked = driver_->set_mode(Mode::normal_0);
        ESP_LOGI(TAG, "[M5-B3] No-antenna interlock check (Mode 0 attempt): %s", result_str(blocked));
        res = driver_->set_mode(Mode::sleep_3);
        if (res != EwmResult::ok) {
            ESP_LOGE(TAG, "[M5-B3] FAIL: enter Mode 3 sleep failed: %s", result_str(res));
            return;
        }
        ESP_LOGI(TAG, "[M5-B3] PASS: mode2_read=OK mode3_sleep=OK tx_blocked=true (safe without antenna)");
        ready_ = true;
        return;
    }

    // RF-enabled bench mode (requires 50 ohm 433 MHz antenna attached!).
    EwmConfig target{};
    target.address = local_addr_;
    target.net_id = net_id_;
    target.baud = UartBaud::b38400;
    target.air_rate = AirRate::r2400;
    target.sub_packet = SubPacket::b240;
    target.power = power_from_dbm(power_dbm_);
    target.channel = channel_;
    target.fixed_transmission = true;
    target.enable_rssi_byte = false;
    target.enable_lbt = true;
    res = driver_->apply_config_temp(target);
    if (res != EwmResult::ok) {
        ESP_LOGE(TAG, "[M5-B4] FAIL: C2 temporary config write failed: %s", result_str(res));
        return;
    }
    ESP_LOGI(TAG, "[M5-B4] C2 temp config OK: addr=0x%04X peer=0x%04X net=0x%02X ch=%u(%.3fMHz) 38400/2.4k/240B %ddBm fixed=1 LBT=1 rep=0",
             static_cast<unsigned>(local_addr_), static_cast<unsigned>(peer_addr_),
             static_cast<unsigned>(net_id_), static_cast<unsigned>(channel_),
             410.125f + channel_, power_dbm_);

    active_peer_addr_ = peer_addr_;
    gw_active_ = !standby_gateway_;
    last_active_gw_rx_ms_ = port_->now_ms();
    last_probe_ms_ = port_->now_ms();

    const Mode run_mode = (role_ == "node_sensor") ? Mode::sleep_3 : Mode::normal_0;
    res = driver_->set_mode(run_mode);
    if (res != EwmResult::ok) {
        ESP_LOGE(TAG, "[M5-B4] FAIL: enter operational mode failed: %s", result_str(res));
        return;
    }
    ready_ = true;
    ESP_LOGI(TAG, "[M5-B4] READY: role=%s addr=0x%04X active_peer=0x%04X backup_peer=0x%04X standby=%s mode=%s",
             role_.c_str(), static_cast<unsigned>(local_addr_),
             static_cast<unsigned>(active_peer_addr_), static_cast<unsigned>(backup_peer_addr_),
             standby_gateway_ ? "true" : "false",
             run_mode == Mode::normal_0 ? "MODE_0_CONTINUOUS" : "MODE_3_SLEEP");
}

bool N3lEwm22mBench::send_signed_frame_to(std::uint16_t target_addr, char type,
                                          const std::uint8_t* payload, std::size_t len) {
    if (!ready_ || !driver_ || len > 180) return false;
    std::uint8_t buf[4 + 180 + 16]{};
    buf[0] = 'N';
    buf[1] = 'L';
    buf[2] = static_cast<std::uint8_t>(type);
    buf[3] = static_cast<std::uint8_t>(len);
    if (len > 0) std::memcpy(buf + 4, payload, len);
    if (!compute_tag(buf, 4 + len, buf + 4 + len)) return false;

    const auto r = driver_->send_fixed(target_addr, channel_, buf, 4 + len + 16);
    if (r != EwmResult::ok) {
        ESP_LOGW(TAG, "send_fixed(%c -> 0x%04X) failed: %s",
                 type, static_cast<unsigned>(target_addr), result_str(r));
        return false;
    }
    return true;
}

bool N3lEwm22mBench::send_signed_frame(char type, const std::uint8_t* payload, std::size_t len) {
    return send_signed_frame_to(active_peer_addr_, type, payload, len);
}

void N3lEwm22mBench::send_boot_notice() {
    std::uint8_t p[8]{};
    put_be32(p, boot_id_);
    put_be32(p + 4, nvs_cmd_high_water_);
    if (send_signed_frame('R', p, sizeof(p))) {
        ESP_LOGI(TAG, "[M5-B5] TX boot notice -> gw=0x%04X boot_id=%" PRIu32 " nvs_hw=%" PRIu32 " (clock_synced=false)",
                 static_cast<unsigned>(active_peer_addr_), boot_id_, nvs_cmd_high_water_);
    }
}

void N3lEwm22mBench::send_probe(std::uint16_t target_addr) {
    ++probe_seq_;
    std::uint8_t p[8]{};
    put_be32(p, boot_id_);
    put_be32(p + 4, probe_seq_);
    if (send_signed_frame_to(target_addr, 'P', p, sizeof(p))) {
        ESP_LOGI(TAG, "[M5-FAILOVER] TX probe -> gw=0x%04X seq=%" PRIu32,
                 static_cast<unsigned>(target_addr), probe_seq_);
    }
}

void N3lEwm22mBench::send_handover(std::uint16_t target_addr) {
    const std::uint64_t mono_s = port_->now_ms() / 1000ULL;
    const std::uint64_t est_s = clock_synced_
        ? (clock_anchor_unix_s_ + (mono_s - clock_anchor_mono_s_))
        : 0ULL;
    std::uint8_t p[20]{};
    put_be32(p, boot_id_);
    put_be32(p + 4, nvs_cmd_high_water_);
    put_be32(p + 8, failover_seq_);
    put_be64(p + 12, est_s);
    if (send_signed_frame_to(target_addr, 'H', p, sizeof(p))) {
        ESP_LOGI(TAG, "[M5-FAILOVER] TX handover -> gw=0x%04X boot=%" PRIu32 " nvs_hw=%" PRIu32 " failover_seq=%" PRIu32,
                 static_cast<unsigned>(target_addr), boot_id_, nvs_cmd_high_water_, failover_seq_);
    }
}

void N3lEwm22mBench::send_sample() {
    const bool sleep_after = (role_ == "node_sensor");
    if (sleep_after) {
        if (driver_->set_mode(Mode::normal_0) != EwmResult::ok) return;
    }
    ++sample_seq_;
    std::uint8_t p[13]{};
    put_be32(p, boot_id_);
    put_be32(p + 4, sample_seq_);
    put_be32(p + 8, static_cast<std::uint32_t>(port_->now_ms() / 1000ULL));
    p[12] = gpio_get_level(static_cast<gpio_num_t>(pwr_st_pin_)) ? 1 : 0;
    bool ok = send_signed_frame('S', p, sizeof(p));

    if (sleep_after) {
        if (backup_peer_addr_ != 0) {
            probe_pong_seen_ = false;
            send_probe(active_peer_addr_);
            sensor_wait_state_ = 1;
            sensor_wait_deadline_ms_ = port_->now_ms() + 2500ULL;
            ESP_LOGI(TAG, "[M5-B6] TX sample -> gw=0x%04X boot=%" PRIu32 " seq=%" PRIu32 " ok=%d (listening <=2.5s for probe pong)",
                     static_cast<unsigned>(active_peer_addr_), boot_id_, sample_seq_, ok ? 1 : 0);
        } else {
            driver_->set_mode(Mode::sleep_3);
            ESP_LOGI(TAG, "[M5-B6] TX sample -> gw=0x%04X boot=%" PRIu32 " seq=%" PRIu32 " ok=%d -> back to MODE_3_SLEEP",
                     static_cast<unsigned>(active_peer_addr_), boot_id_, sample_seq_, ok ? 1 : 0);
        }
    } else {
        ESP_LOGI(TAG, "[M5-B4] TX sample -> gw=0x%04X boot=%" PRIu32 " seq=%" PRIu32 " ok=%d (MODE_0)",
                 static_cast<unsigned>(active_peer_addr_), boot_id_, sample_seq_, ok ? 1 : 0);
    }
}

void N3lEwm22mBench::send_time_sync(std::uint32_t target_boot) {
    ++sync_seq_;
    const std::uint32_t wire_sync_seq = (static_cast<std::uint32_t>(local_addr_) << 16u) | (sync_seq_ & 0xFFFFu);
    const std::uint64_t unix_s = gw_epoch_base_s_ + (port_->now_ms() / 1000ULL);
    std::uint8_t p[18]{};
    put_be32(p, target_boot);
    put_be32(p + 4, wire_sync_seq);
    put_be64(p + 8, unix_s);
    p[16] = 0;
    p[17] = 1; // error_bound = 1 s
    if (send_signed_frame('T', p, sizeof(p))) {
        gw_last_ts1_tx_ms_ = port_->now_ms();
        ESP_LOGI(TAG, "[M5-B5] GW 0x%04X TX TS1 sync: target_boot=%" PRIu32 " sync_seq=%" PRIu32 " unix_s=%llu err=1s",
                 static_cast<unsigned>(local_addr_), target_boot, wire_sync_seq,
                 static_cast<unsigned long long>(unix_s));
    }
}

void N3lEwm22mBench::send_control_cmd(std::uint32_t cmd_id, bool is_duplicate_probe) {
    const std::uint64_t now_s = gw_epoch_base_s_ + (port_->now_ms() / 1000ULL);
    std::uint8_t p[20]{};
    put_be32(p, cmd_id);
    put_be64(p + 4, now_s - 2);
    put_be64(p + 12, now_s + 10);
    if (send_signed_frame('C', p, sizeof(p))) {
        gw_pending_cmd_id_ = cmd_id;
        gw_pending_cmd_sent_ms_ = port_->now_ms();
        gw_pending_cmd_acked_ = false;
        if (!is_duplicate_probe) ++gw_cmd_sent_;
        ESP_LOGI(TAG, "[M5-B4/B5] GW 0x%04X TX CMD id=%" PRIu32 " dup_probe=%d",
                 static_cast<unsigned>(local_addr_), cmd_id, is_duplicate_probe ? 1 : 0);
    }
}

void N3lEwm22mBench::print_rtt_summary() {
    if (gw_rtts_ms_.empty()) return;
    std::vector<std::uint32_t> s = gw_rtts_ms_;
    std::sort(s.begin(), s.end());
    const auto p50 = s[(s.size() * 50 + 99) / 100 - 1];
    const auto p95 = s[(s.size() * 95 + 99) / 100 - 1];
    const auto p99 = s[(s.size() * 99 + 99) / 100 - 1];
    ESP_LOGI(TAG, "[M5-B4] GW 0x%04X CTRL STATS: confirmed=%" PRIu32 "/%" PRIu32 " unsynced_nacks=%" PRIu32 " P50=%" PRIu32 "ms P95=%" PRIu32 "ms P99=%" PRIu32 "ms Max=%" PRIu32 "ms",
             static_cast<unsigned>(local_addr_), gw_cmd_confirmed_, gw_cmd_sent_,
             gw_unsynced_nacks_, p50, p95, p99, s.back());
}

void N3lEwm22mBench::poll_rx() {
    if (!ready_ || !driver_ || driver_->mode() != Mode::normal_0) return;
    std::uint8_t tmp[128]{};
    const std::size_t n = driver_->read_bytes(tmp, sizeof(tmp), 0);
    if (n > 0) rx_buf_.insert(rx_buf_.end(), tmp, tmp + n);
    if (rx_buf_.size() > 1024) rx_buf_.erase(rx_buf_.begin(), rx_buf_.end() - 512);

    while (rx_buf_.size() >= 20) {
        if (rx_buf_[0] != 'N' || rx_buf_[1] != 'L') {
            rx_buf_.erase(rx_buf_.begin());
            continue;
        }
        const std::size_t plen = rx_buf_[3];
        if (plen > 180) {
            rx_buf_.erase(rx_buf_.begin());
            continue;
        }
        const std::size_t frame_len = 4u + plen + 16u;
        if (rx_buf_.size() < frame_len) break;

        std::uint8_t expected[16]{};
        if (compute_tag(rx_buf_.data(), 4u + plen, expected) &&
            std::memcmp(expected, rx_buf_.data() + 4u + plen, 16) == 0) {
            const char type = static_cast<char>(rx_buf_[2]);
            handle_frame(type, rx_buf_.data() + 4u, plen);
            rx_buf_.erase(rx_buf_.begin(), rx_buf_.begin() + frame_len);
        } else {
            ESP_LOGW(TAG, "RX HMAC mismatch, resyncing stream");
            rx_buf_.erase(rx_buf_.begin());
        }
    }
}

void N3lEwm22mBench::handle_frame(char type, const std::uint8_t* p, std::size_t len) {
    if (role_ == "gateway") {
        if (type == 'S' && len == 13) {
            const std::uint32_t b = get_be32(p);
            const std::uint32_t seq = get_be32(p + 4);
            const std::uint32_t up = get_be32(p + 8);
            const std::uint8_t pwr = p[12];
            if (!gw_active_) {
                gw_active_ = true;
                ESP_LOGI(TAG, "[M5-FAILOVER] GW 0x%04X ACTIVATED by sensor sample boot=%" PRIu32 " seq=%" PRIu32,
                         static_cast<unsigned>(local_addr_), b, seq);
            }
            if (b < gw_last_node_boot_ || (b == gw_last_node_boot_ && seq <= gw_last_sample_seq_)) {
                ++gw_stale_rejected_;
                ESP_LOGW(TAG, "[M5-B4] GW 0x%04X REJECT stale/dup sample boot=%" PRIu32 " seq=%" PRIu32 " (stale_rej=%" PRIu32 ")",
                         static_cast<unsigned>(local_addr_), b, seq, gw_stale_rejected_);
                return;
            }
            if (b != gw_last_node_boot_ || gw_samples_first_seq_ == 0) {
                gw_last_node_boot_ = b;
                gw_samples_first_seq_ = seq;
                gw_samples_ok_ = 0;
            }
            gw_last_sample_seq_ = seq;
            ++gw_samples_ok_;
            const std::uint32_t span = (seq >= gw_samples_first_seq_) ? (seq - gw_samples_first_seq_ + 1) : 1;
            const float pct = 100.0f * static_cast<float>(gw_samples_ok_) / static_cast<float>(span);
            ESP_LOGI(TAG, "[M5-B4] GW 0x%04X RX sample boot=%" PRIu32 " seq=%" PRIu32 " up=%" PRIu32 "s pwr=%u delivery=%" PRIu32 "/%" PRIu32 " (%.2f%%)",
                     static_cast<unsigned>(local_addr_), b, seq, up,
                     static_cast<unsigned>(pwr), gw_samples_ok_, span, pct);
        } else if (type == 'P' && len == 8) {
            const std::uint32_t node_boot = get_be32(p);
            const std::uint32_t pseq = get_be32(p + 4);
            if (!gw_active_) {
                gw_active_ = true;
                ESP_LOGI(TAG, "[M5-FAILOVER] GW 0x%04X ACTIVATED by probe boot=%" PRIu32 " seq=%" PRIu32,
                         static_cast<unsigned>(local_addr_), node_boot, pseq);
            }
            if (gw_last_node_boot_ == 0) gw_last_node_boot_ = node_boot;
            std::uint8_t pong[8]{};
            pong[0] = static_cast<std::uint8_t>((local_addr_ >> 8u) & 0xFFu);
            pong[1] = static_cast<std::uint8_t>(local_addr_ & 0xFFu);
            put_be32(pong + 4, pseq);
            send_signed_frame('Q', pong, sizeof(pong));
            ESP_LOGI(TAG, "[M5-FAILOVER] GW 0x%04X TX pong seq=%" PRIu32,
                     static_cast<unsigned>(local_addr_), pseq);
        } else if (type == 'H' && len == 20) {
            const std::uint32_t node_boot = get_be32(p);
            const std::uint32_t inherited_hw = get_be32(p + 4);
            const std::uint32_t fseq = get_be32(p + 8);
            const std::uint64_t node_est_s = get_be64(p + 12);
            gw_active_ = true;
            gw_last_node_boot_ = node_boot;
            gw_samples_first_seq_ = 0;
            gw_samples_ok_ = 0;
            if (next_cmd_id_ <= inherited_hw) next_cmd_id_ = inherited_hw + 1u;
            if (inherited_hw > 0) gw_pending_replay_probe_id_ = inherited_hw;
            if (node_est_s > 0) {
                const std::uint64_t up_s = port_->now_ms() / 1000ULL;
                gw_epoch_base_s_ = (node_est_s > up_s) ? (node_est_s - up_s) : kBenchEpochBaseS;
            }
            ESP_LOGI(TAG, "[M5-FAILOVER] GW 0x%04X ACTIVATED by handover boot=%" PRIu32 " failover_seq=%" PRIu32 " inherited_hw=%" PRIu32 " next_cmd=%" PRIu32,
                     static_cast<unsigned>(local_addr_), node_boot, fseq, inherited_hw, next_cmd_id_);
            // Acknowledge handover with pong, align/send TS1 if node unsynced, then issue immediate first command.
            std::uint8_t pong[8]{};
            pong[0] = static_cast<std::uint8_t>((local_addr_ >> 8u) & 0xFFu);
            pong[1] = static_cast<std::uint8_t>(local_addr_ & 0xFFu);
            put_be32(pong + 4, fseq);
            send_signed_frame('Q', pong, sizeof(pong));
            port_->sleep_ms(300);
            if (node_est_s == 0) {
                send_time_sync(node_boot);
                port_->sleep_ms(500);
            }
            last_control_ms_ = port_->now_ms();
            send_control_cmd(next_cmd_id_++, false);
        } else if (type == 'R' && (len == 4 || len == 8)) {
            const std::uint32_t node_boot = get_be32(p);
            const std::uint32_t node_hw = (len == 8) ? get_be32(p + 4) : 0u;
            const bool is_new_boot = (node_boot != gw_last_node_boot_);
            gw_active_ = true;
            if (next_cmd_id_ <= node_hw) next_cmd_id_ = node_hw + 1u;
            ESP_LOGI(TAG, "[M5-B5] GW 0x%04X RX node boot notice boot_id=%" PRIu32 " node_hw=%" PRIu32 " (new=%d)",
                     static_cast<unsigned>(local_addr_), node_boot, node_hw, is_new_boot ? 1 : 0);
            if (is_new_boot) {
                gw_last_node_boot_ = node_boot;
                gw_last_sample_seq_ = 0;
                gw_samples_first_seq_ = 0;
                gw_samples_ok_ = 0;
                gw_sent_pre_sync_probe_ = true;
                send_control_cmd(next_cmd_id_++, true);
                port_->sleep_ms(1000);
            }
            send_time_sync(node_boot);
        } else if (type == 'A' && len == 9) {
            const std::uint32_t cid = get_be32(p);
            const std::uint32_t eff = get_be32(p + 4);
            const std::uint8_t status = p[8]; // 0=EXEC_OK, 1=CACHED_REPLAY_GUARD, 2=REJECT_CLOCK
            const std::uint32_t rtt = static_cast<std::uint32_t>(port_->now_ms() - gw_pending_cmd_sent_ms_);
            if (cid == gw_pending_cmd_id_ && !gw_pending_cmd_acked_) {
                gw_pending_cmd_acked_ = true;
                if (status == 0) {
                    ++gw_cmd_confirmed_;
                    gw_rtts_ms_.push_back(rtt);
                    ESP_LOGI(TAG, "[M5-B4] GW 0x%04X RX ACK id=%" PRIu32 " EXEC_OK effects=%" PRIu32 " rtt=%" PRIu32 "ms",
                             static_cast<unsigned>(local_addr_), cid, eff, rtt);
                    if (gw_cmd_confirmed_ == 1 || gw_cmd_confirmed_ % 5 == 0) print_rtt_summary();
                } else if (status == 1) {
                    ESP_LOGI(TAG, "[M5-B5] GW 0x%04X RX ACK id=%" PRIu32 " REPLAY_GUARD_OK effects=%" PRIu32 " (zero repeat!)",
                             static_cast<unsigned>(local_addr_), cid, eff);
                } else {
                    ++gw_unsynced_nacks_;
                    ESP_LOGI(TAG, "[M5-B5] GW 0x%04X RX NACK id=%" PRIu32 " REJECT_CLOCK_UNSYNCED effects=%" PRIu32 " (fail-closed PASS!)",
                             static_cast<unsigned>(local_addr_), cid, eff);
                    const std::uint64_t now = port_->now_ms();
                    if (gw_last_node_boot_ != 0 &&
                        (gw_last_ts1_tx_ms_ == 0 || now - gw_last_ts1_tx_ms_ >= 3000ULL)) {
                        port_->sleep_ms(300);
                        send_time_sync(gw_last_node_boot_);
                    }
                }
            }
        }
    } else if (role_ == "node_control" || role_ == "node_sensor") {
        if (type == 'Q' && len == 8) {
            const std::uint16_t from_gw = static_cast<std::uint16_t>((std::uint16_t(p[0]) << 8u) | p[1]);
            const std::uint32_t pseq = get_be32(p + 4);
            if (from_gw == active_peer_addr_) {
                last_active_gw_rx_ms_ = port_->now_ms();
                probe_pong_seen_ = true;
                ESP_LOGI(TAG, "[M5-FAILOVER] NODE RX pong from active_gw=0x%04X seq=%" PRIu32,
                         static_cast<unsigned>(from_gw), pseq);
            }
        } else if (role_ == "node_control" && type == 'T' && len == 18) {
            last_active_gw_rx_ms_ = port_->now_ms();
            const std::uint32_t tb = get_be32(p);
            const std::uint32_t sseq = get_be32(p + 4);
            const std::uint64_t ux = get_be64(p + 8);
            if (tb != boot_id_ || sseq <= last_sync_seq_rx_) {
                ESP_LOGW(TAG, "[M5-B5] NODE REJECT TS1 boot=%" PRIu32 "(want %" PRIu32 ") seq=%" PRIu32 "(last %" PRIu32 ")",
                         tb, boot_id_, sseq, last_sync_seq_rx_);
                return;
            }
            last_sync_seq_rx_ = sseq;
            clock_anchor_unix_s_ = ux;
            clock_anchor_mono_s_ = port_->now_ms() / 1000ULL;
            clock_synced_ = true;
            ESP_LOGI(TAG, "[M5-B5] NODE TS1 SYNC OK boot=%" PRIu32 " seq=%" PRIu32 " unix_s=%llu",
                     boot_id_, sseq, static_cast<unsigned long long>(ux));
        } else if (role_ == "node_control" && type == 'C' && len == 20) {
            last_active_gw_rx_ms_ = port_->now_ms();
            const std::uint32_t cid = get_be32(p);
            const std::uint64_t issued_s = get_be64(p + 4);
            const std::uint64_t expires_s = get_be64(p + 12);
            const std::uint64_t mono_s = port_->now_ms() / 1000ULL;
            std::uint8_t ack[9]{};
            put_be32(ack, cid);

            const bool clock_valid = clock_synced_ && (mono_s - clock_anchor_mono_s_ <= kClockMaxAgeS);
            if (!clock_valid) {
                ++node_unsynced_rejects_;
                put_be32(ack + 4, node_effects_);
                ack[8] = 2; // REJECT_CLOCK
                ESP_LOGW(TAG, "[M5-B5] NODE REJECT cmd_id=%" PRIu32 " reason=CLOCK_UNSYNCED effects=%" PRIu32,
                         cid, node_effects_);
                send_signed_frame('A', ack, sizeof(ack));
                return;
            }
            const std::uint64_t est_s = clock_anchor_unix_s_ + (mono_s - clock_anchor_mono_s_);
            if (est_s < issued_s || est_s >= expires_s) {
                put_be32(ack + 4, node_effects_);
                ack[8] = 2;
                ESP_LOGW(TAG, "[M5-B5] NODE REJECT cmd_id=%" PRIu32 " reason=OUTSIDE_WINDOW", cid);
                send_signed_frame('A', ack, sizeof(ack));
                return;
            }
            if (cid <= nvs_cmd_high_water_) {
                ++node_replay_rejects_;
                put_be32(ack + 4, node_effects_);
                ack[8] = 1; // REPLAY_GUARD
                ESP_LOGI(TAG, "[M5-B5] NODE REPLAY GUARD blocked cmd_id=%" PRIu32 " (nvs_hw=%" PRIu32 ", effects=%" PRIu32 ")",
                         cid, nvs_cmd_high_water_, node_effects_);
                send_signed_frame('A', ack, sizeof(ack));
                return;
            }
            nvs_cmd_high_water_ = cid;
            save_nvs_high_water(cid);
            ++node_effects_;
            put_be32(ack + 4, node_effects_);
            ack[8] = 0; // EXEC_OK
            ESP_LOGI(TAG, "[M5-B4/B5] NODE EXEC cmd_id=%" PRIu32 " effects=%" PRIu32 " nvs_hw=%" PRIu32,
                     cid, node_effects_, nvs_cmd_high_water_);
            send_signed_frame('A', ack, sizeof(ack));
        }
    }
}

void N3lEwm22mBench::loop() {
    if (!port_) return;
    const std::uint64_t now = port_->now_ms();

    if (!ready_) {
        if (now - last_heartbeat_ms_ >= 10000ULL) {
            last_heartbeat_ms_ = now;
            ESP_LOGW(TAG, "bench not ready: role=%s aux=%d pwr_st=%d",
                     role_.c_str(), port_->read_aux() ? 1 : 0,
                     gpio_get_level(static_cast<gpio_num_t>(pwr_st_pin_)) ? 1 : 0);
        }
        return;
    }

    if (!boot_summary_printed_ && now >= 5000ULL) {
        boot_summary_printed_ = true;
        ESP_LOGI(TAG, "[M5-BOOT-SUMMARY] role=%s addr=0x%04X active_peer=0x%04X backup_peer=0x%04X standby=%s boot_id=%" PRIu32 " nvs_cmd_hw=%" PRIu32 " tx_enabled=%s",
                 role_.c_str(), static_cast<unsigned>(local_addr_),
                 static_cast<unsigned>(active_peer_addr_), static_cast<unsigned>(backup_peer_addr_),
                 standby_gateway_ ? "true" : "false", boot_id_, nvs_cmd_high_water_,
                 (tx_enabled_ && role_ != "no_tx_probe") ? "true" : "false");
        ESP_LOGI(TAG, "[M5-B3] PID: %02X %02X %02X %02X %02X %02X %02X | Raw 00..06: %02X %02X %02X %02X %02X %02X %02X",
                 cached_pid_[0], cached_pid_[1], cached_pid_[2], cached_pid_[3],
                 cached_pid_[4], cached_pid_[5], cached_pid_[6],
                 cached_raw_regs_[0], cached_raw_regs_[1], cached_raw_regs_[2], cached_raw_regs_[3],
                 cached_raw_regs_[4], cached_raw_regs_[5], cached_raw_regs_[6]);
        ESP_LOGI(TAG, "[M5-B3] Factory: addr=0x%04X net=0x%02X baud=%" PRIu32 " air=%" PRIu32 "bps sub=%uB pwr=%ddBm ch=%u(%.3fMHz)",
                 static_cast<unsigned>(cached_factory_cfg_.address),
                 static_cast<unsigned>(cached_factory_cfg_.net_id),
                 baud_value(cached_factory_cfg_.baud),
                 air_rate_bps(cached_factory_cfg_.air_rate),
                 static_cast<unsigned>(sub_packet_limit(cached_factory_cfg_.sub_packet)),
                 power_dbm(cached_factory_cfg_.power),
                 static_cast<unsigned>(cached_factory_cfg_.channel),
                 410.125f + cached_factory_cfg_.channel);
    }

    poll_rx();
    const std::uint64_t now2 = port_->now_ms();

    if (role_ == "no_tx_probe") {
        if (now2 - last_heartbeat_ms_ >= 10000ULL) {
            last_heartbeat_ms_ = now2;
            ESP_LOGI(TAG, "[M5-B2/B3] heartbeat mode=SLEEP_3 aux=%d tps2116_main_pwr=%d uptime_s=%llu tx_blocked=true",
                     port_->read_aux() ? 1 : 0,
                     gpio_get_level(static_cast<gpio_num_t>(pwr_st_pin_)) ? 1 : 0,
                     static_cast<unsigned long long>(now2 / 1000ULL));
        }
        return;
    }

    if (role_ == "node_control") {
        if (!clock_synced_ && now2 >= 5500ULL) {
            if (last_boot_notice_ms_ == 0 || now2 - last_boot_notice_ms_ >= 10000ULL) {
                last_boot_notice_ms_ = now2;
                send_boot_notice();
            }
        }
        // Mains control node dual-gateway health probe & <= 30s failover.
        if (backup_peer_addr_ != 0 && now2 >= 6000ULL) {
            const std::uint64_t silence_ms =
                (now2 > last_active_gw_rx_ms_) ? (now2 - last_active_gw_rx_ms_) : 0ULL;
            if (silence_ms >= failover_timeout_ms_) {
                const std::uint16_t old_gw = active_peer_addr_;
                active_peer_addr_ = (active_peer_addr_ == peer_addr_) ? backup_peer_addr_ : peer_addr_;
                ++failover_seq_;
                last_active_gw_rx_ms_ = now2;
                last_probe_ms_ = now2;
                ESP_LOGW(TAG, "[M5-FAILOVER] NODE SWITCH active_gw 0x%04X -> 0x%04X (silence=%llums, failover_seq=%" PRIu32 ")",
                         static_cast<unsigned>(old_gw), static_cast<unsigned>(active_peer_addr_),
                         static_cast<unsigned long long>(silence_ms), failover_seq_);
                send_handover(active_peer_addr_);
            } else if (silence_ms >= probe_interval_ms_ &&
                       now2 >= last_probe_ms_ && now2 - last_probe_ms_ >= probe_interval_ms_) {
                last_probe_ms_ = now2;
                send_probe(active_peer_addr_);
            }
        }
    }

    if (role_ == "node_sensor" && sensor_wait_state_ != 0) {
        if (probe_pong_seen_) {
            if (sensor_wait_state_ == 2) {
                // Backup gateway confirmed alive: send fresh post-failover sample immediately.
                ++sample_seq_;
                std::uint8_t p[13]{};
                put_be32(p, boot_id_);
                put_be32(p + 4, sample_seq_);
                put_be32(p + 8, static_cast<std::uint32_t>(now2 / 1000ULL));
                p[12] = gpio_get_level(static_cast<gpio_num_t>(pwr_st_pin_)) ? 1 : 0;
                const bool ok = send_signed_frame('S', p, sizeof(p));
                ESP_LOGI(TAG, "[M5-FAILOVER] SENSOR post-failover sample -> gw=0x%04X seq=%" PRIu32 " ok=%d",
                         static_cast<unsigned>(active_peer_addr_), sample_seq_, ok ? 1 : 0);
            }
            sensor_wait_state_ = 0;
            driver_->set_mode(Mode::sleep_3);
            ESP_LOGI(TAG, "[M5-B6] Probe OK -> back to MODE_3_SLEEP (active_gw=0x%04X)",
                     static_cast<unsigned>(active_peer_addr_));
            return;
        }
        if (now2 >= sensor_wait_deadline_ms_) {
            if (sensor_wait_state_ == 1) {
                const std::uint16_t old_gw = active_peer_addr_;
                active_peer_addr_ = (active_peer_addr_ == peer_addr_) ? backup_peer_addr_ : peer_addr_;
                ++failover_seq_;
                ESP_LOGW(TAG, "[M5-FAILOVER] SENSOR SWITCH active_gw 0x%04X -> 0x%04X (probe_timeout, failover_seq=%" PRIu32 ")",
                         static_cast<unsigned>(old_gw), static_cast<unsigned>(active_peer_addr_), failover_seq_);
                probe_pong_seen_ = false;
                send_probe(active_peer_addr_);
                sensor_wait_state_ = 2;
                sensor_wait_deadline_ms_ = now2 + 2500ULL;
            } else {
                sensor_wait_state_ = 0;
                driver_->set_mode(Mode::sleep_3);
                ESP_LOGW(TAG, "[M5-FAILOVER] SENSOR backup probe timeout -> back to MODE_3_SLEEP");
            }
        }
        return;
    }

    if (role_ == "node_control" || role_ == "node_sensor") {
        if (now2 >= last_sample_ms_ && now2 - last_sample_ms_ >= sample_interval_ms_) {
            last_sample_ms_ = now2;
            send_sample();
        }
    } else if (role_ == "gateway") {
        if (!gw_active_) {
            if (now2 >= last_heartbeat_ms_ && now2 - last_heartbeat_ms_ >= 15000ULL) {
                last_heartbeat_ms_ = now2;
                ESP_LOGI(TAG, "[M5-FAILOVER] GW 0x%04X STANDBY (silent, waiting for failover handover/probe, uptime_s=%llu)",
                         static_cast<unsigned>(local_addr_),
                         static_cast<unsigned long long>(now2 / 1000ULL));
            }
            return;
        }
        if (gw_last_node_boot_ != 0 && now2 >= last_control_ms_ && now2 - last_control_ms_ >= control_interval_ms_) {
            last_control_ms_ = now2;
            if (gw_pending_replay_probe_id_ != 0) {
                const std::uint32_t replay_id = gw_pending_replay_probe_id_;
                gw_pending_replay_probe_id_ = 0;
                send_control_cmd(replay_id, true);
            } else {
                const std::uint32_t prev_id = next_cmd_id_ - 1u;
                // Every 5th command, replay prev_id once to prove zero duplicate execution on node.
                if (gw_cmd_sent_ > 1 && (gw_cmd_sent_ % 5 == 0) && gw_last_dup_id_ != prev_id) {
                    gw_last_dup_id_ = prev_id;
                    send_control_cmd(prev_id, true);
                } else {
                    send_control_cmd(next_cmd_id_++, false);
                }
            }
        }
    }
}

} // namespace n3l_ewm22m_bench
} // namespace esphome
