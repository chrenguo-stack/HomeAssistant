# BOTA-09.2 S6 attempt 02 and S7 — scoped final acceptance closure

Date: 2026-11-29. User explicitly authorized boot-health candidate redeployment and subsequent S6 attempt 02 if deployment passed. Evidence is operator-returned terminal output; no direct assistant T1 access. Scope: spare T1 Broker-only interrupted-transaction startup recovery, not production release acceptance.

## 1. Authority and local validation

- Repository chrenguo-stack/HomeAssistant_Anti; branch feat/t1-broker-ota-v1-3-20261127; pre-live archive 91dba43a673b5bc46b98f09c74e2b1802c84abe3.
- Original dispatch repair RED f860da6821398647670a7fc928044c61a0086bcb, source bd16b73e02b8252f4d5291a2a78af202da3b8b48; original S4 459 passed, 2 skipped, 1 deselected, 9 unittest passed. S5 original deployment passed.
- Boot-health follow-up RED 055105d7cfee7d455e144bd059260eb85b17cbfd; exact product source dc64425087557fa3d6c3d9e099aa6ba9b8fa980b. 6 expected RED failures (2 actual starting-admission regressions, 4 diagnostic-contract checks); GREEN focused 26 passed; full applicable 471 passed, 2 skipped, 1 deselected, zero failures; 9 unittest passed. Safety, deterministic build, manifest and candidate CLI passed.
- PYZ SHA256 b314e96c91742e3524ed5fe322722bab0014ef0fdbbc691fb1287c81ecd42733 (631412 bytes); manifest SHA256 5617fdc1cf4a9ee7d14968b07a82a0a86da8dce686e16398e2120407d5d99801. One changed payload of 13, predecessor b04760b7e4b876d12d52180e23e89077eddeb74542ede80303e150c1feb19333.
- Local validation route explicitly approved for bounded lab stage. Remote CI migration debt, two skips and one deselection remain not passed. See N3W_T1_BOTA092_BOOT_HEALTH_LOCAL_VALIDATION_PASS_20261129.md and N3W_T1_BOTA092_LOCAL_VALIDATION_ROUTE_RESTORATION_20261129.md.

## 2. Supplemental S5 deployment

Private deploy executor SHA256 53e804d34f27b85ff891a9ff0f97b1ed6f58d35e80073ff0be483606ca3ec33d, checked against actual script in assistant working environment. Operator transcript: PRECHECK=PASS, both MQTT session checks and all 3 guards before/after PASS, PREDECESSOR_BACKUP=PASS, LIVE_PYZ_SHA256=b314e96c91742e3524ed5fe322722bab0014ef0fdbbc691fb1287c81ecd42733, OTHER_12_PAYLOADS_UNCHANGED=PASS, TERMINAL_LEDGERS_AND_DYNSEC_UNCHANGED=PASS, CONTAINERS_UNCHANGED=PASS, OTA_CONTROL_RESTORED=PASS, RESULT=BOTA092_S5_DEPLOYMENT_PASS. Private predecessor backup retained (exact location in operator transcript); no failed rollback required. Baseline container identities sampled anew, not assumed to differ after reboot. No fresh competing MQTT CONNECT performed.

## 3. S6 attempt 02 physical closure

Private S6 executor SHA256 e1ce033b980679f912e63d7ed72993be4e16b1f81438f458b346f123b12fb4cf, checked against actual script; reviewed prepare and collect functions. Only historic Batch3 B7 hook used, no product source mutation. Collect checks private attempt marker bound to pre-reboot boot/transaction, held and copied HA ledger digests, HA active pathname absence, unchanged Manager ledgers, exact installed PYZ and host identity. It requires real changed boot, same tx, B10B_ROLLED_BACK with broker_target_start_interrupted and recovery_required=false, CLEANED restore, new live inode equal published inode, absent canary/start token/staging residue, unchanged DynSec, matched runtime image/contract and application health, all three guards open, timer/socket active and enabled, previous Broker terminal ledger archived. It restores HA ledger and verifies Broker ledger byte immutability and guards before PASS.

