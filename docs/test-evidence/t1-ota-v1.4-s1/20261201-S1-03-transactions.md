# S1-03 事务收敛验证

S1-02 出口证据 EV-20261201-015 通过。本轮从 PR #12 的 `80babcfd6034133ec8cc985618945e3ec938c7f4` 续接。验证使用合成宿主，当前工作范围为 S1-03。

## D4 已提交事务保护

源码 `b2b858ecc7dd33464b4a8b9792aa56d08362526f`，tree `c5c8cca2a771df2df36c8631f661c3465c5b42f1`。Legacy、Generic V2、Broker 和冻结 HA 通用模拟的四套本地回归共 145 项通过。旧冻结 Manager 包模拟由 GitHub Actions 的 pre-U1 V2 simulation 提供输入。

- Legacy 和 Generic V2 的显式回滚保留原未终结记录的恢复路径，并在读取宿主状态前拒绝已提交事务。
- Legacy / V2 的新测试分别注入提交写入前故障、提交写入后故障和返回结果故障。写入前故障仍恢复前代。持久提交之后的故障保留目标和原提交记录。
- Broker 已提交事务遇到结果生成错误时，安装报错后保留新版本。恢复入口返回无待恢复工作。
- 现有 HA 专用事务在 U13A 后由终态分派；相关完整回归在 S1-03 出口验证。

## D5 Broker 启动许可

源码 `910d16c1678abc25dd4c5c5e055304495d1c6cd7`，tree `0aeb215ab523cd531e65ef8669eae176baf11aa4`。Broker 引擎、账本和签名回归共 110 项通过。

- 受保护阶段仅接受活进程持有的单次许可，同时核对事务、执行阶段、Broker 绑定与镜像 ID。只读条件成功后消耗许可。
- 模拟进程 SIGKILL 后文件仍在，内核锁随进程退出释放，启动条件拒绝。错误事务、错误绑定和同名镜像身份错误均被拒绝。
- BOTA-09.2 的启动及定时接管模拟仍能启动正确前代。恢复许可绑定 B9 事务的实际前代镜像。

## 四账本事务协调与独立回滚

最终本地验证提交 `9a89256acc8f22d71868c609b155501255ce1162`，tree `dd4df9b64a13e135abd07c176af7b233b1e7e45e`。Manager 和 HA 两条工作流的源码测试加发布索引回归覆盖 27 个文件，共 588 项通过。冻结 HA 工件用例在本地跳过，由 GitHub Actions 提供工件。

- Legacy Manager、Generic V2、HA USB 和 Broker 四个入口竞争同一目录锁。并发认领仅一个入口成功，活动 Broker 记录会阻止四个入口重复认领。依旧使用现有四个账本。
- 测试注入重复字段、未知 schema、状态与阶段冲突、终态要求恢复、悬空符号链接和双活动记录。各入口均拒绝继续，原文件保持原样。Broker 的启动和恢复入口也拒绝悬空账本。
- 模拟 Manager 提交后写入新数据。随后 Broker 目标在验收失败，只恢复 Broker 前代镜像和 Broker 数据。Manager 镜像引用、实际镜像 ID、已提交账本和新数据保持一致。
- 原 HA U3 容量阻塞后的重新准备和 Broker BOTA-09.2 启动接管仍通过。Manager 冻结包模拟由远端工作流提供输入。
- 初次完整回归在 `6af15022` 发现三处只含状态的旧合成记录，585 项通过、3 项失败、1 项跳过。第二次在 `587c5cfd` 通过两项部署夹具，更换下载夹具时用了错误账本类型，结果为 587 项通过、1 项失败、1 项跳过。最终目标回归使用合法 HA 记录，通过对应下载并发用例。证据分别为 EV-20261201-018、EV-20261201-019 和 EV-20261201-020。

## GitHub Actions 精确包验证与出口

验证 head `7f8071bb30ee5a5753f2ff07cebcb2509b686827`，tree `950b30b7222f70b13259b4fcc771052c9ceabaff`。源码、测试和 CI 配置与本地通过的 `9a89256acc8f22d71868c609b155501255ce1162` 一致。

- Manager 的 source、exact-manager-slice、KF-144 successor package 和 pre-U1 V2 simulation 均通过。冻结包模拟验证已提交事务拒绝回滚。[运行 46603214342](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46603214342)
- HA 的 source 和 exact-binding 均通过，后者提供本地跳过的冻结 HA 工件。[运行 46603214359](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46603214359)
- 独立 HA exact-artifact 工作流的 exact-artifact job 跳过。其工作流结论为 success。[运行 46603214335](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46603214335)
- Current Authority、Public Repository Safety、Fast Source / Exact Closure 和 T1 deployment gate 均通过。运行编号及工件摘要见 EV-20261201-021。

S1-03 源级出口完成。S1-04 等待下一步指令。
