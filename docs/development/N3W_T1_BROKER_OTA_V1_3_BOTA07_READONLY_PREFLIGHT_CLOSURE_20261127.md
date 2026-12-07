# N3-W T1 Core Stack OTA V1.3 — Broker OTA `BOTA-07` Spare T1 Read-Only Preflight & Target Freeze Closure (2026-11-27)

```text
STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_3_BROKER_OTA
TASK_ID=BOTA-07
TASK_VERDICT=CLOSED_PASS
NEXT_TASK_ID=BOTA-08
NEXT_TASK_SCOPE=SPARE_T1_BROKER_PHYSICAL_ACCEPTANCE
NEXT_TASK_REQUIRES_SEPARATE_EXPLICIT_AUTHORIZATION=true
AUTO_EXECUTE_BOTA08=false

TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=feat/t1-broker-ota-v1-3-20261127
CONVERGED_BROKER_PRODUCT_SOURCE_HEAD=a38feece8c1d86df78432ec4eaad16b6667e0f31
BOTA07_PREFLIGHT_SCRIPT=tools/execution_packages/n3w/t1_broker_ota_bota07/N3W_T1_BROKER_OTA_BOTA07_READONLY_PREFLIGHT_20261127.py
BOTA07_PREFLIGHT_SCRIPT_COMMIT=bc6126c700c35686735a9024c31cb601a8922034

HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE
LIVE_T1_MUTATION=false
HARD_BLOCKERS=NONE
TARGET_MANIFEST_FILE=infra/n3w-t1/upgrades/broker-2.1.4.json
TARGET_IMAGE_REF=local/n3w-mosquitto:2.1.4-5d96ab48
TARGET_ARCHIVE_SHA256=e20fd5e3abbc9715d82a8f5d3821e746d71ef1b530e3b146053423e8bb133a8c
TARGET_ARCHIVE_SIZE_BYTES=27893760
UPSTREAM_ARM64_MANIFEST_DIGEST=sha256:5d96ab48dab65f1198659af538139d999ab474dd78ee1c231ffff0f4d52552e0
COMPATIBILITY_REVIEW_SHA256=bdfb41cf68a759b474436e84ff8940ec7844e094222a099c1edf9191b3a5998d

UNARCHIVED_CRITICAL_RESULT_COUNT=0
PRODUCTION_ROLLOUT_AUTHORIZED=false
```

---

## 1. Spare T1 Strictly Read-Only Preflight Evidence (`T1_MUTATION=false`)

Executed strictly read-only against spare T1 (`armbian`, Ed25519 `SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE`) using `N3W_T1_BROKER_OTA_BOTA07_READONLY_PREFLIGHT_20261127.py` (`5c93cda`). Post-preflight re-hashing of `ha-recovery.pyz`, `homeassistant-usb-upgrade.json`, and `dynamic-security.json` confirmed zero host mutation (`T1_MUTATION=false`, `RESULT=BOTA07_SPARE_T1_READONLY_PREFLIGHT_PASS`, `HARD_BLOCKERS=NONE`).

### 1.1 Live Runtime, Containers, Images & Volumes
| Check | Observed Value | Status |
|---|---|---|
| Running Broker container | `n3wfc4-broker-1` (`927aea04a062`), `local/n3w-mosquitto:2.1.2-3184566d`, `linux/arm64`, `image_id=sha256:df265f1e2b2e3dc35d5eb194e698c598e01c5ebca370da307b34332f9bf0a563` (`27,541,691` bytes), `restart_count=0`, `stopped_residue_count=0` | PASS |
| Running Manager container | `n3wfc4-manager-1` (`7e3da6b4e05e`), `local/greenhouse-manager:fresh-1cae18039eee`, `linux/arm64`, `image_id=sha256:c4bcb441...`, `restart_count=0`, `stopped_residue_count=0` | PASS |
| Running Home Assistant container | `n3wfc4-homeassistant-1` (`ec263d5a4a60`), `local/n3w-homeassistant:2026.10.4-5881590f`, `linux/arm64`, `image_id=sha256:31bc185b...`, `restart_count=0`, `stopped_residue_count=0` | PASS |
| Docker volumes (`KF-103`) | `count=0`, `names=[]` (zero orphan/anonymous volumes) | PASS |
| Live `/etc/n3wfc4/docker-compose.yml` broker binding | `legacy_static` (`image: local/n3w-mosquitto:2.1.2-3184566d`); `/etc/n3wfc4/docker-compose.env` has `GH_BROKER_IMAGE=<ABSENT>` (`GH_MANAGER_IMAGE` & `GH_HOMEASSISTANT_IMAGE` already dynamic; `/opt/n3w-t1-core-updater/ha-ota-candidate.compose.yml` already uses `${GH_BROKER_IMAGE:?GH_BROKER_IMAGE required}`) | **BOTA-08 prerequisite gap #1** |

