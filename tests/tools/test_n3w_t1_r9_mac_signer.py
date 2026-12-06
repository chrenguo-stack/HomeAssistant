import subprocess
import sys
import warnings
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).resolve().parents[2] / "experiments/n3w_t1_updater"))
import build_r9_03_manager_channel as signing

OPENSSL = "/usr/bin/openssl"
FIXTURE_PASSPHRASE = "encrypted signing fixture"


@pytest.fixture
def encrypted_key(tmp_path):
    private = tmp_path / "fixture.pem"
    password = (FIXTURE_PASSPHRASE + "\n").encode()
    subprocess.run(
        (OPENSSL, "genpkey", "-algorithm", "ED25519", "-aes-256-cbc", "-pass", "stdin", "-out", str(private)),
        input=password, check=True,
    )
    public = subprocess.check_output(
        (OPENSSL, "pkey", "-in", str(private), "-passin", "stdin", "-pubout", "-outform", "DER"), input=password,
    )
    return private, public


def test_one_prompt_decrypts_the_key_and_both_signatures_verify(tmp_path, encrypted_key, monkeypatch):
    private, public = encrypted_key
    prompts = []

    def getpass(prompt):
        prompts.append(prompt)
        return FIXTURE_PASSPHRASE

    monkeypatch.setattr(signing.getpass, "getpass", getpass)
    sign, verify = signing.openssl_callbacks(OPENSSL, private, tmp_path, expected_public=public)
    assert prompts == []
    for payload in (b"index", b"manifest"):
        signature = sign(payload)
        verify(public, payload, signature)
    assert len(prompts) == 1


@pytest.mark.parametrize(("wrong", "expected"), [
    ("passphrase", "signing_private_key_unlock_failed"),
    ("public", "signing_private_key_public_mismatch"),
    ("terminal", "interactive_terminal_required_for_signing"),
])
def test_rejects_unlock_failure_before_writing_the_payload(tmp_path, encrypted_key, monkeypatch, wrong, expected):
    private, public = encrypted_key

    def getpass(_):
        if wrong == "terminal":
            warnings.warn("insecure input", signing.getpass.GetPassWarning, stacklevel=1)
        return "wrong fixture value" if wrong == "passphrase" else FIXTURE_PASSPHRASE

    monkeypatch.setattr(signing.getpass, "getpass", getpass)
    sign, _ = signing.openssl_callbacks(
        OPENSSL, private, tmp_path, expected_public=b"wrong public DER" if wrong == "public" else public,
    )
    with pytest.raises(ValueError, match=expected):
        sign(b"index")
    assert not (tmp_path / "payload").exists()
