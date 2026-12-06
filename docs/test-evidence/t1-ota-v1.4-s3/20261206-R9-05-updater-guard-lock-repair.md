# R9-05 · Updater 固定入口恢复锁修复

2026-12-06（新加坡时间），用户确认独立进行源码修复与隔离验证。实机部署仍需独立授权。R9-05 在登记 Manager 序号 `6` 前停止，现场 Updater `0.2.0` 的固定入口在业务目录锁已由父进程占用时无法完成能力检查。原冻结工件在隔离环境复现了该冲突。 [原现场回执与复现](20261206-R9-05-spare-manager-normal-trial.md#当前阻塞updater-恢复检查与业务事务争用同一把锁)

## 修复范围

固定入口正常尝试获取现有目录锁。仅在锁已占用且命令属于现有的恢复能力或服务启动检查时，使用受保护的终态记录核对已接纳槽位。验证安装记录和 PYZ 摘要后复读记录确认一致，然后执行原检查。遇到 Updater 非终态、未完成的首次迁移、记录变化或槽位摘要不符时停止。其他命令继续走原有加锁和恢复流程。Manager 目标与回滚启动仍需匹配运行绑定并消费原有一次性启动许可。 [修复源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/d9780d30e128bb0cfbd7258f1c3147d450fc92f3/tools/n3w_t1_core_updater_bootstrap.py)

| 候选绑定 | 值 |
| --- | --- |
| 源码 | `d9780d30e128bb0cfbd7258f1c3147d450fc92f3` |
| 固定入口 PYZ SHA-256 | `5d021fdcde835d8e24cff667c3cf9a25245f81c3c60d62f4f87c36430f4fdf47` |
| 配套安装清单 SHA-256 | `a352a356d7afb8f227f2e210b6a93d0689d0da86c439b870c779e81875dd8179` |
| 核对过的 `0.2.0` 槽位 | `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05` |

候选只改变独立启动器包中的入口代码和配套清单。已与原工件核对恢复 service、timer 及启动器内维护事务模块的字节。现场更换必须同时维护 `updater-bootstrap.json` 中的包绑定，以便后续 Updater 自更新继续核对固定入口。

## 隔离验证

本地 224 项相关回归通过。独立 GitHub Linux Runner 的 266 项 Updater 和恢复契约回归通过。Runner 以精确源码重复构建固定入口，随后由真实 systemd 255 为临时服务执行 `ExecCondition`。夹具使用原 Manager 启动许可代码和模拟的容器镜像身份，临时服务以写入验收标记证明 `ExecStart` 是否获准执行。 [独立验证作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47662251158/job/146122202832) · [结果 JSON](artifacts/r9-03-signing/r9-05-updater-guard-lock-repair-systemd.json)

| 持有业务锁时的条件 | systemd 结果 |
| --- | --- |
| 原固定入口，Manager 目标许可有效 | 启动跳过，许可未消费 |
| 修复入口，目标镜像与许可相符 | 执行 `ExecStart`，一次性许可已消费 |
| 修复入口，回滚镜像与已发布的恢复结果相符 | 执行 `ExecStart`，一次性许可已消费 |
| 修复入口，缺少许可、镜像身份不符或 Updater 正在试运行 | 启动跳过 |

Runner 登记的 ZIP 工件为 `15992936516`，摘要为 `e1333c73533c0b425bebe0e1a20e29eca6b11e7aebd768eaf8f23f5641636de0`。Cloud 的归档回下载失败，已通过 Runner 正式作业记录核对入口 SHA-256，与本地从同一源码重建的候选一致。早期 CI 试跑修正了验收夹具的 Python 和 systemd 跳过态断言，最终作业验证同一修复源码。 [最终 Runner 工件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47662251158/artifacts/15992936516)

## 下一步任务计划

下一步需独立批准在同一台备用 T1 受控更换固定入口及相应保护清单。现场操作前复核实际设备、旧启动器、已接纳 Updater 槽位、事务空闲和恢复服务绑定。先保全旧文件并验证具备恢复原绑定的路径，再核对新旧工件摘要和安装读回。备用机通过恢复保护现场复核后，再决定恢复 R9-05 的原单组件正常升级范围。签名到期时按通道要求复核发布序号与新签名。

`TEST_EVIDENCE_IDS=EV-20261206-039,EV-20261206-040`