### 1.2 Persistent Broker State (`/var/lib/n3wfc4-broker`) & Dynamic `/` Capacity
| Check | Observed Value | Status |
|---|---|---|
| Directory metadata | `/var/lib/n3wfc4-broker`: `uid=1883`, `gid=1883`, `mode=0700`, `symlink_count=0`, `non_regular_count=0` | PASS |
| File inventory (`total_bytes=31,150`) | `dynamic-security.json` (`17,466` B, `1883:1883`, `0600`, `sha256=b319d0027f67b9d5cf4c06fc4aed3eec45df6a1e11f286f724027cedcfa889cb`); `mosquitto.db` (`13,684` B, `1883:1883`, `0600`, `sha256=7bde1daa942b5a2560b7367418002c7824dbf11d5f6c7143a023a33797e47dea`) | PASS |
| Secret-free DynSec summary | `client_count=6` (2 paired nodes + HA + manager + provisioning + admin), `role_count=12`, `group_count=1` (`unauthenticated`), `default_acl_access={publishClientReceive:false, publishClientSend:false, subscribe:false, unsubscribe:true}`, `semantic_sha256=4dcb256a88dadbed7b0fefe2d98ee1c0c649dda450a0b107df8a977e401f709d` | PASS |
| `/` free space | `4,668,637,184` bytes (`4.348 GiB`, `block_size=4096`) | PASS |
| Exact V1.3 dynamic capacity budget (with frozen `27,893,760` B tar) | `target_load_required = 3 * 27,893,760 + 128 MiB = 217,899,008` B (~207.8 MiB); `backup_required = 2 * 31,150 + 64 MiB = 67,171,164` B (~64.1 MiB); combined = `285,070,172` B (~271.9 MiB) -> **16.4x headroom** | PASS |

### 1.3 Systemd Supervision, Security Boundaries, TLS & Updater State
| Check | Observed Value | Status |
|---|---|---|
| Core systemd units (10/10) | `n3wfc4-broker-activation.service` (`active`/`enabled`), `n3wfc4-services-activation.service` (`active`/`enabled`), `n3wfc4-broker-ingress-guard.service` (`active`/`enabled`), `n3wfc4-broker-certificate-lifecycle.service` (`inactive`/`static`), `n3wfc4-broker-certificate-lifecycle.timer` (`active`/`enabled`), `n3wfc4-provision-resume.service` (`active`/`enabled`), `n3wfc4-registration-ingress-guard.service` (`active`/`enabled`), `n3w-t1-ha-recovery-startup.service` (`inactive`/`enabled`), `n3w-t1-ha-recovery-retry.timer` (`active`/`enabled`), `n3w-t1-ha-ota-ipc.socket` (`active`/`enabled`) | PASS |
| Ingress guard firewall | `iptables` chain `N3WFC4-BROKER-INGRESS` present (`rule_count=4`) | PASS |
| Listeners | `127.0.0.1:1883` strictly loopback-only; `tcp_8883=1`, `tcp_47110=1`, `udp_47111=1`, `tcp_47112=0` (pairing closed) | PASS |
| TLS & `mosquitto.conf` | `openssl verify -CAfile /etc/n3wfc4/tls/ca.pem /etc/n3wfc4/tls/server.pem` = `OK` (`notAfter=Feb  3 11:58:56 2029 GMT`), `server.key` `1883:1883` `0600`; `mosquitto.conf` `sha256=6c8d0f134c26987826cbfd3149cf393249586d74642857c8159862d0005ce59a` | PASS |
| Cert lifecycle lock | `/var/lib/n3wfc4-certificate-lifecycle/.certificate-lifecycle.lock` exists (`0600`, `0:0`, `0` B) | PASS |
| Live `ha-recovery.pyz` | `509,280` B, `sha256=a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15` (exact closed R8V13-14 live binary) | **BOTA-08 prerequisite gap #2** |
| Broker systemd drop-ins | `n3wfc4-broker-activation.service.d/ota-broker-recovery.conf`: absent; `n3wfc4-broker-certificate-lifecycle.service.d/ota-broker-recovery.conf`: absent (`ota-ha-recovery.conf` on `services` present, `56122da6...`) | **BOTA-08 prerequisite gaps #3 & #4** |
| Updater state files | `homeassistant-usb-upgrade.json`: terminal `ROLLED_BACK` (`U13B_ROLLED_BACK`, `recovery_required=false`, `f99faf6d...`); `upgrade.json`: terminal `COMMITTED` (`5fa6ee0e...`); `broker-upgrade.json`: absent | PASS |

