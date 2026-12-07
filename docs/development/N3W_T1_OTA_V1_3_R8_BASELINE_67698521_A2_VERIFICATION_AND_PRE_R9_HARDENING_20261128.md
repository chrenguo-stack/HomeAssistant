# N3-W T1 Core Stack OTA V1.3 — R8 Baseline `67698521` A2 Verification & Pre-R9 HA False-Failure Hardening (2026-11-28)

```text
STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_3_HA_PRE_R9_HARDENING
STATUS=CLOSED_PASS_LOCAL_ONLY

R8_IMMUTABLE_ANCHOR_BRANCH=fix/r8v13-07-u11-pending-acceptance-reentry-20261126
R8_IMMUTABLE_ANCHOR_COMMIT=676985216d6b653ff790d9f1109d0bc48ef15bf2
R8_PRODUCT_SOURCE_HEAD=8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85
R8_ANCHOR_MUTATED=false

A2_ON_67698521_PY_COMPILE=PASS
A2_ON_67698521_PYTEST_HA_UPDATER=408_PASSED_1_SKIPPED_0_FAILED
A2_ON_67698521_PYTEST_MANAGER_OTA=35_PASSED_0_FAILED
A2_ON_67698521_PUBLIC_REPO_SAFETY=9_OF_9_UNIT_TESTS_OK_AND_CHECK_PASSED
A2_ON_67698521_RECOVERY_PYZ_SHA256=a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15
A2_ON_67698521_RECOVERY_PYZ_SIZE=509280
A2_ON_67698521_RECOVERY_PYZ_MATCHES_R8_LIVE=true
A2_ON_67698521_SYSTEMD_ANALYZE_VERIFY=PASS

HARDENING_BRANCH=feat/t1-broker-ota-v1-3-20261127
HARDENING_BASE=be5c5318245a033739637afebe81ef2a8ff80a0d
HARDENING_SOURCE_HEAD=fe7b56d (fix(ha-ota): remove two pre-R9 false-failure paths)
REVIEW_FINDING_1_FIXED=true
REVIEW_FINDING_2_FIXED=true
PRODUCTION_SIDECAR_CREATION=false

BASE_CANDIDATE_REPRODUCED=d679188 -> ha-recovery.pyz 3dbd3dde...abab (628904 B), manifest d71c03d9...1eb9
NEW_CANDIDATE_RECOVERY_PYZ_SHA256=72a9887c082930a011f06e2d85a15dc3bbe2c0a9374ac85801f10461fa4ca25c
NEW_CANDIDATE_RECOVERY_PYZ_SIZE=630539
NEW_CANDIDATE_MANIFEST_SHA256=ec5803c85191b86549867ecffcb13669fb8ad75452f7854da0f93f945f152705
NEW_CANDIDATE_REBUILD_EXACT_MATCH=true
NEW_CANDIDATE_NON_PYZ_FILES_IDENTICAL_TO_D679188=12_OF_12

LIVE_T1_MUTATION=false
UNARCHIVED_CRITICAL_RESULT_COUNT=0
```

## 1. Why this document exists

An independent review confirmed `67698521` as the HA OTA V1.3 R8 physical-acceptance
archive baseline (branch identical to the commit; product source equal to `8bf8a94c`;
`ha-recovery.pyz` independently rebuilt to `a9339b21…` / 509,280 B), but noted that the
claimed "A2 full local verification" had no report bound to those two commits, and
reported two reproducible false-failure paths. This document closes those gaps.
The R8 anchor branch is intentionally **not modified**; fixes live on the current
development branch.

## 2. A2 local equivalent CI bound to `67698521` / `8bf8a94c`

GitHub Actions is disabled on this repository, so the user chose Route A2 (local
equivalent CI). Results on a clean checkout of `67698521` are listed in the header
block above. `ha-recovery.pyz` rebuilt from the pinned source equals the R8 live
binary byte-for-byte.

## 3. Scope-precision notes adopted from the review

These are wording corrections, not new findings against the R8 evidence:

1. **Interruption tests** were process `SIGKILL` plus two `systemctl reboot` cycles with
   filesystem sync. They are not physical power-cut tests; power-cut remains an R9 item.
2. **`KF-159` fix verification** was a targeted re-run (`Tx E4`), not a re-run of every
   R8 transaction on the final binary.
3. **"6 capacity interceptions"** is more precisely six capacity acceptance conditions,
   including the resume-after-free-space and replacement rules (Tx C1–C4).
4. **IPC terminal contract** was verified; the end-user UI journey is R9 scope.

## 4. Finding 1 — natural baseline passed, but unavailable self-test blocked install

