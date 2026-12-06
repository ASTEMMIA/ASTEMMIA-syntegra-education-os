"""Verifiable credentials for certificates (CEDA §9.3, ADR-047): framework-free.

A certificate is issued as an Open Badge 3.0 credential, which is a W3C Verifiable Credential 2.0,
secured with a Data Integrity proof using the ``eddsa-jcs-2022`` cryptosuite: the proof options
and the credential are each canonicalised (JSON Canonicalization Scheme), hashed with SHA-256,
and the two hashes signed with the authority's Ed25519 key. The authority is named by a
``did:key`` derived from its public key, so anyone can check a credential offline.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from syntegra.core.canonical import canonical_json

CONTEXTS = [
    "https://www.w3.org/ns/credentials/v2",
    "https://purl.imsglobal.org/spec/ob/v3p0/context-3.0.3.json",
]
_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_ED25519_PUB = b"\xed\x01"  # multicodec prefix of an Ed25519 public key


def b58encode(data: bytes) -> str:
    n = int.from_bytes(data, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return "1" * (len(data) - len(data.lstrip(b"\0"))) + out


def b58decode(text: str) -> bytes:
    n = 0
    for ch in text:
        i = _B58.find(ch)
        if i < 0:
            raise ValueError("not base58")
        n = n * 58 + i
    body = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return b"\0" * (len(text) - len(text.lstrip("1"))) + body


def did_key(public: bytes) -> str:
    return "did:key:z" + b58encode(_ED25519_PUB + public)


def public_of_did(did: str) -> bytes:
    if not did.startswith("did:key:z"):
        raise ValueError("not a did:key")
    raw = b58decode(did.removeprefix("did:key:z"))
    if not raw.startswith(_ED25519_PUB) or len(raw) != 34:
        raise ValueError("not an Ed25519 did:key")
    return raw[2:]


@dataclass(frozen=True, slots=True)
class Authority:
    """The certificate authority's signing key (a 32-byte Ed25519 seed)."""

    seed: bytes

    @property
    def _key(self) -> Ed25519PrivateKey:
        return Ed25519PrivateKey.from_private_bytes(self.seed)

    @property
    def public(self) -> bytes:
        return self._key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)

    @property
    def did(self) -> str:
        return did_key(self.public)

    @property
    def method(self) -> str:
        return f"{self.did}#{self.did.removeprefix('did:key:')}"

    def sign(self, credential: dict[str, Any], created: str) -> dict[str, Any]:
        """The credential with its proof added."""
        options = {
            "@context": credential["@context"],
            "type": "DataIntegrityProof",
            "cryptosuite": "eddsa-jcs-2022",
            "created": created,
            "verificationMethod": self.method,
            "proofPurpose": "assertionMethod",
        }
        signature = self._key.sign(_hash_data(options, credential))
        proof = {k: v for k, v in options.items() if k != "@context"}
        return {**credential, "proof": {**proof, "proofValue": "z" + b58encode(signature)}}


def _hash_data(options: dict[str, Any], document: dict[str, Any]) -> bytes:
    return (
        hashlib.sha256(canonical_json(options)).digest()
        + hashlib.sha256(canonical_json(document)).digest()
    )


def verify(credential: dict[str, Any]) -> bool:
    """Whether the credential's proof is a valid eddsa-jcs-2022 signature by the key it names."""
    try:
        proof = dict(credential["proof"])
        if proof.get("type") != "DataIntegrityProof" or proof.get("cryptosuite") != (
            "eddsa-jcs-2022"
        ):
            return False
        value = proof.pop("proofValue")
        method = str(proof["verificationMethod"])
        public = public_of_did(method.split("#", 1)[0])
        if not str(value).startswith("z"):
            return False
        signature = b58decode(str(value)[1:])
        document = {k: v for k, v in credential.items() if k != "proof"}
        options = {"@context": document["@context"], **proof}
        Ed25519PublicKey.from_public_bytes(public).verify(signature, _hash_data(options, document))
    except InvalidSignature, KeyError, TypeError, ValueError:
        return False
    return True
