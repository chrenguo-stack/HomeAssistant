#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace greenhouse::n3l {

inline constexpr const char* kNvsNamespace = "n3l_state";
inline constexpr std::uint16_t kStateSchemaVersion = 1;
inline constexpr std::size_t kStateBlobSize = 38;

enum class StateLoadStatus : std::uint8_t {
    ok = 0,
    not_found_fresh,
    corrupt,
    unsupported_version,
    io_error,
};

struct PersistedState {
    std::uint16_t schema_ver = kStateSchemaVersion;
    std::uint32_t boot_id = 0;
    std::uint32_t cmd_hw = 0;
    std::uint32_t sync_seq = 0;
    std::uint32_t path_ver = 0;
    std::uint16_t active_gw = 0;
    std::uint16_t backup_gw = 0;
    std::uint16_t key_epoch = 1;
};

// Pure binary record codec (magic "N3LS" + schema_ver + commit_seq + fields + IEEE CRC32).
[[nodiscard]] std::uint32_t compute_crc32(const std::uint8_t* data, std::size_t len) noexcept;
[[nodiscard]] std::array<std::uint8_t, kStateBlobSize> encode_state_blob(
    const PersistedState& state, std::uint32_t commit_seq) noexcept;
[[nodiscard]] StateLoadStatus decode_state_blob(const std::uint8_t* data, std::size_t len,
                                                PersistedState& out_state,
                                                std::uint32_t& out_commit_seq) noexcept;

class StateStore {
public:
    virtual ~StateStore() = default;
    [[nodiscard]] virtual StateLoadStatus load_checked(PersistedState& out) = 0;
    [[nodiscard]] virtual bool save(const PersistedState& state) = 0;

    // Convenience helper: returns true only when load_checked is ok or not_found_fresh.
    [[nodiscard]] bool load(PersistedState& out) {
        const StateLoadStatus st = load_checked(out);
        return st == StateLoadStatus::ok || st == StateLoadStatus::not_found_fresh;
    }
};

// Monotonic persistence helpers:
// - Never silently reset corrupt or newer-version state to defaults.
// - Refuse to initialize when allow_fresh_init=false and state is missing.
// - Refuse to regress boot_id, cmd_hw, sync_seq, or path_ver.
[[nodiscard]] bool advance_boot_id(StateStore& store, PersistedState& state,
                                   bool allow_fresh_init = true,
                                   StateLoadStatus* out_status = nullptr);
[[nodiscard]] bool commit_monotonic_state(StateStore& store, const PersistedState& current,
                                          const PersistedState& next);

// Dual-slot in-memory StateStore using the exact same binary blob + CRC32 + readback logic
// as EspNvsStateStore, with fault/corruption injection hooks for host testing (KF-184).
class MemoryStateStore final : public StateStore {
public:
    StateLoadStatus load_checked(PersistedState& out) override;
    bool save(const PersistedState& state) override;

    void set_fail_reads(bool fail) noexcept { fail_reads_ = fail; }
    void set_fail_writes(bool fail) noexcept { fail_writes_ = fail; }
    void set_fail_readback(bool fail) noexcept { fail_readback_ = fail; }
    void inject_raw_slot(int slot_idx, std::vector<std::uint8_t> raw);
    void clear_slot(int slot_idx);
    void corrupt_slot_byte(int slot_idx, std::size_t byte_offset);
    [[nodiscard]] const std::vector<std::uint8_t>& raw_slot(int slot_idx) const;

    void set_unrelated_sentinel(std::string value) { unrelated_sentinel_ = std::move(value); }
    [[nodiscard]] const std::string& unrelated_sentinel() const noexcept {
        return unrelated_sentinel_;
    }
    [[nodiscard]] std::uint32_t save_count() const noexcept { return save_count_; }
    [[nodiscard]] std::uint32_t last_commit_seq() const noexcept { return last_commit_seq_; }

private:
    std::array<std::vector<std::uint8_t>, 2> slots_{};
    bool fail_reads_ = false;
    bool fail_writes_ = false;
    bool fail_readback_ = false;
    std::uint32_t save_count_ = 0;
    std::uint32_t last_commit_seq_ = 0;
    int last_slot_ = 1;
    std::string unrelated_sentinel_{"n3w_wifi_pairing_intact"};
};

#if defined(ESP_PLATFORM)
// Fail-closed ESP-IDF NVS dual-slot blob store (namespace "n3l_state").
// NEVER calls nvs_flash_erase() and NEVER touches unrelated namespaces (KF-184).
class EspNvsStateStore final : public StateStore {
public:
    explicit EspNvsStateStore(const char* ns = kNvsNamespace) noexcept;
    StateLoadStatus load_checked(PersistedState& out) override;
    bool save(const PersistedState& state) override;

private:
    const char* ns_;
    std::uint32_t last_commit_seq_ = 0;
    int last_slot_ = 1;
};
#endif

} // namespace greenhouse::n3l
