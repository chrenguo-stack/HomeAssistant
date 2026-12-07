# PR #12 · S1-06 宿主只读状态

2026-12-02（新加坡时间）。源码 `1e7d65daf07e1ef02d5afe62b2c42eee4c6ae39a` / tree `9f7aaacdce384158fead5f7bc4ad0d9b87d3fdd7`，续接 PR 基线 `d949e063e3977689aec1b00525f8274c4f2e8ec5`。该基线 26 个 GitHub 工作流通过、2 个按条件跳过。

实现 [宿主只读状态合同](../../development/N3W_T1_OTA_V1_4_1_S1_06_READ_ONLY_STATUS_CONTRACT.md)。宿主 socket 沿用既有 peer UID，新增只读 schema。维护时可由有权限的本机操作员通过恢复包读取相同响应。对四份现用账本做验证及双读，分别输出活动组件和各组件的阶段、终态、恢复责任。容器列表只调用一次带时限的 Docker 只读查询。已记录 HA 介质资格及容量等待来自账本，终态仍明确标成 `EJECT_NOT_VERIFIED`。

## 本地验证

- 72 项定向用例通过，覆盖旧 HA IPC、实际 socket activation 测试进程、三组件交错、旧账本、脱敏、写锁持有、读取时账本变化、容器观测缺失和介质容量。CLI 和新请求复用相同投影。测试核对账本字节及目录结构保持，状态读取不调用 intent resolver 或主动探针。
- 云端 Debian 13、Python 3.12.14、pytest 8.4.2，干净 checkout。Manager 和 HA workflows 的源码测试清单加 Broker 兼容与 HA 精确工件 CI 合同，共 30 个文件，669 项通过、1 个冻结 HA 归档用例本地跳过。Compose config 读取测试仅在进程内将缺失的系统绝对路径映射到已安装的 Compose 客户端。
- Ruff 语法和未定义名称检查、CI 策略校验、仓库安全扫描及 Git 差异检查通过。从精确源码生成的恢复包支持 `--product-status`，在隔离 Python 进程以合成运行和账本输入执行成功。包 manifest SHA-256 `b7fb47889b72f7bc4458cb4b8c417c86d93049bb5e6796acebb8e943ff331aba`，PYZ SHA-256 `b6cd07cf73f1049f718c940d396d88244edba0dab66d28890898e678e481cf9d`。
- EV-20261202-015 绑定本地验证。范围为宿主只读入口，Manager 和前端消费、归档终态回读、USB 在位/卸载事实和统一写入口继续留在 S1-06。

## GitHub Actions

验证 head `0c438ec50e1ea19b0879385ef9a7f08d2185884b` / tree `c94f64285ce92b50d0cee35998d13dc843e137fd`。相对源码提交的差异仅为本记录和证据台账。

| 验证 | 作业结论与工件 |
| --- | --- |
| [HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46776759892) | source `143104138412` 与 exact-binding `143104679899` 通过，包含源码回归、恢复包构建及冻结 HA 归档验签。恢复包工件 `15553848073` / SHA-256 `6344a3ab4884da935ceb698185e30dc8b92510f775d4a82aa133750de79c07cc`。 |
| [Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46776759711) | source `143104138385`、KF-144 `143104873498`、exact-manager-slice `143104873504`、pre-U1 simulation `143106912329` 通过。KF-144 工件 `15554592423` / SHA-256 `632391fdf821452bb2554e61f55941b943e5eccead779ab8812e4309b42e8ed9`。旧目标 slice `15555950031` / SHA-256 `ada01c7fdfa7bd5e7dc5182f4275c2b6a2388b65595043545197f3e67a6b85af`。 |
| [隔离 MQTT](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46776759817) | isolated-runtime `143104138595` 通过，继续覆盖正式收数及探针非干扰。 |
| [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46776759905) | source 通过。独立 exact-artifact `143104323140` 按冻结目标条件跳过。 |

H0/H1、公共仓库安全、当前权威及快速源码与精确闭环通过。复核时 25 个工作流通过、2 个按条件跳过、M2 隔离 CI 仍运行、未观察到失败。结构化结论为 EV-20261202-016。

宿主只读接口的源码与适用精确 CI 已通过。S1-06 仍在进行。Manager/前端读取、最近归档终态、介质在位与可拔盘证据、统一产品写入口仍待实现。未访问物理 T1、板卡、USB 或生产环境，未合并或发布。
