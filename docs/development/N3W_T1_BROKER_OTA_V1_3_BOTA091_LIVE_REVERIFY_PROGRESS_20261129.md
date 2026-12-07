# BOTA-09.1 Lightweight Physical Reverification

Date: 2026-11-29

## P2 Read-only preflight

Operator-returned physical evidence:

- Spare T1 identity: PASS.
- Boot ID: bb200ec6-b6f6-40ee-8cef-c6f8e0800ffe.
- Root available bytes: 4553039872.
- Broker, Manager and Home Assistant running.
- Docker volume count: 0.
- Manager transaction: COMMITTED.
- Broker transaction: B10A_COMMITTED.
- HA transaction: U13B_ROLLED_BACK.
- All observed transaction states terminal.
- Recovery startup and retry units still use HA-only path conditions.

Exact live SHA256:

- Recovery PYZ: 6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686
- Broker transaction: 066c1a823f2974966fd7af9bed63816873bec1d3db1512e9701ba776c4feb6cc
- HA transaction: f99faf6ddf1858649ed52cb5b9a940a691001487fe4b56681cd5b02daa2ba2ba
- DynSec: b319d0027f67b9d5cf4c06fc4aed3eec45df6a1e11f286f724027cedcfa889cb

## P3A Deterministic candidate rebuild

SOURCE_HEAD=d679188b707c3c7af10f5382176cef98da4ff1f8

PYZ_SHA256=3dbd3dde031c3192efa4e2bd0ff9c91b317e4ca246f99fad7491ae60f1a8abab

PYZ_SIZE=628904

MANIFEST_SHA256=d71c03d99e87c84b18a9e3b9fa3773be852f5d138c2074e6af0b5b59d8341eb9

PAYLOAD_FILE_COUNT=13

All 13 payload digests verified.

P2=PASS

P3A=PASS

T1_MUTATION=false

P3B_DEPLOYMENT=PENDING

P4_PHYSICAL_REBOOT_REVERIFY=PENDING

PRODUCTION_ROLLOUT=false

MERGE=false

## P3B Physical candidate deployment

P3B=PASS

LIVE_PYZ_SHA256=3dbd3dde031c3192efa4e2bd0ff9c91b317e4ca246f99fad7491ae60f1a8abab

LIVE_PAYLOAD_FILE_COUNT=13

CHANGED_FILE_COUNT=3

UNCHANGED_FILE_COUNT=10

PREDECESSOR_BACKUP=PASS

GUARDS=3_OF_3_PASS

PROTECTED_FILES_UNCHANGED=true

CONTAINER_RUNTIME_UNCHANGED=true

DOCKER_VOLUME_COUNT=0

REBOOT_EXECUTED=false

## P4 focused source review

Both recovery units now have HA-or-Broker transaction path
conditions. However, the startup entrypoint may return
NO_PRE_CUTOVER_RECOVERY without dispatching Broker recovery.
The timer entrypoint can dispatch Broker recovery through
NO_PENDING_RECOVERY.

This finding requires physical verification and must not be
classified as a successful independent startup recovery.

P4=PENDING

## P4 physical reboot evidence and disposition

Operator-returned evidence from the spare T1, with the exact BOTA-09.1
candidate deployed and its predecessor preserved.

- Pre-reboot boot ID: bb200ec6-b6f6-40ee-8cef-c6f8e0800ffe.
- Post-reboot boot ID: 469a56ca-40bf-47bc-a47d-d09ecda7ede4.
- Before reboot, the terminal HA ledger was preserved by reversible rename;
  the active HA ledger pathname was absent and the Broker ledger was present.
- Both startup and retry units reported ConditionResult=yes while the HA
  ledger pathname was absent.
- Startup: ExecMainStartTimestampMonotonic=37593502, ExecMainCode=1
  (exited), ExecMainStatus=0, Result=success.
- Startup journal: {"status": "NO_PRE_CUTOVER_RECOVERY"} followed by successful exit.
- Retry: ExecMainStartTimestampMonotonic=40695547, ExecMainCode=0,
  ExecMainStatus=0, Result=success; journal showed Starting only at the
  collection point. These values do not establish completed execution.
- BROKER_TERMINAL_IMMUTABILITY=PASS: original B10A_COMMITTED ledger
  digest unchanged at the collection point.
- HA_LEDGER_RESTORED=PASS: original terminal HA ledger digest verified
  after restoring its pathname.
- APPLICATION_STATE=running; HEALTH_STATE=HEALTHY.
- Broker image: local/n3w-mosquitto:2.1.4-5d96ab48.
- HA image: local/n3w-homeassistant:2026.10.4-5881590f.
- Manager image: local/greenhouse-manager:fresh-1cae18039eee.
- MQTT authentication: Manager=true; Home Assistant=true.
- HA HTTP status: 401.
- All three application/Broker/certificate-lifecycle guards passed.
- DYNSEC_UNCHANGED=true; DOCKER_VOLUME_COUNT=0; STACK_HEALTH=PASS.
- RESULT=BOTA091_P4_EVIDENCE_COLLECTED.

### Confirmed startup dispatch gap

Exact source authority: d679188b707c3c7af10f5382176cef98da4ff1f8.

- tools/n3w_t1_core_updater_ha_usb.py lines 854-889:
  resume_host_recovery returns NO_PRE_CUTOVER_RECOVERY when no
  HA recovery applies in non-pending mode.
- tools/n3w_t1_core_updater_ha_recovery_startup.py lines 1574-1587:
  Broker dispatch is gated on NO_PENDING_RECOVERY only.
- Default startup CLI does not set pending_only; the retry CLI does.
  Physical startup output corroborates the missing dispatch route.
- Retry can dispatch Broker recovery by source inspection. The captured
  retry invocation had only started; the HA ledger was restored before
  a completed retry invocation was demonstrated under the absent-HA
  condition. Do not infer successful retry dispatch from its initial
  default success/status fields.
- No new active Broker OTA transaction, fault injection, interrupted
  recovery, or rollback was performed in this lightweight test.
  Healthy reboot and terminal immutability are not proof of active
  Broker-only recovery.

### Final scope and next step

P1=PASS
P2=PASS
P3A=PASS
P3B=PASS
P4_EVIDENCE_COLLECTION=PASS
REAL_REBOOT=PASS
BROKER_ONLY_STARTUP_CONDITION=PASS
BROKER_ONLY_RETRY_CONDITION=PASS
BROKER_STARTUP_DISPATCH=FAIL
BROKER_ONLY_RETRY_COMPLETION=NOT_PROVEN
BROKER_ACTIVE_RECOVERY=NOT_TESTED
BROKER_TERMINAL_IMMUTABILITY=PASS
HA_LEDGER_RESTORED=PASS
STACK_HEALTH=PASS
BOTA091_LIVE_REVERIFY=COMPLETED_WITH_OPEN_FINDING
FULL_ACCEPTANCE=NOT_PASS
SOURCE_REPAIR_REQUIRED=true

The exact BOTA-09.1 candidate remains installed on the spare T1.
The original HA ledger has been restored. No source repair or production
rollout was performed. No merge or further OTA was executed.

Recommended narrowly scoped follow-up: correct startup dispatch while
preserving HA recovery precedence and the retry semantics; test the
actual default startup CLI and retry CLI with no HA ledger and active
Broker transactions, as well as terminal immutability, active HA
precedence and both absent. Rebuild and bind a new exact candidate;
perform representative physical Broker-only recovery with a real
interrupted transaction under separate authorization. Do not mark the
present evidence as full recovery acceptance. Reconcile the fix with
the later HA hardening and MOTA lineage before downstream packaging.
