# R9-03 · S1 测试通道发布与备用机业务公钥登记

用户于 2026-12-06（新加坡时间）批准在 S1 测试通道发布已验签的 Manager 序号 6，并仅为同一台备用 T1 登记新业务公钥。批准编号为 `R9-03-SPARE-S1-SEQ6-PUBLISH-AND-TRUST`。签名有效至 **2026-12-07 15:55:14（新加坡时间）**。Cloud 经代理访问站点被 HTTP 403 拦截，当前也无备用 T1 的 SSH 会话。 [正式验签报告](artifacts/r9-03-signing/replacement-manager-formal-signature-verification.json) · [已批准目标范围](artifacts/r9-03-signing/business-key-replacement-scope.json)

备用 T1 首次现场回读确认主机身份和冻结 Updater，五个线上元数据文件也已通过校验。209,013,760 字节的镜像下载超过原 7 分钟总时限，流程在写入业务信任前停止。新版步骤 2 已在同一台备用机完成回读和登记。 [现场超时回执](artifacts/r9-03-signing/publication-readback-timeout.json)

## 现场完成回执

2026-12-06 20:25（新加坡时间）启动的现场操作返回 `BUSINESS_TRUST_CUTOVER_VERIFIED`。备用 T1 从现有 S1 测试通道读回全部六个文件。Manager ARM64 TAR 的 209,013,760 字节用时 437 秒，大小和 SHA-256 均与正式签名及独立工件绑定吻合。回执确认业务公钥已登记，索引下限为 `6`。已接纳运行组合仍为 `0.0.6`，独立 Updater 保持 `0.2.0` 和原公钥。 [现场回执](artifacts/r9-03-signing/publication-and-spare-trust-readback.json) · [Manager 工件绑定](artifacts/r9-03-maintenance/manager-arm64-binding.json)

归档时从 Mac 原始回传 ZIP 重新验过索引和发布清单，复核现场回执的主机身份、启动标识、Updater 槽位、已接纳前代、业务公钥、序号和镜像摘要。签名清单继续绑定 Manager 单组件迁移 `0.0.6 → 0.0.7`，并保持现行 HA、Broker 和运行绑定。该次现场发布与登记授权已执行完毕。候选准备和安装未执行。 [独立验签报告](artifacts/r9-03-signing/replacement-manager-formal-signature-verification.json) · [备用机前代](artifacts/r9-03-signing/spare-readback.json)

## 1. 原 Mac 发布前核对

在原 Mac 的 `HomeAssistant_Anti` 仓库目录粘贴执行。使用已有签包输出，无需私钥或签名口令。命令核对完整本地上传目录、当前站点索引签名和有效期。

