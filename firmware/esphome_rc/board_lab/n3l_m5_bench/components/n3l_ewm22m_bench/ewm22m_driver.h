#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>

namespace esphome {
namespace n3l_ewm22m_bench {

enum class Mode : std::uint8_t {
    normal_0 = 0, // M1=0, M0=0 (continuous RX/TX, requires tx_enabled=true & 50 ohm antenna)
    wor_1 = 1,    // M1=0, M0=1 (disallowed in Q-V1.2 v1)
    config_2 = 2, // M1=1, M0=0 (9600 8N1 register config, PA off)
    sleep_3 = 3,  // M1=1, M0=1 (deep sleep ~3 uA, PA & RX off)
};

enum class EwmResult : std::uint8_t {
    ok = 0,
    invalid_argument,
    unsupported_mode,
    tx_blocked,
    wrong_mode,
    length,
    aux_timeout,
    io_error,
    io_timeout,
    protocol_error,
};

enum class UartBaud : std::uint8_t {
    b1200 = 0,
    b2400 = 1,
    b4800 = 2,
    b9600 = 3,
    b19200 = 4,
    b38400 = 5,
    b57600 = 6,
    b115200 = 7,
};

enum class AirRate : std::uint8_t {
    r300 = 0,
    r1200 = 1,
    r2400 = 2,
    r4800 = 3,
    r9600 = 4,
    r19200 = 5,
    r38400 = 6,
    r62500 = 7,
};

enum class SubPacket : std::uint8_t {
    b240 = 0,
    b128 = 1,
    b64 = 2,
    b32 = 3,
};

enum class TxPower : std::uint8_t {
    dbm22 = 0,
    dbm17 = 1,
    dbm13 = 2,
    dbm10 = 3,
};

struct EwmConfig {
    std::uint16_t address = 0x0000;
    std::uint8_t net_id = 0x00;
    UartBaud baud = UartBaud::b38400;
    AirRate air_rate = AirRate::r2400;
    SubPacket sub_packet = SubPacket::b240;
    TxPower power = TxPower::dbm10;
    std::uint8_t channel = 23; // 410.125 + ch MHz (default 433.125 MHz)
    bool fixed_transmission = true;
    bool enable_rssi_byte = false;
    bool enable_lbt = true;
    bool repeater_enabled = false;
};

inline std::uint32_t baud_value(UartBaud b) noexcept {
    static constexpr std::uint32_t kTable[8] = {
        1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200
    };
    const auto idx = static_cast<std::uint8_t>(b);
    return idx < 8 ? kTable[idx] : 9600;
}

inline std::uint32_t air_rate_bps(AirRate r) noexcept {
    static constexpr std::uint32_t kTable[8] = {
        300, 1200, 2400, 4800, 9600, 19200, 38400, 62500
    };
    const auto idx = static_cast<std::uint8_t>(r);
    return idx < 8 ? kTable[idx] : 2400;
}

inline std::size_t sub_packet_limit(SubPacket sp) noexcept {
    static constexpr std::size_t kTable[4] = {240, 128, 64, 32};
    const auto idx = static_cast<std::uint8_t>(sp);
    return idx < 4 ? kTable[idx] : 240;
}

inline int power_dbm(TxPower p) noexcept {
    static constexpr int kTable[4] = {22, 17, 13, 10};
    const auto idx = static_cast<std::uint8_t>(p);
    return idx < 4 ? kTable[idx] : 10;
}

inline TxPower power_from_dbm(int dbm) noexcept {
    switch (dbm) {
        case 22: return TxPower::dbm22;
        case 17: return TxPower::dbm17;
        case 13: return TxPower::dbm13;
        default: return TxPower::dbm10;
    }
}

inline std::optional<std::array<std::uint8_t, 7>> encode_config(const EwmConfig& cfg) noexcept {
    if (cfg.channel > 83) return {};
    std::array<std::uint8_t, 7> regs{};
    regs[0] = static_cast<std::uint8_t>((cfg.address >> 8u) & 0xFFu);
    regs[1] = static_cast<std::uint8_t>(cfg.address & 0xFFu);
    regs[2] = cfg.net_id;
    regs[3] = static_cast<std::uint8_t>((static_cast<std::uint8_t>(cfg.baud) << 5u) |
                                        (static_cast<std::uint8_t>(cfg.air_rate) & 0x07u));
    regs[4] = static_cast<std::uint8_t>((static_cast<std::uint8_t>(cfg.sub_packet) << 6u) |
                                        (static_cast<std::uint8_t>(cfg.power) & 0x03u));
    regs[5] = cfg.channel;
    // Repeater bit (0x20) is forced 0 in Q-V1.2 v1.
    regs[6] = static_cast<std::uint8_t>((cfg.enable_rssi_byte ? 0x80u : 0x00u) |
                                        (cfg.fixed_transmission ? 0x40u : 0x00u) |
                                        (cfg.enable_lbt ? 0x10u : 0x00u));
    return regs;
}

inline std::optional<EwmConfig> decode_config(const std::array<std::uint8_t, 7>& regs) noexcept {
    if (regs[5] > 83) return {};
    EwmConfig cfg{};
    cfg.address = static_cast<std::uint16_t>((std::uint16_t(regs[0]) << 8u) | regs[1]);
    cfg.net_id = regs[2];
    cfg.baud = static_cast<UartBaud>((regs[3] >> 5u) & 0x07u);
    cfg.air_rate = static_cast<AirRate>(regs[3] & 0x07u);
    cfg.sub_packet = static_cast<SubPacket>((regs[4] >> 6u) & 0x03u);
    cfg.power = static_cast<TxPower>(regs[4] & 0x03u);
    cfg.channel = regs[5];
    cfg.enable_rssi_byte = (regs[6] & 0x80u) != 0;
    cfg.fixed_transmission = (regs[6] & 0x40u) != 0;
    cfg.repeater_enabled = (regs[6] & 0x20u) != 0;
    cfg.enable_lbt = (regs[6] & 0x10u) != 0;
    return cfg;
}

class EwmPort {
public:
    virtual ~EwmPort() = default;
    virtual void set_mode_pins(bool m0, bool m1) = 0;
    virtual bool read_aux() = 0;
    virtual std::uint64_t now_ms() = 0;
    virtual void sleep_ms(std::uint32_t ms) = 0;
    virtual bool set_baud(std::uint32_t baud) = 0;
    virtual std::size_t write(const std::uint8_t* data, std::size_t len) = 0;
    virtual std::size_t read(std::uint8_t* out, std::size_t max_len, std::uint32_t timeout_ms) = 0;
    virtual void flush_rx() = 0;
};

class Ewm22mDriver final {
public:
    Ewm22mDriver(EwmPort& port, bool tx_enabled) noexcept
        : port_(port), tx_enabled_(tx_enabled) {}

