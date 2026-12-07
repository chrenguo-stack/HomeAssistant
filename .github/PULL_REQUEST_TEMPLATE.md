STATUS=REVIEW_ONLY
PHYSICAL_USE_READY=false
PRODUCTION_AUTHORITY=false

## Scope
- 

## Out of scope
- 

## Test evidence (`docs/test-evidence/`)
<!-- Ready-for-review PRs modifying host/, firmware/, infra/, protocols/, tools/, deploy/, or .github/workflows/ must EITHER commit at least one new validated record in docs/test-evidence/index.jsonl (via `python3 tools/record_test_evidence.py`) OR uncomment TEST_EVIDENCE_EXEMPT below with a concrete reason (>= 10 chars, no placeholders). -->
TEST_EVIDENCE_IDS=NONE_REQUIRED(replace with EV-YYYYMMDD-NNN or concrete reason)
<!-- TEST_EVIDENCE_EXEMPT=<concrete reason why no new EV record is required> -->

## Fast checks
- 

## Full checks
- 

## Live checks pending
- None / list pending board or T1 checks

## Safety boundaries
- `T1_ACCESS=false`, `USB_MUTATION=false`, `BOARD_ACCESS=false`, `DOCKER_MUTATION=false`, `PRODUCTION_AUTHORITY_CHANGED=false`
- No secrets, tokens, private IPs, MAC addresses, or developer home paths committed.

## Rollback impact
- 

## Required user action
- 
