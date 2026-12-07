# N3-W T1 Core Stack OTA V1.3 — Broker (Mosquitto) OTA Architecture & Detailed Design (2026-11-27)

```text
DOCUMENT_STATUS=DESIGN_DRAFT_FOR_REVIEW
STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_3_BROKER_OTA
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=feat/t1-broker-ota-v1-3-20261127
BASE_HA_V1_3_LOCKED_HEAD=676985216d6b653ff790d9f1109d0bc48ef15bf2
BASE_HA_RECOVERY_PYZ_SHA256=a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15
PRODUCT_ARCHITECTURE_AUTHORITY=docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md
LIVE_T1_MUTATION=false
PRODUCTION_ROLLOUT_AUTHORIZED=false
```

---

## 1. Purpose, Scope & Non-Goals

### 1.1 Purpose
Complete the first-time engineering design for **Broker (`Mosquitto`) single-component OTA** under `T1_Core_Stack OTA V1.3`, directly building on the closed & A2-verified Home Assistant OTA V1.3 baseline (`6769852`) and reusing `T1_Core_Updater` Generic V2 primitives without regressing Manager or Home Assistant OTA.

### 1.2 In Scope
- Single-component Broker image upgrade and autonomous rollback (`local/n3w-mosquitto:<version>-<digest>`, `linux/arm64`, `IMAGE_ONLY_V1`).
- Quiescent backup, integrity verification, and idempotent atomic restore of Broker persistent state (`/var/lib/n3wfc4-broker`: `dynamic-security.json` + `mosquitto.db`) on local internal storage (no USB required for Broker-only OTA, per V1.3 Section 2).
- Dynamic `/` internal free-space admission before every local write (`docker load` target image and quiescent Broker backup).
- Broker-aware V1.3 autonomous host recovery across process kill (`SIGKILL`) and real host reboot (`systemctl reboot`), with strict **two-terminal-state contract** (`COMMITTED` / `ROLLED_BACK`).
- Mutual exclusion with `n3wfc4-broker-certificate-lifecycle.service` / `.timer` and boot-guard protection across crashes/reboots.
- V1.3 Section 6 Broker acceptance & negative security-boundary proofs (live TLS 1.2+ handshake + SNI `armbian`, anonymous rejection on 1883/8883, bad-credential rejection, Dynamic Security semantic integrity, ingress guard & loopback-only 1883 binding, zero orphan Docker volumes per `KF-103`, Manager/HA application convergence).
- Product-facing bounded status projection & single-host transaction exclusion against active HA/Manager OTA transactions.

### 1.3 Out of Scope (Sequenced Downstream)
- Modifying already-accepted Home Assistant OTA V1.3 behavior (`U0`–`U13`, `ha-recovery.pyz` HA path).
- Multi-component combined stack commit (e.g., `Broker + Manager` or `Broker + HA` in one atomic release) — follows directly after single-component Broker OTA passes physical acceptance.
- `T1_Core_Updater` self-update delivery pipeline (V1.3 Section 7) — independent downstream stage.
- R9 user-facing Home Assistant UI end-to-end acceptance and R10 canonical PR merge / release / production rollout.
- Any live T1 mutation or production compose/authority mutation during design and local development.

---

## 2. Current T1 Broker Runtime Authority Audit

Verified read-only from `infra/n3w-t1/production/docker-compose.fresh.yml`, `infra/n3w-t1/broker/mosquitto.conf`, `infra/n3w-t1/production/t1-core-stack-current.json`, and `infra/n3w-t1/systemd/`:

