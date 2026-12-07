# UOTA-03 · 候选接管与独立回退

2026-12-04（新加坡时间）。S2 v1.2 的 UOTA-03 通过源码与隔离验收，UOTA-04 可进入。源码 `e64d6767e8c71f1c363ab1bed127f261440698fa`，tree `442f2e7718eb811d1f728f2dc4eace1973d9ed9c`。 [执行计划](../../development/N3W_T1_UPDATER_SIGNED_SELF_UPDATE_S2_STAGE_EXECUTION_PLAN_20261204.md#uota-03--空闲准入自检原子切换与自动回退) · [三项准入条件](20261204-UOTA-03-trial-arming-constraints.md)

## 出口核对

| 条件 | 实现与验收 |
| --- | --- |
| 空闲与授权 | 共享宿主锁核对四份业务账本和待办意图。登记过的 R10 维护目录使用既有的独立锁，一并阻止活跃、未解除的 `BLOCKED` 和损坏的记录。部署底座存在而激活记录缺失时，新业务写入被拒绝。独立公钥、严格 13 文件白名单及持久水位回归通过。 |
| 候选与旧账本 | 受信固定入口认领一次 `TRIAL`。候选必须通过字节、两个 Manager 能力、三个启动守卫和旧业务状态核对。三个守卫的固定入口在试运行期间仍路由到已验证前代。候选只有一次获得试接管 IPC 的机会，重复请求被拒绝。 |
| IPC 与提交 | 上线证据绑定服务 MainPID、进程启动时间、解释器、精确槽位路径、继承的 Unix 监听 socket，并以 Manager UID 读取旧版状态协议。独立入口确认同一进程后才发布 `COMMITTED`。 |
| 回退 | 独立入口可在候选文件丢失、启动失败或提交前中断后重启前代 IPC。旧槽位继续保留。必须收到前代健康与 IPC 接管证据才写 `ROLLED_BACK`。前代无法确认时保留 `RESTORING`，业务写入继续受阻。提交中断即使已经写入候选的安装身份，也能恢复前代身份并保留较高水位。 |
| 业务账本 | 隔离系统内的旧 Manager `ROLLED_BACK` 账本和前代 PYZ 在成功与回退路径均逐字节一致。旧版 Manager 状态仍显示 `ROLLED_BACK`。 |

隔离运行使用精确前代 `a69df434ad706eabfb69784292d391d8ff76eb8f` 的 PYZ（`7108e9b7c6a7017d38f18e1cc9645f9fd5d26bf83b8081e585253043fe606663`）。在断网容器中使用测试适配器代替 systemd D-Bus 执行层，独立启动器、两个 PYZ、Unix socket、PID/FD 核对、UID 降权和旧状态回执使用实际进程和内核接口。四例通过，包括候选提交并拒绝再次认领、候选文件缺失、写过候选安装身份后模拟中断、和损坏维护账本拒绝。两个独立恢复单元和现有 IPC service/socket 另经 `systemd-analyze verify`，其中 Docker 依赖为语法检查占位单元。 [隔离复现脚本](../../../experiments/n3w_t1_updater/verify_activation.py)

## 精确绑定

两个包各从上述提交构建两次，同类文件均逐字节一致。普通包有 13 个载荷文件和清单，非 PYZ 的 12 个文件与精确前代比对一致。

| 工件 | SHA-256 |
| --- | --- |
| 普通恢复 manifest | `621295ed4d4564e90938c5f5e5628831d6c3e63d5e5ae9ca24391927717886dc` |
| 候选 PYZ | `19d966ed11d0a9a2b18b7b42022e8a0c9b044c867d9b576628a34e2a6477bdbf` |
| 独立底座 manifest | `c86e6ced9f8f1365b756e3e4edd3c8a9113821a6c73ab9a9b4524bcd137fb8e2` |
| 固定入口 PYZ | `cf8cae41d195eeab39c5233a290b720f62da2ac5dffe6bac30c50f06e9870c3e` |
| 独立恢复 service | `e7fb65249a61f28995fe920e60d9088af86d939892b6cbaaf2af6fd0ccbea0aa` |
| 独立恢复 timer | `5227c20afc19dff89664d10bc01136d1a51d1770b919002cda264a06f8e2b4b4` |
| 隔离复现脚本 | `5a4472cf4470bda37ea9f4d6dd59c9e9d59cdf20ce4f024ba922934b9efd6458` |

三组定向回归分别通过 174、214、42 项，共 430 项。其中签名组另有一项依赖冻结 HA 工件，由专用精确工件作业提供。本轮测试初次遇到云实例 `0077` 掩码、Docker CLI 路径差异和容器存储耗尽。分别以测试进程 `022` 掩码、只映射只读 Compose 渲染的 CLI 路径，以及清理可重建的旧测试夹具并串行运行容器后复测。

UOTA-04 继续扩展中断与坏包矩阵。UOTA-05 执行精确 CI 与复核。备用 T1 的首次底座安装、实际开机和定时触发、实际断电与实机验收按 UOTA-06 执行。

`TEST_EVIDENCE_IDS=EV-20261204-053,EV-20261204-054`
