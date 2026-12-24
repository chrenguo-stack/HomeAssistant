# [GPT] T1-VERIFY-03 · FIX-C 独立复核

2026-12-24 | 仅审阅，暂停整批关闭。优先处理历史库漏保和网络回调阻塞。结论仅适用于下列源码及隔离实验。

## 来源和判断规则

- 按 03bd06e131bcfe7e6270e4e8ef41e971c0316b42 的 REMEDIATION.md 第 5 节判定。对照 B 为 561962e4c3e55f5cb4ea9b1240efc69b05721f9f，候选 C 为 feat/n3w-t1-fix-c / #853 / ded732f921ac992e6a3686ae464fba1df9fb4acf。远端 main 仍为 b9df0c826b0b2c2c2d3ec55d7a71637b874a510b。D 文档归档不改变 C 代码。
- B 到 C 共 12 文件，86aa88ce 退役、7bab40e6 裁剪、ab65fcb8 按钮与备份及 USB，6c2387c5 调整新增用例，0c6b44a7 登账，ded732f9 测试换行。原 EV-20261223-005 对应 6c2387c5，范围为 contract，明确保留 193/195 限制。未发现靠删除原断言换取通过。新增退役用例存在错误的线程假设。193 和 195 无独立产品修复差异。
- 下文 runtime 指 host/greenhouse-manager/src/greenhouse_manager/runtime。各状态针对原问题，部署、真实 USB 和完整 OTA 均不在本批。未动产品、权威清单、既有记录或设备。

## 七项判定

### 🟠 KF-192 · 等回执时占用回调所需的锁

B 原并发脚本残留一条发现配置。C 增加按节点串行、发送前复查和动态清理，方向合理，但原脚本改为 TimeoutError。runtime/mqtt_service.py:285,446–510 等待 QoS 回执期间仍持节点锁，n3w_simplified_isolated_mqtt_service.py:113–149 的回调也要取该锁。释放全局锁不足以解决这个问题。

ack_cycle.py 使用真实 Paho 单网络循环。暂停已受理的回调，在另一连接登记退役及模拟撤权，首条清理发送前放行回调。B 首次 completed 0.05 秒（仅衡量进度，不能证明清空）。C 发现配置确认超时，10.02 秒后 pending，锁释放后重试 completed。可恢复，但会阻塞同一客户端处理其他消息。新增 test_node_retirement_runtime.py:188–232 用独立线程放行假发布且要求回调阻塞 50 ms，遗漏网络线程自身要处理 ACK 的依赖。

建议沿用退役任务，先阻止新发布、让已失效回调直接返回，排空在途发布后在回调所需锁外等待确认。保留全部确认才完成。复测积压重连、其他节点、N3-L、重启、重新配对及重订阅无残留，不能仅检查任务完成。

### 🔵 KF-193 · 认可 V2 周期实时遥测契约

B/C 均在持久受理后进程退出或队列满时无法重发同一样本，下一样本可刷新。旧用例要求原样本恢复，故保留两个失败。独立注入 rc=4、15 均有 telemetry 错误日志，恢复后输入 1、2、1、2 只发布 2。认可偶发丢样且不新增持久补发队列。进程硬退出本身没有应用层送达证明。未测现场刷新间隔、连续丢失影响，不能推广至告警、控制、OTA 或历史采样，也不代替现场签收。

### 🟠 KF-194 · 正常窗口有效，异常游标仍会触发删除

runtime/n3w_canonical_ingress.py:72–90,149–167,368 在正常受理事务内按序号位置留 64，独立 ReplayRegistry 未改。缺游标重建、跳号 199→300 仅留 300、切 boot 拒旧包、提交前子进程退出后重开均通过。另用合成故障将 0–9 的游标单独置 500。B 重启保留 10 行，C 重启剩 0 行，两版均拒绝 10。未观察旧包被重新接纳。新增风险是未核实异常高水位即清空明细，不能据此断言正常运行必然出现异常游标。

强制 WAL、单节点、直连与中继交替，逐次提交后采样。大小单位为字节，不含事务内瞬时峰值。

|阶段|开库行数→结束|库文件最大值|WAL 最大值|
|---|---|---:|---:|
|B 写 2000 条|0→2000|262144|4128272|
|C 迁移并追加 20000 条|64→64|278528|4132392|
|B 降版再写 1 条|64→65|278528|12392|

迁移和降版均拒绝序号 0，识别上一最大值重复。文件不会随行数同步缩小。启动迁移集中在同一事务，尚无大库分批及锁时长保证。建议在裁剪前检查游标与可验证来源的一致性，异常保留明细和拒旧保护，禁止随意调低高水位。大库按限量处理，无需启动时强制 VACUUM。加速样本不能外推 24–72 小时稳态或所有生产入口。

### 🔴 KF-195 · 原离线残留仍可复现

B/C 实际 HA Core 隔离实例均复现。合成设备首次 6 项、同设备改名后 6 项，恢复 26.5，历史含 25.0、unavailable、26.5。在线清理 6→0。另行构造交错发送留下 5 项并跨重启，属于合成消息顺序，不能当作 C 的 Manager 已再次发布。

独立离线阶段先恢复 6 项，停 HA 后清理，重订阅该样本全部 5 个主题获 SUBACK 且无保留回放。重启仍有 6 项 unavailable，再发空配置仍为 6。最后重新发布合成样本再清空只用于复位夹具。原探针成功退出代表复现。没有验证生产撤权、真实重新配对或退役后的全部历史归属。

认可不直接改 .storage、不引入高权限代理。仍须分别反馈停用与界面清理待确认，给出用户可见证据和限制接受记录。禁止要求用户手删或重放已退役设备。

