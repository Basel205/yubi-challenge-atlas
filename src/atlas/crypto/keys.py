"""Ed25519 ephemeral run keys and key-id derivation (Section 8.3)."""

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from atlas.core.errors import ContractViolation
from atlas.core.hashing import sha256_hex


class RunVerifier:
    """Public-key verifier held by Executor and independent Verifier (no private key)."""

    __slots__ = ("_key_id", "_pem", "_public_key", "_raw_hex")

    def __init__(self, public_key: Ed25519PublicKey) -> None:
        self._public_key: Ed25519PublicKey = public_key
        raw = public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        self._key_id: str = sha256_hex(raw)[:16]
        self._raw_hex: str = raw.hex()
        self._pem: str = public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("ascii")

    @classmethod
    def from_pem(cls, pem_text: str) -> "RunVerifier":
        """Load public verifier from PEM-encoded SubjectPublicKeyInfo."""
        loaded = serialization.load_pem_public_key(pem_text.encode("ascii"))
        if not isinstance(loaded, Ed25519PublicKey):
            raise ContractViolation("Expected Ed25519 public key in PEM")
        return cls(loaded)

    @classmethod
    def from_raw_hex(cls, hex_str: str) -> "RunVerifier":
        """Load public verifier from 64-char hex-encoded raw 32-byte Ed25519 key."""
        raw = bytes.fromhex(hex_str)
        if len(raw) != 32:
            raise ContractViolation("Ed25519 public key must be 32 raw bytes")
        return cls(Ed25519PublicKey.from_public_bytes(raw))

    @property
    def key_id(self) -> str:
        """16-hex-character key fingerprint sha256(public_key_raw)[:16]."""
        return self._key_id

    @property
    def public_key_hex(self) -> str:
        """Hex encoding of raw 32-byte Ed25519 public key."""
        return self._raw_hex

    @property
    def public_key_pem(self) -> str:
        """PEM-encoded Ed25519 public key written to public_key.pem."""
        return self._pem

    def verify(self, message: bytes, signature: bytes) -> bool:
        """Verify an Ed25519 signature over message bytes."""
        try:
            self._public_key.verify(signature, message)
            return True
        except InvalidSignature:
            return False

    def __repr__(self) -> str:
        return f"RunVerifier(key_id={self._key_id!r})"


class RunSigner:
    """Ephemeral Ed25519 signer held exclusively by the Compliance Gate (Section 8.3).

    Private key bytes are never written to disk, logged, derived from master_seed,
    or exposed via __repr__ / __str__.
    """

    __slots__ = ("_private_key", "_verifier")

    def __init__(self, private_key: Ed25519PrivateKey) -> None:
        self._private_key: Ed25519PrivateKey = private_key
        self._verifier: RunVerifier = RunVerifier(private_key.public_key())

    @classmethod
    def generate(cls) -> "RunSigner":
        """Generate an ephemeral Ed25519 run keypair from OS entropy (never from PRNG)."""
        return cls(Ed25519PrivateKey.generate())

    @classmethod
    def from_test_seed(cls, seed32: bytes) -> "RunSigner":
        """Construct deterministic signer strictly for isolated unit/verifier tests."""
        if len(seed32) != 32:
            raise ContractViolation("Test seed for Ed25519 key must be 32 bytes")
        return cls(Ed25519PrivateKey.from_private_bytes(seed32))

    @property
    def verifier(self) -> RunVerifier:
        """Return public-only RunVerifier companion."""
        return self._verifier

    @property
    def key_id(self) -> str:
        """16-hex-char fingerprint of the public key."""
        return self._verifier.key_id

    def sign(self, message: bytes) -> bytes:
        """Sign message bytes with Ed25519 private key."""
        return self._private_key.sign(message)

    def __repr__(self) -> str:
        return f"RunSigner(key_id={self.key_id!r})"

    def __str__(self) -> str:
        return repr(self)
