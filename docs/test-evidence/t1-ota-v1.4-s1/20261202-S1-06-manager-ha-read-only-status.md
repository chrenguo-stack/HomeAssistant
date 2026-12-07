# PR #12 · S1-06 Manager 与 HA Update 只读状态

2026-12-02（新加坡时间）。源码提交 `b584ccf6fc55cb6efaf5085ee2c4afdf2e912737`，tree `4f37dc8a6f43be4cbd38839a498e62092aee11ba`，续接草稿 PR 基线 `f60feb1d31aff0e2c012376ce8fc35728c00dbb4`。该基线 26 个 GitHub 工作流通过，2 个按条件跳过。

Manager 沿用现有 Unix 套接字读取并验证三组件状态，再通过现有 HA Update JSON 属性主题发布 `product_ota_status` 和 UTC `observed_at`。旧宿主、读取失败或无效响应触发保留属性清空。宿主账本不可用时，合法响应仍提供可独立观测的容器信息。旧 HA 状态、发现主题与控制行为沿用原有路径。保留消息代表带采样时间的快照，停机时仍可通过宿主命令查询。[状态合同](../../development/N3W_T1_OTA_V1_4_1_S1_06_READ_ONLY_STATUS_CONTRACT.md)

## 本地验证 · EV-20261202-017

- 定向测试 80 项通过。实际本机 Unix 套接字测试验证宿主和 Manager 使用相同 schema，读取不改变 HA 事务账本。模拟 MQTT 测试验证三组件属性、清空旧快照、HA 命令与发现保持兼容、读取不生成控制 intent。
- Manager 全量回归 1549 项通过，1 项跳过。首次运行使用相对 Python 模块路径，3 个在子目录运行的 CLI 参数测试无法导入依赖。复跑从 Manager 工作目录使用绝对源码路径，三项通过，源码保持一致。CLI 测试只检查帮助文本和缺失参数的拒绝。
- Manager Ruff、仓库安全扫描、证据台账验证、CI 策略校验与 Git 差异检查通过。

验证使用本地隔离进程、临时账本与模拟 MQTT，范围到 HA Update 属性发布。真实 HA 界面呈现、历史终态归档回读、USB 在位与卸载，以及统一检查、准备和安装仍待验证或实现。未访问物理 T1、板卡、USB 或生产环境，未合并或发布。

## GitHub Actions · EV-20261202-018

PR 验证 head `6cb7cd97e1db0884f2a83ec4f1017979bf6f6ba6`，tree `0b460b7e41c64fc09dae70e0ef2f8b1ff2a327ac`。与源码提交之间的差异仅为验证说明和证据台账。该 head 共 27 个工作流通过、2 个按条件跳过，全部结束。

| 验证 | 作业结论与工件 |
| --- | --- |
| [greenhouse-manager CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46783281976) | scope `143126697403`、test `143126769113` 通过。跨语言固件作业按改动范围跳过。 |
| [HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46783281865) | source `143126697214`、exact-binding `143127187303` 通过。恢复包工件 `15558606099`，SHA-256 `cb5071b893aa2592b2c85b4ac72707594d74851dd70ec4b68a5b21381a7051f9`。 |
| [Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46783282006) | source `143126697538`、KF-144 `143127179839`、exact-manager-slice `143127179827` 与 pre-U1 simulation `143129003408` 通过。KF-144 工件 `15558900581`，SHA-256 `60b371b6a38cd5a707030cb4fb0dca22650ba90eb9ce374958d6fb34714a1a81`。旧目标 slice `15558851260`，SHA-256 `e18ec067df2202026c08c8929bca488c2b40a0b9fe7b9227ce2f48ae9b90d7ea`。 |
| [隔离 MQTT](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46783282062) | isolated-runtime `143126697580` 通过，继续覆盖正式收数及探针非干扰。 |
| [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46783281789) | source `143126696567` 通过，exact-artifact `143126876328` 按冻结目标条件跳过。 |
| [H0/H1](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46783281884) | focused-contract `143126697646` 通过。 |

[公共仓库安全](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46783281774)、[当前权威](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46783281995)及[快速源码与精确闭环](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46783282059)也通过。本轮本地仅对仓库清单执行当前权威校验，15 项源码回归通过。

本次关闭 Manager 与 HA Update 只读状态的小步。S1-06 继续，S1-07 待开始。
