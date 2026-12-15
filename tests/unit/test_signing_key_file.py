"""Every web worker signs with one key (the demo server's random sign-outs): the key can come
from a file, and two processes reading it make tokens each other accepts."""

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from syntegra.platform.settings import Settings
from syntegra.web.auth import build_keys


def _pem() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def test_the_key_file_gives_every_worker_the_same_key(tmp_path):
    path = tmp_path / "token-key.pem"
    path.write_text(_pem())
    settings = Settings(env="dev", token_signing_key_file=str(path))
    one, two = build_keys(settings), build_keys(settings)  # two workers
    assert one.signing_kid == two.signing_kid and one.signing_kid in two.verify_keys


def test_without_a_key_each_dev_process_has_its_own():
    settings = Settings(env="dev")
    assert build_keys(settings).signing_kid != build_keys(settings).signing_kid


def test_the_inline_key_wins_and_production_needs_one(tmp_path):
    path = tmp_path / "token-key.pem"
    path.write_text(_pem())
    inline = _pem()
    keys = build_keys(
        Settings(env="dev", token_signing_key_pem=inline, token_signing_key_file=str(path))
    )
    assert (
        keys.signing_kid
        == build_keys(Settings(env="dev", token_signing_key_pem=inline)).signing_kid
    )
    with pytest.raises(RuntimeError, match="required outside dev/test"):
        build_keys(Settings(env="prod"))
