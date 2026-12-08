from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "firmware/esphome_rc/components/greenhouse_n3w_core"


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def function_body(source: str, signature: str, next_signature: str) -> str:
    start = source.index(signature)
    end = source.index(next_signature, start)
    return source[start:end]


def test_pairing_commit_persists_boot_session_floor_before_clearing_ack() -> None:
    pairing_h = text(CORE / "n3w_simple_pairing_client.h")
    pairing_cpp = text(CORE / "n3w_simple_pairing_client.cpp")
    component_h = text(CORE / "n3w_simple_product_component.h")
    core_h = text(CORE / "greenhouse_n3w_core.h")

    assert '#include "n3w_core.h"' in pairing_h
    assert "void set_boot_session_store(BootSessionStore *store)" in pairing_h
    assert "BootSessionStore *boot_session_store_{nullptr};" in pairing_h

    finalize = function_body(
        pairing_cpp,
        "SimplePairingClientError SimplePairingClient::finalize_committed_()",
        "SimplePairingClientError SimplePairingClient::complete_terminal_cleanup_(",
    )
    floor_guard = finalize.index("boot_session_store_ == nullptr")
    floor_persist = finalize.index("ensure_initial_boot_session_floor(boot_session_store_)")
    setup_erase = finalize.index("setup_secret_store_->erase()")
    intent_erase = finalize.index("pairing_intent_store_.erase()")
    ack_erase = finalize.index("ack_store_->erase()")

    assert floor_guard < floor_persist < setup_erase < intent_erase < ack_erase
    assert "return SimplePairingClientError::PERSISTENCE_FAILED;" in finalize[floor_guard:setup_erase]

    assert "void set_boot_session_store(BootSessionStore *store)" in component_h
    assert "pairing_client_.set_boot_session_store(store);" in component_h
    assert "GreenhouseN3wCore() { set_boot_session_store(&boot_session_store_); }" in core_h

    setup = function_body(
        core_h,
        "void setup() override",
        "void loop() override",
    )
    assert setup.index("set_boot_session_store(&boot_session_store_);") < setup.index(
        "SimpleProductComponent::setup();"
    )


def test_initial_boot_session_floor_helper_preserves_existing_floor_and_verifies_zero() -> None:
    core_cpp = text(CORE / "n3w_core.cpp")
    helper = function_body(
        core_cpp,
        "CoreError ensure_initial_boot_session_floor(BootSessionStore *store)",
        "CoreError BootSessionManager::begin_provisioned(",
    )

    load_pos = helper.index("store->load(&existing)")
    ok_return = helper.index("if (loaded == StoreStatus::OK)", load_pos)
    save_pos = helper.index("store->save(0)", ok_return)
    verify_load = helper.index("store->load(&verified)", save_pos)
    verify_zero = helper.index("if (verified != 0)", verify_load)

    assert load_pos < ok_return < save_pos < verify_load < verify_zero
    assert "CoreError::DURABILITY_VERIFY_FAILED" in helper[verify_zero:]


def test_persisted_identity_with_missing_counter_remains_fail_closed() -> None:
    core_h = text(CORE / "greenhouse_n3w_core.h")
    begin_fn = function_body(
        core_h,
        "bool begin_boot_session_if_needed_()",
        "int reset_reason_raw_{0};",
    )
    assert "if (!fresh_identity_candidate_ || !provisioned())" in begin_fn
    assert "Provisioned identity has no durable boot-session counter" in begin_fn
    assert "mark_failed();" in begin_fn
