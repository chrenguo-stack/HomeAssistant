# N3-W T1 OTA V1.3 R8V13-08 Exact 2026.10.0 Read-Only Baseline Confirmation Closure (2026-11-26)

```text
TASK_ID=R8V13-08
TASK_STATUS=PASS
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=fix/r8v13-07-u11-pending-acceptance-reentry-20261126
PRODUCT_SOURCE_HEAD=c47d24294306be1b121aaadaf7c03f3d144e46b4
EXECUTOR_PATH=tools/execution_packages/n3w/t1_ota_r8v13_08/N3W_T1_R8V13_08_EXACT_2026_10_0_READONLY_BASELINE_CONFIRM_20261126.py
EXECUTOR_COMMIT=64560d004757beb578d218a4cacdf977cabfbf18
EXECUTOR_SHA256=7d47873d7a71e39e73476ee8e45726b15667e88132638bccbebcf9568c49fa39
EXECUTOR_UNIT_TESTS=5_PASSED_0_FAILED

TARGET_HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE
LIVE_RECOVERY_PYZ_SHA256=507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0
LIVE_RECOVERY_PYZ_SIZE_BYTES=502850
TEN_NON_PYZ_INSTALLED_EXACT=true

TRANSACTION_A_ID=86b2fb28429672f6bd27269a62549d774e50814e1e428d6a79a8de531eb0cea0
TRANSACTION_A_FILE_SHA256=7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c
TRANSACTION_A_STATUS=COMMITTED
TRANSACTION_A_PHASE=U13A_COMMITTED
TRANSACTION_A_RECOVERY_REQUIRED=false
TRANSACTION_A_ATTEMPTS=2
TRANSACTION_A_USB_CAPACITY_EVENT_COUNT=2
TRANSACTION_A_TERMINAL_NO_REPLAY=true

SYSTEM_STATE=running
FAILED_UNITS=[]
RELEVANT_FAILED_UNITS=[]
UPDATER_TIMER_STATE=active
UPDATER_RETRY_STATE=inactive
UPDATER_SOCKET_STATE=active
UPDATER_STARTUP_ENABLED=enabled
BOOT_GUARD_CHECK_APPLICATION_START=PASS

COMPOSE_YML_SHA256=6cd522b55136beceb8661820896351238d2218c23c3b3e71e98a7521ac67f0f4
COMPOSE_ENV_SHA256=8f4a73bfa8126f9e4ee993197cece40fddcdf140c994687a391014d627c0e8cc
COMPOSE_RENDER_SHA256=5cbe154f8e9e5c8d817002c963cb3677369053c38dc331697ae016ca9b420333
IMAGE_BINDING_MODES={"broker": "legacy_static", "homeassistant": "dynamic", "manager": "dynamic"}
OTA_INSTALLED_VERSION=2026.10.0
LIVE_2026_10_0_LAUNCH_SHA256=6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d
TARGET_ACCEPTANCE_RUNTIME_SHA256=34bcb627610c5d02e08c7648b0ed466759c32bba75dfaa301706efbc18e705be

HA_RUNNING_REF=local/n3w-homeassistant:2026.10.0-0c73235a
HA_RUNNING_ID=sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306
HA_PORTABLE_IDENTITY_VERDICT=VERIFIED
HA_PORTABLE_CONFIG_DIGEST=sha256:b0e1ee82adfb19fa1ff3049034535633b1c4f0df6606721c0e77383854b99879
HA_PORTABLE_CONFIG_SEMANTICS_SHA256=c7469429a04f6b073dcfde270b7438d4cd773c5a2f623b78daa5d74c2ae9cca0
HA_PORTABLE_ROOTFS_DIFF_IDS_SHA256=9202529851374366559f0d943e3ebb8084c7477994d2ac205291adab18200d52
OLD_2026_10_4_IMAGE_PRESENT=false

MANAGER_RUNNING_REF=local/greenhouse-manager:fresh-1cae18039eee
MANAGER_RUNNING_ID=sha256:c4bcb441de0554ebb20e3feb2b98a65cc435750539a2c951eb7be710ff191221
BROKER_RUNNING_REF=local/n3w-mosquitto:2.1.2-3184566d
BROKER_RUNNING_ID=sha256:df265f1e2b2e3dc35d5eb194e698c598e01c5ebca370da307b34332f9bf0a563
LISTENERS={"tcp_47110": 1, "tcp_47112": 0, "tcp_8883": 1, "udp_47111": 1}

PROTECTED_DATA_BASELINE_COMPARE=PASS
PROTECTED_DATA_FRESH_HISTORY_PRESENT=true
PROTECTED_DATA_FRESH_PAIRING_PRESENT=true
PROTECTED_DATA_FRESH_SAMPLE_SHA256=1425c9d3d507704a2fcfd92dae9614247236acf5d2124a5ce579c3ee81e39500
MANAGER_BROKER_HA_SELF_TEST=PASS
MANAGER_BROKER_HA_SELF_TEST_SHA256=c6e5fd6caac555cc5a416a1fc71ec9b65e42b55b9cac197605956d0d7b863073

BOUND_USB_UUID=b72ac2fc-79a0-4fb8-888e-f35b0114f959
BOUND_USB_DEVICE=/dev/sda1
BOUND_USB_MOUNT=/mnt/n3w-ha-r8-predecessor
BOUND_USB_TOTAL_BYTES=31332343808
BOUND_USB_AVAILABLE_BYTES=18336690176
BOUND_USB_TX_A_PRESERVED=true
BOUND_USB_TX_A_TARGET_SIZE=2448553472
BOUND_USB_TX_A_PREDECESSOR_SIZE=2447090176
ROOT_AVAILABLE_BYTES=4676640768

T1_MUTATION=false
HEALTHY_EXACT_2026_10_0_BASELINE=true
R8V13_09_AUTO_ADVANCE=false
BROKER_OTA=DEFERRED
MERGE=false
RELEASE=false
SECRET_VALUES_INCLUDED=false
RESULT=R8V13_08_EXACT_2026_10_0_READONLY_BASELINE_PASS
```

