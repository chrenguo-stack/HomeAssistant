# PR #12 · S1-06 恢复临时卸载与整盘可拔证据

2026-12-02（上海时间）。源码 `c690d3237ee3b96471dedaf90f81bced685fbdb1`，tree `73e17d4f627782592c478f1c67502b8612a94082`。续接草稿 PR 基线 `3d64e636c359b16711495e3531f2da6947550dff`，该基线 27 个工作流通过、2 个按条件跳过。

## 已验证范围 · EV-20261202-023

隔离恢复服务创建自己的临时只读挂载，读恢复材料前从内核挂载表核对挂载 ID、设备号、文件系统与只读选项。退出时在同一 OTA 事务锁下重核挂载身份，执行普通卸载，再确认目标及挂载 ID 从本命名空间的挂载表消失。宿主共享命名空间的手工回退在原盘未挂载时返回等待介质，由隔离的定时服务接手。已有外部挂载的恢复路径继续沿用已有入口。[状态合同](../../development/N3W_T1_OTA_V1_4_1_S1_06_READ_ONLY_STATUS_CONTRACT.md)

- 8 个定向用例通过。错误设备、挂载替换、移位、卸载失败及卸载后读数失败均进入保守分支。模拟了卸载期间另一个事务抢锁及卸载失败前已持久化回滚。复跑保留终态，不重复恢复。
- 去重后的 Manager A-to-B 与 HA target-binding 源码步骤加 HA 精确工件合同，共 29 个测试文件，688 项通过、1 项跳过。冻结 HA 归档由精确 CI 提供。本地 Compose config 测试仅在测试进程内映射客户端路径。
- Python 语法检查、公共仓库安全、证据台账验证、CI 策略和 Git 差异检查通过。精确源码恢复包 manifest SHA-256 为 `cd39b2c75766d206b6d77731f82ff908d88e24bf045418822cdb13c66e4f72e7`，PYZ SHA-256 为 `087a1ed827ba34e686ea6b38cdef14c50d514653aac06c8e7588cc679ef0c1f2`。隔离进程以合成设备、挂载表和挂载命令验证包内路径。
- 用本地 `findmnt --tab-file` 读取合成 mountinfo，确认命令输出的 JSON 包含挂载 ID、目标、设备号、文件系统根及只读选项。

## 整盘可拔停止证据 · EV-20261202-024

- `prepare_requested()` 和 `install_requested()` 复用按 UUID 找到的外部现用挂载，`_original_mountpoint()` 只确认该视图里能找到唯一挂载路径。它们没有记录外部挂载归属或卸载授权。[准备](../../../tools/n3w_t1_core_updater_ha_recovery_startup.py#L490) · [安装](../../../tools/n3w_t1_core_updater_ha_recovery_startup.py#L609) · [挂载发现](../../../tools/n3w_t1_core_updater_ha_recovery_startup.py#L1367)
- `PrivateMounts=yes` 的定时服务与本次挂载表读数只证明该进程自己创建的挂载已清理。缺少其他挂载视图、同一设备的其它使用者及后续读写停止的证据。[定时服务](../../../infra/n3w-t1/systemd/n3w-t1-ha-recovery-retry.service) · [临时挂载入口](../../../tools/n3w_t1_core_updater_ha_recovery_startup.py#L1421)
- 停在 S1-06 整盘可拔取证。保留 `EJECT_NOT_VERIFIED`，继续要求与事务和原盘绑定的独立卸载及无后续读写证据。本轮范围为模拟条件，未访问物理 T1、板卡、USB 或生产环境，未合并或发布。[只读状态](../../../tools/n3w_t1_core_updater_product_status.py#L24)

## GitHub Actions · EV-20261202-025

验证 head `cd6746e3744ebc751701d5b09734c0178fef555b`，tree `2fdd97ee9c3b8fedb6c933f12280db16da9b925d`。与源码提交之间的差异为本记录和证据台账。该 head 共 27 个工作流通过、2 个按条件跳过，已全部结束。

| 验证 | 作业结论与工件 |
| --- | --- |
| [HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46820590956) | source `143253023521` 与 exact-binding `143253515581` 通过。恢复包工件 `15575971943`，SHA-256 `3f4c386577b7ef9ec68c388f1f64fa8dd6d4e1767883010ebf2a95dc38d45c92`。 |
| [Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46820590763) | source `143253022901`、KF-144 `143253474475`、exact-manager-slice `143253474465` 与 pre-U1 simulation `143253726931` 通过。KF-144 工件 `15575603069`，SHA-256 `6dadf1a05c456ccff60f2d84de71c3314ff2fa2272de07c6fc7c2255467f946b`。旧目标 slice `15574943276`，SHA-256 `6917b27340651bb8218fbbe65a2fcc511ad3860c7571c04f97a83e26d7a72972`。 |
| [隔离 MQTT](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46820590744) | isolated-runtime `143253022978` 通过。 |
| [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46820590959) | source `143253023451` 通过。exact-artifact `143253122817` 按冻结目标条件跳过。 |
| [H0/H1](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46820590866) | focused-contract `143253026690` 通过。 |

[公共仓库安全](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46820590926)、[当前权威](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46820591201)与[快速源码及精确闭环](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46820590936)通过。整盘可拔的停止证据继续有效。
