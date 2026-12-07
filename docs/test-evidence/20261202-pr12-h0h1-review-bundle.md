# PR #12 · H0/H1 评审包基线修复

2026-12-02（新加坡时间）。修复绑定 `6a52e1ea59eee09f582ea2557620ac293b3acb54` / tree `f5c992fb75954f7a973a009ebd3c34d675dbe1f5`。

[失败作业 143076788440](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46768874614/job/143076788440) 的 151 项定向测试通过。评审包步骤将目标分支 tip 直接当成 PR 源码的祖先并在检查处退出。远端 `main` 为 `92e90cb2a71e30a7d429538009fce5984a324c4c`，共同祖先为 `36f9f344e7b2783cd65bad3add4b08abcd7dff78`。目标分支自共同祖先只修改了两份开发流程文档。原日志没有打印解析后的 SHA，本地用上述远端引用复现了祖先判断。

工作流明确检出并测试 PR head，打包前核对检出 SHA。包内 `BASE_SHA` 保留目标分支实际 SHA，新增 `PATCH_BASE_SHA` 记录补丁采用的唯一共同祖先，`SOURCE_SHA` 绑定被测源码。若目标分支相对补丁基线还有其他文件的净变化，打包步骤失败。补丁、文件清单、三份 harness 结果及校验和继续上传。

## 本地验证

- 沿用工作流的定向测试清单，云端 Debian 13 / Python 3.12.14 下 151 通过。CI 策略测试 3 通过，策略对齐、仓库安全扫描和 Git 差异检查通过。
- 从工作流提取实际 Bash 打包步骤，在隔离目录验证真实 PR 谱系、基线已是祖先、目标分支仅文档漂移、检出 SHA 错误、目标分支源码漂移五种场景。前三种生成包并通过 SHA256SUMS，二进制补丁通过独立 Git index 应用到 `PATCH_BASE_SHA` 后得到 `SOURCE_SHA` 的完整树。后两种在写补丁前失败。
- EV-20261202-013 记录本地验证。验证使用 Git 与合成文件，范围限于 H0/H1 CI，未访问设备或生产环境。

## GitHub Actions 复核

[运行 46770451998](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46770451998/job/143082264554) 绑定 `06c36c12559fd520f677793ff4b7015140e448b0` / tree `0bc082914d78e71716ff83a37e94863c046eefff`。151 项测试、三个 host-only harness、评审包生成和上传均通过。日志记录 `BASE_SHA=92e90cb2a71e30a7d429538009fce5984a324c4c`、`PATCH_BASE_SHA=36f9f344e7b2783cd65bad3add4b08abcd7dff78`、`SOURCE_SHA=06c36c12559fd520f677793ff4b7015140e448b0`，补丁校验和通过。

[评审包工件 15550514512](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46770451998/artifacts/15550514512) 的归档 SHA-256 为 `331641cb01172c6cee40f8ab51fdba36c31e5d25c46ec4a7a17bcfdfe54dd557`。EV-20261202-014 绑定该运行和工件。