| Dimension | Current T1 Production Authority |
|---|---|
| Image binding | `GH_BROKER_IMAGE` in `/etc/n3wfc4/docker-compose.env` (`dynamic` mode in `docker-compose.fresh.yml`, `pull_policy: never`) |
| Current repository image | `local/n3w-mosquitto:2.1.2-3184566d` (`linux/arm64`, derived from `eclipse-mosquitto:2.1.2-alpine`) |
| Service supervision | `n3wfc4-broker-activation.service` (`Requires=docker.service n3wfc4-broker-ingress-guard.service`, `ExecStartPre=systemctl reload n3wfc4-broker-ingress-guard.service`, `Restart=always`) |
| Dependent application unit | `n3wfc4-services-activation.service` (`Requires=n3wfc4-broker-activation.service`, `ExecStartPre=/usr/local/sbin/n3w-t1-broker-authenticated-readiness ...`) |
| Certificate lifecycle actor | `n3wfc4-broker-certificate-lifecycle.timer` -> `.service`, synchronized via flock `/var/lib/n3wfc4-certificate-lifecycle/.certificate-lifecycle.lock` |
| Persistent state mount | `/var/lib/n3wfc4-broker` -> `/mosquitto/data` (`uid=1883`, `gid=1883`, owner-writable, zero symlinks): holds `dynamic-security.json` (`0600`) and `mosquitto.db` |
| Ephemeral log mount | `tmpfs /mosquitto/log` (explicitly prevents `KF-103` anonymous Docker log volume leak) |
| Read-only config & TLS binds | `/opt/HomeAssistant/infra/n3w-t1/broker/mosquitto.conf`, `/etc/n3wfc4/tls/{ca.pem,server.pem,server.key}` |
| Ports & ingress guard | `127.0.0.1:1883` (loopback-only local HA MQTT 5.0), `0.0.0.0:8883` (TLS 1.2+ `armbian`, guarded by `N3WFC4-BROKER-INGRESS` firewall chain) |
| Auth & ACL plugin | `allow_anonymous false`, `global_plugin /usr/lib/mosquitto_dynamic_security.so`, `plugin_opt_config_file /mosquitto/data/dynamic-security.json` |

---

## 3. Concrete Gap Analysis of Existing Generic V2 Skeleton

Codebase inspection of `tools/n3w_t1_core_updater_v2.py`, `tools/n3w_t1_core_updater_host.py`, `tools/n3w_t1_core_updater_a1_policy.py`, and `infra/n3w-t1/systemd/` revealed **6 concrete gaps** that must be closed before Broker OTA is safe for physical acceptance:

### Gap 1: `observe_state_v2()` and `_classify_transaction_state()` fail when Broker is stopped
- **Observed code**: `LocalHost.observe_state_v2()` (`tools/n3w_t1_core_updater_host.py:805-837`) only recognizes `application_state == "stopped"` when `counts == {"manager": 0, "homeassistant": 0, "broker": 1}`.
- **Failure mode**: `quiesce_component("broker")` stops both `n3wfc4-services-activation.service` AND `n3wfc4-broker-activation.service` (`counts["broker"] == 0`). If the updater exits (`SIGKILL`) or T1 reboots while Broker is stopped, `observe_state_v2()` returns `application_state="unresolved"`, `_classify_transaction_state()` returns `("UNRESOLVED", "FAILED")`, and `rollback()` aborts with `rollback_runtime_unresolved`, leaving the entire stack permanently down.
- **Required design**: Extend `observe_state_v2()` to also observe `broker_owner_state` (`systemctl is-active n3wfc4-broker-activation.service`) and explicitly classify:
  - `BROKER_AND_SERVICES_STOPPED_PREDECESSOR` (`broker=0, manager=0, homeassistant=0`, binding=predecessor)
  - `BROKER_AND_SERVICES_STOPPED_TARGET` (`broker=0, manager=0, homeassistant=0`, binding=target)
  - `BROKER_ONLY_RUNNING_PREDECESSOR` / `BROKER_ONLY_RUNNING_TARGET` (`broker=1, manager=0, homeassistant=0`)
  - `ALL_RUNNING_PREDECESSOR` / `ALL_RUNNING_TARGET`

