# N3-W T1 OTA V1.3 R8V13-09 Fresh Transaction B PREPARE-to-U4 Closure (2026-11-26)

```text
TASK_ID=R8V13-09
SUBSTEP=TX_B_FRESH_PREPARE_TO_U4
SUBSTEP_STATUS=PASS
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=fix/r8v13-07-u11-pending-acceptance-reentry-20261126
PRODUCT_SOURCE_HEAD=c47d24294306be1b121aaadaf7c03f3d144e46b4
LIVE_RECOVERY_PYZ_SHA256=507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0
EXECUTOR_PATH=tools/execution_packages/n3w/t1_ota_r8v13_09/N3W_T1_R8V13_09_TX_B_PREPARE_TO_U4_20261126.py
EXECUTOR_COMMIT=41386dc20e7410630abaef5335f3d09870efbf57
EXECUTOR_SHA256=43584da81fdf3a2cd1b9f41672f3c2e4fe2155d4f51a7d44bd4ae4235d61aedf

TARGET_HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE
TARGET_MANIFEST=infra/n3w-t1/upgrades/homeassistant-2026.10.4.json
TARGET_MANIFEST_BLOB=6966b4fe4d7620ccc436643cc840da9ae95e6010
RELEASE_IDENTITY=homeassistant-r8-v13-2026.10.4
APPROVED_MANIFEST_SHA256=65fe59bdb6f5cf30aa889d6f6d6564419ff33a5ad912e554596cf8be6a47a3fb

TRANSACTION_B_ID=c6f8f9a04f04215a894cb47f0c07f87e125c35e841394de006e3bbee56cc10fb
TRANSACTION_B_FILE_SHA256=e9d24977dedff60bc99c8e5e6ee11abdc94f998da89cb99f1b77f9e239b1ec7d
TRANSACTION_B_STATUS=ACTIVE
TRANSACTION_B_PHASE=U4_READY_TO_INSTALL
TRANSACTION_B_INSTALL_BINDING_SHA256=67d98da3413fffcc2bce8fc8de21aff372cf71361ea3548cc9bf5956fc0a6b55
PREPARED_TARGET_REF=local/n3w-homeassistant:2026.10.4-5881590f
PREPARED_TARGET_SHA256=eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973
PREPARED_TARGET_SIZE=835309535
PREPARED_PREDECESSOR_REF=local/n3w-homeassistant:2026.10.0-0c73235a
PREPARED_PREDECESSOR_SHA256=77f9019474c5256bfb249bb381743cbf0f18c4341236f0b61205a67139d64686
PREPARED_PREDECESSOR_SIZE=2448522752

USB_CAPACITY_EVENT_1=target_archive|before=18336686080|required=835313664|actual=835309535|after=17501372416|capacity_pass=true
USB_CAPACITY_EVENT_2=predecessor_archive|before=17501372416|required=2448527360|actual=2448522752|after=15052845056|capacity_pass=true
USB_AVAILABLE_BYTES_AFTER=15052845056
ROOT_AVAILABLE_BYTES_AFTER=4676354048
FINAL_LAUNCH_SHA256=6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d
FINAL_SELF_TEST_SHA256=d9c38d0fc1a8e3bd1e1edc44e5ab919996de50504ac24e9b9b1664f0e7688019
INSTALL_AUTHORITY_RESIDUE=OLD_TERMINAL_TX_A_ONLY

TARGET_2026_10_4_PRESENT_AFTER_PREPARE=false
TRANSACTION_A_REPLAY=false
INSTALL_INTENT=false
INSTALL_AUTHORITY_ISSUED_FOR_TX_B=false
HA_INSTALL_OR_CUTOVER=false
BROKER_OTA=false
HOST_REBOOT=false
MANDATORY_STOP_BOUNDARY=U4_READY_TO_INSTALL
SECRET_VALUES_INCLUDED=false
RESULT=R8V13_09_TX_B_PREPARE_TO_U4_PASS
```

## 1. Summary

Under explicit operator authorization (`N3W_T1_R8V13_09_TX_B_PREPARE_APPROVED=YES`), executed `N3W_T1_R8V13_09_TX_B_PREPARE_TO_U4_20261126.py` (`41386dc...`, SHA256 `43584da8...`) against the spare T1 using the exact frozen `2026.10.4` target manifest (`infra/n3w-t1/upgrades/homeassistant-2026.10.4.json`, blob `6966b4fe...`) and frozen archive (`eba1da95...`, 835,309,535 bytes).

1. **Pre-mutation rebind**: `PASS` (`LIVE_2026_10_0_LAUNCH_SHA256=6df314ff...`, monitoring self-test `28eab3bf...`, bound USB `/mnt/n3w-ha-r8-predecessor` 18,336,690,176 bytes free, root 4,674,621,440 bytes free).
2. **Candidate materialization**: `CANDIDATE_MATERIALIZED=PASS` (`APPROVED_MANIFEST_SHA256=65fe59bd...`, internal spool verified and later automatically retired on U4 completion).
3. **Fresh transaction B creation & V1.3 dynamic-capacity PREPARE (`U1 → U4`)**:
   - Created fresh transaction B `c6f8f9a04f04215a894cb47f0c07f87e125c35e841394de006e3bbee56cc10fb` (`TX_FILE_SHA256=e9d24977...`);
   - Sequential V1.3 per-operation dynamic USB capacity admission passed for both `target_archive` (835,309,535 bytes, `eba1da95...`) and `predecessor_archive` (2,448,522,752 bytes, `77f90194...`), both verified and fsynced under `N3W-OTA/c6f8f9a0.../` while preserving transaction A `N3W-OTA/86b2fb28.../` untouched;
   - Reached `ACTIVE / U4_READY_TO_INSTALL` and stopped cleanly at the mandatory U4 boundary.
4. **Post-PREPARE runtime & safety invariants**:
   - Internal spool retired (`ROOT_AVAILABLE_BYTES_AFTER=4,676,354,048`); USB free after PREPARE `15,052,845,056` bytes (~14.02 GiB);
   - Home Assistant remained continuously running on exact `2026.10.0-0c73235a` (`FINAL_LAUNCH_SHA256=6df314ff...`, `FINAL_SELF_TEST_SHA256=d9c38d0f...`);
   - Target `2026.10.4` Docker image is NOT loaded (`TARGET_2026_10_4_PRESENT_AFTER_PREPARE=false`); zero INSTALL intent, zero INSTALL authority for transaction B, zero service stop/cutover/reboot.

## 2. Next Boundary

Stops cleanly before `R8V13-09` Step 2 (`INSTALL / cutover`: `U4 → U5 → U13A_COMMITTED`), which requires separate explicit operator authorization (`N3W_T1_R8V13_09_TX_B_INSTALL_APPROVED=YES`).
