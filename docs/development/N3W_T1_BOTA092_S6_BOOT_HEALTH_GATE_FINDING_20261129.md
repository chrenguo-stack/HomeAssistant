# BOTA-09.2 S6 attempt 01 — boot health gate finding

Operator-returned terminal evidence 2026-11-29; exact deployed source bd16b73e02b8252f4d5291a2a78af202da3b8b48, PYZ b04760b7e4b876d12d52180e23e89077eddeb74542ede80303e150c1feb19333. Prior archive 1f22f4ffb6120bfe62346f2c1f537dcc9416d13b. New boot bc2c81e2-ddfd-4eab-91b4-4ee9a47d732d (pre 469a56ca-40bf-47bc-a47d-d09ecda7ede4). Real B7 SIGKILL -9, tx 904bd8186e800c882ae5fe84c4c46a8f680d1e7d52704b66c6c83a7471a78f13, mid ledger sha256 7c2d4404f4483a1328af59ad7a9299b16c0875ae82fc5f0c25581f97acfed8a0; backup verified, HA terminal ledger absent at boot.

## Timeline (kernel monotonic seconds)
- 29.752 and 33.844: broker/application boot guards skipped initial activation.
- 33.871 startup begins; 48.130 broker and 56.435 application owners started.
- 70.418 startup failure_reason UpdaterError (generic); 70.830 exits 1; 70.838 multi-user.target reached.
- 70.844 retry starts, stops/restarts both owners; application owner starts 105.574.
- 117.222 retry failure_reason UpdaterError; 117.641 exit 1; 117.649 systemd Startup finished.
- 117.679 second retry; owners stopped and restarted again; application owner starts 150.076.
- 207.686 retry BROKER_ROLLED_BACK; 207.939 successful finish. Later terminal no-op retries.

## Final observed state
- Same tx B10B_ROLLED_BACK, failure_code broker_target_start_interrupted, rollback_step COMPLETED, terminal ledger SHA256 5fc2ea3f5c135136e2d2d872322d93f2b83b3f8fe65809df6163f527f1e093bd.
- Broker restore CLEANED, duplicate_overwrite_skipped=true, live_inode=published_inode=60451. Canary absent; DynSec SHA256 b319d0027f67b9d5cf4c06fc4aed3eec45df6a1e11f286f724027cedcfa889cb unchanged.
- HA U13B_ROLLED_BACK restored SHA256 f99faf6ddf1858649ed52cb5b9a940a691001487fe4b56681cd5b02daa2ba2ba; Manager COMMITTED SHA256 5fa6ee0effdeafca0a34bbc143a52d3e1d18990274b7514fdd86f3a61245a915 unchanged.
- APPLICATION_STATE=running HEALTH_STATE=HEALTHY, system state degraded (not full OS health), Broker 2.1.4-5d96ab48, HA 2026.10.4-5881590f, Manager fresh-1cae18039eee; both existing MQTT authentication true, HA HTTP401, zero Docker volumes.
- STARTUP_DISPATCH=PASS, STARTUP_DIRECT_RECOVERY=FAIL, RETRY_AUTONOMOUS_RECOVERY=PASS, S6=NOT_PASS, S7=BLOCKED. No further live mutation needed for diagnosis.

## Source finding and confidence
LocalHost._system_health_v2 rejects all systemctl is-system-running states except running/degraded. During boot, startup oneshot is WantedBy multi-user.target, so global boot completion can depend on the very recovery task that calls start_services -> wait_services -> observe_v2 -> _system_health_v2. Retry can likewise run during early boot. Both failures before Startup finished and success after it strongly support this structural defect. However exception text was sanitized to UpdaterError, so exact historical exception not proven. Do not claim root cause certainty. Independently test this defect and narrowly allow starting only in Broker recovery entrypoint with all existing relevant units, failed-unit checks, cert quiescence, image, MQTT and HTTP gates preserved. Do not wait for global boot completion inside a boot-critical task, disable startup, or weaken normal admission. Improve safe error code visibility for this exact condition. No T1 writes/reboot or merge until new exact local validation and separate live scope approved. Existing retry path and HA precedence preserved.