### Gap 2: Missing Broker Boot-Guard & Reboot-Safe Certificate-Lifecycle Mutual Exclusion
- **Observed code**:
  - `infra/n3w-t1/systemd/n3wfc4-services-activation.service.d/ota-ha-recovery.conf` only checks HA USB recovery on `n3wfc4-services-activation.service`.
  - `n3wfc4-broker-activation.service` has `WantedBy=docker.service` and `Restart=always`, with **no `ExecCondition` boot-guard**.
  - `_acquire_broker_certificate_guard()` holds an in-process `flock` that is automatically released on process crash or host reboot, allowing `n3wfc4-broker-certificate-lifecycle.timer` to race with Broker recovery.
- **Required design**:
  1. Add a lightweight drop-in `ExecCondition` boot-guard for `n3wfc4-broker-activation.service` (and extend `--check-application-start` on `n3wfc4-services-activation.service`) so that if an **uncommitted Broker OTA transaction** exists on boot (with binding on target or data restore pending), systemd defers starting Broker/Services until the host recovery coordinator validates or rolls back the transaction.
  2. Before `n3w-broker-certificate-lifecycle` runs (or via a non-destructive drop-in/check), fail-closed / defer renewal whenever a non-terminal Broker OTA transaction is active in `/var/lib/n3w-t1-core-updater/`, in addition to holding `.certificate-lifecycle.lock` during active steps.

### Gap 3: Missing Quiescent Backup & Atomic Restore of `/var/lib/n3wfc4-broker`
- **Observed code**: `MultiComponentCoreUpdater` switches `GH_BROKER_IMAGE` without backing up `/var/lib/n3wfc4-broker`.
- **Risk**: Starting a new Mosquitto version mounts `/var/lib/n3wfc4-broker` read-write as `/mosquitto/data`. The new Broker may rewrite `mosquitto.db` (new persistence binary format/version) or mutate `dynamic-security.json`. Rolling back only the image without restoring `/var/lib/n3wfc4-broker` can prevent the predecessor Broker from starting or silently drop paired node credentials/retained discovery data.
- **Required design**:
  - After quiescing `services` + `broker` (ensuring zero open writers to `/var/lib/n3wfc4-broker`), run a **read-only size measurement** of `/var/lib/n3wfc4-broker`, check dynamic `/` free bytes (`available >= 2 * measured_bytes + bounded_overhead`), and create a durable, verified snapshot under `/var/lib/n3w-t1-core-updater/broker-backups/<tx-id>/` containing:
    - Exact copies of `dynamic-security.json`, `mosquitto.db` (if present), and any regular data files in `/var/lib/n3wfc4-broker` (rejecting symlinks/non-regular files).
    - `backup-manifest.json` with per-file SHA256, size, `uid`/`gid` (`1883:1883`), octal mode (`0600` for `dynamic-security.json`), and canonical DynSec semantic summary (client/role/group counts & sorted names hash).
    - Full `fsync` on every file and parent directories.
  - On rollback:
    - **Before target Broker ever started** (`target_writes_possible == False`): skip unnecessary data restore; simply restore binding (if changed) and start predecessor Broker + Services.
    - **After target Broker may have started** (`target_writes_possible == True`): stop Services + Broker, verify backup manifest SHA256s, stage a fresh sibling directory on the same filesystem (`/var/lib/.n3wfc4-broker.restore.<tx-id>`), restore exact files + `1883:1883` + modes + `fsync`, and perform an **idempotent atomic swap** (`STAGING` -> `PUBLISHED` -> `CLEANED`, preserving the exact crash-safe non-duplicate-overwrite pattern proven in HA `R8V13-12`/`R8V13-13`!).

