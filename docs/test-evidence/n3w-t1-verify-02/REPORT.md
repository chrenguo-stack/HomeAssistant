# [GPT] T1-VERIFY-02　系统稳定性与异常恢复

2026-12-24 UTC · REVIEW_ONLY · 独立复核。暂缓签收 FIX-B。仅归档审阅脚本、报告及证据，未改产品、原 [AGY] 记录、清单或实机。结论按 [V2.0](../n3w-t1-review/REMEDIATION.md) 的问题范围给出。

|编号|独立判定|决定依据|
|---|---|---|
|KF-199 P1|🟠 实现存在问题，停止签收|原恢复锁误选已消除。激活者死于探锁后、写入后、执行前均实际运行候选。另有 fork 继承风险|
|KF-200 P3|✅ 已确认修复（软件边界）|已接纳槽缺件、权限异常或漂移可辨，终态不改，业务拒写，隔离 IPC 验证通过|
|KF-189 P1|🟡 部分修复|三个故障场景均恢复发起应用启动，但标记清得过早，人工取消和无新事件续办缺少闭环|
|KF-191 P1|🟠 实现存在问题，需要再次整改|延迟监听恢复正常。双重启仍可超出服务硬限，回退无法完成核验|

## 版本和原始证据

远端 main b9df0c826b0b2c2c2d3ec55d7a71637b874a510b。#852–854 均开放，D 8969e5998e52eb9b57f78d044e8c5fd7403b32d5 仅汇总资料。FIX-B 是在 A 上实施，使用相邻 A 作旧版对照。两版探针独立运行，未拼入 #849 实现。以下编号省略 EV-20261224-。

|版本|被测提交|证据|
|---|---|---|
|A|dfd3b01983e6fac7d0f7302d2886302993c11b9a|007 旧探针及网络旧对照|
|B|561962e4c3e55f5cb4ea9b1240efc69b05721f9f|008 旧探针，009 独立验证|
|C|ded732f921ac992e6a3686ae464fba1df9fb4acf|010 旧探针，011 独立验证，012 项目回归，013 KF-200|

本分支继承 VERIFY-01 的 ab0bd5ff0b5ecdb6bb8917430cd72bb0124c4a8e。台账 branch 为审阅分支，commit_sha 为被测提交。[脚本](check_stability.py) 复用临时材料和状态夹具。独立设计进程切断、锁、执行输出、业务准入、网络和单调时钟断言。B、C 各重复两轮，均为 24 通过、6 失败，四项选槽、一个标记、一个超时。没有把已知失败改为预期通过。

## KF-199　实际执行标记

