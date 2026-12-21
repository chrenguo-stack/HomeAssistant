from __future__ import annotations

from pathlib import Path

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components.esp32 import (
    add_extra_build_file,
    add_idf_sdkconfig_option,
    include_builtin_idf_component,
)

DEPENDENCIES = ["esp32"]
CONFIG_SCHEMA = cv.Schema({})


async def to_code(config: dict) -> None:
    # Align generated ESPHome component TUs with ESP-IDF 5.5.x mbedTLS ABI
    # (accelerated GCM ALT paths live in mbedtls/esp_config.h; without this flag
    # legacy mbedtls_gcm_* symbols fail to link on ESP32-C6).
    add_idf_sdkconfig_option("CONFIG_MBEDTLS_GCM_C", True)
    include_builtin_idf_component("mbedtls")
    cg.add_build_flag('-DMBEDTLS_CONFIG_FILE=\\"mbedtls/esp_config.h\\"')
    include_builtin_idf_component("nvs_flash")
    include_builtin_idf_component("driver")
    include_builtin_idf_component("esp_timer")
    add_extra_build_file(
        "src/esphome/components/greenhouse_n3l_core/greenhouse_lora/ewm22m.hpp",
        Path(__file__).parent / "greenhouse_lora" / "ewm22m.hpp",
    )
