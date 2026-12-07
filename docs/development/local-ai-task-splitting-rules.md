# 开发环境分层与 AI 任务拆分规则

**文档状态：** 项目开发工作流规则（2026-12-01 修订：新增云端开发 VM 层，Mac 调整为实机终端）  
**适用仓库：** `chrenguo-stack/HomeAssistant`  
**适用对象：** 参与本项目开发、测试、审查和交接的 AI 助手与开发者  
**生效原则：** 在不削弱安全、回滚、凭据隔离、CI 门禁和实机验收的前提下，把开发和测试放到与目标环境最接近、反馈最快的执行环境中，并让用户只承担必须由实机完成的操作。

## 1. 目标

本项目使用四层执行环境：

| 层 | 执行者 | 主要职责 |
|---|---|---|
| L1 云端开发 VM | AI 助手 | 编码、单元与合同测试、ESPHome config/编译、可选 Docker 预检、提交与推送 |
| L2 GitHub | 团队共享 | 长期共享工作区、PR、required CI gate、归档 |
| L3 用户 Mac | 用户 | 实机终端：拉取代码、运行单条驱动命令、连接备用 T1/实板、回传输出；必要时本地编译与烧录 |
| L4 实机 / 生产阶段门 | 用户授权 | 备用 T1、ESP32-C6 实板、生产 T1 的执行、回滚与审计 |

核心目标：

1. 开发与测试默认在 L1 完成，用户 Mac 不再承担常规测试负载；
2. 避免每个小改动都推送并等待完整 CI；
3. 保留 GitHub CI 的干净环境复核和 required gate；
4. 不以 L1/L3 测试替代 Docker required gate、T1、实板或生产阶段门；
5. 用户每个实机阶段只需执行一条可复制命令，并回传结构化结果；
6. 在文件和接口互不冲突时拆分独立工作包。

## 2. 环境基线

### 2.1 L1 云端开发 VM（默认开发与测试环境）

| 项目 | 基线 |
|---|---|
| 操作系统 | Ubuntu 24.04（x86_64） |
| 用户与仓库 | VM 普通用户，仓库位于 `$HOME/<owner>/<repo>` |
| Python | 3.12（与 CI 和 T1 侧 Python 3.12+ 更接近） |
| 主虚拟环境 | `<repo>/.venv`：`greenhouse-manager[dev,pairing,bootstrap,physical-handoff]` 与 `greenhouse-simulator[dev]`，`cryptography` 遵守 `<50` 约束 |
| ESPHome | 独立虚拟环境 `<repo>/.venv-esphome`，入口 `~/.local/bin/esphome`；与主环境隔离，因 ESPHome 依赖 `cryptography>=50` |
| Docker 与 ARM64 交叉构建 | 预装 `docker-ce` + `docker-buildx-plugin`；通过 `tonistiigi/binfmt --install arm64` 注册 `qemu-aarch64` 并启用 `multi-arch-builder`（支持 `linux/amd64`、`linux/arm64`）；需项目网络规则放行镜像仓库及 CDN 重定向域名（Docker Hub：`registry-1.docker.io`、`auth.docker.io`、`production.cloudfront.docker.com`；GHCR：`ghcr.io`、`pkg-containers.githubusercontent.com`） |
| 环境初始化 | 项目级 `$HOME/env-setup.sh`，幂等、非交互，新 VM 自动执行（依赖 PyPI：`pypi.org`、`files.pythonhosted.org`） |
| 持久性 | `/home` 保留；`/`（系统包等）可能在 VM 休眠后重置，由 `env-setup.sh` 恢复 |
| 网络 | 受项目网络规则限制；**不能且不得**访问用户局域网中的 T1、实板或其他内网设备 |

已验证能力：

- 公共仓库安全扫描；
- Ruff 与 pytest（`tests/tools` 全量约 2000+ 用例，约 2.5 分钟）；
- greenhouse-manager 与 simulator 测试；
- ESPHome 命令可用（`config`/编译按变更范围执行）；
- 隔离 Docker 集成预检（已验证 Docker Hub 与 GHCR 镜像拉取及隔离运行时测试）；
- `linux/arm64` 交叉架构容器构建与模拟运行（`qemu-aarch64` + Buildx `multi-arch-builder`）；
- 确定性构建产物（如 `ha-recovery.pyz`、manifest）的离线重建与 SHA-256 核对。

### 2.2 L3 用户 Mac（实机终端与本地编译备选）

