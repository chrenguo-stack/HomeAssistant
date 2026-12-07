# Repository development instructions

For work involving GitHub Actions, pull requests, ESPHome or ESP32-C6 builds, greenhouse-manager tests, MQTT or Dynamic Security, T1 live validation, release preparation, development handoff, or development-efficiency changes, read and follow:

- `docs/skills/greenhouse-github-development-efficiency/SKILL.md`
- `docs/development/local-ai-task-splitting-rules.md`
- `docs/development/development-artifact-archive-rules.md`
- `docs/development/TEAM_COLLABORATION_WORKSPACE_STANDARD.md`

The project treats the user, high-level model, Codex, and other bounded executors as one development team. GitHub is the durable shared collaboration workspace; chat, Codex sessions, local scratch paths, and temporary directories are ephemeral workspaces. Valuable source, tests, tools, decisions, handoffs, review artifacts, and other continuation-critical outputs are not durably complete while they exist only in a private session. Share them through GitHub as soon as practical, bind them by commit/hash, and use review/archive branches with explicit non-production status when they are not yet approved. Never commit secrets or use this rule to bypass authorization, rollback, branch-protection, or physical-safety boundaries.

The primary execution principle is accuracy, safety, efficiency, and verifiability. Workflow conventions and role assignments are means, not goals. `HIGH_LEVEL_MODEL_PLUS_CODEX_LOW_ORDER_EXECUTION` may be used as a default coordination pattern, but task decomposition and role allocation should adapt when another bounded approach materially improves correctness, safety, efficiency, or auditability.

The local task-splitting rules define the execution-environment tiers: the cloud development VM (Ubuntu/Linux, initialized via Setup Script) is the default environment for coding, tests, ESPHome builds, optional Docker pre-checks, and `linux/arm64` cross-architecture image builds (`tonistiigi/binfmt` + Docker Buildx); GitHub is the durable workspace and required-gate authority; the user's Mac is the physical-access terminal for spare/production T1 and ESP32-C6 boards on the local edge network (plus an optional local build fallback). Before executing cloud tests or builds, bounded executors must verify the initialized environment (`.venv`, and ARM64 Buildx when building T1 images) is available. AI assistants must run cloud-eligible work on the cloud VM rather than handing routine tests to the user, split independent work packages when safe, and reserve GitHub required gates, board validation, and T1 production validation for their appropriate environments. When a boundary requires unreachable physical targets (T1 or boards), the cloud executor must stop cleanly at the live boundary and hand off a single user Mac command rather than attempting workarounds or generating false failures.

System instructions, security boundaries, explicit user decisions, production authorization requirements, and repository safety rules take precedence.

These workflow documents do not authorize production mutations, credential generation, anonymous MQTT closure, T1 writes, or reuse of consumed or expired production authorization.

The development artifact archive rules apply to every meaningful development,
diagnostic, validation, and live-acceptance boundary. A new boundary must not
start while a previous boundary still reports unarchived critical results;
archive-recovery work is the only permitted continuation, and it does not
claim or consume a pending physical authorization.

Every meaningful test, simulation, E2E, board, or T1 execution boundary
(including `PASS`, `FAIL`, and `STOP` outcomes) must record a sanitized entry
in `docs/test-evidence/index.jsonl` via `tools/record_test_evidence.py`
(validated by `tools/validate_test_evidence.py`), rather than leaving test
results only in PR comments or chat. Every boundary closure and handoff must
report `TEST_EVIDENCE_IDS=EV-YYYYMMDD-NNN` or
`TEST_EVIDENCE_IDS=NONE_REQUIRED(<reason>)`; an unrecorded meaningful test or
live result leaves `UNARCHIVED_CRITICAL_KNOWLEDGE != 0`.

对于任何新建模块、重构已有模块、或清理孤立代码的工作，读取并遵循：
- `docs/development/module-lifecycle-rules.md`

## 对话回复风格要求

在不降低工程严谨性、安全边界和仓库归档要求的前提下，面向用户的对话回复必须精简、易读：
- **说人话、直接给结论**：只讲关键现象、做了什么、结果如何、需要用户拍板什么，避免抽象术语和冗长铺垫。
- **细节放进 Git 和 PR**：完整的提交记录、SHA/树哈希、校验清单和详细日志留在 Git 仓库、PR 描述和 `docs/test-evidence/` 中备查，对话里不刷大段技术流水账（除非用户明确要求查看完整报告）。

