from test_n3w_t1_core_updater_bootstrap import host, ready_switch, test_ipc_switch_process_output as probe
def test_exec_gap(ready_switch, tmp_path):
    probe(ready_switch,tmp_path,"exec")