| 项目 | 基线 |
|---|---|
| 操作系统 | macOS 12.7.6 |
| CPU 架构 | Intel x86_64 |
| Shell | `zsh` |
| 新开发与测试工作区 | `$HOME/HomeAssistant-local-test` |
| 历史工作区 | `$HOME/HomeAssistant`，保留旧分支和历史未跟踪文件，不作为新任务默认工作区 |
| 系统 Python（实机驱动脚本基线） | `python3` 3.9，驱动脚本只能使用标准库 |
| 开发 Python 虚拟环境 | Python 3.11.9，`$HOME/.venvs/greenhouse-homeassistant-dev` |
| 本地统一入口 | `gh-local` |
| ESPHome | 2026.4.3，`$HOME/.local/bin/esphome` |
| ESPHome 构建缓存 | `$HOME/.cache/esphome-greenhouse` |
| PlatformIO 缓存 | `$HOME/.platformio` |
| Docker | 不作为受支持测试能力使用 |

Mac 保留的职责：

- 访问局域网中的备用 T1、生产 T1（须授权）和实板；
- USB 串口烧录与实板观察；
- 在 L1 不可用或需要复核时，作为本地测试与编译的备选环境（`gh-local`）。

## 3. AI 必须先做的任务分类

每个任务开始时先分为以下四类，不能默认全部串行推送到 GitHub，也不能默认交给用户 Mac 执行。

### A. L1 立即运行

- Ruff、格式和静态检查；
- pytest 单元测试和合同测试；
- 公共仓库安全扫描；
- YAML、JSON 和 schema 校验；
- ESPHome `config`；
- 纯 Python 工具、生成器、manifest 和离线检查；
- 实机驱动脚本的离线单元测试（模拟 SSH/远端）；
- 不需要真实 Broker、T1 或板卡的故障模型测试。

### B. L1 重型运行，与其他工作并行

- 完整 RC2 固件编译；
- 多个独立 ESPHome 目标编译；
- 较长 pytest 矩阵；
- 大型静态扫描；
- 固件 artifact 生成和校验；
- 镜像仓库已放行时的 Docker 集成预检。

重型任务在后台运行期间，可继续处理不修改相同构建输入的工作。

### C. 必须由 GitHub CI 完成的 required gate

- required checks；
- Ubuntu 干净环境复核；
- Docker Compose、Mosquitto / Dynamic Security 隔离集成、M0/M1/M2 容器垂直链路的正式结论；
- workflow、路径过滤、Runner 和 cache 行为。

L1 的 Docker 预检用于提前发现问题、减少 CI 往返，**不能替代** required gate。

### D. 必须由用户 Mac 实机终端或生产阶段门完成

- ESP32-C6 实板烧录和传感器验证；
- LCD、RS485、Wi-Fi、LoRa 和电源行为；
- 备用 T1 / 生产 T1 只读探测、执行、回滚和提交后审计；
- 真实 Mosquitto、Home Assistant 和 greenhouse-manager 连续性；
- 任何生产凭据、授权或服务变更。

编译通过、模拟测试或 L1 Docker 测试不得表述为实机或生产验收完成。

## 4. 默认开发顺序

```text
确认唯一目标和文件范围
→ L1 从最新目标分支创建独立任务分支
→ L1 运行受影响模块的 focused test
→ L1 运行全量相关测试与公共仓库安全扫描
→ 固件变更在 L1 运行 ESPHome config / 必要编译
→ 需要时在 L1 做 Docker 预检
→ 汇总证据，一次推送并创建或更新 PR
→ GitHub CI 完成干净环境和 required gate
→ 需要实机时，向用户提供一条 Mac 命令（见第 10 节）
→ 用户回传输出，L1 归档结果并推送
```

禁止默认采用：

```text
改一小处 → push → 等 CI → 再改一小处 → 再 push
```

也不得把可在 L1 完成的测试转交给用户 Mac 运行。普通 PR 应尽量在 1～3 次远程推送内闭环。

## 5. 统一入口

### 5.1 L1 云端 VM

环境可能变化（新对话、VM 恢复、依赖异常）时先执行：

```bash
bash "$HOME/env-setup.sh"
```

在仓库根目录运行测试（必须用 `python -m pytest`，使仓库根进入 `sys.path`）：

```bash
TMPDIR=/dev/shm .venv/bin/python -m pytest -q -p no:cacheprovider --basetemp=/dev/shm/pytest-<task> tests/tools
.venv/bin/python tools/check_public_repository_safety.py
```

ESPHome：

```bash
~/.local/bin/esphome config <yaml>
```

### 5.2 L3 Mac（备选）

```bash
gh-local status
gh-local fast
```

`gh-local fast` 覆盖公共仓库安全测试和扫描、greenhouse-manager 与 simulator 的 Ruff 和 pytest、前后 Git 工作区完整性检查。仅在 L1 不可用或需要 Mac 复核时使用。

## 6. 分支与工作区

L1 新开发默认在 VM 仓库目录中，从最新目标分支创建任务分支：

```bash
set -euo pipefail
git fetch origin --prune
git switch -c <branch-name> origin/<target-branch>
```