### 🟡 KF-196 · 版本门槛修正，满额原因缺失

runtime/ha_update.py:129 加入 update_available。B 同版仍携带命令。C 目标 2026.10.4，已装 .4 或 .10 重投影均无 command_topic 和 payload_install，旧命令被 Manager 拒绝，已装 .0 时有效命令生成一次模拟意图。实际 HA 探针 DISCOVERED 3 项、READY_TO_INSTALL 2 项，仅证明实体变化，未实点升级。原 Manager/Broker 并发和容量用例通过。

tools/n3w_t1_core_updater_product_intent.py:321–374 在 127 条时允许新升级，128 条隐藏且拒绝写入，未提供专属原因，未见终端提示证据。建议沿用面板显示已达上限，保留账本和独立校验。补做重连控件、宿主队列和满额界面验收。

### 🟠 KF-197 · 有效配置仍能漏保历史且报告完整

tools/n3w_t1_core_updater_ha_backup.py:126,195–256,538 增强静态检查，原带引号键和行内映射在 B 失败、C 拒绝，默认 WAL 往返通过。独立用两种合法 YAML 键（显式映射及双引号 Unicode 转义）分别经 HA parse_yaml 和 recorder.CONFIG_SCHEMA 确认指向目录外 SQLite。合成外库样本 25，默认旧库样本 11。B/C 两例均通过测量、创建、验证及临时目录恢复，integrity_check 为 ok，但只恢复 11，外库缺失，complete_production_config=True 且 unsupported_external_state=False。

这是配置解析和实际备份提供器的反例。未运行真实 Recorder 写入，未证明正式镜像默认配置存在漂移，未覆盖现场库。建议以已知基础及监控配置、实际挂载和数据库位置正向确认覆盖，无法证明就在变更前停止并提示。无需继续增加 YAML 正则。补验子挂载、配置漂移和真实历史副本恢复。

### ✅ KF-198 · 软件账本边界确认修复

tools/n3w_t1_core_updater_ha_usb_state.py:218 改为先验单条事件，保留原事务和最终列表校验。B 第 32 条补全被临时第 33 条挡住，C 追加及补全通过。独立落盘读回后，操作、批准量、写前空间不匹配及写入超额均拒绝且账本不变。合法补全后重复补全和真正第 33 条均拒绝，仍为 32 条。R2 同介质恢复守卫通过。限于文件和模拟介质，未做物理拔插或断电。

## 复跑和证据索引

Python 3.12.14、pytest 8.4.2、Jinja2、Paho MQTT 2.2.0。另用 Python 3.14.10 和 HA Core 2026.10.0，按组件清单补齐依赖。Docker 本机临时 Mosquitto 2.1.2-alpine，镜像 ID 见 ha_lab.py，拒绝匿名、随机临时凭据、无持久化。初跑缺依赖、端口占用和 Jinja 跳过均在补齐后重跑，摄像头 turbojpeg 告警与被测 MQTT 和历史断言无关。未存储秘密或原始配置。

在隔离机分别从 B、C 根目录执行。R 指本报告目录绝对路径，OLD 指独立空目录，HA_PYTHON 和 T105_HASS 分别指专用 HA 环境的 python 和 hass。保持默认本机端口 1883 空闲，按顺序运行。旧断言及发现问题的探针会返回非零，保留原结果。

~~~bash
for f in check_manager check_ha_usb check_ota check_ha; do
  git show 34555a8da630ad53d6dae5d833e827ec718814b1:docs/test-evidence/n3w-t1-review/$f.py > "$OLD/$f.py"
done
export PYTHONPATH=.:tools:tests/tools:host/greenhouse-manager/src:host/greenhouse-manager/tests/runtime:$OLD:$R
python -m pytest -qrs --tb=short "$OLD"/check_{manager,ha_usb,ota}.py
python -m pytest -qs --tb=short "$R/check_edges.py"
python "$R/ha_lab.py" "$R/ack_cycle.py"
python "$R/ha_lab.py" "$OLD/check_ha.py"
# DB 为同一新建临时目录下尚不存在的文件，按 B、C、B 顺序执行
(cd "$B" && python "$R/check_scale.py" "$DB" seed)
(cd "$C" && python "$R/check_scale.py" "$DB" migrate)
(cd "$B" && python "$R/check_scale.py" "$DB" rollback)
# 以下只在 C 运行
python -m pytest -qrs host/greenhouse-manager/tests/runtime/test_{node_retirement_runtime,n3w_canonical_ingress,replay_registry,ha_update,mqtt_service}.py tests/tools/test_n3w_t1_{core_updater_ha_data_evidence,core_updater_ha_usb_r2,ota_v1_3_dynamic_usb_capacity,clean_reference_r2a}.py
python -m pytest -qrs host/greenhouse-manager/tests/runtime/test_{n3l_m7a_02_registration_retirement,n3l_m7a_03_ha_diagnostics_downlink,n3l_manager_integration,n3l_persistence_and_factory,t1_ota_ipc,t1_ota_manager,t1_ota_runtime_wiring}.py
~~~

- 旧 32 例 B/C 各 26 通过、6 失败。共同为并发清理及两种原样本恢复。B 另有两种外库和第 32 条补全。C 另有旧断言要求保留 1000 行及同版、降版仍带命令，这三项失败符合新目标。
- 新 9 例 B 4 过 5 败（窗口、按钮、两种漏保、补全），C 6 过 3 败（异常游标和两种漏保）。C 九文件 211 通过，另七文件 100 通过。各组有覆盖重合，不相加作独立验收数量。
- 台账 EV-20261224-014 起。下一批建议按 VERIFY-04 对照 D 的实际执行层级，不将本批未闭项转为通过。等待用户确认。
