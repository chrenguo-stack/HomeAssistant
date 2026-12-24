# [GPT] T1-VERIFY-01　出厂部署与 OTA 权限独立复核

2026-12-24 UTC · REVIEW_ONLY · 仅审阅，未修改产品、授权、生产清单或设备。作者标识 [GPT]。[AGY] 的实施记录保留原文。基线沿用 [VERIFY-00](../n3w-t1-verify-00/BASELINE.md)，复核时 main、0、A、B、C、D 均未漂移。

|问题|独立判定|决定依据|
|---|---|---|
|KF-201|🟡 部分修复|装配入口、拆包、登记和门禁已有实证。当前 CI 包缺策略，无法用于实机激活，尚无空白机闭环|
|KF-190|🟠 需要再次整改|原六次拒绝已修复。旧角色补权后若后续激活失败，新增 15 条 ACL 仍在。未满足 V2.0 失败恢复原角色的条件|

两项 P1 均保持开放，暂缓交付。未观察到跨系统命令放行，也没有证据证明残留权限已导致升级执行。

## 1　版本与证据

|台账 EV-20261224-|源码 SHA|结果|
|---|---|---|
|001|b9df0c826b0b2c2c2d3ec55d7a71637b874a510b|原 Broker 六项均拒绝。基础 Compose 三项缺失，候选对照齐全|
|002|76e427da7e81840eda5c46d64dc38310a6f42e7d|FIX-0 六项仍拒绝|
|003|dfd3b01983e6fac7d0f7302d2886302993c11b9a|FIX-A 原 Broker 通过，新增回退断言失败|
|004|ded732f921ac992e6a3686ae464fba1df9fb4acf|FIX-C 同样复现回退断言失败，原 Broker 通过|
|005|同 C|基础模板、CLI、F5、候选装配及 CI 包核验|
|006|同 C|项目测试和本地环境限制|

