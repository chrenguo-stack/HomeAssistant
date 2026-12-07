# PR #12 · S1-05 Broker B4 前代恢复修复

日期 2026-12-02（新加坡时间）。修复源码 `d968888173092e1e4dd06ec4214fbb818ec9f1fc`，tree `5c104dc9d68fb65b94af280912058d074349d85d`。对应阻塞 [EV-20261202-008](20261202-S1-01-to-S1-05-resume-review.md)。

B4 表示 INSTALL 已接受、升级尚未停服。恢复执行器把已接受事务持久化为 B9 前代补验，复用精确 Broker 镜像、两个同伴的运行身份、数据目录、健康和监控证据检查。运行中的前代继续服务。已停止时依照既有启动许可校验精确前代后启动。账本转换拒绝 B4 直接写 B10B，历史终态仍可读取。

## 本地证据

- 两个同引用、不同镜像 ID 的漂移样本报告 `PROVEN_FAIL` 并留在 B9。HA 503、读状态失败及缺少监控证据报告 `EVIDENCE_UNAVAILABLE`。重建执行器持续补验，恢复精确证据后写入 B10B。观察到运行中的前代期间没有停服、启动或恢复数据；数据与已消费授权摘要保持。
- 自然收据优先。只有先前资格为等效自检且自然收据缺失时调用一次等效自检。身份漂移及整体健康缺证时没有启动自检。无漂移的运行中对照和已停止前代通过。定向回归包含 10 项通过。
- Debian 13 云端干净 checkout，Python 3.12、pytest 8.4.2、umask 022。Manager 和 HA 两条工作流的源级测试清单，加 Broker 兼容及 HA 工件 CI 合同，共 30 个文件，660 通过、1 个冻结 HA 归档用例本地跳过。Compose 文件渲染在测试进程内把 `/usr/bin/docker compose … config` 映射到已安装的 Docker 路径，只运行 config。初跑 5 个冻结历史执行包用例在未提交工作区触发 `tracked_worktree_dirty`，提交后在干净工作树复跑通过。
- 仓库安全扫描、CI 策略与改动 Python 的静态检查通过。按精确源码构建的本地恢复包可启动 `--help`，并返回 `MANAGER_RECOVERY_GUARD_V2`。安装 manifest SHA-256 `d777ba36ccc6874716ea80e5a721ef134cc2aa091d58edbe7b8959e9be5c7c9d`，PYZ SHA-256 `dc61a9461712dbeee85c86fe87f99998dcda950df629e855509f3a82889b8a72`。本地结果为 EV-20261202-009。

范围为源码、临时合成宿主、包构建及隔离 CI。物理 T1、板卡、USB、真实重启及断电、生产、合并和发布均未执行。

## 精确 CI

验证 head `c02ec3d469d33374ad4e3e46ccc2515a0d036c92`，tree `947c94755b976e68f9f77752c3c0f1a55c34b603`。相对本地通过的 `d96888817` 只有本报告和台账，产品、测试、workflow 和打包输入完全一致。

| 验证 | 作业结论与工件 |
| --- | --- |
| [Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46767237905) | source `143071094518`、KF-144 `143071881958`、exact-manager-slice `143071882425`、pre-U1 simulation `143072846982` 均通过。KF-144 工件 `15551285399` / SHA-256 `2c468e2510dddb69beac8570da2b14e54dfadcddb52414bf015ff2991ea36839`，旧目标 slice `15550654853` / SHA-256 `0f9e772de2adc9b8d61652d86f2a3192fb9704b370b0041424b7280cc624f120`。 |
| [HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46767240002) | source `143071102589` 和 exact-binding `143071702040` 通过，后者实际验证冻结归档。HA recovery 工件 `15549627686` / SHA-256 `2e83e3b52b3803e2cb05372a2bb03a9bcab607a78823b75eb67e0420a1d353d1`。 |
| [隔离 MQTT](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46767237641) | isolated-runtime `143071091579` 通过，以此 head 打包的探针验证正式收数非干扰。 |
| [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46767237221) | source `143071091551` 通过。exact-artifact `143071225676` 因冻结目标而跳过。 |

当前权威、Public Repository Safety、Fast Source / Exact Closure、部署门禁和 Broker 入口检查均通过。已知的 [H0/H1 评审包失败](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46767237156) 在 `143071089680` 再次出现在评审包生成步骤，源码和隔离测试步骤均通过。该步骤在此前复核已确认不属于 S1 进场依赖。保留该失败。CI 与工件证据为 EV-20261202-010。

## S1-05 出口复核

**PASS。** 从 B4 账本起点跟踪接受检查、持久 B9、已运行服务的精确前代核对、暂缺补验以及 B10B 原子终态。Broker 与 Manager 同引用不同内容的两个旧阻塞样本均通过回归，故障发生期间留在 B9。保留 B5/B6 停服后回滚、B8 新版验收和已提交事务语义。启动与定时分派仍通过旧的宿主打包入口。结合 EV-20261202-009 的源级通过、EV-20261202-010 的精确包及隔离证据，关闭 EV-20261202-008。前四项复核适用的源、配置和证据范围未被这笔改动推翻，S1-06 可以进入。出口证据为 EV-20261202-011。
