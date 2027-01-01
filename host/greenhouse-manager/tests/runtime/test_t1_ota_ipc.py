from __future__ import annotations

import json
import socket
import threading
from http import HTTPStatus
from http.client import HTTPConnection
from pathlib import Path
from typing import Any

import pytest

from greenhouse_manager.runtime.t1_ota_ipc import (
    PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA,
    PRODUCT_STATUS_HISTORY_SCHEMA,
    PRODUCT_STATUS_LATEST_REQUEST_SCHEMA,
    PRODUCT_STATUS_LATEST_SCHEMA,
    PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA,
    PRODUCT_STATUS_MEDIA_SCHEMA,
    PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA,
    PRODUCT_STATUS_MOUNT_SCHEMA,
    PRODUCT_STATUS_REQUEST_SCHEMA,
    PRODUCT_STATUS_SCHEMA,
    REQUEST_SCHEMA,
    RESPONSE_SCHEMA,
    VERSIONED_STATUS_OPERATION,
    VERSIONED_STATUS_SCHEMA,
    ApprovedManifestFileProvider,
    UnixSocketOtaBridge,
)
from greenhouse_manager.runtime.t1_ota_manager import (
    OtaControlError,
    OtaControlIntent,
    OtaRuntimeSnapshot,
)
from greenhouse_manager.runtime.t1_ota_status_page import StatusPageServer


