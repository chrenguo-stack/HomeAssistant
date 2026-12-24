# [GPT] Isolated source-only suite, run at the pinned C root in a disposable workspace.
set -eu
test "$(git rev-parse HEAD)" = ded732f921ac992e6a3686ae464fba1df9fb4acf
umask 022
unset T1_BROKER_LAB T1_MANAGER_LAB
export PYTHONPATH=.:tools:tests/tools:host/greenhouse-manager/src:host/greenhouse-manager/tests/runtime
scratch=$(mktemp -d /dev/shm/verify04.XXXXXX)
case "$1" in
tools) set -- tests/tools/test_n3w_t1_{broker_ota,broker_authenticated_readiness,clean_reference_r2a,core_updater,core_updater_a2,core_updater_self_update,core_updater_ha_data_evidence,core_updater_ha_usb_r2,core_updater_broker_engine,core_updater_manager_data,f4_activation_host,f4_certificate_runtime_guard,f4_reboot_verify,f4_package_builder,ota_v1_3_dynamic_usb_capacity}.py ;;
manager) set -- host/greenhouse-manager/tests/runtime/test_{ha_update,mqtt_discovery_retry,mqtt_ota_control_plane,mqtt_service,n3w_canonical_ingress,node_retirement_runtime,replay_registry,t1_ota_ipc,t1_ota_manager,t1_ota_runtime_wiring,n3l_m7a_02_registration_retirement}.py ;;
*) exit 2 ;;
esac
python -m pytest -qrs --tb=short --basetemp="$scratch" "$@"
