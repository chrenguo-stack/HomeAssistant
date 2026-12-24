"""[GPT] N3-L gateway envelopes crossing the shared canonical retention boundary."""
import sqlite3
import test_n3l_manager_integration as n


def test_reopen(tmp_path):
    def post(seq, gw, boot=7):
        raw = n.encode_frame(
            header=n.FrameHeader(frame_type=n.FrameType.TELEM, flags=3, src_short=n.NODE_SHORT,
                                 dst_short=n.GW_PRIMARY_SHORT, key_epoch=1, boot_id=boot, seq=seq),
            body=n.TelemBody(uptime_s=100 + seq, sampled_unix_s=1765980000 + seq,
                             vbat_mv=4680, battery_pct=92,
                             metrics=(n.TelemMetric(bit=0, quality=n.MetricQuality.OK, raw=2345),)),
            system_id=n.SYSTEM_ID, root_key=n.NODE_ROOT_KEY)
        return coordinator.process_gateway_frame(
            n._frame_topic(gw), n._frame_envelope(gateway_id=gw, node_id=n.NODE_ID, raw_frame=raw),
            received_at=n.BASE_TIME)

    a, b = n.GW_PRIMARY_ID, n.GW_BACKUP_ID
    for first in [True, False]:
        coordinator, replay = n._build_coordinator(tmp_path)
        try:
            coordinator.router.bind_node_path(node_id=n.NODE_ID, gateway_id=a,
                                              path_version=1, now=n.BASE_TIME)
            if first:
                for i in range(1, 131):
                    r = post(i, a if i % 2 else b)
                    assert r.status == "accepted" and len(r.messages) == 2
            with sqlite3.connect(tmp_path / "replay.sqlite3") as db:
                count, low, high = db.execute(
                    "SELECT count(*),min(seq),max(seq) FROM n3w_replay_seen").fetchone()
            print(first, count, low, high)
            for i, boot, expected in [(1, 7, "rejected"), (66, 7, "rejected"),
                                       (130, 7, "duplicate"), (131, 6, "rejected")]:
                r = post(i, a, boot)
                assert r.status == expected and not r.messages
            assert coordinator.canonical.snapshot(n.NODE_ID).seq == 130
            if not first:
                assert post(131, b).status == "accepted"
                assert coordinator.router.get_route(n.NODE_ID).active_gateway_id == a
                assert post(1, b, 8).status == "accepted"
                late = post(132, a)
                assert late.status == "rejected" and not late.messages
        finally:
            replay.close()
    assert (count, low, high) == (64, 67, 130)
