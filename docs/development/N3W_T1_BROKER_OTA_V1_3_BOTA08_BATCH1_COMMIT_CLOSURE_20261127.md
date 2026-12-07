# N3-W T1 Core Stack OTA V1.3 — Broker OTA `BOTA-08` Batch 1 Physical Acceptance Closure & `KF-160` Guarded (2026-11-27)

```text
STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_3_BROKER_OTA
TASK_ID=BOTA-08-BATCH-1
TASK_VERDICT=CLOSED_PASS
NEXT_SUBTASK_ID=BOTA-08-BATCH-2
NEXT_SUBTASK_SCOPE=SPARE_T1_FAULT_INJECTION_ROLLBACK_CANARY_AND_CAPACITY_GUARD
NEXT_SUBTASK_REQUIRES_SEPARATE_EXPLICIT_AUTHORIZATION=true
AUTO_EXECUTE_BATCH2=false

TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=feat/t1-broker-ota-v1-3-20261127
CONVERGED_PRODUCT_SOURCE_HEAD=626f6c80a650ba58f96d69a510a03090df7ae8d8
LIVE_RECOVERY_PYZ_SHA256=6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686
LIVE_RECOVERY_PYZ_SIZE=623157
DROPIN_BROKER_ACTIVATION_SHA256=505345c5749906919542df4746c19a4c74f3ba6ddd9ace91e53ce32ca299bfdc
DROPIN_BROKER_CERT_LIFECYCLE_SHA256=a2b1c31276986d1bfb6f46e6e016663cf95fdf7ad30558c5444f53d187954e20

HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE
BROKER_TX_1_ID=3c40d60851de25b29e5ead0b40ea1de4b75d31709c5443289c080643bd5a7f89
BROKER_TX_1_FILE_SHA256=2d5cc152fae014f95ff0a9b09b8d88880abac622f8254913f8b3c16283085f05
BROKER_TX_1_PHASE=B10A_COMMITTED
BROKER_TX_1_STATUS=COMMITTED
PREDECESSOR_BROKER_IMAGE=local/n3w-mosquitto:2.1.2-3184566d
PREDECESSOR_BROKER_BINDING_MODE=legacy_static
TARGET_BROKER_IMAGE=local/n3w-mosquitto:2.1.4-5d96ab48
TARGET_BROKER_IMAGE_ID=sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b
POST_BROKER_BINDING_MODE=dynamic
KF_160_STATUS=GUARDED

UNARCHIVED_CRITICAL_RESULT_COUNT=0
PRODUCTION_ROLLOUT_AUTHORIZED=false
```

---

## 1. Control-Plane Deployment & `KF-160` Discovery / Live Closure

1. **Controlled host control-plane deployment**:
   - Atomically replaced `/opt/n3w-t1-core-updater/ha-recovery.pyz` from R8V13-14 live (`a9339b21...`) -> `b56361c8...` (`62788902...`) -> `KF-160` converged `6d49417e...` (`626f6c80...`, `623,157` B), leaving all 10 non-pyz HA control-plane files byte-identical.
   - Installed both Broker systemd drop-ins (`n3wfc4-broker-activation.service.d/ota-broker-recovery.conf` `505345c5...` and `n3wfc4-broker-certificate-lifecycle.service.d/ota-broker-recovery.conf` `a2b1c312...`) and executed `systemctl daemon-reload`.
2. **Real hardware defect `KF-160` surfaced & guarded (`626f6c80...`)**:
   - During the live `B8 -> B10A_COMMITTED` commit write on spare T1, all 8 V1.3 §6 acceptance checks returned `PASS`, but `BrokerStateStore.write()` raised `broker_tx_forbidden_key:bad_password_1883` because the negative-probe report key `"bad_password_1883"` matched `_FORBIDDEN_KEY_FRAGMENTS` (`"password"`). Furthermore, the `_install_locked` exception handler passed the mutated in-memory `tx` into `_execute_rollback()`, leaving the clean persisted `B8_TARGET_ACCEPTANCE` transaction intact on disk.
   - **Root-cause fix (`626f6c80...`)**: Renamed the acceptance report key to `"invalid_auth_1883"` in `tools/n3w_t1_core_updater_broker_acceptance.py`, reloaded the clean persisted transaction (`self.store.read() or tx`) before invoking `_execute_rollback()` in `tools/n3w_t1_core_updater_broker.py`, and added a direct `_check_no_secrets` regression test over real `evaluate_broker_acceptance()` output in `tests/tools/test_n3w_t1_core_updater_broker_acceptance.py`.
   - **Live verification (`GUARDED`)**: Deployed `6d49417e...` via single-file replacement without wiping `broker-upgrade.json` and invoked the production host recovery entrypoint (`/usr/bin/python3 -I /opt/n3w-t1-core-updater/ha-recovery.pyz --resume-pending`). The host autonomously resumed `B8_TARGET_ACCEPTANCE -> B10A_COMMITTED` on attempt 1, verified terminal non-replay on a second `--resume-pending`, and converged cleanly.

