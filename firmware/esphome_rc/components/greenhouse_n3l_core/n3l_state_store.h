#pragma once

#include <cstdint>

namespace greenhouse::n3l {

inline constexpr const char* kNvsNamespace = "n3l_state";
inline constexpr std::uint16_t kStateSchemaVersion = 1;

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

class StateStore {
public:
    virtual ~StateStore() = default;
    [[nodiscard]] virtual bool load(PersistedState& out) = 0;
    [[nodiscard]] virtual bool save(const PersistedState& state) = 0;
};

// Monotonic persistence helper: refuses to regress boot_id, cmd_hw, sync_seq, or path_ver.
[[nodiscard]] bool advance_boot_id(StateStore& store, PersistedState& state);
[[nodiscard]] bool commit_monotonic_state(StateStore& store, const PersistedState& current,
                                          const PersistedState& next);

class MemoryStateStore final : public StateStore {
public:
    bool load(PersistedState& out) override;
    bool save(const PersistedState& state) override;
    void set_fail_writes(bool fail) noexcept { fail_writes_ = fail; }
    [[nodiscard]] std::uint32_t save_count() const noexcept { return save_count_; }

private:
    bool has_data_ = false;
    bool fail_writes_ = false;
    std::uint32_t save_count_ = 0;
    PersistedState stored_{};
};

#if defined(ESP_PLATFORM)
class EspNvsStateStore final : public StateStore {
public:
    explicit EspNvsStateStore(const char* ns = kNvsNamespace) noexcept;
    bool load(PersistedState& out) override;
    bool save(const PersistedState& state) override;

private:
    const char* ns_;
};
#endif

} // namespace greenhouse::n3l
