#include "n3l_state_store.h"

#include <cstring>
#include <limits>

#if defined(ESP_PLATFORM)
#include <nvs.h>
#include <nvs_flash.h>
#endif

namespace greenhouse::n3l {
namespace {

constexpr std::uint8_t kBlobMagic[4] = {0x4E, 0x33, 0x4C, 0x53}; // "N3LS"
constexpr const char* kSlotKeys[2] = {"s0", "s1"};

void put_be16(std::uint8_t* dst, std::uint16_t v) noexcept {
    dst[0] = static_cast<std::uint8_t>((v >> 8u) & 0xFFu);
    dst[1] = static_cast<std::uint8_t>(v & 0xFFu);
}

void put_be32(std::uint8_t* dst, std::uint32_t v) noexcept {
    dst[0] = static_cast<std::uint8_t>((v >> 24u) & 0xFFu);
    dst[1] = static_cast<std::uint8_t>((v >> 16u) & 0xFFu);
    dst[2] = static_cast<std::uint8_t>((v >> 8u) & 0xFFu);
    dst[3] = static_cast<std::uint8_t>(v & 0xFFu);
}

std::uint16_t get_be16(const std::uint8_t* src) noexcept {
    return static_cast<std::uint16_t>((std::uint16_t(src[0]) << 8u) | std::uint16_t(src[1]));
}

std::uint32_t get_be32(const std::uint8_t* src) noexcept {
    return (std::uint32_t(src[0]) << 24u) | (std::uint32_t(src[1]) << 16u) |
           (std::uint32_t(src[2]) << 8u) | std::uint32_t(src[3]);
}

bool counters_regressed(const PersistedState& older, const PersistedState& newer) noexcept {
    return newer.boot_id < older.boot_id || newer.cmd_hw < older.cmd_hw ||
           newer.sync_seq < older.sync_seq || newer.path_ver < older.path_ver;
}

StateLoadStatus resolve_dual_slots(StateLoadStatus st0, const PersistedState& p0, std::uint32_t seq0,
                                   StateLoadStatus st1, const PersistedState& p1, std::uint32_t seq1,
                                   PersistedState& out, std::uint32_t& out_seq,
                                   int& out_slot) noexcept {
    if (st0 == StateLoadStatus::io_error || st1 == StateLoadStatus::io_error) {
        return StateLoadStatus::io_error;
    }
    if (st0 == StateLoadStatus::unsupported_version ||
        st1 == StateLoadStatus::unsupported_version) {
        return StateLoadStatus::unsupported_version;
    }
    // Never silently fall back to an older slot when a slot is corrupted; fail closed so
    // high-water marks can never silently regress (KF-184).
    if (st0 == StateLoadStatus::corrupt || st1 == StateLoadStatus::corrupt) {
        return StateLoadStatus::corrupt;
    }
    if (st0 == StateLoadStatus::not_found_fresh && st1 == StateLoadStatus::not_found_fresh) {
        out = PersistedState{};
        out_seq = 0;
        out_slot = 1;
        return StateLoadStatus::not_found_fresh;
    }
    if (st0 == StateLoadStatus::ok && st1 == StateLoadStatus::not_found_fresh) {
        if (seq0 > 1u) {
            return StateLoadStatus::corrupt;
        }
        out = p0;
        out_seq = seq0;
        out_slot = 0;
        return StateLoadStatus::ok;
    }
    if (st1 == StateLoadStatus::ok && st0 == StateLoadStatus::not_found_fresh) {
        if (seq1 > 1u) {
            return StateLoadStatus::corrupt;
        }
        out = p1;
        out_seq = seq1;
        out_slot = 1;
        return StateLoadStatus::ok;
    }
    // Both slots valid: select strictly higher commit_seq and verify monotonic counters.
    if (seq0 == seq1) {
        return StateLoadStatus::corrupt;
    }
    if (seq1 > seq0) {
        if (counters_regressed(p0, p1)) {
            return StateLoadStatus::corrupt;
        }
        out = p1;
        out_seq = seq1;
        out_slot = 1;
        return StateLoadStatus::ok;
    }
    if (counters_regressed(p1, p0)) {
        return StateLoadStatus::corrupt;
    }
    out = p0;
    out_seq = seq0;
    out_slot = 0;
    return StateLoadStatus::ok;
}

} // namespace

std::uint32_t compute_crc32(const std::uint8_t* data, std::size_t len) noexcept {
    std::uint32_t crc = 0xFFFFFFFFu;
    for (std::size_t i = 0; i < len; ++i) {
        crc ^= static_cast<std::uint32_t>(data[i]);
        for (int bit = 0; bit < 8; ++bit) {
            const std::uint32_t mask = static_cast<std::uint32_t>(-(crc & 1u));
            crc = (crc >> 1u) ^ (0xEDB88320u & mask);
        }
    }
    return ~crc;
}

std::array<std::uint8_t, kStateBlobSize> encode_state_blob(const PersistedState& state,
                                                           std::uint32_t commit_seq) noexcept {
    std::array<std::uint8_t, kStateBlobSize> buf{};
    std::memcpy(buf.data(), kBlobMagic, 4);
    put_be16(buf.data() + 4, state.schema_ver);
    put_be32(buf.data() + 6, commit_seq);
    put_be32(buf.data() + 10, state.boot_id);
    put_be32(buf.data() + 14, state.cmd_hw);
    put_be32(buf.data() + 18, state.sync_seq);
    put_be32(buf.data() + 22, state.path_ver);
    put_be16(buf.data() + 26, state.active_gw);
    put_be16(buf.data() + 28, state.backup_gw);
    put_be16(buf.data() + 30, state.key_epoch);
    put_be16(buf.data() + 32, 0);
    const std::uint32_t crc = compute_crc32(buf.data(), kStateBlobSize - 4);
    put_be32(buf.data() + 34, crc);
    return buf;
}

StateLoadStatus decode_state_blob(const std::uint8_t* data, std::size_t len,
                                  PersistedState& out_state,
                                  std::uint32_t& out_commit_seq) noexcept {
    if (data == nullptr || len < 6) {
        return StateLoadStatus::corrupt;
    }
    if (std::memcmp(data, kBlobMagic, 4) != 0) {
        return StateLoadStatus::corrupt;
    }
    const std::uint16_t schema_ver = get_be16(data + 4);
    if (schema_ver == 0) {
        return StateLoadStatus::corrupt;
    }
    if (schema_ver != kStateSchemaVersion) {
        // Newer or unknown schema version: preserve untouched and fail closed.
        return StateLoadStatus::unsupported_version;
    }
    if (len != kStateBlobSize) {
        return StateLoadStatus::corrupt;
    }
    const std::uint32_t expected_crc = get_be32(data + 34);
    if (compute_crc32(data, kStateBlobSize - 4) != expected_crc) {
        return StateLoadStatus::corrupt;
    }
    const std::uint32_t commit_seq = get_be32(data + 6);
    const std::uint16_t key_epoch = get_be16(data + 30);
    const std::uint16_t reserved = get_be16(data + 32);
    if (commit_seq == 0 || key_epoch == 0 || reserved != 0) {
        return StateLoadStatus::corrupt;
    }
    PersistedState parsed{};
    parsed.schema_ver = schema_ver;
    parsed.boot_id = get_be32(data + 10);
    parsed.cmd_hw = get_be32(data + 14);
    parsed.sync_seq = get_be32(data + 18);
    parsed.path_ver = get_be32(data + 22);
    parsed.active_gw = get_be16(data + 26);
    parsed.backup_gw = get_be16(data + 28);
    parsed.key_epoch = key_epoch;

    out_state = parsed;
    out_commit_seq = commit_seq;
    return StateLoadStatus::ok;
}

bool advance_boot_id(StateStore& store, PersistedState& state, bool allow_fresh_init,
                     StateLoadStatus* out_status) {
    PersistedState loaded{};
    const StateLoadStatus st = store.load_checked(loaded);
    if (out_status != nullptr) {
        *out_status = st;
    }
    if (st == StateLoadStatus::not_found_fresh) {
        if (!allow_fresh_init) {
            return false;
        }
        loaded = PersistedState{};
    } else if (st != StateLoadStatus::ok) {
        return false;
    }
    if (loaded.boot_id == std::numeric_limits<std::uint32_t>::max()) {
        return false;
    }
    loaded.schema_ver = kStateSchemaVersion;
    loaded.boot_id += 1u;
    if (loaded.key_epoch == 0) {
        loaded.key_epoch = 1;
    }
    if (!store.save(loaded)) {
        return false;
    }
    state = loaded;
    return true;
}

bool commit_monotonic_state(StateStore& store, const PersistedState& current,
                            const PersistedState& next) {
    if (next.boot_id < current.boot_id || next.cmd_hw < current.cmd_hw ||
        next.sync_seq < current.sync_seq || next.path_ver < current.path_ver ||
        next.key_epoch == 0) {
        return false;
    }
    PersistedState sanitized = next;
    sanitized.schema_ver = kStateSchemaVersion;
    return store.save(sanitized);
}

StateLoadStatus MemoryStateStore::load_checked(PersistedState& out) {
    if (fail_reads_) {
        return StateLoadStatus::io_error;
    }
    PersistedState p[2]{};
    std::uint32_t seq[2]{0, 0};
    StateLoadStatus st[2]{StateLoadStatus::not_found_fresh, StateLoadStatus::not_found_fresh};
    for (int i = 0; i < 2; ++i) {
        if (!slots_[i].empty()) {
            st[i] = decode_state_blob(slots_[i].data(), slots_[i].size(), p[i], seq[i]);
        }
    }
    PersistedState resolved{};
    std::uint32_t resolved_seq = 0;
    int resolved_slot = 1;
    const StateLoadStatus final_st =
        resolve_dual_slots(st[0], p[0], seq[0], st[1], p[1], seq[1], resolved, resolved_seq,
                           resolved_slot);
    if (final_st == StateLoadStatus::ok || final_st == StateLoadStatus::not_found_fresh) {
        out = resolved;
        last_commit_seq_ = resolved_seq;
        last_slot_ = resolved_slot;
    }
    return final_st;
}

bool MemoryStateStore::save(const PersistedState& state) {
    if (fail_writes_ || state.schema_ver != kStateSchemaVersion || state.key_epoch == 0) {
        return false;
    }
    // Check existing state before writing so we never overwrite newer/corrupt data.
    PersistedState existing{};
    const StateLoadStatus cur_st = load_checked(existing);
    if (cur_st != StateLoadStatus::ok && cur_st != StateLoadStatus::not_found_fresh) {
        return false;
    }
    if (cur_st == StateLoadStatus::ok && counters_regressed(existing, state)) {
        return false;
    }
    if (last_commit_seq_ == std::numeric_limits<std::uint32_t>::max()) {
        return false;
    }
    const std::uint32_t next_seq = last_commit_seq_ + 1u;
    const int target_slot = last_slot_ ^ 1;
    const auto blob = encode_state_blob(state, next_seq);
    if (fail_readback_) {
        // Simulate write/readback mismatch: leave existing slots untouched.
        return false;
    }
    slots_[target_slot].assign(blob.begin(), blob.end());
    PersistedState verify{};
    std::uint32_t verify_seq = 0;
    if (decode_state_blob(slots_[target_slot].data(), slots_[target_slot].size(), verify,
                          verify_seq) != StateLoadStatus::ok ||
        verify_seq != next_seq || verify.boot_id != state.boot_id ||
        verify.cmd_hw != state.cmd_hw || verify.sync_seq != state.sync_seq ||
        verify.path_ver != state.path_ver) {
        return false;
    }
    last_commit_seq_ = next_seq;
    last_slot_ = target_slot;
    ++save_count_;
    return true;
}

void MemoryStateStore::inject_raw_slot(int slot_idx, std::vector<std::uint8_t> raw) {
    if (slot_idx == 0 || slot_idx == 1) {
        slots_[slot_idx] = std::move(raw);
    }
}

void MemoryStateStore::clear_slot(int slot_idx) {
    if (slot_idx == 0 || slot_idx == 1) {
        slots_[slot_idx].clear();
    }
}

void MemoryStateStore::corrupt_slot_byte(int slot_idx, std::size_t byte_offset) {
    if ((slot_idx == 0 || slot_idx == 1) && byte_offset < slots_[slot_idx].size()) {
        slots_[slot_idx][byte_offset] ^= 0xFFu;
    }
}

const std::vector<std::uint8_t>& MemoryStateStore::raw_slot(int slot_idx) const {
    return slots_[slot_idx == 0 ? 0 : 1];
}

#if defined(ESP_PLATFORM)
namespace {

StateLoadStatus read_nvs_slot(nvs_handle_t h, const char* key, PersistedState& out_state,
                              std::uint32_t& out_seq) noexcept {
    std::size_t required = 0;
    esp_err_t err = nvs_get_blob(h, key, nullptr, &required);
    if (err == ESP_ERR_NVS_NOT_FOUND) {
        return StateLoadStatus::not_found_fresh;
    }
    if (err != ESP_OK) {
        return StateLoadStatus::io_error;
    }
    if (required < 6 || required > 256) {
        return StateLoadStatus::corrupt;
    }
    std::vector<std::uint8_t> buf(required);
    err = nvs_get_blob(h, key, buf.data(), &required);
    if (err != ESP_OK) {
        return StateLoadStatus::io_error;
    }
    return decode_state_blob(buf.data(), required, out_state, out_seq);
}

} // namespace

EspNvsStateStore::EspNvsStateStore(const char* ns) noexcept
    : ns_(ns != nullptr ? ns : kNvsNamespace) {}

StateLoadStatus EspNvsStateStore::load_checked(PersistedState& out) {
    // Never call nvs_flash_erase() from a component: preserve shared NVS and fail closed (KF-184).
    const esp_err_t init_err = nvs_flash_init();
    if (init_err != ESP_OK) {
        return StateLoadStatus::io_error;
    }
    nvs_handle_t h{};
    const esp_err_t err = nvs_open(ns_, NVS_READONLY, &h);
    if (err == ESP_ERR_NVS_NOT_FOUND) {
        out = PersistedState{};
        last_commit_seq_ = 0;
        last_slot_ = 1;
        return StateLoadStatus::not_found_fresh;
    }
    if (err != ESP_OK) {
        return StateLoadStatus::io_error;
    }
    PersistedState p[2]{};
    std::uint32_t seq[2]{0, 0};
    const StateLoadStatus st0 = read_nvs_slot(h, kSlotKeys[0], p[0], seq[0]);
    const StateLoadStatus st1 = read_nvs_slot(h, kSlotKeys[1], p[1], seq[1]);
    nvs_close(h);

    PersistedState resolved{};
    std::uint32_t resolved_seq = 0;
    int resolved_slot = 1;
    const StateLoadStatus final_st =
        resolve_dual_slots(st0, p[0], seq[0], st1, p[1], seq[1], resolved, resolved_seq,
                           resolved_slot);
    if (final_st == StateLoadStatus::ok || final_st == StateLoadStatus::not_found_fresh) {
        out = resolved;
        last_commit_seq_ = resolved_seq;
        last_slot_ = resolved_slot;
    }
    return final_st;
}

bool EspNvsStateStore::save(const PersistedState& state) {
    if (state.schema_ver != kStateSchemaVersion || state.key_epoch == 0) {
        return false;
    }
    PersistedState existing{};
    const StateLoadStatus cur_st = load_checked(existing);
    if (cur_st != StateLoadStatus::ok && cur_st != StateLoadStatus::not_found_fresh) {
        return false;
    }
    if (cur_st == StateLoadStatus::ok && counters_regressed(existing, state)) {
        return false;
    }
    if (last_commit_seq_ == std::numeric_limits<std::uint32_t>::max()) {
        return false;
    }

    const std::uint32_t next_seq = last_commit_seq_ + 1u;
    const int target_slot = last_slot_ ^ 1;
    const auto blob = encode_state_blob(state, next_seq);

    nvs_handle_t h{};
    if (nvs_open(ns_, NVS_READWRITE, &h) != ESP_OK) {
        return false;
    }
    const bool written = nvs_set_blob(h, kSlotKeys[target_slot], blob.data(), blob.size()) ==
                             ESP_OK &&
                         nvs_commit(h) == ESP_OK;
    bool verified = false;
    if (written) {
        PersistedState rb_state{};
        std::uint32_t rb_seq = 0;
        verified = read_nvs_slot(h, kSlotKeys[target_slot], rb_state, rb_seq) ==
                       StateLoadStatus::ok &&
                   rb_seq == next_seq && rb_state.boot_id == state.boot_id &&
                   rb_state.cmd_hw == state.cmd_hw && rb_state.sync_seq == state.sync_seq &&
                   rb_state.path_ver == state.path_ver;
    }
    nvs_close(h);
    if (!verified) {
        return false;
    }
    last_commit_seq_ = next_seq;
    last_slot_ = target_slot;
    return true;
}
#endif

} // namespace greenhouse::n3l