```bash
(
  set -euo pipefail
  umask 077
  pin='7c4d197d2231b58bf6a0d4ebeb8ee7b3bdbae25b'
  site='https://ota.hahub.top/host/s1-06-test'
  upload="$HOME/Downloads/n3w-r9-03-manager-seq6-replacement/site"
  facts='docs/test-evidence/t1-ota-v1.4-s3/artifacts/r9-03-signing'
  stage=$(mktemp -d)
  trap 'rm -rf -- "$stage"' EXIT
  git fetch 'https://github.com/chrenguo-stack/HomeAssistant_Anti.git' "$pin"
  test "$(git rev-parse FETCH_HEAD)" = "$pin"
  for file in business-key-replacement-scope.json business-key-replacement-public.json replacement-manager-formal-signature-verification.json; do
    git show "$pin:$facts/$file" > "$stage/$file"
  done
  curl -fsS --proto '=https' --max-time 30 "$site/index.json" -o "$stage/current.json"
  curl -fsS --proto '=https' --max-time 30 "$site/index.json.sig" -o "$stage/current.sig"
  python3.12 - "$stage" "$upload" <<'PY'
import base64
import hashlib
import json
import sys
import time
from pathlib import Path

stage, upload = map(Path, sys.argv[1:])
scope = json.loads((stage / "business-key-replacement-scope.json").read_bytes())
public = json.loads((stage / "business-key-replacement-public.json").read_bytes())
proof = json.loads((stage / "replacement-manager-formal-signature-verification.json").read_bytes())
if time.time() >= proof["expires_at_unix"]:
    raise SystemExit("STOP signed_release_expired")
members = proof["return_members"]
bundle = "manager-dc1b3bde17ff/"
files = {
    "index.json": members["index.json"],
    "index.json.sig": members["index.json.sig"],
    bundle + "release.json": members["release.json"],
    bundle + "release.json.sig": members["release.json.sig"],
    bundle + "release.json.compatibility.json": members["compatibility.json"],
    bundle + "image.tar": {"bytes": proof["tar_bytes"], "sha256": proof["tar_sha256"]},
}
for name, expected in files.items():
    path = upload / name
    if not path.is_file() or path.stat().st_size != expected["bytes"]:
        raise SystemExit(f"STOP local_upload_file_missing_or_size_differs {name}")
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != expected["sha256"]:
            raise SystemExit(f"STOP local_upload_sha256_differs {name}")
sha = hashlib.sha256((stage / "current.json").read_bytes()).hexdigest()
if sha == scope["previous_index_sha256"]:
    role = "previous"
elif sha == members["index.json"]["sha256"]:
    role = "replacement"
    sig = (stage / "current.sig").read_bytes()
    if len(sig) != 64 or hashlib.sha256(sig).hexdigest() != members["index.json.sig"]["sha256"]:
        raise SystemExit("STOP published_index_signature_differs")
else:
    raise SystemExit("STOP published_index_differs")
key = base64.b64decode(public[f"{role}_public_key_der_base64"], validate=True)
if hashlib.sha256(key).hexdigest() != scope[f"{role}_business_key_sha256"]:
    raise SystemExit("STOP approved_key_fingerprint_differs")
(stage / "public.der").write_bytes(key)
(stage / "result").write_text("READY_TO_PUBLISH_SEQUENCE_6" if role == "previous" else "SEQUENCE_6_INDEX_ALREADY_PUBLISHED")
PY
  "$(brew --prefix openssl@3)/bin/openssl" pkeyutl -verify -rawin -pubin \
    -keyform DER -inkey "$stage/public.der" -sigfile "$stage/current.sig" -in "$stage/current.json"
  cat "$stage/result"
  printf '\n'
)
```

看到 `READY_TO_PUBLISH_SEQUENCE_6` 后，登录上次发布 S1 用过的站点后台。目标是现有的 `/host/s1-06-test/`。先上传本地 `site/manager-dc1b3bde17ff/` 目录中的四个文件，保留目录名。然后发布同一个 `site/` 目录的 `index.json` 和 `index.json.sig`。如果后台支持成组提交，将两个索引文件一起提交。其他发布目录和历史版本原样保留。看到 `SEQUENCE_6_INDEX_ALREADY_PUBLISHED` 可直接进入步骤 2，核对六个在线文件。任何 `STOP` 先回传终端输出。 [既有 S1 发布入口](../t1-ota-v1.4-s1/20261204-S1-06-manager-https-channel-verification.md)

## 2. 从备用 T1 回读六个在线文件并登记公钥

站点发布完成后，在同一 Mac 仓库目录执行。输入原先已登记的备用 T1 SSH 目标或别名。备用 T1 会以冻结 Updater 验证两份签名，并流式读回约 209 MB 的 Manager TAR。镜像下载总时限为 30 分钟，下载期间约每 30 秒报告收到的字节数。单次底层读取仍使用既有 10 秒等待上限。在线字节、目标设备、实际前代、Updater 和事务空闲状态全部核对后才写入业务信任，并以原权限备份旧策略。整个操作只登记业务新公钥与序号下限 6。 [固定命令源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/abfe8016e520bd42818613be281fbdadf0dfaccb/experiments/n3w_t1_updater/apply_r9_03_spare_business_trust.py)