def _serve_once(
    path: Path,
    response: dict[str, Any],
    captured: list[dict[str, Any]],
) -> threading.Thread:
    ready = threading.Event()

    def run() -> None:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(path))
            listener.listen(1)
            ready.set()
            connection, _ = listener.accept()
            with connection:
                payload = bytearray()
                while b"\n" not in payload:
                    block = connection.recv(1024)
                    if not block:
                        break
                    payload.extend(block)
                captured.append(json.loads(bytes(payload).decode("utf-8")))
                connection.sendall(
                    json.dumps(
                        response,
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                    + b"\n"
                )

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert ready.wait(2)
    return thread


def _response(*, phase: str, accepted: bool = True, code: str = "status") -> dict[str, Any]:
    return {
        "schema": RESPONSE_SCHEMA,
        "accepted": accepted,
        "code": code,
        "phase": phase,
        "progress_percent": None,
        "error_code": None,
    }


def test_bridge_status_uses_exact_narrow_schema(tmp_path: Path) -> None:
    path = tmp_path / "ota.sock"
    captured: list[dict[str, Any]] = []
    response = {
        **_response(phase="COMMITTED"),
        "schema": VERSIONED_STATUS_SCHEMA,
        "installed_version": "2026.10.4",
    }
    thread = _serve_once(path, response, captured)

    snapshot = UnixSocketOtaBridge(path).get_homeassistant_ota_runtime_state()
    thread.join(2)

    assert snapshot.phase == "COMMITTED"
    assert snapshot.installed_version == "2026.10.4"
    assert captured == [{"schema": REQUEST_SCHEMA, "operation": VERSIONED_STATUS_OPERATION}]


def _product_status(schema: str = PRODUCT_STATUS_LATEST_SCHEMA) -> dict[str, Any]:
    component = {
        "transaction_status": "IDLE", "phase": None, "recovery_required": False,
        "media_state": "NOT_APPLICABLE", "running": None, "running_image_tag": None,
    }
    if schema != PRODUCT_STATUS_SCHEMA:
        component.update(archive_state_available=True, archived_terminal=None)
    if schema in (PRODUCT_STATUS_MEDIA_SCHEMA, PRODUCT_STATUS_MOUNT_SCHEMA, PRODUCT_STATUS_LATEST_SCHEMA):
        component["bound_media_presence"] = "NOT_APPLICABLE"
    if schema in (PRODUCT_STATUS_MOUNT_SCHEMA, PRODUCT_STATUS_LATEST_SCHEMA):
        component["bound_media_mounts"] = "NOT_APPLICABLE"
    response = {
        "schema": schema,
        "transaction_state_available": True,
        "active_component": "broker",
        "components": {
            "manager": dict(component),
            "homeassistant": {**component, "transaction_status": "ROLLED_BACK", "phase": "U13B_ROLLED_BACK",
                              "media_state": "EJECT_NOT_VERIFIED", "running": True,
                              "running_image_tag": "2026.10.0-0c73235a"},
            "broker": {**component, "transaction_status": "RECOVERING", "phase": "B9_ROLLING_BACK",
                       "recovery_required": True, "running": False},
        },
    }
    if schema in (PRODUCT_STATUS_MEDIA_SCHEMA, PRODUCT_STATUS_MOUNT_SCHEMA, PRODUCT_STATUS_LATEST_SCHEMA):
        response["components"]["homeassistant"]["bound_media_presence"] = "OBSERVED"
    if schema in (PRODUCT_STATUS_MOUNT_SCHEMA, PRODUCT_STATUS_LATEST_SCHEMA):
        response["components"]["homeassistant"]["bound_media_mounts"] = "MOUNT_SEEN"
    if schema == PRODUCT_STATUS_LATEST_SCHEMA:
        response["latest_component"] = "broker"
    return response


def test_bridge_reads_product_status_through_separate_schema(tmp_path):
    path = tmp_path / "ota.sock"
    captured = []
    response = _product_status()
    response["components"]["broker"]["archived_terminal"] = {
        "transaction_status": "PREPARE_REJECTED", "phase": "B2R_PREPARE_REJECTED",
    }
    thread = _serve_once(path, response, captured)
    assert UnixSocketOtaBridge(path).get_product_ota_status() == response
    thread.join(2)
    assert captured == [{"schema": PRODUCT_STATUS_LATEST_REQUEST_SCHEMA, "operation": "status"}]


def test_independent_http_page_uses_only_the_read_only_unix_status_operation(tmp_path):
    path = tmp_path / "ota.sock"
    captured = []
    ipc = _serve_once(path, _product_status(), captured)
    bridge = UnixSocketOtaBridge(path, timeout_s=0.25)
    with StatusPageServer(0, bridge.get_product_ota_status) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        connection = HTTPConnection(*server.server_address, timeout=2)
        try:
            for method, target, headers in (
                ("POST", "/", {}),
                ("GET", "/install", {}),
                ("GET", "/", {"Host": "different.example"}),
            ):
                connection.request(method, target, headers=headers)
                rejected = connection.getresponse()
                assert rejected.status >= 400
                rejected.read()
            assert captured == []

            connection.request("GET", "/")
            response = connection.getresponse()
            assert response.status == HTTPStatus.OK
            assert response.headers["Cache-Control"] == "no-store"
            page = response.read().decode()
            assert "当前更新 · Broker" in page
            assert "正在恢复" in page
            assert "服务暂不可用" in page
            assert "升级失败，已恢复升级前的版本" in page
            assert "2026.10.0-0c73235a" in page
            assert "请在系统更新状态中确认 U 盘可以安全拔除" in page
            assert str(path) not in page
            ipc.join(2)
            assert captured == [{"schema": PRODUCT_STATUS_LATEST_REQUEST_SCHEMA, "operation": "status"}]

            connection.request("GET", "/")
            unavailable = connection.getresponse()
            assert unavailable.status == HTTPStatus.SERVICE_UNAVAILABLE
            page = unavailable.read().decode()
            assert "状态不可用" in page
            assert "升级失败" not in page
        finally:
            connection.close()
            server.shutdown()
            worker.join(2)


@pytest.mark.parametrize(("schema", "older_request"), [
    (PRODUCT_STATUS_SCHEMA, PRODUCT_STATUS_REQUEST_SCHEMA),
    (PRODUCT_STATUS_HISTORY_SCHEMA, PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA),
    (PRODUCT_STATUS_MEDIA_SCHEMA, PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA),
    (PRODUCT_STATUS_MOUNT_SCHEMA, PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA),
])
def test_bridge_falls_back_to_supported_product_status(tmp_path, monkeypatch, schema, older_request):
    bridge = UnixSocketOtaBridge(tmp_path / "ota.sock")
    captured = []
    legacy = _product_status(schema)

    def exchange(request):
        captured.append(request)
        if request["schema"] != older_request:
            return _response(phase="ERROR", accepted=False, code="ha_ota_ipc_request_invalid")
        return legacy

    monkeypatch.setattr(bridge, "_exchange", exchange)
    assert bridge.get_product_ota_status() == legacy
    requests = [
        PRODUCT_STATUS_LATEST_REQUEST_SCHEMA, PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA,
        PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA, PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA,
        PRODUCT_STATUS_REQUEST_SCHEMA,
    ]
    attempted = requests[:requests.index(older_request) + 1]
    assert captured == [{"schema": item, "operation": "status"} for item in attempted]


@pytest.mark.parametrize(
    "fault", ["legacy", "private_field", "bad_tag", "active_mismatch", "unavailable_terminal",
              "archive_unavailable", "archive_active", "archive_private_field",
              "eject_claim", "presence_wrong_component", "mount_without_identity", "safe_eject_by_mount",
              "latest_mismatch_active", "latest_invalid_name"],
)
def test_bridge_does_not_publish_malformed_or_legacy_product_status(tmp_path, fault):
    path = tmp_path / "ota.sock"
    response = _product_status()
    broker = response["components"]["broker"]
    if fault == "legacy":
        response = _response(phase="ERROR", accepted=False, code="ha_ota_ipc_peer_uid_rejected")
    elif fault == "private_field":
        response["components"]["manager"]["private_path"] = "/var/test-only"
    elif fault == "bad_tag":
        response["components"]["homeassistant"]["running_image_tag"] = "registry/test:tag"
    elif fault == "active_mismatch":
        response["active_component"] = "homeassistant"
    elif fault == "unavailable_terminal":
        response["transaction_state_available"] = False
    elif fault == "archive_unavailable":
        broker.update(archive_state_available=False,
                      archived_terminal={"transaction_status": "COMMITTED", "phase": "B10A_COMMITTED"})
    elif fault == "archive_active":
        broker["archived_terminal"] = {"transaction_status": "ACTIVE", "phase": "B9_ROLLING_BACK"}
    elif fault == "archive_private_field":
        broker["archived_terminal"] = {
            "transaction_status": "COMMITTED", "phase": "B10A_COMMITTED", "private_field": "/var/test-only",
        }
    elif fault == "eject_claim":
        response["components"]["homeassistant"]["bound_media_presence"] = "SAFE_TO_EJECT"
    elif fault == "presence_wrong_component":
        broker["bound_media_presence"] = "OBSERVED"
    elif fault == "mount_without_identity":
        response["components"]["homeassistant"]["bound_media_presence"] = "NOT_OBSERVED"
    elif fault == "latest_mismatch_active":
        response["latest_component"] = "manager"
    elif fault == "latest_invalid_name":
        response["latest_component"] = "unknown"
    else:
        response["components"]["homeassistant"]["bound_media_mounts"] = "SAFE_TO_EJECT"
    thread = _serve_once(path, response, [])
    with pytest.raises(OtaControlError, match="ota_product_status_invalid"):
        UnixSocketOtaBridge(path).get_product_ota_status()
    thread.join(2)


def test_bridge_keeps_runtime_observation_when_ledger_status_is_unknown(tmp_path):
    path = tmp_path / "ota.sock"
    response = _product_status()
    response.update(transaction_state_available=False, active_component=None, latest_component=None)
    for name, record in response["components"].items():
        record.update(transaction_status="UNKNOWN", phase=None, recovery_required=None)
        if name == "homeassistant":
            record["media_state"] = "UNKNOWN"
            record["bound_media_presence"] = "UNKNOWN"
            record["bound_media_mounts"] = "UNKNOWN"
    thread = _serve_once(path, response, [])
    assert UnixSocketOtaBridge(path).get_product_ota_status() == response
    thread.join(2)


@pytest.mark.parametrize("code", ["ha_ota_ipc_operation_invalid", "ota_ipc_unavailable"])
def test_bridge_falls_back_only_for_legacy_status_operation(tmp_path, monkeypatch, code):
    bridge = UnixSocketOtaBridge(tmp_path / "ota.sock")
    operations = []

    def request(document):
        operation = document["operation"]
        operations.append(operation)
        if operation == VERSIONED_STATUS_OPERATION:
            raise OtaControlError(code)
        return OtaRuntimeSnapshot(phase="ROLLED_BACK")

    monkeypatch.setattr(bridge, "_request", request)
    if code == "ha_ota_ipc_operation_invalid":
        snapshot = bridge.get_homeassistant_ota_runtime_state()
        assert snapshot.phase == "ROLLED_BACK" and snapshot.installed_version is None
        assert operations == [VERSIONED_STATUS_OPERATION, "status"]
    else:
        with pytest.raises(OtaControlError, match=code):
            bridge.get_homeassistant_ota_runtime_state()
        assert operations == [VERSIONED_STATUS_OPERATION]


def test_bridge_submit_cannot_carry_host_paths_or_commands(tmp_path: Path) -> None:
    path = tmp_path / "ota.sock"
    captured: list[dict[str, Any]] = []
    thread = _serve_once(path, _response(phase="PREPARE_REQUESTED", code="accepted"), captured)

    UnixSocketOtaBridge(path).submit_homeassistant_ota_intent(
        OtaControlIntent(
            action="PREPARE",
            target_release_id="homeassistant-2026.10.4",
        )
    )
    thread.join(2)

    assert captured == [
        {
            "schema": REQUEST_SCHEMA,
            "operation": "submit",
            "action": "PREPARE",
            "target_release_id": "homeassistant-2026.10.4",
        }
    ]
    serialized = json.dumps(captured[0])
    for forbidden in ("/dev/", "docker", "shell", "path", "authorization"):
        assert forbidden not in serialized.lower()


def test_bridge_rejects_host_rejection(tmp_path: Path) -> None:
    path = tmp_path / "ota.sock"
    captured: list[dict[str, Any]] = []
    thread = _serve_once(
        path,
        _response(
            phase="ERROR",
            accepted=False,
            code="ha_ota_ipc_admission_drift",
        ),
        captured,
    )

    with pytest.raises(OtaControlError, match="ha_ota_ipc_admission_drift"):
        UnixSocketOtaBridge(path).submit_homeassistant_ota_intent(
            OtaControlIntent(
                action="INSTALL",
                target_release_id="homeassistant-2026.10.4",
            )
        )
    thread.join(2)


def test_manifest_file_provider_rejects_duplicate_fields(tmp_path: Path) -> None:
    path = tmp_path / "approved.json"
    path.write_text('{"schema":"a","schema":"b"}', encoding="utf-8")
    with pytest.raises(OtaControlError, match="ota_ipc_duplicate_field"):
        ApprovedManifestFileProvider(path).get_approved_homeassistant_manifest()


def test_manifest_file_provider_rejects_symlink(tmp_path: Path) -> None:
    real = tmp_path / "real.json"
    real.write_text("{}", encoding="utf-8")
    link = tmp_path / "link.json"
    link.symlink_to(real)
    with pytest.raises(OtaControlError, match="approved_manifest_path_invalid"):
        ApprovedManifestFileProvider(link).get_approved_homeassistant_manifest()


def test_product_panel_and_submit_use_narrow_socket_messages(tmp_path: Path) -> None:
    from greenhouse_manager.runtime.t1_ota_manager import (
        JOURNAL_LIMIT_UNAVAILABLE_REASON,
        PRODUCT_INTENT_REASONS_OPERATION,
        PRODUCT_INTENT_REASONS_SCHEMA,
        PRODUCT_INTENT_REQUEST_SCHEMA,
        PRODUCT_INTENT_SCHEMA,
    )

    path = tmp_path / "product.sock"
    captured: list[dict[str, Any]] = []
    panel = {
        "schema": PRODUCT_INTENT_REASONS_SCHEMA,
        "offers": {
            "manager": {
                "offer_id": "a" * 64, "release_id": "b" * 64, "target_tag": "fresh-fixture",
                "next_action": None, "last_result": None,
                "unavailable_reason": JOURNAL_LIMIT_UNAVAILABLE_REASON,
            },
        },
        "usb_eject_state": "EJECT_NOT_VERIFIED",
    }
    thread = _serve_once(path, panel, captured)
    bridge = UnixSocketOtaBridge(path)
    assert bridge.get_product_intent_panel() == panel
    thread.join(2)
    path.unlink()
    assert captured == [
        {"schema": PRODUCT_INTENT_REQUEST_SCHEMA, "operation": PRODUCT_INTENT_REASONS_OPERATION},
    ]

    thread = _serve_once(path, {"schema": PRODUCT_INTENT_SCHEMA, "accepted": True}, captured)
    bridge.submit_product_intent("broker", "a" * 64, "INSTALL")
    thread.join(2)
    assert captured[-1] == {
        "schema": PRODUCT_INTENT_REQUEST_SCHEMA, "operation": "submit",
        "component": "broker", "offer_id": "a" * 64, "action": "INSTALL",
    }


def test_kf196_product_panel_falls_back_to_v1_on_legacy_host_and_preserves_v1_for_legacy_manager(
    tmp_path: Path,
) -> None:
    import socket as sock_mod
    import threading

    from greenhouse_manager.runtime.t1_ota_ipc import RESPONSE_SCHEMA
    from greenhouse_manager.runtime.t1_ota_manager import (
        PRODUCT_INTENT_REASONS_OPERATION,
        PRODUCT_INTENT_REQUEST_SCHEMA,
        PRODUCT_INTENT_SCHEMA,
    )

    # New Manager talking to Old Host (rejects offers_with_reasons -> falls back to offers v1).
    path = tmp_path / "legacy-host.sock"
    seen: list[dict[str, Any]] = []
    v1_panel = {
        "schema": PRODUCT_INTENT_SCHEMA,
        "offers": {
            "manager": {
                "offer_id": "a" * 64, "release_id": "b" * 64, "target_tag": "fresh-fixture",
                "next_action": "UPGRADE", "last_result": None,
            },
        },
        "usb_eject_state": "NOT_BOUND",
    }

    ready = threading.Event()

    def serve_legacy() -> None:
        with sock_mod.socket(sock_mod.AF_UNIX, sock_mod.SOCK_STREAM) as srv:
            srv.bind(str(path))
            srv.listen(2)
            ready.set()
            for _ in range(2):
                conn, _ = srv.accept()
                with conn:
                    req = json.loads(conn.recv(4096).decode("utf-8"))
                    seen.append(req)
                    if req["operation"] == PRODUCT_INTENT_REASONS_OPERATION:
                        reply = {
                            "schema": RESPONSE_SCHEMA, "accepted": False,
                            "code": "product_intent_fields_invalid", "phase": "DISCOVERED",
                            "progress_percent": None, "error_code": "product_intent_fields_invalid",
                        }
                    else:
                        reply = v1_panel
                    conn.sendall(json.dumps(reply).encode("utf-8") + b"\n")

    t = threading.Thread(target=serve_legacy, daemon=True)
    t.start()
    assert ready.wait(2.0)
    assert UnixSocketOtaBridge(path).get_product_intent_panel() == v1_panel
    t.join(2)
    assert seen == [
        {"schema": PRODUCT_INTENT_REQUEST_SCHEMA, "operation": PRODUCT_INTENT_REASONS_OPERATION},
        {"schema": PRODUCT_INTENT_REQUEST_SCHEMA, "operation": "offers"},
    ]


def test_product_panel_rejects_private_or_invalid_public_fields(tmp_path: Path) -> None:
    from greenhouse_manager.runtime.t1_ota_manager import PRODUCT_INTENT_REASONS_SCHEMA

    path = tmp_path / "product.sock"
    thread = _serve_once(path, {
        "schema": PRODUCT_INTENT_REASONS_SCHEMA, "usb_eject_state": "SAFE_TO_REMOVE",
        "offers": {"manager": {
            "offer_id": "a" * 64, "release_id": "b" * 64, "target_tag": "latest",
            "next_action": "INSTALL", "last_result": "PREPARED",
            "unavailable_reason": None, "authorization_id": "fixture-secret",
        }},
    }, [])
    with pytest.raises(OtaControlError, match="ota_product_intent_panel_invalid"):
        UnixSocketOtaBridge(path).get_product_intent_panel()
    thread.join(2)