---

## 2. Frozen Real ARM64 `eclipse-mosquitto:2.1.4-alpine` Target Artifact

Exported cleanly on Mac using the Docker-less pure-Python OCI Registry v2 puller (`curl --http1.1`, `bc6126c`, zero T1 access) and cryptographically verified end-to-end against `tools/n3w_t1_portable_image_identity.py` (`parse_image_archive` + `parse_verified_load_archive`, `KF-106`):

- **Upstream source**: `m.daocloud.io/docker.io/library/eclipse-mosquitto:2.1.4-alpine` (`linux/arm64/v8`)
- **Upstream ARM64 manifest digest**: `sha256:5d96ab48dab65f1198659af538139d999ab474dd78ee1c231ffff0f4d52552e0`
- **Target image ref**: `local/n3w-mosquitto:2.1.4-5d96ab48`
- **Deterministic `docker-save` tar**:
  - Size: `27,893,760` bytes (~26.6 MiB)
  - SHA256: `e20fd5e3abbc9715d82a8f5d3821e746d71ef1b530e3b146053423e8bb133a8c`
  - Config digest: `sha256:7242e9c4722390ce92de3f4a9fb4f21ae8b2d4ed27783f4613d431d128f3af3f`
  - Config semantics SHA256: `385bed806ea89babff77b3c1f71f95719c8f06d4b6dbacbc9af95a74a85e625c`
  - RootFS diff IDs (3 layers, `rootfs_diff_ids_sha256=8ca2e9ca3e713739ca7d3615b8c2a376165ad0b5eb46421ddf4f7e95a032db12`):
    1. `sha256:3d971ddbca237031066ab6609a11ae2e9e5b109da24d5c5d94d2e584dd94bd54`
    2. `sha256:232089da4d2bc9ba568c25754e8e83fa933e28083f59c9b146aa0c9a3d4e7f9d`
    3. `sha256:7f6a4abc84f9fe81e782bc0ed05818dfbfa2a71eca19e03e6406157e84956958`
- **In-layer content verification**:
  - `VERSION=2.1.4` present in image `Env`
  - `/usr/lib/mosquitto_dynamic_security.so` present
  - `etc/passwd` contains `mosquitto:1883:1883`
- **Frozen manifest**: `infra/n3w-t1/upgrades/broker-2.1.4.json` (bound to `broker-2.1.4-compatibility-review.json` SHA `bdfb41cf...` and `A1_CLASSIFICATION_SHA256`, validated via `ComponentTarget.load()` unit test).

---

## 3. Explicit `BOTA-08` Prerequisite Gaps & Decision Point (Stop Boundary)

`BOTA-07` has uncovered **4 concrete, bounded prerequisites** that must be addressed before/at entry into `BOTA-08` (all 4 are clean and expected, with zero hard blockers):

1. **`broker_binding_mode_is_legacy_static` (design choice before `BOTA-08`)**:
   - Spare T1's `/etc/n3wfc4/docker-compose.yml` still binds `broker` statically (`local/n3w-mosquitto:2.1.2-3184566d`) and `/etc/n3wfc4/docker-compose.env` has no `GH_BROKER_IMAGE`.
   - Currently `LocalHost.assert_component_upgradeable("broker")` and `rewrite_component_image("broker", ...)` reject `legacy_static` with `broker_runtime_template_convergence_required` (only `homeassistant` auto-converges `legacy_static -> dynamic`).
   - **Recommended product fix (pure local code before `BOTA-08`)**: Add symmetric, atomic, rollback-safe `legacy_static -> dynamic` Broker template convergence (`GH_BROKER_IMAGE`) in `tools/n3w_t1_core_updater_host.py` (reusing the exact HA template convergence pattern) and rebuild deterministic `ha-recovery.pyz`. That way both spare T1 and any existing field/production T1 can upgrade Broker cleanly without manual compose edits.