报告基于 0b8b3f2165a1796bdceb7c45c2886a4c4da75f8a 另开分支。测试均从独立、干净的指定源码工作树启动。台账 branch 为审阅分支，commit_sha 为被测源码。原探针来自 [3b3c5b64](https://github.com/chrenguo-stack/HomeAssistant/tree/3b3c5b64424abb407e8d87b1ccfd485b7c38a3ea/docs/test-evidence/n3w-t1-review)，未经修改。check_broker.py blob 866a1b421634759778c953319e2809445b9748ab，check_fresh_ota.py blob 028d4f6e2828ab6a694da0433e0d584196321a64。

## 2　KF-190　正常路径与失败补偿

**同输入对照**　Linux x86_64，Docker 回环 TLS，独立卷与临时身份。Mosquitto 2.1.2-alpine 实际镜像 ID sha256:ceaa1d541610ed761c1399787c4108d4cfa6eec6a28bdefe4d169c9d675d18ee，与旧脚本一致。四个版本均按自身代码生成默认服务角色。

|版本|四个发现主题 PUBACK|Manager SUBACK|HA 命令 PUBACK|
|---|---|---|---|
|main、0|135 × 4|135|135|
|A、C|16 × 4|1|0|

135 为未授权。16 表示 Broker 接受发布但无匹配订阅者。另以 C 的 test_n3w_t1_broker_ota.py 开启 T1_BROKER_LAB，2 项通过，覆盖实际订阅接收 11 条发现与空载荷清理、HA 伪造状态拒绝、其他系统和节点控制拒绝、未知按钮拒绝、重启重连、角色同步及读回回滚。MQTT 5 保留命令由 Manager 拒绝，Broker 仍会接受保留发布。Unix socket 测试使用模拟服务对象和临时状态，确认 Manager CHECK 进入 QUEUED。重连后再次送达仅核实收到字节，不能据此证明完整业务回执或重复执行次数。没有设置 T1_MANAGER_LAB，未调用真实 Manager 镜像内管理员同步入口。

**新增反例**　[独立测试](check_delivery.py) 复用仓库 TLS、临时签名和装配夹具，另行连接真实 DynSec 与 install_factory。先从角色移除全部新 OTA 项，核实旧集合为 Manager 17、HA 9。用实际 synchronize_ota_roles 恢复到 31、10。模拟监控自检失败，捕获安装异常，在重试之前直接 getRole 比较。原装配夹具还核对 Compose 和环境文件恢复原字节，之后重试激活与再次登记成功。

```text
A / C
ACL delta after activation rollback, before retry: [14, 1]
retry and registered readback completed
assert [[14, 1]] == [[0, 0]]   FAIL
```

[同步函数](../../../host/greenhouse-manager/src/greenhouse_manager/bootstrap/fresh_broker.py#L796) 只在自身异常时回退。[装配调用](../../../tools/n3w_t1_core_updater_ha_recovery_deploy.py#L1092) 先同步再验证，[激活回退](../../../tools/n3w_t1_core_updater_ha_recovery_deploy.py#L578) 只恢复运行配置和服务。两个局部测试各自通过，不能覆盖跨步骤失败。此反例针对需要补权的旧角色。出厂默认已含权限时无需删除原有条目。试验在隔离 Broker 上读回真实 ACL，systemd、IPC 探测、镜像、架构和监控结果使用夹具，未证明所有存量设备都能进入该路径。

**最小建议**　保留一次性同步。记录本次实际新增的角色差集，在后续激活失败时仅撤销仍与本次写入一致的新增项，读回前态。失败时阻止签收并留下可重试状态。复用现有安装事务处理进程中断，不引入常驻代理。复测零变更、部分缺项、并发改权、补偿失败及重试，保留 N3-L 定制权限。

## 3　KF-201　区分开发模板与正式交付

原脚本在 main 和 C 均输出 fresh 三项 false、control 三项 true。基础模板单用仍缺 Manager OTA 实例、IPC、HA 监控。V2.0 允许开发模板关闭 OTA。正式链路增加 F3 策略与清单、F4 assemble-ota、重启门禁及 F5 前置校验，不能以基础模板结果单独判失败。

- [项目测试](../../../tests/tools/test_n3w_t1_core_updater_ha_recovery_deploy.py#L809) 实际构建不同 PYZ，校验交换、缺件、版本、架构、信任及权限异常，演练登记中断重试和水位保护。真实 Compose 渲染后用 Manager 构造函数验证入口。F4 丢回复测试模拟了安装调用与部分绑定。未运行实际 ARM64 宿主。
- [GPT] 另以 CLI 和临时策略构造正反两包，按 CI 使用 tar 的 ./ 路径，调用真实 F5 嵌套预检。缺策略时 CLI 可构建但 F5 正确拒绝。有策略时通过，并在 python -I 中仅从 recovery.pyz 加载预检模块，按 F3 权限和模拟 aarch64 验证内部清单。两例通过。此测试使用合成镜像 ID、临时信任及最小外层包，未安装。
- 实查 [A](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51345754187/job/158628228334)、[B](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51357055957/job/158667230144)、[C](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51361568247/job/158682924688) 日志均有 `REVIEW_ONLY: missing factory public policy, activation unavailable`。三次绿色构建都不能作为可激活交付证据。只证明这些运行缺少有效输入，不能推断当前仓库变量状态。[构建逻辑](../../../tools/n3w_t1_core_updater_ha_recovery_deploy.py#L1185) 与 [F5](../../../tools/n3w_t1_production_v2_executor.py#L293) 一致，拒绝缺件的安全保护有效。
- 另有 VERIFY-00 的 C 三镜像回读失败。保留开发包模式，正式交付任务应显式要求策略并核验最终包。待授权后用同源、摘要可追溯的完整包分别测试空白冷启动和旧机迁移。禁止用手工补装作为验收前提。真实服务身份 IPC、HA 操作与宿主结果、升级回执重发、设备重启及实际维护代价仍待验。

## 4　复验与归档

Python 3.12.14 隔离 venv，pytest 8.4.2、cryptography 49.0.0、paho-mqtt 2.2.0、jsonschema 4.26.0、zeroconf 0.154.1、pyserial 3.5。Docker 29.9.2，Compose 2.40.3。以独立临时目录保存旧探针和本目录脚本，变量 REVIEW 指向脚本目录，OLD 指向旧探针目录。在相应 SHA 根目录、隔离 Docker 下执行。原 Broker 探针限定 test_broker，证书续签留在下一批。

```bash
umask 022
export PYTHONPATH=host/greenhouse-manager/src:tools:.:tests/tools
python -m pytest -qs "$OLD/check_broker.py::test_broker"
python "$OLD/check_fresh_ota.py"
T1_BROKER_LAB=1 python -m pytest -qs "$REVIEW/check_delivery.py"
T1_BROKER_LAB=1 python -m pytest -qs tests/tools/test_n3w_t1_broker_ota.py
python -m pytest -q tests/tools/test_n3w_t1_{f4_reboot_verify,core_updater_a2,core_updater_manager_data}.py
```

独立脚本按阶段运行。A、C 均运行前两例，Compose 路径适配通过，ACL 断言如实保留失败。CLI 两例另在 C 运行。首次尝试无 alpine 后缀镜像标签不存在，未用其运行测试，改用上文与旧脚本 ID 一致的镜像。C 项目八套初跑（tmpfs basetemp）207 通过、1 跳过、1 环境失败。包括 Manager 的 service_identity_plan、mqtt_service、n3l_m7a_03_ha_diagnostics_downlink、t1_s20_real_service_handoff 及 Tools 的 broker_ota、core_updater_ha_recovery_deploy、f4_activation_host、production_v2。补跑真实 Broker 通过。失败项 test_runtime_candidate_preserves_production_hybrid_binding_contract 原因是环境只有 /usr/local/bin/docker。独立脚本只在该例重定向 CLI 路径，原断言通过。原套件未宣称全绿。另跑 F4 reboot_verify 38 通过，Updater A2 与 Manager 数据 101 通过。均为软件测试，未启动实机。N3-L 存量现场迁移不在本轮证明范围内。

本批仅归档报告、脚本和脱敏台账。不分配新 KF，不修改 AGY 登记表或策略。本阶段没有执行真实 OTA、实机或生产操作。下一步等待用户确认 VERIFY-02。