    EwmResult begin(Mode initial_mode) {
        if (initial_mode == Mode::wor_1) return EwmResult::unsupported_mode;
        if (initial_mode == Mode::normal_0 && !tx_enabled_) return EwmResult::tx_blocked;
        drive_pins(initial_mode);
        const std::uint32_t baud = initial_mode == Mode::config_2 ? 9600u : normal_baud_;
        if (!port_.set_baud(baud)) return EwmResult::io_error;
        if (auto r = wait_aux_high(); r != EwmResult::ok) return r;
        port_.flush_rx();
        mode_ = initial_mode;
        initialized_ = true;
        return EwmResult::ok;
    }

    EwmResult set_mode(Mode mode) {
        if (!initialized_) return EwmResult::wrong_mode;
        if (mode == Mode::wor_1) return EwmResult::unsupported_mode;
        if (mode == Mode::normal_0 && !tx_enabled_) return EwmResult::tx_blocked;
        if (auto r = wait_aux_high(); r != EwmResult::ok) return r;
        drive_pins(mode);
        const std::uint32_t baud = mode == Mode::config_2 ? 9600u : normal_baud_;
        if (!port_.set_baud(baud)) return EwmResult::io_error;
        if (auto r = wait_aux_high(); r != EwmResult::ok) return r;
        if (mode == Mode::config_2) port_.flush_rx();
        mode_ = mode;
        return EwmResult::ok;
    }

    EwmResult read_product_info(std::array<std::uint8_t, 7>& out) {
        return read_registers(0x80, 7, out.data());
    }

    EwmResult read_config(EwmConfig& out, std::array<std::uint8_t, 7>* raw_out = nullptr) {
        std::array<std::uint8_t, 7> regs{};
        if (auto r = read_registers(0x00, 7, regs.data()); r != EwmResult::ok) return r;
        if (raw_out) *raw_out = regs;
        auto dec = decode_config(regs);
        if (!dec) return EwmResult::protocol_error;
        out = *dec;
        normal_baud_ = baud_value(out.baud);
        max_payload_ = sub_packet_limit(out.sub_packet);
        return EwmResult::ok;
    }