Mac 实机阶段使用 `$HOME/HomeAssistant-local-test`，只执行 `git fetch` / `git pull` 与驱动命令，不在 Mac 上做开发修改。

规则：

1. detached HEAD 只用于验证，不直接开发；
2. 不对历史工作区执行未经确认的 `reset --hard`、清理或覆盖；
3. 不删除历史日志、未跟踪验收证据或缓存，除非单独确认清理范围；
4. 并行任务不得同时写同一文件、同一接口或同一分支；
5. 需要并行写入时使用独立 worktree、分支和明确文件所有权；
6. L1 是临时工作区：有价值的源码、测试、工具、决策和交接应尽快提交并推送到 GitHub，不得只留在 VM 中。

## 7. 编译

| 变更范围 | 默认动作（L1） |
|---|---|
| 纯文档 | 不编译 |
| Python Manager 或 Simulator | focused pytest + 全量相关测试 |
| YAML 参数或实体定义 | ESPHome `config` |
| external component Python/C++ | ESPHome `config` + 最小目标编译 |
| LCD、传感器、RS485、板级接口 | 完整 RC2 编译 |
| 工具链、ESPHome 或平台版本 | 最小目标 + 完整 RC2 编译 |
| 多个独立固件目标 | 可并行编译，但必须使用独立 build path |

实板烧录需要 USB 连接，由用户在 Mac 上执行；需要时 L1 产出固件 artifact 及 SHA-256，由 Mac 拉取后烧录。

缓存规则：

- 构建目录放在仓库外；
- 不提交 `.esphome`、生成配置或 secret substitution 结果；
- 不因小额清理提示执行 `pio system prune`；
- Mac `$HOME/.platformio` 是已验证工具链缓存，不得默认整体删除；
- 只有磁盘不足或缓存损坏时才制定精确清理方案；
- 不得默认执行 `esphome clean-all` 或删除全部 ESPHome 缓存。

## 8. 临时 secrets

配置或编译使用临时非生产 secrets 时必须：

1. 使用保留测试地址和随机非生产值；
2. 创建前拒绝覆盖现有 `secrets.yaml`；
3. 权限设置为 `0600`；
4. 检查日志未打印临时密码；
5. 结束后通过 trap 或显式步骤删除；
6. 最后确认 Git 工作区没有意外变化；
7. 不使用 T1、真实 Wi-Fi、生产 Broker 或节点长期凭据；
8. 不在 L1 的 `env-setup.sh`、仓库配置或提交中写入任何 secret、token 或内网地址。

## 9. 并行任务拆分

可以并行的条件：

- 输入、文件和接口范围互不冲突；
- 每个工作包有明确完成条件；
- 不依赖另一个尚未冻结的接口结果；
- 不重复执行同一昂贵测试；
- 最终能够通过一个集成 gate 汇总。

推荐示例：

```text
工作包 A：Manager 逻辑和 focused tests（L1）
工作包 B：ESPHome 适配器合同和 config 验证（L1）
工作包 C：协议、文档和 PR 说明（L1）
工作包 D：完整 RC2 编译（L1 后台）
最终：L1 全量测试 + GitHub Full CI + 必要实机 gate（Mac）
```

不得并行：

- 两个任务同时修改同一状态机；
- 一个任务更改 schema，另一个仍按旧 schema 编写 producer；
- 编译运行期间修改相同配置或组件；
- 接口未冻结时并行生成多个生产执行包；
- 任何绕过安全、回滚、授权或实机验证的拆分。

## 10. 给用户 Mac 实机命令的输出合同

只有 D 类任务才要求用户在 Mac 上运行命令。每次应提供：

1. 任务目的；
2. 是否只读、是否修改文件或设备状态；
3. 完整可复制的**单条**命令（或单个命令块）；
4. 仓库、分支和预期提交 SHA；
5. 预期成功标志（如 `RESULT=...PASS`）；
6. 失败时需要返回的最小日志范围；
7. 明确停止条件；
8. 对 secrets、T1 和生产服务的影响。

Mac 命令格式要求：

- 面向 `zsh`，命令块中**不得包含以 `#` 开头的注释行**；
- 拉取代码使用 `git -c http.version=HTTP/1.1 fetch` / `pull`；
- 驱动脚本以系统 `python3`（3.9）运行，只使用标准库；
- 交互式 SSH 密码提示不得设置短超时（不得低于 10 分钟，推荐不限时）；
- 涉及重启或长流程的驱动必须分阶段且可从中间阶段恢复（如 `--start-phase`）；
- 命令应执行依赖和分支 preflight，输出结构化终态，并在结束后检查工作区变化。

## 11. 测试证据

结果至少记录：