- **Before**: `LocalHaAcceptanceObserver.capture_baseline()` raised
  `ha_usb_monitoring_fallback_unavailable` whenever the fallback self-test was not a
  valid PASS, even if a valid natural monitoring baseline had already been captured.
  V1.3 treats a natural baseline as sufficient, so this was a false block back to `U4`.
- **After** ([`n3w_t1_core_updater_ha_acceptance.py`](../../tools/n3w_t1_core_updater_ha_acceptance.py)):
  - natural PASS + self-test unavailable → proceed with `NATURAL_MONITORING_METHOD`,
    no `monitoring_fallback_sha256` recorded;
  - no natural traffic + self-test unavailable → still fails closed;
  - `monitoring_self_test_qualified()` now requires a well-formed SHA-256 value, so an
    unverified fallback can never be used for target acceptance or rollback judgement.
- **Tests**: `test_natural_traffic_proceeds_when_fallback_self_test_unavailable` (4 kinds
  of unavailable evidence) and `test_no_natural_traffic_and_no_self_test_proof_still_defers_install`.

## 5. Finding 2 — cleanly closed WAL database returned `EVIDENCE_UNAVAILABLE`

- **Before**: a WAL-mode database with no `-wal`/`-shm` files (normal state after a clean
  close) was rejected as "sidecar invalid".
- **Rejected naive fix**: reproduced locally that `sqlite3.connect(...?mode=ro)` on such a
  database **creates `-wal` and `-shm` on disk**. On T1 the updater runs as root while
  Manager runs as `uid=999`, so this would leave root-owned sidecars in
  `/var/lib/greenhouse-manager/manager/` and could break Manager database access.
- **Also rejected**: copying the database to a temporary directory (the HA history
  database can be very large; copying it is slow and needs extra space).
- **Adopted fix** ([`n3w_t1_core_updater_ha_data_evidence.py`](../../tools/n3w_t1_core_updater_ha_data_evidence.py)):
  - both `-wal` and `-shm` present → unchanged live `mode=ro` read (sees recent WAL commits);
  - exactly one present, or any symlink / non-regular sidecar → fail closed
    (`ha_usb_data_evidence_sidecar_invalid`);
  - neither present → open with `mode=ro&immutable=1` (verified to create no files),
    then after reading re-check that no `-wal`/`-shm` appeared and the main file's
    `(dev, ino, size, mtime_ns)` is unchanged; otherwise fail with
    `ha_usb_data_evidence_database_changed` (→ `EVIDENCE_UNAVAILABLE` in `compare()`).
    This is safe because a cleanly closed WAL database holds every commit in the main file.
- **Tests**: clean WAL read on both history and pairing DBs (PASS and PROVEN_FAIL paths)
  with zero sidecars left; partial `-wal`/`-shm` fail closed without creating the other;
  symlink sidecar fail closed; concurrent writer / file change detected; existing live-WAL
  test unchanged and passing.

## 6. Local CI on the hardened head (`fe7b56d`, rebased onto `be5c531`)

| Check | Result |
|---|---|
| `py_compile tools/n3w_t1_core_updater*.py` | PASS |
| `tests/tools/test_n3w_t1_core_updater*.py` + `tests/tools/test_n3w_t1_broker*.py` | **448 passed, 2 skipped, 1 env-only failure** |
| Manager OTA (`host/greenhouse-manager/tests/runtime/test_t1_ota_manager.py`, `test_t1_ota_ipc.py`) | **35 passed** |
| `python3 -m unittest discover -s tools/tests` | OK |
| `python3 tools/check_public_repository_safety.py` | passed |
| `ha-recovery.pyz` rebuilt twice from `fe7b56d` | identical `72a9887c…` (630,539 B), manifest `ec5803c8…` |
| Base candidate rebuilt from `d679188` | reproduces published `3dbd3dde…` / `d71c03d9…` exactly |
| Other 12 bundle files vs `d679188` bundle | byte-identical (systemd units unchanged) |
| `python3 -I ha-recovery.pyz --help` | PASS; bundle contains both fixes |

The env-only failure is `test_u1_v2_exact_package_against_frozen_pre_u1_reference`, which
reads `U1_MANAGER_PACKAGE_DIR` supplied only by the CI package job. It fails identically on
`b230589` and `be5c531` without these changes, and is unrelated to them. The two skips are
the CI-only Docker release integration and the frozen-HA-archive binding job.

## 7. Boundaries

- No T1 access, no production authority change, no merge or release.
- The new candidate `72a9887c…` has **not** been deployed to the spare T1. Physical evidence
  for HA (R8, `a9339b21…`) and Broker (BOTA-08, `6d49417e…`) remains valid for the tested
  scenarios; the two fixes only remove false-failure paths and will be physically exercised
  in the next authorized spare-T1 window (MOTA or R9).