Operator returned final collection:
```text
BOOT_ID=e0c7eff4-345f-4576-b520-071138b9c330
BROKER_TX_ID=ddec1ccc42d53c42f38867c43c513a6d96925885309108ec4a53f2d8baf9997e
BROKER_PHASE=B10B_ROLLED_BACK
BROKER_STATUS=ROLLED_BACK
STARTUP_PROPERTIES={"ActiveState":"inactive","ConditionResult":"yes","ExecMainCode":"1","ExecMainExitTimestampMonotonic":"118044152","ExecMainStartTimestampMonotonic":"34721357","ExecMainStatus":"0","Result":"success"}
STARTUP_STATUS=["BROKER_ROLLED_BACK"]
RETRY_STATUS=[]
STARTUP_DIRECT_RECOVERY=PASS
BROKER_ROLLBACK_AND_DATA=PASS
STACK_HEALTH=PASS
GUARDS=3_OF_3_PASS
HA_LEDGER_RESTORED=PASS
BBROKER_TERMINAL_SHA256=886e8e72691eb47af1fd9d1d1c125613a92076c0b46f43da7944355a8060fb14
HA_LEDGER_SHA256=f99faf6ddf1858649ed52cb5b9a940a691001487fe4b56681cd5b02daa2ba2ba
HA_LEDGER_RESTORE_AND_TERMINAL_IMMUTABILITY=PASS
RESULT=BOTA092_S6_ACTIVE_BROKER_STARTUP_RECOVERY_PASS
```

Note: returned terminal SHA label has extra B; normalize field name in index, retain value as reported. Pre-attempt boot bc2c81e2-ddfd-4eab-91b4-4ee9a47d732d. Prepare stdout (child exit -9, pre-reboot B7 digest, backup manifest digest) not separately returned for attempt 02. Final collection is sufficient for the scoped acceptance because it is gated on matching durable marker produced only after verified B7 injection and backup, changed boot, held HA ledger and validated terminal restore. Do not invent missing raw pre-reboot values, claim an additional live probe, or classify retry no-op as absent execution: empty retry status means no reported retry recovery. Preserve private attempt marker and raw logs on spare T1/Mac; not remotely downloaded. Terminal immutability is within collection/restoration, not an additional terminal reboot test.

## 4. Comparison and disposition

Attempt 01 startup failed, first retry failed, second retry succeeded at boot monotonic 207.686s; application healthy but OS degraded then. Attempt 02 startup completed successfully at 118.044s after starting at 34.721s (83.323s invocation); no retry rollback status. Approximately 89.6s earlier convergence, 43.2% shorter in this representative pair; not a promised time or equivalent to measured service downtime. Startup dispatch and boot-starting gate are physically guarded in tested scenario. Original attempt 01 error was sanitized to UpdaterError; exact historical exception cannot be reconstructed. No current OS-wide health state measured in returned attempt 02 output. Do not infer universal recovery or full HA OTA live acceptance from Broker rollback.

## 5. S7 acceptance and stop

S1=PASS
S2=PASS_SOURCE_COMMITTED
S3=PASS_REGRESSION
S4=PASS_LOCAL_APPLICABLE_SCOPE
S5=PASS_EXACT_REDEPLOYMENT
S6=PASS_ACTIVE_BROKER_ONLY_STARTUP_RECOVERY
S7=CLOSED_PASS_SCOPED_LAB
BOTA092_ACCEPTANCE=CLOSED_PASS_SCOPED_LAB
BOTA092_PRODUCT_SOURCE_HEAD=dc64425087557fa3d6c3d9e099aa6ba9b8fa980b
SPARE_T1_LIVE_PYZ_SHA256=b314e96c91742e3524ed5fe322722bab0014ef0fdbbc691fb1287c81ecd42733
BROKER_TERMINAL_SHA256=886e8e72691eb47af1fd9d1d1c125613a92076c0b46f43da7944355a8060fb14
HA_LEDGER_RESTORED=true
REMOTE_CI=DEFERRED_NOT_PASS
PRODUCTION_RELEASE_ACCEPTANCE=NOT_ESTABLISHED
FURTHER_T1_ACCESS_AUTHORIZED=false
FURTHER_T1_MUTATION_AUTHORIZED=false
MERGE=false
RELEASE=false
PRODUCTION_ROLLOUT=false
MOTA_ENTRY=false

Original BOTA-08 historical acceptance remains bound to its own tested binary. S7 closes this specific follow-up based on exact candidate and operator-reported checks; do not mark whole release validated. Remaining release/merge debt: remote CI artifact namespace/automatic trigger migration and Draft PR #7 conflict, actual Docker image deletion integration, frozen HA archive test, historical U1 exact package test; inherited HA pre-R9 evidence hardening physical follow-up when authorized, cross-lineage integration/packaging. No new local test, T1 access, or workflow dispatch necessary for this closure. No downstream entry without separate decision.