- 执行环境（L1 云端 VM / L3 Mac / GitHub CI / 实机）；
- repository SHA；
- 分支名；
- 工作区是否干净；
- Python、ESPHome 和关键工具版本；
- 实际命令或统一入口；
- 通过、失败、跳过的测试数量及已知无关失败的原因；
- 编译目标；
- 固件大小和 SHA-256；
- 临时 secrets 是否删除；
- 尚未执行的 gate。

PR 描述必须区分：

```text
L1 cloud VM passed/pending
GitHub CI passed/pending
Docker integration (required gate) passed/pending
Board/T1 live passed/pending
```

不得把 `pending` 写成 `passed`，不得把 L1 Docker 预检写成 required gate 通过。

## 12. L1 结果与 GitHub CI

- L1 测试通过后再推送；
- L1 编译通过后，CI 可按变更范围决定是否重复完整编译；
- required CI 不得因 L1 通过而跳过；
- CI 失败时先判断环境差异还是代码缺陷；
- 代码缺陷应先在 L1 复现和修复，再推送；
- 不得通过反复 rerun 掩盖失败；
- Docker 相关正式结论以 GitHub CI 为准。

## 13. 实机和生产安全边界

任何提速不得改变：

- 不重放已消费或过期授权；
- 不擅自关闭 anonymous MQTT；
- 不生成、读取或提交生产凭据；
- 不让 L1 云端 VM 连接 T1、实板或用户局域网，不建立隧道、端口转发或反向连接绕过网络边界；
- 不让 Mac 上的测试连接生产 T1，除非属于已授权的实机阶段；
- 不让 CI 修改生产服务；
- 不以模拟、配置验证或编译代替实板；
- 不以本地或 L1 Broker 代替 T1 提交后审计；
- 写操作必须有明确授权、回滚和终态审计；
- 受保护服务和真实节点修改必须遵守 M2 阶段门。

## 14. AI 默认行为

后续 AI 应：

1. 默认在 L1 完成开发、测试和编译，不把可在 L1 完成的工作转交给用户；
2. 修改代码前区分 L1、CI 和实机三层测试；
3. 对可安全并行的工作明确拆分；
4. 新对话、VM 恢复或执行测试/构建前，先确认 `.venv`（及涉及 T1 镜像时的 `linux/arm64` Buildx）已就绪，必要时先运行 `env-setup.sh`；
5. 重型测试或 ARM64 构建在后台运行期间继续不冲突工作；
6. 失败时先定位首个根因，不立即推送试错；
7. 通过后尽量一次推送，并及时把有价值成果与测试证据同步到 GitHub；
8. 明确 Docker required gate、T1 和实板任务不可被 L1 替代；遇到 L1 不可达的物理设备（T1 / ESP32-C6 实板）边界时，必须直接停止在实机边界并转交用户通过 Mac 执行，不得绕过网络边界或硬跑制造假失败；
9. 需要实机时只给用户一条符合第 10 节的命令；
10. 每轮只汇报增量结果、剩余 gate 和是否需要用户操作；
11. 达到完成条件后停止扩展。

## 15. 每任务检查表

### 开始前

- [ ] 已确认唯一目标和文件范围
- [ ] 已确认 L1 的 `.venv`（及必要时的 ARM64 Buildx）已就绪（必要时运行 `env-setup.sh`）
- [ ] 已从最新目标分支创建任务分支
- [ ] 已区分 L1、CI、实机任务；不可达物理目标不硬跑
- [ ] 已识别可并行工作包
- [ ] 已确认安全边界

### 推送前

- [ ] focused test 已通过
- [ ] 全量相关测试与公共仓库安全扫描已通过
- [ ] 固件变更已完成必要 config/compile
- [ ] 临时 secrets 已删除
- [ ] 工作区状态符合预期
- [ ] 证据已记录（含执行环境）
- [ ] PR 已明确剩余 Docker/CI/Live gate

### 阶段结束

- [ ] GitHub required gate 状态明确
- [ ] 实板/T1 pending 或结果明确
- [ ] 实机输出已归档到 GitHub
- [ ] 未误报验收状态
- [ ] 缓存未被无必要清理
- [ ] 下一步不依赖隐含上下文

## 16. 与其他规则的关系

本规则补充 `docs/skills/greenhouse-github-development-efficiency/SKILL.md`，重点定义执行环境分层（云端 VM、GitHub、用户 Mac、实机）、任务拆分和并行执行方法。

优先级：

1. 系统、开发者和用户明确指令；
2. 生产安全、授权、回滚和凭据隔离规则；
3. 根目录 `AGENTS.md`；
4. 项目开发效率 Skill；
5. 本规则；
6. 单个任务中的临时便利做法。

本规则不构成生产授权，也不允许 AI 自动执行 T1、Broker、Home Assistant、greenhouse-manager 或真实节点写操作。