2. **Replace `/opt/n3w-t1-core-updater/ha-recovery.pyz`** on spare T1 (currently R8V13-14 `a9339b21...`) with the converged Broker OTA `ha-recovery.pyz` under explicit `BOTA-08` authorization.
3. **Install `/etc/systemd/system/n3wfc4-broker-activation.service.d/ota-broker-recovery.conf`** and `systemctl daemon-reload` under explicit `BOTA-08` authorization.
4. **Install `/etc/systemd/system/n3wfc4-broker-certificate-lifecycle.service.d/ota-broker-recovery.conf`** and `systemctl daemon-reload` under explicit `BOTA-08` authorization.

**STOP BOUNDARY**: `BOTA-07` is `CLOSED_PASS` with `LIVE_T1_MUTATION=false` and `UNARCHIVED_CRITICAL_RESULT_COUNT=0`. Entering `BOTA-08` live writes on spare T1 requires separate explicit user authorization.

---

## 4. Pre-`BOTA-08` Local Source Convergence Addendum (`broker` `legacy_static -> dynamic`)

Per user confirmation of the recommended option, symmetric atomic `legacy_static -> dynamic` Broker template convergence and rollback restore were implemented purely locally (zero T1 mutation) and verified:

```text
PRE_BOTA08_CONVERGED_SOURCE_HEAD=dd683296b37f3423baed69798fe03ae32516dda0
DETERMINISTIC_RECOVERY_PYZ_SHA256=3a9ddf6d470bafc5ae6008bf84a71715f69be904154b29088a2130b00a48b5ea
DETERMINISTIC_RECOVERY_PYZ_SIZE=622794
DETERMINISTIC_MANIFEST_SHA256=c66471718fcc53771215fcf8dfe5b6729caea3327109d9becf3d41ee0b87cbec
DETERMINISTIC_REBUILD_EXACT_MATCH=true
TEN_NON_PYZ_IDENTICAL_TO_R8V13_14=true
LOCAL_EQUIVALENT_CI_RESULT=561_PASSED_1_SKIPPED_0_FAILED
PUBLIC_REPO_SAFETY=PASS
LIVE_T1_MUTATION=false
```

- **Code changes (`dd683296...`)**:
  - `tools/n3w_t1_core_updater_v2_common.py`: added `BROKER_DYNAMIC_IMAGE_BINDING`, `converge_broker_compose`, `converge_broker_env`, `restore_broker_compose`, `restore_broker_env` (symmetric with HA; zero HA error-code or export changes).
  - `tools/n3w_t1_core_updater_host.py`: enabled `legacy_static` Broker in `assert_component_upgradeable("broker")`, added atomic `_converge_broker_binding` in `rewrite_component_image("broker", ...)`, and added symmetric rollback restore in `restore_component_binding("broker", ..., "legacy_static")` (Manager still strictly requires `dynamic`).
  - `tools/n3w_t1_core_updater_broker_state.py` & `tools/n3w_t1_core_updater_broker.py`: persisted `predecessor_binding_mode` in `broker-upgrade.json` and wired `B9` rollback to call `restore_component_binding(..., "legacy_static")` when a transaction started from `legacy_static`.
  - `tools/n3w_t1_core_updater_v2.py`: emitted `converge_{component}_runtime_template` in V2 `plan`.
- **Verification**:
  - Core OTA + Broker + HA V1.3 + R8V13-13 + BOTA-07 suites: `365 passed, 1 skipped` + HA template/P3/target-binding `11 passed` + portable identity `40 passed` + stack/ingress/readiness `85 passed` + cert-lifecycle `60 passed` (**561 passed, 1 skipped, 0 failed**).
  - Byte-reproducible `ha-recovery.pyz` dual-build exact match (`3a9ddf6d...`, `622,794` B), 10/10 non-pyz control-plane files byte-identical, isolated `/usr/bin/python3 -I` probes (`--check-broker-start`, `--check-broker-cert-lifecycle`, bundled symbol import) PASS.
  - Remaining live prerequisites for `BOTA-08` (all require explicit `BOTA-08` authorization): single-file replacement of `/opt/n3w-t1-core-updater/ha-recovery.pyz` (`a9339b21...` -> `3a9ddf6d...`) + installing the 2 Broker systemd drop-ins (`ota-broker-recovery.conf`) and `systemctl daemon-reload`.

