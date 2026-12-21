from __future__ import annotations

from pathlib import Path

import esphome.config_validation as cv
from esphome.components.esp32 import (
    add_extra_build_file,
    include_builtin_idf_component,
)

DEPENDENCIES = ["esp32"]
CONFIG_SCHEMA = cv.Schema({})


async def to_code(config: dict) -> None:
    include_builtin_idf_component("mbedtls")
    include_builtin_idf_component("nvs_flash")
    include_builtin_idf_component("driver")
    include_builtin_idf_component("esp_timer")
    add_extra_build_file(
        "src/esphome/components/greenhouse_n3l_core/greenhouse_lora/ewm22m.hpp",
        Path(__file__).parent / "greenhouse_lora" / "ewm22m.hpp",
    )