## 1. Read-Only Confirmation Summary

Executed `tools/execution_packages/n3w/t1_ota_r8v13_08/N3W_T1_R8V13_08_EXACT_2026_10_0_READONLY_BASELINE_CONFIRM_20261126.py` (`64560d004757beb578d218a4cacdf977cabfbf18`, SHA256 `7d47873d...`) from local macOS (Python 3.9 stdlib) against the spare T1 (LAN address supplied privately via `N3W_T1_SSH_TARGET`).

All `R8V13-08` exit criteria passed with zero persistent mutation on the spare T1:

1. **Control plane & updater integrity**: Host ED25519 fingerprint verified (`SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE`); live `/opt/n3w-t1-core-updater/ha-recovery.pyz` matches `c47d2429...` byte-for-byte (`507b23c9...`, 502,850 bytes); 10/10 non-pyz control-plane files match exact expected SHA256s; `require_recovery_install()` and `--check-application-start` pass.
2. **Terminal transaction A immutability**: Transaction `86b2fb28...` (`TX_FILE_SHA256=7de77da1...`) remains `COMMITTED / U13A_COMMITTED`, `failure_code=null`, `recovery_required=false`, `attempts=2`, `monitoring_path=PASS`, `protected_data=PASS`, `receipt` present, `retry_after_unix` absent. Post-check hashes of both the transaction file and `ha-recovery.pyz` remained identical.
3. **Exact `2026.10.0` Home Assistant & Compose convergence**:
   - Home Assistant runs `local/n3w-homeassistant:2026.10.0-0c73235a` (`sha256:c261fa53f305...`, `linux/arm64`, `RestartCount=0`, zero container residue), portable image identity `VERIFIED`, exclusive image reference verified;
   - `/etc/n3wfc4/docker-compose.yml` (`6cd522b5...`) and `/etc/n3wfc4/docker-compose.env` (`8f4a73bf...`) render `GH_N3W_T1_OTA_INSTALLED_VERSION=2026.10.0` with `homeassistant=dynamic`, `manager=dynamic`, `broker=legacy_static`, live launch hash `6df314ff...`;
   - Previous `2026.10.4-5881590f` (`sha256:31bc185b...`) image is completely absent from the local Docker image store (`OLD_2026_10_4_IMAGE_PRESENT=false`).
4. **Peer services, systemd health & listeners**:
   - `SYSTEM_STATE=running`, `FAILED_UNITS=[]`, all core units (`n3wfc4-services-activation.service`, `n3wfc4-broker-activation.service`, `n3wfc4-broker-ingress-guard.service`, `n3wfc4-registration-ingress-guard.service`, `n3wfc4-broker-certificate-lifecycle.timer`, `n3wfc4-provision-resume.service`) `active/enabled`, `n3wfc4-broker-certificate-lifecycle.service` `inactive`;
   - Manager (`local/greenhouse-manager:fresh-1cae18039eee`, `sha256:c4bcb441...`) and Broker (`local/n3w-mosquitto:2.1.2-3184566d`, `sha256:df265f1e...`) running on `linux/arm64` with `RestartCount=0`;
   - Listeners exact: `tcp_8883=1`, `tcp_47110=1`, `udp_47111=1`, `tcp_47112=0`.
5. **Protected data & formal monitoring path**:
   - Running bind mounts verified against `/config`, `/var/lib/greenhouse-manager/manager`, `/var/lib/greenhouse-manager/n3w`;
   - Protected data baseline comparison against transaction A `data_sample`: `PASS`; fresh `2026.10.0` protected data capture (`history` + `pairing`) present (`1425c9d3...`);
   - Formal Manager → Broker → HA maintenance self-test: `PASS` (`c6e5fd6c...`).
6. **Authorities & storage**:
   - `ha-prepare-authority.json` (`27e911ff...`, `TERMINAL_TX_A_ONLY`), `ha-install-authority.json` (`db407c52...`, `TERMINAL_TX_A_ONLY`), and `ha-release-pin.json` (`809cefe4...`) are all `expired=true`; no active mutation authority exists on host.
   - Bound USB `b72ac2fc-79a0-4fb8-888e-f35b0114f959` (`/dev/sda1`, `/mnt/n3w-ha-r8-predecessor`, ext4 rw): total 31,332,343,808 bytes (~29.18 GiB, above 14 GiB floor), free 18,336,690,176 bytes (~17.08 GiB); transaction A directory `N3W-OTA/86b2fb28.../` preserved untouched (`target.tar` 2,448,553,472 bytes, `predecessor.tar` 2,447,090,176 bytes); root `/` free 4,676,640,768 bytes (~4.36 GiB).

## 2. Boundary Stop

`R8V13-08` is `CLOSED_PASS`. Execution stops before `R8V13-09` (fresh transaction B: `2026.10.0 → 2026.10.4` normal success path), which requires a fresh `2026.10.4` release authority and separate explicit live authorization. Transaction A (`86b2fb28...`) is terminal and must never be replayed.
