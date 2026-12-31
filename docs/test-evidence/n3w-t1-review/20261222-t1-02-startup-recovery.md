> **历史复核与审议原文** · [V2.0 定稿与编号对照](REMEDIATION.md)优先。下文 T1 出厂装配旧号 KF-188 现为 KF-201。T1 原 EV-20261222-011、012、013 依次映射至 053、054、055。N3-L 记录不变。

# N3-W T1-02 · 启动、异常退出和自动恢复

2026-12-22 · REVIEW_ONLY · 复核提交 `7126f438f3e761cd73643c4553211ccee1505410`，产品代码对应 `21fe9a65`。与发布候选 `2574a367` 对比，systemd 和 NetworkManager 目录没有变化。

## KF-189 · 网络保护失败后，应用可能持续离线（建议 P1，开放）

**触发条件**　设备已投入使用，三个服务原先正常。网络事件处理发生实际执行错误或超时，显式停止 Broker 成功。普通断网或没有可信子网不必然触发此路径。后一种情况可能成功应用拒绝访问的规则并返回 0。

1. [F4 安装入口](../../../tools/n3w_t1_f4_activation_host.py#L181)部署了 [eth0 事件脚本](../../../infra/n3w-t1/NetworkManager/dispatcher.d/90-n3wfc4-broker-ingress-guard#L17-L28)。任一保护刷新或 Broker 启动失败，脚本都尝试停止 Broker。
2. [应用服务](../../../infra/n3w-t1/systemd/n3wfc4-services-activation.service#L3-L16)通过 Requires 依赖 Broker。按 [systemd.unit](https://www.freedesktop.org/software/systemd/man/latest/systemd.unit.html#Requires=) 的语义，显式停止依赖会连带停止应用。由服务管理器发起的停止不触发 [Restart=always](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html#Restart=) 的自动重启。
3. 下一次成功事件只启动 [Broker](../../../infra/n3w-t1/systemd/n3wfc4-broker-activation.service)，它没有反向拉起应用的依赖。Docker 服务保持运行时，开机启用关系不会自动重放。无待处理事务时，[OTA 定时恢复](../../../infra/n3w-t1/systemd/n3w-t1-ha-recovery-retry.service)也不提供通用应用保活。
4. 结果可能是 Broker 已在线，Manager 和 HA 仍停止。用户可能无法查看数据或进入更新页面。已确认命令序列缺少应用恢复，实际发生概率、持续时间和其他现场服务的补救能力未测。

## 独立检查

[复现脚本](https://github.com/chrenguo-stack/HomeAssistant/blob/3b3c5b64424abb407e8d87b1ccfd485b7c38a3ea/docs/test-evidence/n3w-t1-review/check_service_recovery.py)在仓库根目录执行。无参数时只模拟事件调度，替换 systemctl 及其超时外壳。分别让 Broker 保护刷新、注册保护刷新、Broker 启动命令返回失败，随后模拟成功的 eth0 up。三次均先请求停止 Broker，再仅请求启动 Broker。非 eth0、非目标事件和 Docker 未运行三组对照均按预期退出。既有[生命周期测试](../../../tests/tools/test_n3w_broker_ingress_guard_lifecycle.py#L109-L131)只断言 Broker 的恢复命令，未覆盖应用组。

服务启动顺序为 Docker 和入口保护先行，Broker 启动后，应用组先执行最长 120 秒的认证就绪检查。两组都配置了 5 秒重启间隔。若已安装 OTA 保护，启动前还要通过 ExecCondition。条件拒绝时应核查事务状态与恢复调度，不能靠无条件重启绕过保护。

加上 `--compose` 可运行三个独立容器实验。使用 Docker Compose v2.40.3，测试镜像为云端已有的 AMD64 Mosquitto 2.1.2，镜像 ID 见脚本。禁用容器网络并用受控进程代替业务，沿用服务文件中的 Compose up 参数。以下试验模拟普通崩溃，和前面的显式停止分开判读。

| 退出对象 | 第一次运行 | 模拟监督进程等 5 秒再执行同一命令，4 秒后观察 |
|---|---|---|
| Manager | 目标退出 17，HA 同时被停止 | 两容器均 running |
| HA | 目标退出 17，Manager 同时被停止 | 两容器均 running |
| Broker | 独立组退出 17 | Broker running |

应用组的联动退出来自 `--abort-on-container-exit`。容器运行不等于业务认证成功，试验未使用目标镜像、真实系统服务或生产数据。脚本最终退出 1 表示事件调度缺少应用恢复命令，容器实验单独通过，临时容器已清理。

## 项目回归与后续

Python 3.12 虚拟环境下以下 390 项通过，覆盖入口保护、认证就绪、重启验收逻辑、OTA 启动器、回滚和维护互斥等。未在现场操作 Docker 守护进程、T1 或 USB，未做真实断电。

```bash
python -m pytest -q -rs --tb=short tests/tools/test_n3w_{broker_ingress_guard_lifecycle,registration_ingress_guard,trusted_product_lan_authority,t1_broker_authenticated_readiness,t1_f4_reboot_verify,t1_post_reboot_acceptance,t1_core_updater_bootstrap,t1_core_updater_ha_usb_r2,t1_core_updater_broker_engine,t1_maintenance_activation_gate}.py
```

**建议关闭条件**　保留失败时停止 Broker 的安全策略。恢复时应区分原先正常运行、未完成初始化、操作员主动停机及升级维护等场景。仅对允许恢复的应用组，在两个保护和 Broker 认证就绪后通过既有 systemd 服务恢复。加入连续多次失败、重复通知、保护持续拒绝及 OTA 待恢复的反例，确认不会绕过启动条件。备用机复验需观察同一次开机内服务状态、容器运行、MQTT 重新认证、HA 可用及新数据到达。另测 Docker 守护进程重启和主机断电恢复。

证据编号 EV-20261222-016 至 EV-20261222-018。KF-188 仍开放，本批没有改变产品配置。

---

## 拟议修复方案

[返回八批整改计划](https://github.com/chrenguo-stack/HomeAssistant/blob/34555a8da630ad53d6dae5d833e827ec718814b1/docs/test-evidence/n3w-t1-review/REMEDIATION.md) · 待评审。本节为后续设计，未实施或验收。

### T1-R03 · KF-189 · 网络事件后的服务恢复

**改动位置** 拟在 90-n3wfc4-broker-ingress-guard、Broker 与应用组 systemd 单元、F4 部署清单间建立同一套恢复流程。保留保护失败立即停止 Broker 的行为。Manager 与 HA 继续按同一个应用组管理。

1. 事件脚本只负责刷新保护和提交恢复请求。明确区分保护脚本出错、规则成功但当前拒绝访问、保护已允许业务。只在保护故障引发停机前记录原运行意图、事件序号、启动周期及受影响服务。不得把重复失败时看到的停止状态覆盖为人工停机。
2. 由单独的短时恢复任务合并重复事件，串行读取最新保护结果。维护入口、人工停止和 OTA 接管应能取消或暂停旧请求。跨启动周期只按开机策略及当前维护状态判断，不能无条件复用旧请求。
3. 先验证保护仍有效，再请求 Broker 启动并等待认证探测成功。重新核对应用组原意图、当前事件序号和启动许可，通过既有 systemd 入口恢复应用组。禁止绕过 ExecCondition 或直接调用容器启动。验证 Manager 连接、HA 可用性后才清除记录。
4. 暂时失败采用有界退避，超时保留原因和待处理状态。网络再次失效立即终止本次恢复。人工停机、许可拒绝与故障超时分别记录，避免持续重启。

**回归与回退** 扩展 check_service_recovery.py 的命令序列断言，再用真实 systemd 测正常恢复、重复通知、慢认证、人工停机、维护中断及并发 OTA。确认主动停止的服务未被拉起，保护失败期间无对外暴露。回退时停用新增恢复任务并恢复原单元，保留网络保护和待核查记录。

---

## 审议意见 [AGY]

2026-12-23 · REVIEW_ONLY · 原则：**保稳定、不增加不必要的系统复杂度**。

1. **同意问题定位**：核对 [90-n3wfc4-broker-ingress-guard](../../../infra/n3w-t1/NetworkManager/dispatcher.d/90-n3wfc4-broker-ingress-guard) 与 [n3wfc4-services-activation.service](../../../infra/n3w-t1/systemd/n3wfc4-services-activation.service) 后确认问题属实。网络保护失败时脚本执行 `systemctl stop n3wfc4-broker-activation.service`，因 `Requires=` 会级联停止应用组；下次网络事件恢复时脚本只 `start` Broker，应用组可能停留在停止状态。
2. **反对拟议方案的过度设计**：拟议方案计划新增“独立短时恢复任务 + 事件序号 + 启动周期状态文件 + 有界退避重试循环 + 维护取消接口”。这相当于在 systemd 之上再自建一套服务编排状态机，会引入新的并发状态漂移、锁竞争和排障黑盒，风险高于原问题本身。
3. **推荐最小稳定替代方案（约 10–15 行 Shell，零新增服务）**：
   - 在 [90-n3wfc4-broker-ingress-guard](../../../infra/n3w-t1/NetworkManager/dispatcher.d/90-n3wfc4-broker-ingress-guard) 的失败分支（执行 `systemctl stop n3wfc4-broker-activation.service` 之前），先检查 `systemctl --quiet is-active n3wfc4-services-activation.service`：
     - 若原本处于活跃态，则在内存文件系统 `/run/` 下写一个极简标记文件（如 `/run/n3wfc4-guard-stopped-services`），再停止 Broker；若原本已人工停机或未初始化，则不写标记（注意重复失败时不清除既有标记）。
   - 在成功分支（`systemctl start n3wfc4-broker-activation.service` 成功后），若该 `/run/` 标记存在，则直接执行 `systemctl start --no-block n3wfc4-services-activation.service` 并清理标记。
   - **为什么该方案更稳更简**：
     - `/run/` 为 tmpfs，主机重启自动消失，天然杜绝跨启动周期脏状态；
     - 人工停机与未初始化主机不会写标记，绝不误拉起；
     - 拉起仍走既有 systemd 单元，完整经过现有 `ExecCondition`（OTA 维护门禁自动拦截）和 120 秒 Broker 认证就绪 `ExecStartPre`，零绕过、零重复造轮子；
     - 不新增任何常驻/定时 systemd 单元，回退只需还原一个 dispatcher 脚本。

—— **[AGY]**