### Gap 4: Missing Autonomous Recovery Coordinator & V1.3 Two-Terminal-State Contract
- **Observed code**: `MultiComponentCoreUpdater.apply()` runs synchronously in one CLI call and writes `status="FAILED_EMERGENCY"` on rollback error; there is no systemd startup/retry autonomous recovery loop for V2 Broker transactions.
- **Required design**:
  - Adopt V1.3's strict **two-terminal-state contract** (`COMMITTED` or `ROLLED_BACK`) with bounded host-autonomous recovery driven by the existing host startup/retry recovery infrastructure (`n3w-t1-ha-recovery-startup.service` + `n3w-t1-ha-recovery-retry.timer`, extended cleanly rather than creating a parallel daemon).
  - Never expose `FAILED_EMERGENCY` as a product terminal state; any interrupted/failed Broker transaction stays `RECOVERING` (`recovery_required=True`) until the host autonomously restores healthy predecessor Broker + Services and commits `ROLLED_BACK` (or finishes target acceptance / post-commit finalization).
  - Transaction storage: dedicated active file `/var/lib/n3w-t1-core-updater/broker-upgrade.json` (schema `gh.n3w-t1-core-updater-broker-transaction/1`, `0600`, root-owned, atomic write + fsync), sharing the **same directory lock** (`/var/lib/n3w-t1-core-updater`) and strict mutual-exclusion guards with `homeassistant-usb-upgrade.json` and `upgrade.json` so only ONE core-stack OTA transaction can be active at any time.

