# PR #12 · S1-06 绑定盘可见挂载

2026-12-02（新加坡时间）。源码 `63049cc94f422076998a61306659ed90329f304d`，tree `2d5572771e9b3e2fff64feb2b688a4171f91af45`。续接草稿 PR 基线 `bd03366e7e4c7fd5dec1758fa7eec9c98e8e7a28`，该基线 27 个工作流通过、2 个按条件跳过。

状态 /4 增加 `bound_media_mounts`。宿主从识别出的绑定盘及其列出的子设备号出发，查询可见进程的挂载命名空间。只输出匹配挂载、当次未见匹配或未知。匹配包括同盘其它分区。命名空间变化、超时和挂载表不完整会保守降级。用户可从 HA Update 属性和宿主只读命令获取结果，旧协议和旧控制入口沿用既有行为。未打开块设备或读取介质文件。[状态合同](../../development/N3W_T1_OTA_V1_4_1_S1_06_READ_ONLY_STATUS_CONTRACT.md)

## 本地验证 · EV-20261202-026

- 113 项定向测试通过。覆盖其它命名空间的同盘分区挂载、无匹配挂载、缺失及畸形表、命名空间变化、超时、旧协议回退及拒绝伪造的可拔状态。对比账本字节及输出脱敏。测试还覆盖持有事务锁时状态查询可读。
- Manager 全量回归 1559 项通过、1 项跳过。Manager A-to-B、HA target-binding 源码测试及独立 HA 工件合同共 29 个测试文件，695 项通过、1 项跳过。冻结 HA 归档由精确 CI 提供。本地 Compose config 测试仅在测试进程内映射客户端路径。
- Manager Ruff、Python 语法检查、公共仓库安全、CI 策略及证据台账通过。精确源码恢复包 manifest SHA-256 为 `43a6d2d93b5d14562dcd67e399d2ee9b00d874b67f792219ef957b29dcce913b`，PYZ SHA-256 为 `e559bfbfd6fefb73d6f9116d345159a76bcfa9625471493ee838c1236cd84978`。隔离进程以合成设备清单与 mountinfo 验证 `--product-status-with-mounts`。

整盘可拔停止证据 EV-20261202-024 继续适用。未见挂载不能提供外部挂载归属、未采样命名空间的卸载、后续无读写者或真实可拔盘证据，终态仍为 `EJECT_NOT_VERIFIED`。未访问实际 T1、板卡、USB 或生产环境，未合并或发布。[原停止证据](20261202-S1-06-scoped-recovery-unmount.md)

## GitHub Actions · EV-20261202-027

验证 head `e0e8e79f7eca43266faca9bc4dfeea52e3f64e91`，tree `75a987a455bec0ff7c990b2d45c144c14b1e075e`。与源码提交之间的差异为本记录和证据台账。该 head 的 27 个工作流通过、2 个按条件跳过，全部结束。

| 验证 | 作业结论与工件 |
| --- | --- |
| [greenhouse-manager CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46823414662) | scope `143262455132` 与 test `143262526877` 通过，跨语言固件作业按改动范围跳过。 |
| [HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46823414721) | source `143262456203` 与 exact-binding `143262883777` 通过。恢复包工件 `15576472799`，SHA-256 `1cee7d9c3ae1d5d13bc1dc4f46415fc0c9fab97f1a6949c7fc89297291251436`。 |
| [Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46823414592) | source `143262455453`、KF-144 `143262851768`、exact-manager-slice `143262851978` 与 pre-U1 simulation `143264351566` 通过。KF-144 工件 `15577345702`，SHA-256 `e068cdb4b0ef13a7fd2faee18f8b0e081b3b890ba885cca21ec7d97c1e55476d`。旧目标 slice `15576372063`，SHA-256 `73c90b399e458739ef09c1017989257439159651147a0561721676fbe636a246`。 |
| [隔离 MQTT](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46823414814) | isolated-runtime `143262456549` 通过。 |
| [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46823414538) | source `143262455045` 通过。exact-artifact `143262650998` 按冻结目标条件跳过。 |
| [H0/H1](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46823414757) | focused-contract `143262457386` 通过。 |

[公共仓库安全](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46823414696)、[当前权威](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46823414474)和[快速源码与精确闭环](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46823414753)通过。
