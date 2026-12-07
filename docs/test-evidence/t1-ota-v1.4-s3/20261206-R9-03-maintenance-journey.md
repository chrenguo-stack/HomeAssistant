# R9-03 · OTA 升级前告知与恢复结果

2026-12-06（新加坡时间）。按用户批准的本轮范围，从现有 HA 设备页提供升级前维护提示，宿主独立执行，服务恢复后在「系统更新状态」显示终态和实际运行版本。独立「OTA 进程状态页」作为历史原型保留。测试源码 `dc1b3bde17ffb7f15f0695194b0e40afe0f16498` / tree `013257231a8fa963a601e34c48089100c2abd998` / Manager 子树 `6f04e218906cc876c73b3a224a1bfcd6234f89f5`。 [本轮冻结门禁](../../development/N3W_T1_OTA_V1_4_1_R9_03_FREEZE_CHECKLIST_20261205.md)

## 本地证据

- Manager 聚焦测试 54 项通过。统一测试环境的虚拟环境 PATH 和 `umask 022` 后，全量回归 1,580 项通过、1 项跳过。变更模块 Ruff 通过。直接运行的首轮全量测试命中两个权限断言和三个子进程导入断言，现有环境修正也适用于本轮。
- Chromium 连到隔离运行的真实 Home Assistant 2026.10.4 和 Mosquitto，通过 Manager 当前源码和冻结 Updater 0.2.0 实际 Unix IPC 连接。点击 Manager 前出现保电与结果查看提示，一次点击交给宿主，提交后 HA 显示「升级成功」和夹具观察到的版本。
- 从 HA 设备页发起一次 HA 准备和一次安装。安装请求前看到了 HA 可能暂时打不开、保持供电与 U 盘、一次点击和返回入口的提示。冻结 worker 在隔离恢复夹具模拟新版数据验收失败，实际执行数据保存和恢复路径，写入 `U13B_ROLLED_BACK`、恢复步骤 `PUBLISHED`。
- 在同一实验场景中停止 HA、确认 HTTP 已不可达、再启动 HA。重开 T1 设备页后显示「Home Assistant 升级失败，已恢复升级前的版本」及 `2026.10.0-0c73235a`。总计三次真实 MQTT 点击对应三次 IPC 提交。状态读回维持宿主账本不变。
- 冻结 Updater PYZ 摘要为 `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05`。设备身份、USB 枚举、镜像切换与隔离目标版本来自 R9-02 夹具。页面、MQTT、签名校验、IPC、恢复 worker 和 HA 进程重启实际运行。本轮本地测试覆盖产品源码和用户路径，备用 T1、正式签名及候选镜像实机切换仍需对应范围的验证。

## ARM64 工件

原生 ARM64 构建执行 CLI、依赖校验、Ruff 和全量回归，1,580 项通过、1 项跳过。工件 `15944516210` 绑定精确源码及固定基础镜像。第二个独立 Runner 重新下载原始 ZIP，核对 SHA-256 和 CRC，解出并复算 TAR，重新装载核对容器镜像身份，再从实际镜像读取升级提醒和运行 CLI。两项作业均通过。 [镜像构建](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47547284440/job/145758647205) · [独立回验](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47547493619/job/145759317465) · [工件绑定](artifacts/r9-03-maintenance/manager-arm64-binding.json)

## 复跑与交接

复跑入口接受现有 HA、Chromium 和冻结工件路径，复用固定提交 `43735060eec716350262ed2847f65beea7b08d33` 的隔离回退夹具。临时凭据及详细日志留在隔离运行目录。 [浏览器复跑入口](artifacts/r9-03-maintenance/run-browser.sh)

备用 T1 已有 Manager 的首次升级前，由操作员提供同一份维护说明。HA 恢复后从 T1 设备页查询实际结果。正式冻结仍取决于新 Manager 工件、已批准的迁移范围、目标机当前前代与通道读回及受控正式签名。等待窗口按代表性实测确定。

归档入口复跑通过。回滚终态与重启后读回的事务 ID 相同，宿主记录逐项一致。 [脱敏事件](artifacts/r9-03-maintenance/browser-events.jsonl)

`TEST_EVIDENCE_IDS=EV-20261206-005,EV-20261206-006,EV-20261206-007,EV-20261206-008`
