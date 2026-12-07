import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from playwright.sync_api import expect

HA = "http://127.0.0.1:38123"
USERNAME = os.environ.get("R902_HA_USERNAME", "r9lab")
HA_LOGIN = os.environ["R902_HA_PASSWORD"]

def api(path, data=None, token=None, *, form=False):
    headers = {}
    if token:
        headers["Authorization"] = "Bearer " + token
    if data is not None:
        if form:
            data, headers["Content-Type"] = urlencode(data).encode(), "application/x-www-form-urlencoded"
        else:
            data, headers["Content-Type"] = json.dumps(data).encode(), "application/json"
    with urlopen(Request(HA + path, data, headers), timeout=6) as response:
        return json.load(response)

def until(fn, timeout=35):
    end = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < end:
        try:
            result = fn()
            if result:
                return result
        except (HTTPError, URLError) as error:
            last_error = error
        time.sleep(0.2)
    raise AssertionError(f"condition timed out: {last_error}")

def initialize_ha():
    try:
        steps = api("/api/onboarding")
    except HTTPError as error:
        if error.code == 404:
            return
        raise
    if any(step["step"] == "user" and not step["done"] for step in steps):
        code = api("/api/onboarding/users", dict(name="R9 lab", username=USERNAME, password=HA_LOGIN,
                                               client_id=HA + "/", language="en"))["auth_code"]
        token = api("/auth/token", dict(grant_type="authorization_code", code=code, client_id=HA + "/"),
                    form=True)["access_token"]
        api("/api/onboarding/core_config", {}, token)
        api("/api/onboarding/analytics", {}, token)
        api("/api/onboarding/integration", dict(client_id=HA + "/", redirect_uri=HA+"/"), token)

def login(browser):
    context = browser.new_context(viewport={"width": 1440, "height": 1050})
    page = context.new_page()
    page.goto(HA)
    if page.get_by_role("textbox", name="Username").count() == 0:
        page.get_by_role("textbox", name="Username").wait_for(timeout=19000)
    page.get_by_role("textbox", name="Username").fill(USERNAME)
    page.get_by_label("Password", exact=True).fill(HA_LOGIN)
    page.get_by_role("button", name="Log in", exact=False).click()
    page.wait_for_function("!!document.querySelector('home-assistant')?.hass?.connected", timeout=25000)
    return context, page

def device_page(page):
    page.wait_for_function("Object.keys(document.querySelector('home-assistant')?.hass?.states || {}).some(x => x.includes('n3_w_t1') || x.includes('n3w_t1') || x.includes('xitong_gengxin'))", timeout=35000)
    devices = page.evaluate("document.querySelector('home-assistant').hass.callWS({type: 'config/device_registry/list'})")
    device = next(d for d in devices if ["mqtt", "gh_greenhouse_t1"] in d["identifiers"])
    page.goto(HA + "/config/devices/device/" + device["id"], wait_until="domcontentloaded")
    page.wait_for_function("!!document.querySelector('home-assistant')?.hass?.connected", timeout=35000)
    expect(page.get_by_text("N3-W T1", exact=True).first).to_be_visible(timeout=19000)
