# UOTA-03 · 独立前代选择与初步准入验证

2026-12-04（新加坡时间）。UOTA-01 设计先在 `73e283b12e975865ad6ea94cab45ec4a65fd02aa` 冻结并推送，再实施 UOTA-03 的独立启动器与业务写入的双向准入首段。此轮验证候选无法启动时的本地独立恢复边界。源码 `02cb849c4cfae9df66f3698d7be5c315728bdf26`，tree `445e0f5feab7d1a55aa564bd5e36fb6caab0d049`。 [UOTA-01 设计冻结](../../development/N3W_T1_UPDATER_SELF_UPDATE_UOTA_01_DESIGN_20261204.md)

## 已验证行为

- 独立启动器仅使用 Python 标准库，从受保护的激活记录选择、复算并运行前代槽位。隔离用例以缺失的候选和上一轮开机身份构造未完成试运行，新进程实际执行了前代 PYZ。到期或收到受信恢复请求时同样进入 `RESTORING`。重复恢复保持同一记录及授权摘要。前代字节不匹配时拒绝运行并保留恢复责任。 [独立启动器](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/02cb849c4cfae9df66f3698d7be5c315728bdf26/tools/n3w_t1_core_updater_bootstrap.py)
- 新增 `check-updater-release --require-idle`。在共享宿主锁内核对业务账本和 Manager/Broker 排队意图，再验签；结果只报告本轮检查。HA 的 PREPARE/INSTALL、Manager/Broker 产品意图提交与刷新，以及共享账本的空闲准入，都会检查持久 Updater 事务。损坏记录继续拒绝新写入。现有账本的只读快照不依赖该准入。 [共享锁准入](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/02cb849c4cfae9df66f3698d7be5c315728bdf26/tools/n3w_t1_core_updater_v2_state.py)
- 早期测试组出现 7 项通过、1 项失败，失败来自测试用例用位置参数实例化只接受关键字参数的 HA IPC 执行器。修正测试调用后，初步用例 8 项通过。 [测试源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/02cb849c4cfae9df66f3698d7be5c315728bdf26/tests/tools/test_n3w_t1_core_updater_bootstrap.py)

## 回归与精确构建

| 检查 | 结果 |
| --- | --- |
| 独立启动、签名包、HA IPC | 104 项通过 |
| 现有单组件签名合同 | 97 项通过 |
| Manager 与共享事务 | 78 项通过 |
| 恢复安装器 | 42 项通过。沿用已归档的 Compose 测试进程局部 Docker 路径适配 |
| 本地精确构建两次 | 输出逐字节一致。恢复 manifest SHA-256 `2bd0b3c7fa17c3d12d3042b280e79f5dc2d9f5b40456cd85751525a4a79da9a0`，PYZ SHA-256 `e40799307876fac81d90fcb117cdd261b36dae778dc7de0d0fdd5f198120a6d6`。独立 Python 可加载新增参数，原 Manager 新版验收能力查询通过 |

UOTA-03 仍在进行。独立启动器实际安装、独立开机/定时入口、完整维护责任核对、签名候选试运行切换、IPC 实际接管和确认前代健康的终态仍待接入。本轮恢复模块保留 `RESTORING`，未把运行一次前代样本视为健康终态。模型中的重启由新进程与不同开机身份模拟。备用 T1 实装、签名与实际断电依计划保留。

`TEST_EVIDENCE_IDS=EV-20261204-048,EV-20261204-049`
