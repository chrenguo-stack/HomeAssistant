# BOTA-09.2 — restore local equivalent verification route, S5 admission

Date: 2026-11-29. User explicitly approved restoring the original local validation route after remote CI migration diagnostics. Scope is spare-T1 BOTA-09.2 engineering validation only. This is a recorded, stage-specific decision superseding the remote-CI-before-live-deploy requirement introduced during S5 preparation; not a repository-wide CI policy change or a release/merge waiver. Deployment and active interrupted-recovery experiments still require distinct explicit authorization.

## Authority and evidence

- Product source bd16b73e02b8252f4d5291a2a78af202da3b8b48 (unchanged).
- Prior archive 72afacc2ea5c2d3720ae9d296e287662d8c36450.
- Historical route A2 explicitly chosen with Actions disabled: N3W_T1_OTA_V1_3_R8_BASELINE_67698521_A2_VERIFICATION_AND_PRE_R9_HARDENING_20261128.md; BOTA-06 original plan used full local equivalent CI; BOTA-09.1 432 passed, 2 skipped and historical U1 exclusion. Pre-R9 hardening record 448 passed, 2 skipped, 1 environment-only failure, Manager 35 passed.
- Exact S4 current source: RED expected defect, GREEN 12 passed; 459 passed, 2 skipped, 1 deselected; tool unittest 9 passed; safety and py_compile passed; deterministic bundle, 13 payload digests and CLI passed. No repetition required.
- Exact candidate PYZ b04760b7e4b876d12d52180e23e89077eddeb74542ede80303e150c1feb19333 (630958 bytes); manifest 7592e71a884d2b408b8d497c57aa5fcb064c0c8194efa4f4cd8f5a99dedbebe6.
- S5 baseline: spare-T1 identity verified; boot 469a56ca-40bf-47bc-a47d-d09ecda7ede4; all three containers running; terminal ledgers; HA HTTP401; 4552912896 available bytes; 13/13 old payload match; 12 unchanged and only PYZ differs. No fresh authenticated MQTT or guard execution in collection. Prior baseline remains evidence; recheck critical conditions immediately before any authorized write.

## Applicability review, not blanket pass

Compared deployed predecessor d679188b707c3c7af10f5382176cef98da4ff1f8 to candidate product source. Production deltas confined to ha_recovery_startup.py (default startup dispatch when HA absent/terminal), ha_acceptance.py (qualified fallback evidence) and ha_data_evidence.py (clean WAL read-only evidence); associated tests changed. The latter two HA changes are inherited pre-R9 hardening, not independently physically accepted on this candidate. No Manager source, Docker image release helper, signed package distribution implementation or systemd payload change.

1. test_n3w_t1_core_updater_ha_docker_release_integration.py::test_real_docker_engine_removes_single_tag_image_with_same_repository_digest: tests image pull, _exclusive_image_references and deletion on Docker. Its tested helper is unchanged; does not exercise new startup dispatch. Deferred, not passed.
2. test_n3w_t1_core_updater_signed_release.py::test_signed_distribution_stages_frozen_ha_archive: validates real HA archive staging, signed metadata and approved intent. No changed distribution/target artifact logic. Deferred, not passed.
3. test_n3w_t1_core_updater_u1_pre_u1_simulation.py::test_u1_v2_exact_package_against_frozen_pre_u1_reference: historical Manager exact-package simulation requires U1_MANAGER_PACKAGE_DIR, no changed Manager source. Previously excluded under local route. Deferred, not passed.

Applicable regression tests were already executed on exact source, including changed HA/Broker tests and modeled recovery. Historical separate Manager 35-pass result is from earlier source, not new execution; no Manager source delta since that evidence. Unchanged systemd files are bound by exact byte comparison, no new systemd verification claimed. This is risk-based admission for bounded lab deployment only, not full remote CI equivalence or full product acceptance. Retain the deferred real Docker and exact artifact tests and physical HA hardening follow-up before affected release/merge acceptance. S6 must prove active Broker-only recovery using the exact candidate.

## Remote CI debt

PR #7 remains Draft/Open, merge conflict (main divergence); no merge/rebase. Prior manual main runs 46265840090 and 46265848254 source jobs passed; exact jobs failed with gh HTTP404 because upstream run IDs 41976542377 / 41826182757 belong to original HomeAssistant, not Anti. Both upstream artifacts reported present and unexpired. Details in PR comment 7256360606. No additional runs, no CI workflow changes or permission changes, no source/target identity checks weakened. Keep remote CI failure visible and resolve migration/automatic-trigger and applicable checks before formal merge/release. Do not mark remote CI success or disable Actions as a side effect.

## Current next step

S4=PASS_LOCAL_APPLICABLE_SCOPE
S5_VALIDATION_ROUTE=LOCAL_EQUIVALENT_SCOPED_LAB
S5_REMOTE_CI=DEFERRED_NOT_PASS
S5_READONLY_BASELINE=PASS_COLLECTED_SCOPE
S5_PREDECESSOR_MATCH=13_OF_13
S5_CANDIDATE_CHANGED_PAYLOAD_COUNT=1
S5_DEPLOYMENT_PREPARATION=READY_FOR_SEPARATE_AUTHORIZATION
S5_DEPLOYMENT_AUTHORIZED=false
S5_DEPLOYMENT_EXECUTED=false
S6_AUTHORIZED=false
T1_MUTATION=false
MERGE=false
RELEASE=false
MOTA_ENTRY=false

S5.4 plan: verify identity, exact boot and terminal state, fresh baseline digests and idle recovery/IPC workers; verify local candidate and predecessor; preserve old PYZ in private durable backup with digest; replace only /opt/n3w-t1-core-updater/ha-recovery.pyz using safe same-filesystem atomic publication and verify ownership/mode; no container recreation, no new OTA transaction, no USB or reboot. Verify new digest, other 12 payloads, ledgers, DynSec, existing runtime/container IDs, guard checks only with verified terminal state, MQTT authentication with non-conflicting probe IDs and HA HTTP. If drift/active transaction or unsafe concurrent activity, stop before write. If post-write validation fails, restore verified predecessor using bounded rollback authorization and recheck; do not claim healthy if evidence unavailable. Exact commands to be prepared for authorized deployment. S6 separate authorization for active Broker-only recovery and reboot.
