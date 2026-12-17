from __future__ import annotations

import esphome.config_validation as cv
from esphome.components.esp32 import include_builtin_idf_component

DEPENDENCIES = ["esp32"]
CONFIG_SCHEMA = cv.Schema({})


async def to_code(config: dict) -> None:
    include_builtin_idf_component("mbedtls")
    include_builtin_idf_component("nvs_flash")
    include_builtin_idf_component("driver")
    include_builtin_idf_component("esp_timer")