    EwmResult apply_config_temp(const EwmConfig& cfg) {
        if (!initialized_ || mode_ != Mode::config_2) return EwmResult::wrong_mode;
        auto regs = encode_config(cfg);
        if (!regs) return EwmResult::invalid_argument;
        if (auto r = wait_aux_high(); r != EwmResult::ok) return r;
        port_.flush_rx();
        std::uint8_t req[10]{0xC2, 0x00, 0x07};
        for (int i = 0; i < 7; ++i) req[3 + i] = (*regs)[i];
        if (port_.write(req, sizeof(req)) != sizeof(req)) return EwmResult::io_error;
        std::uint8_t resp[10]{};
        if (port_.read(resp, sizeof(resp), 300) != sizeof(resp)) return EwmResult::io_timeout;
        if (resp[0] != 0xC1 || resp[1] != 0x00 || resp[2] != 0x07)
            return EwmResult::protocol_error;
        for (int i = 0; i < 7; ++i) {
            if (resp[3 + i] != (*regs)[i]) return EwmResult::protocol_error;
        }
        // Explicitly clear write-only CRYPT_H/CRYPT_L (0x07..0x08) to 0x0000 in RAM
        // so boards with pre-existing CRYPT keys interoperate with factory-fresh boards.
        if (auto r = wait_aux_high(); r != EwmResult::ok) return r;
        port_.flush_rx();
        const std::uint8_t crypt_req[5]{0xC2, 0x07, 0x02, 0x00, 0x00};
        if (port_.write(crypt_req, sizeof(crypt_req)) != sizeof(crypt_req)) return EwmResult::io_error;
        std::uint8_t crypt_resp[5]{};
        if (port_.read(crypt_resp, sizeof(crypt_resp), 300) != sizeof(crypt_resp)) return EwmResult::io_timeout;
        if (crypt_resp[0] != 0xC1 || crypt_resp[1] != 0x07 || crypt_resp[2] != 0x02)
            return EwmResult::protocol_error;
        normal_baud_ = baud_value(cfg.baud);
        max_payload_ = sub_packet_limit(cfg.sub_packet);
        return EwmResult::ok;
    }

    EwmResult send_fixed(std::uint16_t target_addr, std::uint8_t channel,
                         const std::uint8_t* payload, std::size_t len) {
        if (!tx_enabled_) return EwmResult::tx_blocked;
        if (!initialized_ || mode_ != Mode::normal_0) return EwmResult::wrong_mode;
        if (!payload || len == 0 || channel > 83) return EwmResult::invalid_argument;
        if (len > max_payload_) return EwmResult::length;
        if (auto r = wait_aux_high(); r != EwmResult::ok) return r;
        std::uint8_t frame[3 + 240]{};
        frame[0] = static_cast<std::uint8_t>((target_addr >> 8u) & 0xFFu);
        frame[1] = static_cast<std::uint8_t>(target_addr & 0xFFu);
        frame[2] = channel;
        for (std::size_t i = 0; i < len; ++i) frame[3 + i] = payload[i];
        const std::size_t total = 3u + len;
        if (port_.write(frame, total) != total) return EwmResult::io_error;
        return wait_aux_high();
    }

    std::size_t read_bytes(std::uint8_t* out, std::size_t max_len, std::uint32_t timeout_ms) {
        if (!initialized_ || mode_ != Mode::normal_0 || !out || max_len == 0) return 0;
        return port_.read(out, max_len, timeout_ms);
    }

    Mode mode() const noexcept { return mode_; }

private:
    void drive_pins(Mode m) {
        const auto v = static_cast<std::uint8_t>(m);
        port_.set_mode_pins((v & 0x01u) != 0, (v & 0x02u) != 0);
    }

    EwmResult wait_aux_high() {
        const std::uint64_t start = port_.now_ms();
        while (!port_.read_aux()) {
            if (port_.now_ms() - start >= 1000u) return EwmResult::aux_timeout;
            port_.sleep_ms(2);
        }
        port_.sleep_ms(3); // >= 2 ms EWM22M settle margin
        return EwmResult::ok;
    }

    EwmResult read_registers(std::uint8_t start, std::uint8_t len, std::uint8_t* out) {
        if (!initialized_ || mode_ != Mode::config_2) return EwmResult::wrong_mode;
        if (auto r = wait_aux_high(); r != EwmResult::ok) return r;
        port_.flush_rx();
        const std::uint8_t req[3]{0xC1, start, len};
        if (port_.write(req, sizeof(req)) != sizeof(req)) return EwmResult::io_error;
        std::uint8_t resp[12]{};
        const std::size_t expected = 3u + len;
        if (port_.read(resp, expected, 300) != expected) return EwmResult::io_timeout;
        if (resp[0] != 0xC1 || resp[1] != start || resp[2] != len)
            return EwmResult::protocol_error;
        for (std::uint8_t i = 0; i < len; ++i) out[i] = resp[3u + i];
        return EwmResult::ok;
    }

    EwmPort& port_;
    bool tx_enabled_;
    Mode mode_ = Mode::sleep_3;
    bool initialized_ = false;
    std::uint32_t normal_baud_ = 9600;
    std::size_t max_payload_ = 240;
};

} // namespace n3l_ewm22m_bench
} // namespace esphome