### Gap 5: Incomplete Broker Acceptance & Negative Security-Boundary Oracle
- **Observed code**: `LocalA1Policy` checks only `dynsec_top_level_keys_sha256` (top-level keys only), static `openssl verify`, and `docker logs` regex (which fails closed if logs exceed 10,000 lines or format changes across Mosquitto versions!).
- **Required design (V1.3 Section 6 compliant)**:
  Build a dedicated, decoupled Broker acceptance oracle (`tools/n3w_t1_core_updater_broker_acceptance.py`) verifying:
  1. **Container & Runtime Identity (`CORE`)**: Exact running `local/n3w-mosquitto:<ver>-<digest>`, portable identity verified against target tar (`KF-106`), `runtime_contract_sha256` unchanged, zero stopped Broker residue containers, **Docker volume set unchanged** (zero anonymous `/mosquitto/log` volume leak per `KF-103`).
  2. **Live TLS 1.2+ Transport Proof (`CORE`)**: Direct TLS connection to `127.0.0.1:8883` verifying server certificate against `/etc/n3wfc4/tls/ca.pem` with SNI `armbian` (matching real `server.pem` + `ca.pem` chain), AND verifying that an untrusted/wrong-hostname verification fails as expected (no `--insecure`).
  3. **Negative Access Boundary Proofs (`CORE`)**:
     - Anonymous MQTT 5.0 `CONNECT` (no username/password) to `127.0.0.1:1883` MUST be rejected (`CONNACK` reason code != 0 or immediate disconnect).
     - Anonymous MQTT 5.0 `CONNECT` over TLS to `127.0.0.1:8883` MUST be rejected.
     - Wrong-password MQTT 5.0 `CONNECT` MUST be rejected.
  4. **Authenticated MQTT 5.0 & Dynamic Security Continuity (`CORE`)**:
     - Authenticated MQTT 5.0 `CONNECT` on `127.0.0.1:1883` using HA credentials succeeds (`CONNACK == 0`, reusing `n3w_t1_broker_authenticated_readiness` protocol logic).
     - Authenticated MQTT 5.0 `CONNECT` over TLS `127.0.0.1:8883` using Manager credentials succeeds (`CONNACK == 0`).
     - Dynamic Security file integrity: `/var/lib/n3wfc4-broker/dynamic-security.json` parses cleanly, `uid=1883, gid=1883, mode=0600`, and exact client/role/group membership matches pre-upgrade snapshot (zero silent DynSec loss).
  5. **Listener & Ingress Guard Integrity (`CORE`)**:
     - `127.0.0.1:1883` bound strictly to loopback (NOT `0.0.0.0:1883`), `tcp_8883 == 1`, `tcp_47110 == 1`, `udp_47111 == 1`, `tcp_47112 == 0`.
     - `n3wfc4-broker-ingress-guard.service` active and `N3WFC4-BROKER-INGRESS` anchor rules present.
  6. **Application Convergence (`CORE`)**:
     - `n3wfc4-services-activation.service` active, `manager` & `homeassistant` running with unchanged `pre_peer_runtime`, HA HTTP ready, and bounded acceptance retry window (matching V1.3's bounded-retry pattern — never failing on a single transient reconnect tick immediately after Broker restart, and not relying solely on `docker logs` regex!).

### Gap 6: Dynamic Internal `/` Capacity Admission & Reproducible Broker Target Artifact
- **Key difference from HA OTA**:
  - A Mosquitto Alpine ARM64 image tar is ~10–30 MB (vs HA's ~835 MB compressed / ~2.4 GB uncompressed).
  - Therefore **predecessor Broker image is NEVER removed from local Docker store during upgrade**! Both predecessor and target Mosquitto images coexist locally on T1, eliminating any USB dependency for Broker-only OTA.
- **Still mandatory per V1.3 Section 4**:
  - Dynamically measure `/` free bytes before `docker load` (requiring `available_bytes >= exact_target_tar_bytes * unpack_factor + bounded_headroom`, e.g., `3 * tar_bytes + 128 MiB`, with explicit `capacity_events` recorded).
  - Dynamically measure `/` free bytes again after quiescing Broker and counting `/var/lib/n3wfc4-broker` bytes before writing local backup (requiring `available_bytes >= 2 * measured_data_bytes + 64 MiB`).
  - If pre-stop `/` capacity is insufficient: fail-closed in `B2`/`B3` without stopping any service.
  - If post-stop backup `/` capacity is insufficient: immediately restore predecessor Broker + Services before reporting failure.

---

## 4. Broker OTA Transaction State Machine (`B0`–`B10A` / `B10B`)

Maps cleanly onto V1.3 Section 3's 4 product phases while keeping durable per-action intent/completion facts:

| Product Phase (V1.3 §3) | Broker Tx Phase | Host Action | Critical Boundary | Crash / Reboot Default Recovery |
|---|---|---|---|---|
| ① 在线准备 | `B0_DISCOVERED` | Approved target manifest & compatibility review validated; peer/A1/cert-lifecycle/pairing preflight | Pre-stop | No-op; predecessor untouched |
| ① 在线准备 | `B1_PREPARE_REQUESTED` | Lock acquired; mutual exclusion verified (no active HA/Manager tx); predecessor image & runtime identity captured | Pre-stop | Terminal pre-stop abort or retry |
| ① 在线准备 | `B2_TARGET_STAGING_VERIFYING` | Dynamic `/` capacity check; verify target tar SHA256 + portable ARM64 identity; `docker load` (keeping predecessor image intact!) | Pre-stop | Predecessor untouched; safe to retry or fail-closed |
| ① 在线准备 | `B3_READY_TO_INSTALL` | Target image verified in local Docker store; predecessor still running healthy; ready for install authority | Pre-stop | Stable waiting state |
| ② 建立恢复点 | `B4_INSTALL_REVALIDATING` | Re-validate baseline, cert-lifecycle idle, pairing closed (`tcp_47112 == 0`), acquire cert-lifecycle lock, claim install authority | Pre-stop | Fail-closed pre-stop if preflight fails |
| ② 建立恢复点 | `B5_BROKER_QUIESCED_DATA_BACKUP` | **FIRST STOP**: stop `n3wfc4-services-activation.service` -> stop `n3wfc4-broker-activation.service`; measure `/var/lib/n3wfc4-broker`; dynamic `/` check; snapshot & verify backup manifest | **Boundary 1 (First Stop)** | `target_writes_possible=False` -> verify predecessor binding & start predecessor Broker + Services -> `B10B_ROLLED_BACK` |
| ③ 切换与试运行 | `B6_TARGET_BINDING_PUBLISHED` | Atomically rewrite `GH_BROKER_IMAGE` in `/etc/n3wfc4/docker-compose.env` + validate target-only compose render delta (`validate_component_candidate`) | Pre-target-start | `target_writes_possible=False` -> restore `GH_BROKER_IMAGE` to predecessor -> start predecessor Broker + Services -> `B10B_ROLLED_BACK` |
| ③ 切换与试运行 | `B7_TARGET_STARTED` | Mark `target_writes_possible=True` BEFORE starting target; start `n3wfc4-broker-activation.service` -> wait broker -> start `n3wfc4-services-activation.service` | **Boundary 2 (Target Writes Possible)** | Boot-guard blocks blind service boot -> host recovery runs bounded acceptance if target binding active, else enters full rollback (`stop -> atomic restore /var/lib/n3wfc4-broker -> restore GH_BROKER_IMAGE -> start predecessor`) |
| ④ 验收与结束 | `B8_TARGET_ACCEPTANCE` | Run Broker acceptance oracle (identity, TLS 8883 handshake+SNI, negative anonymous/bad-auth rejection, authenticated 1883+8883, DynSec integrity, ingress guard, zero orphan volumes, Manager/HA convergence) with bounded retries (e.g., max 3 attempts) | Pre-commit | On crash/reboot: resume remaining attempts or roll back to predecessor + atomic data restore |
| ④ 验收与结束 | `B9_ROLLING_BACK` | Sub-steps persisted: `STOP_SERVICES_AND_BROKER` -> `DATA_RESTORE (STAGING -> PUBLISHED -> CLEANED)` -> `RESTORE_PREDECESSOR_BINDING` -> `START_PREDECESSOR` -> `VERIFY_PREDECESSOR_HEALTH` | Idempotent rollback | Resume from exact persisted sub-step; if `DATA_RESTORE == PUBLISHED`, **NEVER** overwrite `/var/lib/n3wfc4-broker` a second time! |
| ④ 验收与结束 | `B10A_COMMITTED` | Durable terminal commit (`status=COMMITTED`, `recovery_required=False`); release cert guard; keep archived backup for bounded audit or mark cleanable | **Boundary 3 (Durable Commit)** | Immutable across reboot & retries; never re-run or roll back |
| ④ 验收与结束 | `B10B_ROLLED_BACK` | Durable terminal rollback (`status=ROLLED_BACK`, `recovery_required=False`) after predecessor Broker + Services verified healthy | **Boundary 3 (Durable Terminal)** | Immutable across reboot & retries; no replay |

---

## 5. Module Architecture (`module-lifecycle-rules.md` Compliant)

Per `docs/development/module-lifecycle-rules.md`, we reuse and extend existing modules where appropriate, prohibit version/stage suffixes (`_v2`, `_lab`, `_probe`), and wire every new module directly into production entrypoints (`t1-core-updater` / host recovery / IPC):

| Module | Disposition | Responsibility |
|---|---|---|
| `tools/n3w_t1_core_updater_host.py` | **Extend** | Fix `observe_state_v2()` to classify stopped Broker cleanly; add Broker boot-guard check & Docker volume-set inventory helper |
| `tools/n3w_t1_core_updater_v2_state.py` | **Extend** | Add mutual-exclusion guard for `broker-upgrade.json` alongside `upgrade.json` and `homeassistant-usb-upgrade.json` |
| `tools/n3w_t1_core_updater_broker_state.py` | **New (focused)** | Durable Broker transaction store (`broker-upgrade.json`, schema `gh.n3w-t1-core-updater-broker-transaction/1`, lock, atomic fsync write, history archival, `B0`–`B10A`/`B10B` transition invariants) |
| `tools/n3w_t1_core_updater_broker_backup.py` | **New (focused)** | Quiescent `/var/lib/n3wfc4-broker` size measurement, dynamic `/` capacity admission, SHA256 + `1883:1883` + mode + DynSec semantic backup, and crash-safe `STAGING -> PUBLISHED -> CLEANED` atomic restore |
| `tools/n3w_t1_core_updater_broker_acceptance.py` | **New (focused)** | Live TLS 1.2+ `armbian:8883` handshake proof, negative anonymous/bad-auth rejection on `1883`/`8883`, authenticated MQTT 5.0 probes, DynSec semantic continuity, loopback-1883 & ingress-guard check, zero orphan Docker volume check |
| `tools/n3w_t1_core_updater_broker.py` | **New (focused)** | Broker OTA orchestrator (`prepare`, `install`, `advance_or_recover`, `status`, `check_broker_start`) enforcing V1.3 two-terminal-state contract & crash/reboot resumption |
| `tools/n3w_t1_core_updater_ha_recovery_startup.py` & `tools/n3w_t1_core_updater_ha_recovery_deploy.py` | **Extend** | Wire Broker `advance_or_recover` into the existing host startup/retry recovery loop and add `n3wfc4-broker-activation.service.d/ota-broker-recovery.conf` boot-guard (keeping existing HA path 100% unchanged when no Broker tx exists) |
| `tools/n3w_t1_core_updater.py` | **Extend** | Expose Broker OTA subcommands / unified host recovery CLI entrypoints (ensuring zero orphan modules) |

---

## 6. Target Candidate Strategy for Spare T1 Physical Acceptance

- Current spare T1 runs `local/n3w-mosquitto:2.1.2-3184566d` (`linux/arm64`, built from `eclipse-mosquitto:2.1.2-alpine`).
- In task `BOTA-02`, we will inspect official upstream `eclipse-mosquitto` ARM64 releases (e.g., newer `2.1.x` patch release if available, or verified `2.1.2` <-> compatible `2.0.x`/`2.1.x` pair) and verify in an isolated Docker Mosquitto lab:
  1. Exact `mosquitto.conf` compatibility (`global_plugin /usr/lib/mosquitto_dynamic_security.so`, `tls_version tlsv1.2`, `persistence true`).
  2. Forward & backward compatibility of `dynamic-security.json` and `mosquitto.db` across upgrade and rollback.
  3. Zero anonymous `/mosquitto/log` Docker volume creation (`KF-103`).
  4. Portable ARM64 tar identity (`KF-106`) and signed/approved target manifest + compatibility review JSON frozen in `infra/n3w-t1/upgrades/`.

---

## 7. Security, Governance & Downstream Boundaries

- **Privilege boundary**: Manager and HA remain strictly non-privileged; only host-side `T1_Core_Updater` touches Docker, `/etc/n3wfc4/docker-compose.env`, `/var/lib/n3wfc4-broker`, or systemd units.
- **No secret leakage**: Broker acceptance probes read credentials strictly from existing root/mode-`0600` files in `/opt/greenhouse-secrets/mqtt/...`, never echoing passwords into logs, status JSON, or transaction files.
- **Authorization gates**: Local design, coding, unit tests, and Docker-isolated integration tests (`BOTA-01`–`BOTA-06`) do NOT touch real T1 hardware. Spare T1 read-only preflight (`BOTA-07`) and spare T1 physical acceptance (`BOTA-08`) each require explicit user authorization before execution.
- **Downstream roadmap after `BOTA-09` closure**:
  1. Multi-component combined stack commit (`Broker + Manager` / `Broker + HA` atomic release orchestration).
  2. `T1_Core_Updater` signed self-update pipeline (V1.3 Section 7).
  3. R9 user-facing HA UI end-to-end acceptance.
  4. R10 canonical merge, release tagging, and production T1 rollout.
