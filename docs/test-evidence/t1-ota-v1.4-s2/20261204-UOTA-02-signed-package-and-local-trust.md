# S2 · UOTA-02 签名包与本地信任验收

2026-12-04（新加坡时间）。UOTA-02 的签名包、本地信任及追加式归档通过源码与隔离验收。验证绑定源提交 `00131963eed4c50daa5af2a6ceca9e81c18cb106`，tree `2f3582fb871c55350f7d897fdda80eaf31d4d4b0`。下一项 UOTA-03 将把验证结果接入独立宿主维护事务、切换和自动回退。 [S2 主计划](../../development/N3W_T1_UPDATER_SIGNED_SELF_UPDATE_S2_STAGE_EXECUTION_PLAN_20261204.md#uota-02--签名包格式与本地信任根校验)

## 验证入口

- `ha-recovery.pyz check-updater-release` 复用现有 Ed25519 原语，只读固定宿主路径的 Updater 专用信任和已装记录。不可信签名、业务信任 schema、危险的本地文件属性或实测 PYZ 与记录不一致均被拒绝。已签名的前代版本和摘要须匹配当前宿主，目标版本严格高于独立保存的已接受最高版本。过期、降级和回退后的重放被拒绝。
- 签名清单绑定原始 ZIP 摘要及长度、源提交、内部恢复清单、PYZ、checker 字节和兼容声明。读取返回字节已核验的 payload，不落地或执行候选。已验证对象可交给后续持锁执行器；候选试运行仍须校验实际启动、自检和能力。
- 工程 CLI 的 `archive-updater-release` 将原始 manifest 和签名追加到版本目录。相同字节重试复用原记录，冲突版本被拒绝。注入发布中断后，下一次可重新归档且没有暴露残缺版本目录。 [包格式与本地信任](../../../infra/n3w-t1/updater-releases/README.md#signed-updater-package) · [验证源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/00131963eed4c50daa5af2a6ceca9e81c18cb106/tools/n3w_t1_core_updater_self_update.py)

## 精确构建与回归

| 检查 | 结果 |
| --- | --- |
| Updater 专用签名包与 CLI | 30 项通过。覆盖两条入口的可达性、可信签名、错签、改写、重复字段、版本/摘要/源不匹配、非普通成员、逐成员摘要、兼容字段、同版本发布冲突及中断重试。 |
| 原有单组件签名合同 | 97 项通过。 |
| 原有恢复包安装与保护 | 42 项通过。Compose 渲染用例沿用 UOTA-01 的测试进程局部 CLI 路径适配，对源码和宿主路径无写入。 |
| 精确本地恢复包 | 从同一 Git 提交构建两次，目录字节一致。恢复清单 SHA-256 `e02e1b17a01840fb9ceeca5cd98a7429acee4be28857158d8e4946ddbb880b5f`，PYZ SHA-256 `e758d41a723742540cb9f575e9e74e625dd3f7f04cbd17e34cb4d4a38826bad4`。独立 Python 模式可加载新校验入口，原 Manager 新版验收能力查询通过。 |

测试签名、安装前代和归档均仅在测试目录。UOTA-03 仍需把签名包验证、共享锁、实际试运行、前代保存和恢复责任接入同一维护流程。正式签名发行、同候选 CI 收口、实机安装与断电验收分别保留在计划的后续任务。

`TEST_EVIDENCE_IDS=EV-20261204-046`
