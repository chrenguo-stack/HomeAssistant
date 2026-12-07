#!/usr/bin/env bash
set -euo pipefail

fixture_ref=43735060eec716350262ed2847f65beea7b08d33
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export R902_REPO="$(git -C "$script_dir" rev-parse --show-toplevel)"
: "${R902_FROZEN_MANAGER_DIR:?Set this to the verified R9-02 Manager package directory}"
: "${R902_FROZEN_PYZ:?Set this to the verified frozen Updater PYZ}"
: "${R903_HASS:?Set this to the isolated Home Assistant executable}"
: "${R902_CHROMIUM:?Set this to the Chromium executable}"
lab_python="${R903_LAB_PYTHON:-python3}"
export R902_LAB_ROOT="$(mktemp -d -t r9-maintenance.XXXXXX)"
export R902_BROKER_CONTAINER="r9-maintenance-${R902_LAB_ROOT##*.}"
export R902_NATIVE_MANAGER_B=local/greenhouse-manager:fresh-5b32e1ae8210
export PYTHONPATH="$R902_REPO/host/greenhouse-manager/src:$R902_LAB_ROOT/browser"
export R902_MQTT_PASSWORD="$(openssl rand -hex 16)"
export R902_HA_PASSWORD="$(openssl rand -hex 16)"

lab="$R902_LAB_ROOT"
mkdir -p "$lab/broker" "$lab/ha/.storage" "$lab/logs" "$lab/fixture"
trap 'docker rm -f "$R902_BROKER_CONTAINER" >/dev/null 2>&1 || true' EXIT
cd "$R902_REPO"
git archive "$fixture_ref" tests/tools/r9_02_native_lab tests/tools/test_n3w_t1_core_updater_release_contract.py |
  tar -x -C "$lab/fixture"
cat > "$lab/broker/mosquitto.conf" <<'EOF'
listener 1883
allow_anonymous false
password_file /config/passwords
persistence false
EOF
docker run --rm --network none --user "$(id -u):$(id -g)" -v "$lab/broker:/config"   -e R902_MQTT_PASSWORD --entrypoint sh eclipse-mosquitto:2 -ec '
    mosquitto_passwd -b -c /config/passwords ha "$R902_MQTT_PASSWORD"
    mosquitto_passwd -b /config/passwords manager "$R902_MQTT_PASSWORD"
    mosquitto_passwd -b /config/passwords observer "$R902_MQTT_PASSWORD"
  ' >/dev/null
docker run -d --name "$R902_BROKER_CONTAINER" -p 127.0.0.1:31883:1883   --user "$(id -u):$(id -g)" -v "$lab/broker:/config:ro" eclipse-mosquitto:2   mosquitto -c /config/mosquitto.conf >/dev/null
cat > "$lab/ha/configuration.yaml" <<'EOF'
homeassistant:
  name: Isolated R9 maintenance
  time_zone: Asia/Singapore
frontend:
config:
lovelace:
history:
http:
  server_host: 127.0.0.1
  server_port: 38123
EOF
"$lab_python" - <<'PY'
import json
import os
from pathlib import Path

template = Path("infra/compose/c06b2c-history-projection-e2e/homeassistant/core.config_entries.template.json")
config = json.loads(template.read_bytes())
entry = config["data"]["entries"][0]
entry["data"] = {"broker": "127.0.0.1", "port": 31883, "username": "ha", "password": os.environ["R902_MQTT_PASSWORD"]}
config["data"]["entries"] = [entry]
root = Path(os.environ["R902_LAB_ROOT"])
(root / "ha/.storage/core.config_entries").write_text(json.dumps(config))
PY
"$lab_python" "$lab/fixture/tests/tools/r9_02_native_lab/prepare_browser.py" "$R902_REPO"   "$lab/browser" --host-rollback
cp "$lab/fixture/tests/tools/test_n3w_t1_core_updater_release_contract.py" "$lab/browser"
"$lab_python" - "$lab/browser/browser_rollback.py" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
anchor = '        page.get_by_role("button", name="Update", exact=True).last.click(timeout=10000)'
assert source.count(anchor) == 1
checks = """        expect(page.get_by_text("Home Assistant 可能暂时打不开", exact=False).first).to_be_visible()
        expect(page.get_by_text("升级只需点击一次", exact=False).first).to_be_visible()
        expect(page.get_by_text("系统更新状态", exact=False).first).to_be_visible()
        print('{"event":"ha_maintenance_notice_visible"}', file=lab_stdout, flush=True)
"""
path.write_text(source.replace(anchor, checks + anchor))
PY
"$lab_python" "$script_dir/verify_browser.py"
