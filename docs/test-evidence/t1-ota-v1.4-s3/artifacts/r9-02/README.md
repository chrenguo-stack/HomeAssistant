# R9-02 Linux 浏览器夹具

本目录保存隔离验证的入口与脱敏观察。业务镜像、U 盘、发行 HTTPS 和信任根使用仓库既有测试夹具。运行只使用本机夹具地址，HA 与 MQTT 服务需已启动。

- HA Core 2026.10.4 的原生前端通过 HTTP `127.0.0.1:38123` 提供。启用 `frontend`、`config`、`lovelace`、`history`，按 `infra/compose/c06b2c-history-projection-e2e/homeassistant/core.config_entries.template.json` 的 MQTT 条目连接回环 Broker。使用 MQTT 发现，HA 当前夹具账户由 `R902_HA_USERNAME`（默认 `r9lab`）和 `R902_HA_PASSWORD` 指定。
- Broker 用 `eclipse-mosquitto:2` 的归档 digest，在 `127.0.0.1:31883` 提供 MQTT，容器名默认 `n3w-r902-broker`，可用 `R902_BROKER_CONTAINER` 指定。禁用匿名，配置三个隔离账户 `ha`、`manager`、`observer`，使用夹具密码 `R902_MQTT_PASSWORD`。Manager 断连例会停止并重启这个专用容器。
- 在测试虚拟环境安装被测提交的 `host/greenhouse-manager[dev]` 和 Playwright。需要本机 `/usr/bin/chromium` 和 OpenSSL。设定 `R902_REPO`（源码检出）、`R902_LAB_ROOT`（日志目录的父路径）、`R902_FROZEN_PYZ`（已验证的 0.2.0 PYZ）。
- 用 `python verify_artifacts.py DOWNLOAD_ROOT` 验证每个原始 ZIP，目录下每个 ZIP 放在各自子目录。业务候选和输入摘要见主验收页。
- 用同一个虚拟环境 Python 依次运行 `browser_ota.py homeassistant prepare_install`、`browser_ota.py broker rollback`、`browser_ota.py manager unknown_outcome` 和 `browser_ota.py manager lost_response`。同一组 HA、MQTT 和状态页端口须串行使用。每例使用新的临时事务根和实验签名密钥。

归档事件只保留操作、持久状态、公开测试摘要和经过脱敏的可见文案。