```bash
(
  set -euo pipefail
  umask 077
  pin='abfe8016e520bd42818613be281fbdadf0dfaccb'
  scripts='experiments/n3w_t1_updater'
  facts='docs/test-evidence/t1-ota-v1.4-s3/artifacts/r9-03-signing'
  printf '备用 T1 的已登记 SSH 目标或别名: '
  IFS= read -r t1_target
  printf '%s\n' "$t1_target" | LC_ALL=C grep -Eq '^([A-Za-z0-9][A-Za-z0-9._-]*@)?[A-Za-z0-9][A-Za-z0-9._-]*$'
  stage=$(mktemp -d)
  trap 'rm -rf -- "$stage"' EXIT
  git fetch 'https://github.com/chrenguo-stack/HomeAssistant_Anti.git' "$pin"
  test "$(git rev-parse FETCH_HEAD)" = "$pin"
  git archive "$pin" "$scripts/inspect_spare_baseline.py" "$scripts/inspect_spare_signing_inputs.py" \
    "$scripts/apply_r9_03_spare_business_trust.py" "$facts/business-key-replacement-scope.json" \
    "$facts/replacement-manager-formal-signature-verification.json" "$facts/business-key-replacement-public.json" |
    tar -x -C "$stage"
  python3.12 - "$stage/$scripts" "$stage/$facts" > "$stage/cutover.py" <<'PY'
import base64
import sys
from pathlib import Path

scripts, facts = map(Path, sys.argv[1:])
print("import base64, json, sys\nfrom types import ModuleType")
for name in ("inspect_spare_baseline", "inspect_spare_signing_inputs", "apply_r9_03_spare_business_trust"):
    path = scripts / f"{name}.py"
    encoded = base64.b64encode(path.read_bytes()).decode()
    print(f"module = ModuleType({name!r})\nsys.modules[{name!r}] = module")
    print(f"exec(compile(base64.b64decode({encoded!r}), {path.name!r}, 'exec'), vars(module))")
names = ("business-key-replacement-scope.json", "replacement-manager-formal-signature-verification.json",
         "business-key-replacement-public.json")
arguments = ", ".join(f"json.loads({(facts / name).read_text()!r})" for name in names)
print(f"raise SystemExit(module.main({arguments}, 'R9-03-SPARE-S1-SEQ6-PUBLISH-AND-TRUST'))")
PY
  ssh -T -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=10 "$t1_target" \
    'sudo -n /usr/bin/python3 -IB -' < "$stage/cutover.py"
)
```

回传最后一行 JSON。`BUSINESS_TRUST_CUTOVER_VERIFIED` 表示六个 HTTPS 文件已回验、仅备用 T1 已登记公钥，且实际运行组合仍为 `0.0.6`。若再返回 `STOP`，回传 JSON 中的下载字节数、用时和原因字段便于定位。候选准备、安装、服务重启、故障注入和 R9-04 等待后续各自的验收或授权。

## 下一步任务计划

签名、精确工件、备用机前代、真实 HTTPS 回读和业务公钥登记均已复核。用户确认后，R9-03 已正式冻结 Manager 单组件候选，交接 R9-04 备用机只读预检。 [R9-03 候选冻结清单](../../development/N3W_T1_OTA_V1_4_1_R9_03_FREEZE_CHECKLIST_20261205.md) · [R9-04 只读预检](20261206-R9-04-spare-read-only-preflight.md)

新版隔离回归共 115 项通过，覆盖真实 Ed25519 发布签名、完整 TAR 的流式摘要、下载超过原 7 分钟仍可通过、新总时限和底层读取超时、索引回读期间变化、过期、事务忙碌、策略备份和恢复。

`TEST_EVIDENCE_IDS=EV-20261206-018,EV-20261206-019,EV-20261206-020,EV-20261206-021,EV-20261206-022`
