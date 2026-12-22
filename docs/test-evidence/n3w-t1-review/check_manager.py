"""Offline SQLite and retained-message checks. Import fixtures from the tested checkout."""

import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock

import pytest
from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.n3w_canonical_ingress import (
    N3wCanonicalIngressCoordinator,
)
from greenhouse_manager.runtime.n3w_simplified_isolated_mqtt_service import (
    N3wSimplifiedIsolatedMqttService,
)
from greenhouse_manager.runtime.registration import (
    RegistrationRegistry,
    RetirementState,
)
from greenhouse_manager.runtime.replay_registry import ReplayRegistry
from test_node_retirement_runtime import (
    HARDWARE_ID,
    NODE_ID,
    NOW,
    PAIRING_ID,
    hello,
    telemetry,
)

BOOT = "boot_0000000000000001"
TOPIC = f"gh/v1/greenhouse/ingress/node/{NODE_ID}/telemetry"


def sample(seq=1):
    payload = dict(telemetry(), boot_id=BOOT, seq=seq)
    return Mock(topic=TOPIC, payload=json.dumps(payload).encode(), retain=False)


def service(path, reg, replay):
    obj = N3wSimplifiedIsolatedMqttService(
        Settings(system_id="greenhouse", pairing_db_path=str(path)),
        registration=reg,
        replay=replay,
        keys=Mock(),
    )
    obj.client = Mock()
    return obj


def register(reg):
    reg.observe_hello(hello(), now=NOW)
    reg.approve(HARDWARE_ID, PAIRING_ID, node_id=NODE_ID, now=NOW)


@pytest.mark.parametrize("overlap", [False, True])
def test_cleanup(tmp_path, overlap):
    path = tmp_path / "registration.sqlite3"
    with (
        RegistrationRegistry(path) as reg,
        ReplayRegistry(tmp_path / "replay.db") as replay,
    ):
        register(reg)
        svc = service(path, reg, replay)
        saved = {}
        accepted = Event()
        release = Event()
        handle = svc._handle_simplified_result

        def paused(result):
            assert result.status == "accepted"
            accepted.set()
            assert release.wait(5)
            handle(result)

        svc._handle_simplified_result = paused

        def publish(topic, *, payload, retain, qos):
            if retain:
                if payload:
                    saved[topic] = payload
                else:
                    saved.pop(topic, None)
            info = Mock(rc=0)
            if not payload and not release.is_set():

                def wait(timeout):
                    release.set()
                    future.result(timeout=4)

                info.wait_for_publish.side_effect = wait
            info.is_published.return_value = True
            return info

        svc.client.publish.side_effect = publish
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(svc._on_message, svc.client, None, sample())
            assert accepted.wait(4)
            if not overlap:
                release.set()
                future.result(timeout=4)
                assert saved
            with RegistrationRegistry(path) as operator:
                job = operator.retire(HARDWARE_ID, system_id="greenhouse", now=NOW)
                operator.mark_credentials_revoked(
                    job.retirement_id, evidence="fixture", now=NOW
                )
            svc._process_retirement_jobs()
            future.result(timeout=4)
            assert (
                reg.get_retirement_job(job.retirement_id).state
                == RetirementState.COMPLETED
            )
            assert not reg.is_node_id_ingress_allowed(NODE_ID)
            svc._process_retirement_jobs()
            print("overlap", overlap, "remaining", sorted(saved))
            assert not saved, sorted(saved)


def fail_before_publish(path):
    with (
        RegistrationRegistry(path) as reg,
        ReplayRegistry(path.parent / "replay.db") as replay,
    ):
        svc = service(path, reg, replay)

        def crash(result):
            if result.status == "accepted":
                os._exit(71)

        svc._handle_simplified_result = crash
        svc._on_message(svc.client, None, sample())


@pytest.mark.parametrize("failure", ["exit", "queue"])
def test_republish(tmp_path, failure):
    path = tmp_path / "registration.sqlite3"
    with RegistrationRegistry(path) as reg:
        register(reg)
    if failure == "exit":
        proc = subprocess.run(
            [sys.executable, __file__, str(path)], check=False, timeout=10
        )
        assert proc.returncode == 71
    else:
        with (
            RegistrationRegistry(path) as reg,
            ReplayRegistry(tmp_path / "replay.db") as replay,
        ):
            svc = service(path, reg, replay)
            svc.client.publish.return_value = Mock(rc=15)
            svc._on_message(svc.client, None, sample())
            assert svc.client.publish.called
    with (
        RegistrationRegistry(path) as reg,
        ReplayRegistry(tmp_path / "replay.db") as replay,
    ):
        svc = service(path, reg, replay)
        svc.client.publish.return_value = Mock(rc=0)
        svc._on_message(svc.client, None, sample())
        recovered = any(
            c.args[0].endswith("/telemetry") for c in svc.client.publish.call_args_list
        )
        svc._on_message(svc.client, None, sample(2))
        assert any(
            c.args[0].endswith("/telemetry") for c in svc.client.publish.call_args_list
        )
        print("same sample recovered", recovered, "next sample accepted")
        assert recovered


def test_cursor(tmp_path):
    def post(seq, boot=BOOT):
        return coordinator.process(
            node_id=NODE_ID, boot_id=boot, seq=seq, source="direct", now=NOW
        ).status

    db = tmp_path / "replay.db"
    for start, end in [(0, 1000), (1000, 10000), (10000, 20000)]:
        with ReplayRegistry(db) as replay:
            coordinator = N3wCanonicalIngressCoordinator(
                replay_registry=replay, ingress_allowed=lambda _: True
            )

            if start:
                assert post(start - 1) == "duplicate"
                assert post(start - 2) == "rejected"
            for seq in range(start, end):
                assert post(seq) == "accepted"
        with sqlite3.connect(db) as conn:
            assert conn.execute("pragma integrity_check").fetchone() == ("ok",)
            count = conn.execute("select count(*) from n3w_replay_seen").fetchone()[0]
            print(end, count, db.stat().st_size)
            assert count == end
    with ReplayRegistry(db) as replay:
        coordinator = N3wCanonicalIngressCoordinator(
            replay_registry=replay, ingress_allowed=lambda _: True
        )
        assert post(0, "boot_0000000000000002") == "accepted"
        assert post(20001) == "rejected"
    with sqlite3.connect(db) as conn:
        assert conn.execute("select count(*) from n3w_replay_seen").fetchone() == (1,)
        print("new boot size", db.stat().st_size)


def test_cleanup_retry(tmp_path):
    path = tmp_path / "registration.sqlite3"
    for attempt in range(2):
        with (
            RegistrationRegistry(path) as reg,
            ReplayRegistry(tmp_path / "replay.db") as replay,
        ):
            svc = service(path, reg, replay)
            if not attempt:
                register(reg)
                job = reg.retire(HARDWARE_ID, system_id="greenhouse", now=NOW)
                reg.mark_credentials_revoked(
                    job.retirement_id, evidence="fixture", now=NOW
                )
            info = Mock(rc=0)
            info.is_published.return_value = bool(attempt)
            svc.client.publish.return_value = info
            svc._process_retirement_jobs()
            assert (
                reg.get_retirement_job(job.retirement_id).state
                == RetirementState.COMPLETED
            ) == bool(attempt)
            if attempt:
                assert svc.client.publish.call_count == 5


if __name__ == "__main__":
    from pathlib import Path

    fail_before_publish(Path(sys.argv[1]))