---

## 2. Physical Transaction #1 Evidence (`2.1.2-3184566d` → `2.1.4-5d96ab48`)

- **Transaction ID**: `3c40d60851de25b29e5ead0b40ea1de4b75d31709c5443289c080643bd5a7f89`
- **Transaction file SHA256**: `2d5cc152fae014f95ff0a9b09b8d88880abac622f8254913f8b3c16283085f05`
- **Template convergence**: `predecessor_binding_mode=legacy_static` → `post_commit.broker_binding_mode=dynamic` (`GH_BROKER_IMAGE=local/n3w-mosquitto:2.1.4-5d96ab48`).
- **Quiescent Broker data backup**: `/var/lib/n3w-t1-core-updater/broker-backups/3c40d608...` (`2` files, `31,150` B, `manifest_sha256=4f53dc0c102d437f74cc3fe4ea9ce343f0b1df06df77d65999ef6c91407e906c`).
- **Dynamic `/` capacity admission events (2/2 PASS)**:
  1. `target_image_load`: `required=217,899,008` B, `available_before=4,638,912,512` B, `available_after=4,581,232,640` B, `written=27,893,760` B, `capacity_pass=true`.
  2. `broker_data_backup`: `required=67,171,164` B, `available_before=4,585,406,464` B, `available_after=4,585,373,715` B, `written=32,749` B, `capacity_pass=true`.

### 2.1 Live V1.3 §6 Broker Acceptance & Negative Security-Boundary Oracle (8 / 8 PASS)
| Gate | Live Result on Mosquitto `2.1.4-5d96ab48` | Status |
|---|---|---|
| `container_identity` | `local/n3w-mosquitto:2.1.4-5d96ab48` (`19f50f000f25...`, `sha256:77c0c69f...`), `residue_count=0` | PASS |
| `docker_volume_invariant` (`KF-103`) | `docker_volumes=[]`, `extra_volumes=[]`, `missing_volumes=[]` | PASS |
| `listener_and_ingress_guard` | `loopback_1883_only=true`, `listeners_match=true`, `ingress_guard_active=true` | PASS |
| `tls_8883_authenticated_and_sni` | `TLSv1.3` `CONNACK=0` with SNI `armbian` & Manager bound `client_id`; wrong-SNI rejected (`tls_cert_verification_failed`) | PASS |
| `plaintext_1883_authenticated` | `CONNACK=0` with bound HA `client_id` on `127.0.0.1:1883` | PASS |
| `negative_anonymous_and_bad_auth` | `anonymous_1883`: `CONNACK 135`; `anonymous_8883` (`TLSv1.3`): `CONNACK 135`; `invalid_auth_1883`: `CONNACK 135` | PASS |
| `dynsec_semantic_continuity` | `semantic_sha256=38c3c8d2b7bb0b5e5754573978a5ff34336c9b698708c4110310589ac325f853` matches backup; raw `dynamic-security.json` SHA256 `b319d002...` unchanged | PASS |
| `application_and_peer_continuity` | `peer_runtime_ok=true`, `homeassistant_http_status=401`, `mqtt_authenticated={homeassistant:true, manager:true}`, Manager `fresh-1cae18039eee` & HA `2026.10.4-5881590f` unchanged | PASS |

### 2.2 Post-Commit Invariants
- All 3 systemd `ExecCondition` guards (`--check-broker-start`, `--check-broker-cert-lifecycle`, `--check-application-start`) return `0`.
- `homeassistant-usb-upgrade.json` unchanged (`f99faf6ddf1858649ed52cb5b9a940a691001487fe4b56681cd5b02daa2ba2ba`).
- Both predecessor (`2.1.2-3184566d`) and target (`2.1.4-5d96ab48`) ARM64 images remain locally cached in Docker store on spare T1.

---

## 3. Stop Boundary Before `BOTA-08` Batch 2

Batch 1 is `CLOSED_PASS` with `UNARCHIVED_CRITICAL_RESULT_COUNT=0`.
Entering **`BOTA-08` Batch 2** (real fault-injection `B10B_ROLLED_BACK` with `/var/lib/n3wfc4-broker` canary elimination & exact predecessor restoration, plus dynamic `/` capacity shortage fail-closed proof) requires separate explicit user authorization.
