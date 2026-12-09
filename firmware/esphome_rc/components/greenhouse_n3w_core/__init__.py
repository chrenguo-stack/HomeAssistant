from __future__ import annotations

from pathlib import Path

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components.esp32 import (
    add_extra_script,
    add_idf_sdkconfig_option,
    include_builtin_idf_component,
)
from esphome.const import CONF_ID

DEPENDENCIES = ["esp32"]
AUTO_LOAD = ["json"]

CONF_PRODUCT_RUNTIME = "product_runtime"
CONF_FIRMWARE_VERSION = "firmware_version"
CONF_HARDWARE_MODEL = "hardware_model"
CONF_FW_BUILD_SEQ = "fw_build_seq"
CONF_OTA_PUBLIC_KEY_HEX = "ota_public_key_hex"
CONF_OTA_CHANNEL_URL = "ota_channel_url"
CONF_PHASE4_SOURCE_HARNESS = "phase4_source_harness"
CONF_PHASE4_PRODUCT_RUNTIME = "phase4_product_runtime"
CONF_PHASE4_LAB_DIAGNOSTICS = "phase4_lab_diagnostics"


def _firmware_version(value: object) -> str:
    candidate = cv.string_strict(value)
    if not 1 <= len(candidate) <= 64:
        raise cv.Invalid("firmware_version must be 1-64 characters")
    return candidate


def _hardware_model(value: object) -> str:
    candidate = cv.string_strict(value)
    if not 3 <= len(candidate) <= 64:
        raise cv.Invalid("hardware_model must be 3-64 characters")
    return candidate


def _ota_public_key_hex(value: object) -> str:
    candidate = cv.string_strict(value).strip()
    if candidate == "":
        return ""
    if len(candidate) != 64 or any(c not in "0123456789abcdefABCDEF" for c in candidate):
        raise cv.Invalid("ota_public_key_hex must be empty or 64 hex characters")
    return candidate.lower()


greenhouse_n3w_core_ns = cg.esphome_ns.namespace("greenhouse_n3w_core")
GreenhouseN3wCore = greenhouse_n3w_core_ns.class_("GreenhouseN3wCore", cg.Component)

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(GreenhouseN3wCore),
        cv.Optional(CONF_PRODUCT_RUNTIME, default=False): cv.boolean,
        cv.Optional(CONF_FIRMWARE_VERSION, default="phase4-simple"): _firmware_version,
        cv.Optional(CONF_HARDWARE_MODEL, default="greenhouse-wifi-c6"): _hardware_model,
        cv.Optional(CONF_FW_BUILD_SEQ, default=1): cv.int_range(min=1, max=4294967295),
        cv.Optional(CONF_OTA_PUBLIC_KEY_HEX, default=""): _ota_public_key_hex,
        cv.Optional(
            CONF_OTA_CHANNEL_URL, default="https://ota.hahub.top/node"
        ): cv.string_strict,
        cv.Optional(CONF_PHASE4_SOURCE_HARNESS, default=False): cv.boolean,
        cv.Optional(CONF_PHASE4_PRODUCT_RUNTIME, default=False): cv.boolean,
        cv.Optional(CONF_PHASE4_LAB_DIAGNOSTICS, default=False): cv.boolean,
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config: dict) -> None:
    add_extra_script(
        "pre",
        "n3w_tls_server_name_patch.py",
        Path(__file__).with_name("n3w_tls_server_name_patch.py.script"),
    )
    add_extra_script(
        "pre",
        "n3w_mqtt_retarget_barrier_patch.py",
        Path(__file__).with_name("n3w_mqtt_retarget_barrier_patch.py.script"),
    )
    add_idf_sdkconfig_option("CONFIG_MBEDTLS_HKDF_C", True)
    add_idf_sdkconfig_option("CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE", True)
    add_idf_sdkconfig_option("CONFIG_MBEDTLS_CERTIFICATE_BUNDLE", True)
    add_idf_sdkconfig_option("CONFIG_MBEDTLS_CERTIFICATE_BUNDLE_DEFAULT_CMN", True)
    include_builtin_idf_component("app_update")
    include_builtin_idf_component("nvs_flash")
    include_builtin_idf_component("esp_event")
    include_builtin_idf_component("esp_netif")
    include_builtin_idf_component("esp_wifi")
    include_builtin_idf_component("esp_http_client")
    include_builtin_idf_component("esp_http_server")
    include_builtin_idf_component("esp_timer")
    include_builtin_idf_component("mbedtls")
    cg.add_build_flag('-DMBEDTLS_CONFIG_FILE=\\"mbedtls/esp_config.h\\"')
    production_deharness = (
        config[CONF_PRODUCT_RUNTIME]
        and not config[CONF_PHASE4_SOURCE_HARNESS]
        and not config[CONF_PHASE4_PRODUCT_RUNTIME]
        and not config[CONF_PHASE4_LAB_DIAGNOSTICS]
    )
    if production_deharness:
        cg.add_build_flag("-DGH_N3W_PRODUCTION_DEHARNESS=1")
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    cg.add(var.set_product_runtime_enabled(config[CONF_PRODUCT_RUNTIME]))
    cg.add(var.set_pairing_firmware_version(config[CONF_FIRMWARE_VERSION]))
    cg.add(var.set_ota_hardware_model(config[CONF_HARDWARE_MODEL]))
    cg.add(var.set_ota_fw_build_seq(config[CONF_FW_BUILD_SEQ]))
    cg.add(var.set_ota_public_key_hex(config[CONF_OTA_PUBLIC_KEY_HEX]))
    cg.add(var.set_ota_channel_base_url(config[CONF_OTA_CHANNEL_URL]))
    if not production_deharness:
        cg.add(var.set_phase4_source_harness_enabled(config[CONF_PHASE4_SOURCE_HARNESS]))
        cg.add(var.set_phase4_product_runtime_enabled(config[CONF_PHASE4_PRODUCT_RUNTIME]))
        cg.add(var.set_phase4_lab_diagnostics_enabled(config[CONF_PHASE4_LAB_DIAGNOSTICS]))
