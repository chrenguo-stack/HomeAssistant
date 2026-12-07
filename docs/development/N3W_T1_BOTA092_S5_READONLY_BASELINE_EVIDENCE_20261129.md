# BOTA-09.2 S5 — spare T1 read-only baseline evidence

Date: 2026-11-29. User explicitly approved S5 spare-T1 read-only access only. Evidence: operator-returned terminal output, not direct tool access. No deployment, reboot, USB or transaction writes authorized.

PRODUCT_SOURCE_HEAD=bd16b73e02b8252f4d5291a2a78af202da3b8b48
S4_ARCHIVE_HEAD=501ff9accb7e955ced9b98891557b9804df02ba4
SPARE_T1_IDENTITY=PASS
BOOT_ID=469a56ca-40bf-47bc-a47d-d09ecda7ede4
ARCH=aarch64
ROOT_AVAILABLE_BYTES=4552912896
BROKER_IMAGE=local/n3w-mosquitto:2.1.4-5d96ab48
MANAGER_IMAGE=local/greenhouse-manager:fresh-1cae18039eee
HA_IMAGE=local/n3w-homeassistant:2026.10.4-5881590f
ALL_THREE_RUNNING=true
ALL_RESTART_COUNTS=0
DOCKER_VOLUME_COUNT=0
HA_HTTP_STATUS=401
TRANSACTION_TERMINAL_CHECK=PASS
TRANSACTION_FILES_UNCHANGED=PASS
LIVE_PREDECESSOR_PYZ=PASS
LIVE_PAYLOAD_FILE_COUNT=13
RESULT=S5_READONLY_EVIDENCE_COLLECTED
T1_MUTATION=false

## Terminal records

- upgrade.json COMMITTED / COMMITTED: 5fa6ee0effdeafca0a34bbc143a52d3e1d18990274b7514fdd86f3a61245a915
- manager-upgrade.json absent (canonical upgrade.json present).
- broker-upgrade.json COMMITTED / B10A_COMMITTED: 066c1a823f2974966fd7af9bed63816873bec1d3db1512e9701ba776c4feb6cc
- homeassistant-usb-upgrade.json ROLLED_BACK / U13B_ROLLED_BACK: f99faf6ddf1858649ed52cb5b9a940a691001487fe4b56681cd5b02daa2ba2ba
- DynSec SHA256 b319d0027f67b9d5cf4c06fc4aed3eec45df6a1e11f286f724027cedcfa889cb.
- Broker/HA ledgers, DynSec and boot ID match historical BOTA-09.1 physical evidence.
- All queried systemd units loaded, Result=success. Application and Broker activation active/running, retry timer active/waiting, IPC socket active/running. Certificate lifecycle/startup/retry inactive/dead (oneshot/idle, not a failure).
- No fresh authenticated MQTT or guard execution in this read-only pass; no claim of complete new stack acceptance. Exact container IDs are available in private operator transcript.

## Observed installed payload digests

```text
c6381d8cfa39ffb1fa82ef0bce7705cf7ff80f45ec2144a507cdfc5f69e2b9bd ha-ota-candidate.compose.yml
97c26f3c46977fd0e3954dfbed3e87bdbedbe8c023bf897c2ebe3fa01460f003 ha-ota-monitoring.configuration.yaml
dabda554722edbc46fe98535e24591c3d0cd92f6a30a2800fff4a03a14b7d424 ha-ota-monitoring.manifest.json
94347a2d183fa5ba2a0c3570f48f812f2cd686fecc4d966cc2f904df004b2d1a ha-ota-monitoring.py
3dbd3dde031c3192efa4e2bd0ff9c91b317e4ca246f99fad7491ae60f1a8abab ha-recovery.pyz
101ae89088bf5749e3ec97e853e5c994f2622ac3b72826aba65d89c52a3c4538 n3w-t1-ha-ota-ipc.service
3fe49568640fcd84b53e0b20b1c225b678855fbd28993adabab0fb9048cd5c49 n3w-t1-ha-ota-ipc.socket
8d71ec96b0b25a0236830d1bc14a10ba1d8aa433ea146aa9f365a46f35f6112c n3w-t1-ha-recovery-retry.service
98aa71efe365c5ca87cbe52a587a2e156bb53d41ae9bc9162744028149650b41 n3w-t1-ha-recovery-retry.timer
523369521961bdd392c9f0f4c08633967a1ef0c3d99c149c3f332af1db4e6be3 n3w-t1-ha-recovery-startup.service
505345c5749906919542df4746c19a4c74f3ba6ddd9ace91e53ce32ca299bfdc ota-broker-activation-recovery.conf
a2b1c31276986d1bfb6f46e6e016663cf95fdf7ad30558c5444f53d187954e20 ota-broker-cert-lifecycle-recovery.conf
56122da602fb46af0b3fba6b839dab9cd7ac54905b163a6ed18e124fc14910e2 ota-ha-recovery.conf
```

S5.3 collection passed; exact 13-file match against the operator-returned predecessor manifest has subsequently passed. Do not re-access T1 merely to compare these captured hashes. S5.2 remains open: no associated PR-triggered CI runs returned by available query; absence is not a CI failure or proof of no manual runs. Repository skill Live Validation Efficiency requires repository CI before live deployment. Target-binding workflow includes both S4 skipped checks. Manager A-to-B workflow contains original historical pre-U1 check. Both support manual dispatch. Obtain applicable success on the exact product tree (docs-only successor acceptable only with proven unchanged source tree); no need to rebuild existing frozen HA image indiscriminately. No workflow dispatch capability available in current GitHub connector. Do not bypass these gates.

S5.3=PASS_READONLY_BASELINE_AND_PAYLOAD_MATCH
S5.4=BLOCKED_PENDING_CI_AND_SEPARATE_WRITE_AUTHORIZATION
S6=NOT_AUTHORIZED
MERGE=false
RELEASE=false
MOTA_ENTRY=false

## Manifest comparison closure

Operator returned both local manifests (schema gh.n3w-t1-ha-recovery-install/1). Predecessor source d679188b707c3c7af10f5382176cef98da4ff1f8; candidate source bd16b73e02b8252f4d5291a2a78af202da3b8b48. Compared all 13 names and SHA256 values with the archived live observation: predecessor match 13/13, candidate unchanged 12/13, exactly one intentional difference ha-recovery.pyz (new b04760b7e4b876d12d52180e23e89077eddeb74542ede80303e150c1feb19333). No unexpected drift. S4 already verified manifest byte hashes; this comparison is of operator-returned parsed contents, not an independent read of local manifest bytes. Read-only baseline closure is scoped to the collected checks, not fresh MQTT authentication or guard execution. Revalidate critical baseline at authorized deployment; no further T1 access needed for this comparison. CI and explicit write authorization remain open.
