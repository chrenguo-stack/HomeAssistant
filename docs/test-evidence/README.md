# Structured Test Evidence Ledger (`docs/test-evidence/`)

> Status: repository-wide lightweight test evidence standard  
> Schema: `gh.test-evidence-record/1`  
> Ledger file: `docs/test-evidence/index.jsonl`

## 1. Purpose

GitHub PR Conversation comments are not copied by `git clone` and become difficult to audit when a PR accumulates dozens or hundreds of comments. This directory provides the durable, Git-tracked, machine-checkable home for valuable test and live-validation records (both `PASS` and `FAIL`/`STOP`).

Why `docs/test-evidence/` instead of `docs/evidence/`?  
`tools/check_public_repository_safety.py` intentionally blocks any tracked path segment literally named `evidence` (`BLOCKED_COMPONENTS`) to prevent accidentally committing local private raw evidence dumps. Keeping this ledger under `docs/test-evidence/` preserves that safety boundary intact.

Historical upstream PR comment evidence (pre-2026-11-26) was curated separately on branch `docs/antigravity-pr-comment-evidence-20261126` (PR #1).

## 2. Four-Layer Evidence Model

1. **Machine-checkable regression tests / CI gates (highest priority)**  
   Whenever a failure exposes a real defect, false oracle, or environment contract, encode it as a test or gate first (per `docs/development/development-artifact-archive-rules.md`).
2. **Structured ledger (`docs/test-evidence/index.jsonl`) + optional detail page**  
   Every valuable test boundary, live attempt, or root-cause-revealing failure gets one compact JSONL line in `docs/test-evidence/index.jsonl`. Only complex failures, live forensics, or milestone closures need a short detail page under `docs/test-evidence/<track>/<YYYYMMDD>-<id>-<slug>.md`.
3. **Known Failures (`docs/development/KNOWN_FAILURES_AND_REGRESSION_GUARDS.md`)**  
   Promote a failure to `KF-xxx` only when it establishes a new root cause, false oracle, executor trap, or environment constraint; cross-link the `EV-xxx` ID.
4. **PR description & PR comments (collaboration / index layer only)**  
   PR descriptions carry the test-tier summary (`SKILL.md`). PR comments carry discussion and short pointers to `EV-xxx`, never acting as the sole durable record.

## 3. What to Record vs. What Not to Record

| Category | Record in `index.jsonl`? | Notes |
|---|---|---|
| Any real T1 / USB / Board attempt (`PASS`, `FAIL`, `STOP`) | **Yes (required)** | Always capture authorization & mutation state |
| Failures revealing a new root cause, false oracle, or env trap | **Yes (required)** | Cross-link `kf_refs` if promoted to `KF-xxx` |
| PR closure / pre-merge final CI, simulation, or E2E verification | **Yes** | Bundle with the PR closure commit (avoid extra pushes) |
| Routine local syntax/lint typos during drafting | **No** | Fix locally without cluttering the ledger |
| Superseded CI runs cancelled by `cancel-in-progress` | **No** | Unless investigating an unexpected cancellation |
| Raw logs, secrets, tokens, private IPs, MACs, home paths | **Never** | Keep raw private evidence outside Git; store only sanitized summary + SHA256/run ID |

## 4. Record Schema (`gh.test-evidence-record/1`)

Each non-empty line in `docs/test-evidence/index.jsonl` is a single JSON object with exact keys:

| Field | Type / Constraint | Meaning |
|---|---|---|
| `schema` | `"gh.test-evidence-record/1"` | Fixed schema identifier |
| `id` | `EV-YYYYMMDD-NNN` | Globally unique sequential evidence ID |
| `date` | `YYYY-MM-DD` | Execution date |
| `track` | kebab-case slug (`^[a-z0-9][a-z0-9._-]*$`) | Workstream (e.g. `t1-ota-v1.2`, `broker-ota`, `pairing`) |
| `task_id` | non-empty string | Active Stage Execution Plan task ID, or `UNBOUND` |
| `pr` | positive integer or `null` | Associated PR number, if any |
| `branch` | non-empty string | Branch name tested |
| `commit_sha` | 40-char lowercase hex SHA | Exact Git commit tested |
| `test_layer` | enum | One of `unit`, `contract`, `ci_fast`, `ci_full`, `simulation`, `e2e`, `board_physical`, `t1_readonly`, `t1_live_mutation` |
| `outcome` | enum | One of `PASS`, `FAIL`, `STOP`, `PARTIAL`, `CANCELLED_SUPERSEDED` |
| `proven` | non-empty `list[str]` | Concrete facts proven by this run |
| `not_proven` | non-empty `list[str]` | Explicit boundaries **not** proven by this run |
| `authorization` | object | `{ "id": str\|null, "state": "none"\|"granted"\|"unclaimed"\|"claimed"\|"consumed", "replay_permitted": bool }` |
| `mutations` | object | `{ "t1": bool, "usb": bool, "board": bool, "docker": bool, "prod_authority": bool }` |
| `kf_refs` | `list[str]` (`^KF-\d+$`) | Related Known Failure IDs (may be `[]`) |
| `artifact_refs` | object | Optional sanitized locators (`ci_run_id`, `artifact_id`, `artifact_sha256`, `private_evidence_sha256`, `private_evidence_path_class`, etc.) |
| `summary` | non-empty string | 1–2 sentence human-readable takeaway |
| `detail_doc` | repo-relative path or `null` | Optional path to a markdown detail page inside the repository |

### Fail-Closed Safety Invariants

`tools/validate_test_evidence.py` rejects any record that violates:
- `authorization.state` in `{"claimed", "consumed"}` with `replay_permitted == true`;
- `test_layer == "t1_live_mutation"` (non-cancelled) with `authorization.state == "none"`;
- `test_layer == "t1_readonly"` with any of `mutations.{t1,usb,docker,prod_authority} == true`;
- empty `proven` or empty `not_proven`;
- non-existent or escaping (`..`) `detail_doc`;
- any public-repository safety leak detected by `tools/check_public_repository_safety.py` (tokens, private keys, private IPs, MAC addresses, developer home paths).

## 5. Quick Usage

### Preview a record (`--dry-run`, no file mutation)

```bash
python3 tools/record_test_evidence.py \
  --track t1-ota-v1.2 \
  --task-id R1 \
  --pr 1 \
  --test-layer ci_fast \
  --outcome PASS \
  --proven "public_safety_and_unit_tests_passed" \
  --not-proven "t1_live_runtime_not_tested" \
  --summary "Fast CI safety and unit checks passed on exact source head." \
  --dry-run
```

### Append a validated record (and optionally scaffold a detail page)

```bash
python3 tools/record_test_evidence.py \
  --track t1-ota-v1.2 \
  --task-id R8.1 \
  --test-layer t1_live_mutation \
  --outcome STOP \
  --auth-id "N3W_EXAMPLE_AUTH_ID" \
  --auth-state unclaimed \
  --proven "stopped_before_write" \
  --not-proven "live_install_not_completed" \
  --summary "Attempt stopped cleanly before mutating target state." \
  --create-detail-doc u4-import-stop
```

### Validate the ledger locally (also enforced by Public repository safety CI)

```bash
python3 tools/validate_test_evidence.py
```

### Query examples with `jq`

```bash
# List all FAIL and STOP records
jq -c 'select(.outcome == "FAIL" or .outcome == "STOP")' docs/test-evidence/index.jsonl

# List all records for a track
jq -c 'select(.track == "t1-ota-v1.2")' docs/test-evidence/index.jsonl

# Check consumed authorizations
jq -c 'select(.authorization.state == "consumed")' docs/test-evidence/index.jsonl
```

## 6. Anti-Omission Enforcement Gates

To prevent valuable test results from being forgotten across sessions:

1. **AI session rule (`AGENTS.md`)**: Every meaningful test/live boundary must report `TEST_EVIDENCE_IDS=EV-YYYYMMDD-NNN` or `NONE_REQUIRED(<reason>)` before closure.
2. **PR template (`.github/PULL_REQUEST_TEMPLATE.md`)**: Every new PR prompts for `TEST_EVIDENCE_IDS=` (and optional `TEST_EVIDENCE_EXEMPT=<reason>`).
3. **Ready-for-review PR gate (`tools/check_pr_test_evidence_gate.py`)**: Enforced in `.github/workflows/public-repository-safety-ci.yml`. Draft PRs and docs-only PRs are skipped; Ready-for-review PRs modifying `host/`, `firmware/`, `infra/`, `protocols/`, `tools/`, `deploy/`, or `.github/workflows/` must either add a valid new `EV-YYYYMMDD-NNN` entry in `docs/test-evidence/index.jsonl` or provide a concrete non-placeholder `TEST_EVIDENCE_EXEMPT=<reason>` line in the PR body.

