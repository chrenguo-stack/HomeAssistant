# BOTA-09.2 native Linux validation attempt 01 — environment correction required

Date: 2026-11-29. Operator-returned Terminal transcript, not a direct audit of the Mac filesystem.

PRODUCT_SOURCE_HEAD=bd16b73e02b8252f4d5291a2a78af202da3b8b48
RED_TEST_HEAD=f860da6821398647670a7fc928044c61a0086bcb
NATIVE_LINUX_ENVIRONMENT=PASS (Python 3.12.3, Git 2.43.0)
RED=PASS (expected startup dispatch assertion; 1 failed, 22 deselected)
GREEN_FOCUSED=PASS (12 passed, 11 deselected)
FULL_REGRESSION=FAIL (47 failed, 412 passed, 2 skipped, 1 deselected, 92.41s)
SOURCE_SAFETY=NOT_RUN
EXACT_CANDIDATE=NOT_BUILT
S4=OPEN

Private evidence binding: supplied pasted transcript, SHA256 5efed6a8a17313d43d61eefd6678ec5b3012aeba71202961dddcfd08519c00e5, 352322 bytes. Hash is for the supplied attachment, not a verified digest of the original local log. Raw transcript remains private.

## Root cause classification

- 3 historical HA execution-package tests fail at authority_parent_not_ancestor rather than expected source_blob_mismatch. Original local fetch used depth=2. Remote compare confirms dcd295e7f31afc7fe23f67655516fe4b56594bca and 764e95c8ed736a07757995d4b5fb190357182537 are actual ancestors of GREEN.
- 42 failures: 22 HA recovery deploy, 2 HA USB install worker, 18 signed release. Failures cluster at existing ownership / group-other write permission / safe file admission checks. Likely inherited permissive umask; confirm actual mode and rerun with standard 022. Do not modify or weaken product security checks.
- 2 historical Broker package tests fail because the local git init checkout lacks origin. BOTA08 also reads exact historical candidate 626f6c80a650ba58f96d69a510a03090df7ae8d8; remote compare confirms it is an ancestor.
- No product repair justified by these results yet. Environment causes must be confirmed by corrected full regression, not simply reclassified as pass. No additional exclusion. Original U1 external package exclusion remains. Record skip reasons.
- This is the continuation checkpoint for the original native entry; preserve previous logs. Existing RED/GREEN results remain valid for exact heads. No repeat install, no Docker image pull, no T1 access, no merge/release/MOTA.

## Resume

Use existing Linux checkout if still present; verify its exact GREEN head and tracked cleanliness. Complete Git history from the original local Anti Git common directory, set origin to the verified original Anti URL, set umask 022 only in the test shell, verify fixture modes and required ancestors. Use a new local evidence directory; preserve prior logs. Re-run full regression with -rs and original U1 exclusion. If any failure persists, stop and diagnose. Only after success run the original safety/compile checks, build twice and verify all 13 payload hashes, full reference bundle integrity and PYZ-only change. No new T1 authorization. The current-state master pointer remains S4. The environment record and final S4 evidence must be reconciled into the known-failure registry at closure.
