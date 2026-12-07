import hashlib
import logging
import os
from pathlib import Path
import sys

from greenhouse_manager.bootstrap.fresh_product_state import create_fresh_state
from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.n3w_manager_runtime_wiring import build_manager_mqtt_service

logging.basicConfig(level=logging.INFO)
root, host = (Path(arg).resolve() for arg in sys.argv[1:3])
if not root.exists():
    root.mkdir(mode=0o700)
    for name in ("manager", "n3w"):
        (root / name).mkdir(mode=0o700)
    create_fresh_state(root / "manager", root / "n3w",
                       expected_system_id_sha256=hashlib.sha256(b"greenhouse").hexdigest())

runtime = root / f"run-{os.getpid()}"
runtime.mkdir(mode=0o700)

settings = Settings(
    system_id="greenhouse", mqtt_host="127.0.0.1", mqtt_port=31883,
    mqtt_username="manager", mqtt_password=os.environ["R902_MQTT_PASSWORD"], mqtt_client_id="r902-manager",
    mqtt_tls=False,
    pairing_db_path=str(root / "manager/manager-state.sqlite3"),
    n3w_replay_db_path=str(root / "n3w/replay.sqlite3"),
    n3w_relay_authorization_db_path=str(root / "n3w/relay-authorization.sqlite3"),
    n3w_relay_key_dir=str(root / "n3w/relay-keys"),
    n3w_pairing_socket_path=str(runtime / "pairing.sock"),
    n3w_runtime_enabled=True, n3w_t1_ota_enabled=True, n3w_t1_ota_installed_version="2026.10.0",
    n3w_t1_ota_manifest_path=str(host / "approved-homeassistant.json"),
    n3w_t1_ota_socket_path=str(host / "host.sock"),
)
service = build_manager_mqtt_service(settings)
assert service.ota_manager is not None
service.run()