[启动器锁](../../../tools/n3w_t1_core_updater_bootstrap.py#L156) · [选槽](../../../tools/n3w_t1_core_updater_bootstrap.py#L474) · [激活](../../../tools/n3w_t1_core_updater_bootstrap.py#L740) · [执行](../../../tools/n3w_t1_core_updater_bootstrap.py#L815)

旧探针在 A 的恢复控制器持锁窗口打印 trial candidate process，B/C 打印 accepted predecessor process 并进入 RESTORING。专用锁解决了原锁语义混淆。安全门仍要求错误候选执行 0 次。

独立试验在临时目录创建两个只输出标记的 PYZ。独立进程运行真实 activate_trial 至 SWITCHING，模拟 runtime 暂停于 restart_ipc。另一进程执行真实 main 与 execv。Python 行跟踪仅用于暂停并终止本次夹具的激活者，不替换锁判断、状态写入或执行函数。前三个探锁后切点在继续前均真正取到并释放专用锁，父进程确认退出值 -9。下表计数为一次用例中的 IPC 启动，不计启动前自检。

|切点|B/C 程序输出与阶段|结果|
|---|---|---|
|正常两次 IPC|首次候选 VERIFYING，第二次前代|通过|
|探锁前终止|前代 RESTORING|通过|
|发现锁忙后、候选摘要核验前终止|候选 VERIFYING|失败|
|写完 VERIFYING、返回前终止|候选 VERIFYING|失败|
|即将调用 execv 前终止|候选 VERIFYING|失败|
|激活进程 fork 未 exec 子进程后父进程退出|候选 VERIFYING|失败|
|锁文件为符号链接|拒绝执行，保留 SWITCHING|通过|

一次忙锁观察无法证明到执行时激活者仍在。O_CLOEXEC 在执行新程序时关闭描述符，纯 fork 存活子进程仍可持锁。fork 是人工构造边界，未观察到生产常态存在该子进程。上述失败证明选错并执行了测试槽，未证明生产设备已错误提交或执行实际升级。

**最小建议**　保留两把锁，显式处理 fork 描述符。把执行权交接的时点和死亡后的责任写清，重新评审最后检查到执行的窗口。多查一次只能缩短窗口。仍以真实执行计数验收，不能以最终回退替代。未证明前暂停候选自更新签收，不先引入常驻服务。

## KF-200　恢复状态与准入分开验证

[槽核验](../../../tools/n3w_t1_core_updater_bootstrap.py#L288) · [终态输出](../../../tools/n3w_t1_core_updater_bootstrap.py#L771) · [共享准入](../../../tools/n3w_t1_core_updater_v2_state.py#L269) · [HA IPC](../../../tools/n3w_t1_core_updater_ha_ipc.py#L391) · [组件命令](../../../tools/n3w_t1_core_updater_product_intent.py#L375)

原始 Updater 和 TLS 探针合跑，A 为 13 通过、4 失败（恢复重叠、两种终态缺件、0.5 秒慢监听）。B/C 各 8 通过、9 失败。原失败保留。七项旧测试要求返回字典严格等于两字段，新版增加 accepted_slot_available 和 accepted_slot_error。另两项要求终态缺件时 recovery_required 为真。B/C 保持 false，明确返回 available=false 和 updater_accepted_slot_missing。V2.0 将试运行恢复责任与程序可用性分开，这一选择合理，不能单看退出码或 recovery_required。

- 对七个兼容样本逐一额外断言新字段为 true/null，再将原两字段交给未改旧脚本继续检查实际选槽、版本上限、二次恢复及重启次数。七例均通过。[AGY] 更新仓库内旧断言时也增加了字段核验。
- COMMITTED、ROLLED_BACK 各注入移走文件、内容漂移、不安全写权限 0666。原仓另有 000 不可读。将模块的生产目录常量指向临时树，走默认目录分支。已有和新建 HA 执行器的 PREPARE/INSTALL，以及 Manager、Broker 的 CHECK/PREPARE/INSTALL/UPGRADE 均于解析前拒绝，JSON 记录未变。恢复原字节与权限后仅一次 HA PREPARE 成功，重提被拒，授权未消费。
- 另启动真实本地 Unix socket，运行中移走已接纳程序，前后只读查询成功，四类提交均按缺件拒绝。新启动器进程未执行 PYZ。首次试验客户端漏了协议要求的 shutdown(SHUT_WR)，状态请求失败。对照 Manager 客户端修正测试发送端后复测通过。
- 限定范围为正式默认目录和显式传入 releases_root 的入口。非默认根目录且未传 releases 时会跳过槽核验，未发现本轮正式入口使用该组合。测试身份为云端用户，未验证 T1 uid 999、真实固定启动器部署或整机恢复。旧版未登记兼容路径保留。

## KF-189　启动请求和业务恢复存在间隔

[dispatcher](../../../infra/n3w-t1/NetworkManager/dispatcher.d/90-n3wfc4-broker-ingress-guard#L19) · [F4 应用单元](../../../infra/n3w-t1/f4/n3wfc4-services-activation.service#L8) · [定时续办](../../../tools/n3w_t1_core_updater_ha_recovery_startup.py#L1685)

沿用原 check_service_recovery.py 的三种故障输入，独立 shell 模拟明确区分停服前后活动状态，并把 /run 改到临时目录，替换全部 systemctl，不操作宿主服务。旧脚本的 mock 不模拟应用停止且仅查同步 start，未直接作为新契约判据。Broker 网络保护失败、注册保护失败、Broker 启动失败三例 A 均无应用恢复请求，B/C 三例均有。原本停机不唤醒，重复故障留标记，异步启动返回时保留标记。

- F4 的 Type=simple 在 ExecStartPost 删除标记，ExecStartPre 验证 Broker 认证，不能证明刚启动的 Manager 和 HA 已可用。dispatcher 和定时助手也仅查 is-active。模拟仅进程活动、业务未确认时，助手只调用一次 is-active 即返回 CLEARED_ACTIVE 并删除标记。仓库测试明确期待这个结果，未覆盖业务就绪要求。Restart=always 有助恢复，不保证业务健康。
- Broker 不活动时返回 WAITING_BROKER，助手不启动 Broker。若维护期 Broker 启动被拒、解除后无新事件且无其他调度拉起，存在持续等待风险。start 返回失败时仍报 START_REQUESTED，但标记尚在。并未证明实机一定持续离线。未找到故障之后、恢复之前的人工停机取消入口。现有 ExecCondition 与认证前置仍保留，未发现直接绕过。
- **最小建议**　保留 /run 标记和现有 30 秒定时器，用已有健康读回作为清除条件，检查启动返回值。只在确认由保护停机、门禁允许时续办 Broker 和应用，明确人工取消。实机另验认证延迟、维护结束无新事件、进程活着但业务未就绪和重启。

## KF-191　续签与回退共用时间不足

[重启](../../../tools/n3w_broker_certificate_lifecycle.py#L513) · [探测](../../../tools/n3w_broker_certificate_lifecycle.py#L563) · [续签与回退](../../../tools/n3w_broker_certificate_lifecycle.py#L888) · [F4 180 秒限制](../../../infra/n3w-t1/f4/n3wfc4-broker-certificate-lifecycle.service#L11)

原探针使用真实回环 TLS 和临时证书。延迟 0 秒三版均正常，0.5 秒时 A 重启两次、恢复原文件但 rollback_unproven，B/C 一次重启 renewed。独立模拟候选指纹错误立即回退、旧监听首次拒绝后恢复，原证书字节一致。套件覆盖 SSL 错误、过期旧证书单独报告、互斥锁与 Broker OTA 维护条件。重试范围还包含 reset、主机及网络不可达，宽于 V2.0，存在额外等待成本。

**预算反例**　临时证书真实生成和文件替换，以虚拟单调时钟模拟 systemctl，首次重启用 110 秒，已超 150−45=105 秒的续签可用时间，回退重启再用 80 秒。两次实参上限都是 120 秒。累计 190 秒，返回 rollback_unproven、代码 3。原文件已恢复，服务健康未证。未实际等待 190 秒，也未在 systemd 上制造超时；真实 180 秒限制可能更早中断。生成前的检查也未计入整体预算。原测试用立即返回的重启替身，只覆盖探测时间。

**最小建议**　把共同截止时间传给重启、状态查询和探测，替换前验证回退余量，对每次调用按剩余预算封顶。超时保留备份及告警。继续单次受控回退，避免叠加重试。按备用机测量再校准。未验证真实 OTA 与续签同时竞争。

## 复验与其他边界

Linux x86_64，Python 3.12.14，pytest 8.4.2，.venv，umask 022。用独立仓库工作树，REVIEW 为本报告目录绝对路径，OLD 为独立探针临时目录。以下从各被测版本仓库根执行。原脚本只运行证书子项，不启动 Broker 容器。

```bash
umask 022
export PYTHONPATH=.:tools:tests/tools:host/greenhouse-manager/src:$OLD
git show 34555a8da630ad53d6dae5d833e827ec718814b1:docs/test-evidence/n3w-t1-review/check_updater.py > "$OLD/up02.py"
git show 3b3c5b64424abb407e8d87b1ccfd485b7c38a3ea:docs/test-evidence/n3w-t1-review/check_broker.py > "$OLD/broker02.py"
python -m pytest -qs --tb=short "$OLD/up02.py" "$OLD/broker02.py::test_renewal"
# A only
python -m pytest -qs --tb=short "$REVIEW/check_stability.py" -k guard_pair
# B and C
python -m pytest -qs --tb=short "$REVIEW/check_stability.py"
```

旧探针 blob 为 04ecacf176b470cfddd42f17dca2a9b43230f6f2、866a1b421634759778c953319e2809445b9748ab。网络原样本 blob 391472354ed435345d998cae252523e7e8d3bfd0。独立进程测试仅用测试 PYZ 和临时状态，不得指向真实状态目录。

C 复跑 tests/tools 下 ingress guard lifecycle、certificate lifecycle、Updater bootstrap、self_update、ha_recovery_deploy、ha_usb_r2、F4 activation_host、production_stack_staging 八套，共 420 通过、1 环境失败。云端 Docker CLI 在 /usr/local/bin，原用例调用 /usr/bin/docker。另跑 broker_engine、A2 证书锁互斥、VERIFY-01 的 CLI 路径适配共 76 通过。原失败仍记录。未将项目回归、历史复现和独立测试相加。#852 已把 R2A 旧源一致性与构包限为手动，本轮未验证历史工件复用。

后续仍需实机授权，特别是双锁修订后的进程演练、网络维护恢复和证书重启时长。先处理 KF-199 的签收阻断。下一审阅批次 VERIFY-03 等待确认。
