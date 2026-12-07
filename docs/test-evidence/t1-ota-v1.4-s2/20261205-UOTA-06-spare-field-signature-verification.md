# UOTA-06 · 备用 T1 现场签名原件复验

2026-12-05（新加坡时间），从操作员 Mac 收齐本次试运行的三份公开原件。用 OpenSSL 对上传清单的原始字节执行 Ed25519 分离签名验证，结果为 `Signature Verified Successfully`。清单和公钥的 SHA-256 与现场准备回执一致，清单摘要亦与已提交的激活事务一致。 [现场回执 EV-20261205-036](20261205-UOTA-06-spare-signed-trial-accepted.md)

| 公开原件 | 字节数 | SHA-256 |
| --- | ---: | --- |
| [manifest.json](artifacts/uota06-spare-signed-trial/manifest.json) | 1382 | `448ae132ae3ff6f36f25b6a29e21b3347cd346c1b351d1ea5b962da8b53580ff` |
| [manifest.sig](artifacts/uota06-spare-signed-trial/manifest.sig) | 64 | `e9d24f9da5022cdd2ceca1555c066e9c08ff0be5c0bf997f37d5fe77304df89a` |
| [updater-public.der](artifacts/uota06-spare-signed-trial/updater-public.der) | 44 | `90e381d5c5478adb02c18844576be430ddc143000cc1f8af7a72a156c3a72d24` |

清单签名状态为 `APPROVED`，签名清单所载有效期截至 2026-12-05 11:24:23（新加坡时间）。去掉 `release_state` 与 `expires_at_unix` 后，余下字段与首次迁移后冻结的签名输入逐项一致。按原合同规范化复算的摘要为 `8dd31b01acd33fe3114f8d5d333f672e69dadd009eb6aa8666bfdd5af4b816fd`。清单绑定原始 Actions 候选 `15860198124`、已验收兼容前代 `0.1.0` 和现场实际提交的 `0.2.0`。 [冻结签名输入](20261205-UOTA-06-spare-first-migration-accepted.md#冻结候选签名输入)

在本文件所在目录可复验签名。

```bash
cd artifacts/uota06-spare-signed-trial
openssl pkeyutl -verify -pubin -keyform DER -inkey updater-public.der \
  -sigfile manifest.sig -rawin -in manifest.json
```

原件归档用于复核历史备用机验收。一次性授权已由现场事务消费。本次复验全程离线。

`TEST_EVIDENCE_IDS=EV-20261205-038`
