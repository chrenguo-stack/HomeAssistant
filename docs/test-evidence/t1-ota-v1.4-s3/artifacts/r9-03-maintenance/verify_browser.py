"""Verify the OTA user journey in a real isolated HA and frozen Updater fixture."""
import os
from pathlib import Path
import sys
import subprocess
from urllib.error import URLError
from urllib.request import urlopen

from ha_browser import api

from playwright.sync_api import expect, sync_playwright

repo = Path(os.environ["R902_REPO"])
sys.path[:0] = [str(Path(os.environ["R902_LAB_ROOT"]) / "browser"), os.environ["R902_FROZEN_PYZ"],
                str(repo / "tools"), str(repo / "tests/tools")]
import test_n3w_t1_core_updater_release_contract
test_n3w_t1_core_updater_release_contract.ROOT = repo

import browser_ota as lab
from native_manager_host import NativeManagerHost


class LabHost(lab.FakeHost):
    """Bind the archived input bytes while isolating Docker lifecycle and USB actions."""

    def __init__(self, _):
        super().__init__()
        self.bindings = {
            "manager": "local/greenhouse-manager:r9-02-a-b863ddd95909",
            "homeassistant": "local/n3w-homeassistant:2026.10.0-0c73235a",
            "broker": "local/n3w-mosquitto:2.1.2-3184566d",
        }
        self.image_ids.update(zip(self.bindings.values(), ("sha256:" + char * 64 for char in "abc")))
        self.image_ids[os.environ["R902_NATIVE_MANAGER_B"]] = (
            "sha256:80d34358094638ce9c8ce5fb2635fe0a5c75ee7cc5e8c628b38ab223134e585f"
        )

    configure_target = NativeManagerHost.configure_target

    def registrations(self):
        return ["sandbox"]

    def check_committed_business(self):
        pass

    def check_peers_after_host_lab(self, _):
        pass


def start_ha():
    log = (lab.WORK / "logs/ha.log").open("ab")
    try:
        process = subprocess.Popen(
            [os.environ["R903_HASS"], "--config", str(lab.WORK / "ha")], stdout=log, stderr=log
        )
    finally:
        log.close()
    return process


def open_device(page):
    original_device_page(page)
    confirm = page.get_by_role("button", name="Confirm", exact=True)
    if confirm.count():
        confirm.first.click()


def inspect_button(page, text, **kwargs):
    if "升级 Manager" in text.inner_text():
        for phrase in ("请保持供电", "服务恢复后查看「系统更新状态」"):
            assert phrase in text.inner_text()
        lab.evidence(event="manager_maintenance_notice_visible")
    original_click_button(page, text, **kwargs)


def verify_rollback_and_restart(*args):
    global ha_process
    page = args[4]
    expect(page.get_by_text(
        "Manager 升级成功（当前运行 fresh-5b32e1ae8210）", exact=False
    ).first).to_be_visible(timeout=30000)
    assert args[2].read()["status"] == "COMMITTED"
    lab.evidence(event="manager_commit_version_visible")
    original_rollback(*args)
    store = lab.HaUsbStateStore(args[2].root)
    recovered = store.read()
    assert recovered["phase"] == "U13B_ROLLED_BACK"
    lab.stop_process(ha_process)
    try:
        urlopen(lab.HA, timeout=1).close()
    except URLError:
        pass
    else:
        raise AssertionError("HA was still reachable after the isolated stop")
    ha_process = start_ha()
    lab.until(lambda: urlopen(lab.HA, timeout=2).status == 200, timeout=55)
    page.goto(lab.HA, wait_until="domcontentloaded")
    open_device(page)
    expect(page.get_by_text(
        "Home Assistant 升级失败，已恢复升级前的版本（当前运行 2026.10.0-0c73235a）", exact=False
    ).first).to_be_visible(timeout=35000)
    assert store.read() == recovered
    lab.evidence(event="ha_rollback_version_visible_after_ha_restart",
                 phase=recovered["phase"], transaction=recovered["transaction_id_sha256"],
                 version="2026.10.0-0c73235a")


lab.NativeManagerHost = LabHost
original_device_page, lab.device_page = lab.device_page, open_device
original_click_button, lab.click_button = lab.click_button, inspect_button
original_rollback, lab.verify_host_rollback = lab.verify_host_rollback, verify_rollback_and_restart
ha_process = start_ha()
try:
    lab.until(lambda: api("/api/onboarding"), timeout=55)
    lab.initialize_ha()
    with sync_playwright() as provider:
        browser = provider.chromium.launch(
            executable_path=os.environ["R902_CHROMIUM"], args=["--disable-dev-shm-usage"]
        )
        lab.launch(browser, "manager", "native_manager")
finally:
    lab.stop_process(ha_process)
