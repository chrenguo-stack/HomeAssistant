# BOTA-09.2 S5 — exact recovery deployment and postcheck closure

Date: 2026-11-29. Scope: authorized spare T1 only. Evidence is operator-returned terminal output, not direct remote access by reviewer. User explicitly authorized S5.4–S5.5 deployment, health verification and necessary rollback; this authorization does not include S6 active transaction or reboot.

## Exact binding
- Product source: bd16b73e02b8252f4d5291a2a78af202da3b8b48.
- Pre-deployment archive: 01cc8defb22026197dc7748335f7467ef6728710.
- Predecessor source d679188b707c3c7af10f5382176cef98da4ff1f8; PYZ SHA256 3dbd3dde031c3192efa4e2bd0ff9c91b317e4ca246f99fad7491ae60f1a8abab (628904 bytes).
- Candidate PYZ SHA256 b04760b7e4b876d12d52180e23e89077eddeb74542ede80303e150c1feb19333 (630958 bytes); manifest 7592e71a884d2b408b8d497c57aa5fcb064c0c8194efa4f4cd8f5a99dedbebe6; S4 exact deterministic local candidate.
- Attempt 01 executor SHA256 b855cfbe5d05d576b23b324647e9041425d817220ff95d16163b2b1641cd2abe. Precheck and 3 guards passed, stopped before replacement, OTA control restored. Both pinned-client-ID diagnostic probes returned CONNACK 135; existing credentials' client IDs matched DynSec. False-failure mechanism: random-ID probe conflicts with pinned identity. Predecessor PYZ verified unchanged. See PR #7 comments 7256647703 and 7256703798.
- Corrected private executor V2 SHA256 9df6ffc72ac5197b4842af93a5cc3c042eb7de13f320be1eb25610da7d00b391. Uses unchanged LocalHost._mqtt_authenticated log-based current-session check, no active CONNECT or session takeover. No product change or rebuild. Prior reported mocked tests 6/6 PASS. Authorized retry.

## Attempt 02 operator-returned result

```text
PHASE=S5_PRECHECK
PRECHECK=PASS
GUARDS=3_OF_3_PASS
MQTT_AUTH_METHOD=EXISTING_BROKER_LOG_SESSION_NO_NEW_CONNECTION
MANAGER_MQTT_CURRENT_AUTH=PASS
HA_MQTT_CURRENT_AUTH=PASS
PHASE=S5_BACKUP
PREDECESSOR_BACKUP=PASS
PHASE=S5_ATOMIC_REPLACE
LIVE_PYZ_SHA256=b04760b7e4b876d12d52180e23e89077eddeb74542ede80303e150c1feb19333
PHASE=S5_POSTCHECK
GUARDS=3_OF_3_PASS
MQTT_AUTH_METHOD=EXISTING_BROKER_LOG_SESSION_NO_NEW_CONNECTION
MANAGER_MQTT_CURRENT_AUTH=PASS
HA_MQTT_CURRENT_AUTH=PASS
OTHER_12_PAYLOADS_UNCHANGED=PASS
TERMINAL_LEDGERS_AND_DYNSEC_UNCHANGED=PASS
CONTAINERS_UNCHANGED=PASS
OTA_CONTROL_RESTORED=PASS
RESULT=BOTA092_S5_DEPLOYMENT_PASS
```

Private durable predecessor backup under /opt/n3w-t1-core-updater/.bota092-predecessor-*/ha-recovery.pyz; exact path retained in operator transcript. Do not delete. Actual terminal reports digest readback and checks above; no separately printed new boot ID, HA HTTP status, timestamps or fresh CONNECT. Do not claim a newly measured value absent from output. OTA timer/socket/service were temporarily paused/restored as part of bounded deployment; no application container change or reboot reported. No failed replacement or rollback reported. S5 mutation is authorized deployment, not zero mutation. Active recovery not demonstrated. The prior physical acceptance is valid only for its tested binary/scenarios.

## State
S5_4=PASS_OPERATOR_REPORTED
S5_5=PASS_OPERATOR_REPORTED_SCOPED
S5_ATTEMPT01=STOP_BEFORE_REPLACE
S5_ATTEMPT02=PASS
S5_DEPLOYMENT_AUTHORIZED_AND_COMPLETED=true
S5_DEPLOYMENT_ROLLBACK_PERFORMED=false
SPARE_T1_LIVE_SOURCE_HEAD=bd16b73e02b8252f4d5291a2a78af202da3b8b48
SPARE_T1_LIVE_PYZ_SHA256=b04760b7e4b876d12d52180e23e89077eddeb74542ede80303e150c1feb19333
S6=WAITING_SEPARATE_AUTHORIZATION
BOTA092_FULL_ACCEPTANCE=NOT_PASS
REMOTE_CI=DEFERRED_NOT_PASS
T1_MUTATION=true
FURTHER_T1_MUTATION_AUTHORIZED=false
REBOOT_AUTHORIZED=false
MERGE=false
RELEASE=false
PRODUCTION_ROLLOUT=false

Next S6: independently plan and obtain explicit authorization for representative active Broker-only interrupted-transaction recovery using this exact installed candidate, including no HA ledger at boot (only controlled reversible handling of verified terminal HA ledger, with backup/restoration), prove actual startup dispatch and recovery rather than relying on retry timer or healthy terminal no-op. Verify transaction terminal, data and authenticated existing sessions, runtime health and ledger restoration. Do not replay terminal transaction, modify USB, or enter downstream stages. S7 final acceptance archive only after S6 evidence. HA hardening live follow-up, three deferred external-input tests and remote CI migration/conflict debt remain before affected release/merge acceptance.
