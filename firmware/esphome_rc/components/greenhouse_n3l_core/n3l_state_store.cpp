#include "n3l_state_store.h"

#include <limits>

#if defined(ESP_PLATFORM)
#include <nvs.h>
#include <nvs_flash.h>
#endif

namespace greenhouse::n3l {

bool advance_boot_id(StateStore& store, PersistedState& state) {
    PersistedState loaded{};
    if (!store.load(loaded)) {
        return false;
    }
    if (loaded.boot_id == std::numeric_limits<std::uint32_t>::max()) {
        return false;
    }
    loaded.schema_ver = kStateSchemaVersion;
    loaded.boot_id += 1;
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

bool MemoryStateStore::load(PersistedState& out) {
    if (!has_data_) {
        out = PersistedState{};
        return true;
    }
    out = stored_;
    return true;
}

bool MemoryStateStore::save(const PersistedState& state) {
    if (fail_writes_) {
        return false;
    }
    stored_ = state;
    has_data_ = true;
    ++save_count_;
    return true;
}

#if defined(ESP_PLATFORM)
EspNvsStateStore::EspNvsStateStore(const char* ns) noexcept
    : ns_(ns != nullptr ? ns : kNvsNamespace) {}

bool EspNvsStateStore::load(PersistedState& out) {
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        if (nvs_flash_erase() != ESP_OK || nvs_flash_init() != ESP_OK) {
            return false;
        }
    } else if (err != ESP_OK) {
        return false;
    }
    nvs_handle_t h{};
    err = nvs_open(ns_, NVS_READONLY, &h);
    if (err == ESP_ERR_NVS_NOT_FOUND) {
        out = PersistedState{};
        return true;
    }
    if (err != ESP_OK) {
        return false;
    }
    PersistedState tmp{};
    (void)nvs_get_u16(h, "schema_ver", &tmp.schema_ver);
    (void)nvs_get_u32(h, "boot_id", &tmp.boot_id);
    (void)nvs_get_u32(h, "cmd_hw", &tmp.cmd_hw);
    (void)nvs_get_u32(h, "sync_seq", &tmp.sync_seq);
    (void)nvs_get_u32(h, "path_ver", &tmp.path_ver);
    (void)nvs_get_u16(h, "active_gw", &tmp.active_gw);
    (void)nvs_get_u16(h, "backup_gw", &tmp.backup_gw);
    (void)nvs_get_u16(h, "key_epoch", &tmp.key_epoch);
    nvs_close(h);
    if (tmp.schema_ver == 0) {
        tmp.schema_ver = kStateSchemaVersion;
    }
    if (tmp.key_epoch == 0) {
        tmp.key_epoch = 1;
    }
    out = tmp;
    return true;
}

bool EspNvsStateStore::save(const PersistedState& state) {
    nvs_handle_t h{};
    if (nvs_open(ns_, NVS_READWRITE, &h) != ESP_OK) {
        return false;
    }
    const bool ok = nvs_set_u16(h, "schema_ver", state.schema_ver) == ESP_OK &&
                    nvs_set_u32(h, "boot_id", state.boot_id) == ESP_OK &&
                    nvs_set_u32(h, "cmd_hw", state.cmd_hw) == ESP_OK &&
                    nvs_set_u32(h, "sync_seq", state.sync_seq) == ESP_OK &&
                    nvs_set_u32(h, "path_ver", state.path_ver) == ESP_OK &&
                    nvs_set_u16(h, "active_gw", state.active_gw) == ESP_OK &&
                    nvs_set_u16(h, "backup_gw", state.backup_gw) == ESP_OK &&
                    nvs_set_u16(h, "key_epoch", state.key_epoch) == ESP_OK &&
                    nvs_commit(h) == ESP_OK;
    nvs_close(h);
    return ok;
}
#endif

} // namespace greenhouse::n3l
