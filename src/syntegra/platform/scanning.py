"""Malware scanning of uploaded files before release (CEDA §26.1, §15; ADR-034).

* ``ClamdScanner`` streams the file to a ClamAV daemon (``clamd``) over TCP with INSTREAM; the
  daemon runs beside the application with signatures kept current by ``freshclam``.
* ``DevScanner`` (dev/test) finds only the EICAR test file.

A scanner that cannot be reached raises :class:`ScannerUnavailable`; the caller holds the file
as "pending" and nobody can download it until a later scan finds it clean.
"""

from __future__ import annotations

import asyncio
import struct
from dataclasses import dataclass
from typing import Protocol

from syntegra.platform.settings import Settings

EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
CHUNK = 64 * 1024


class ScannerUnavailable(Exception):
    pass


@dataclass(frozen=True, slots=True)
class ScanResult:
    clean: bool
    signature: str | None = None


class Scanner(Protocol):
    async def scan(self, data: bytes) -> ScanResult: ...


class DevScanner:
    def __init__(self) -> None:
        self.down = False  # tests switch this on to see files held as pending

    async def scan(self, data: bytes) -> ScanResult:
        if self.down:
            raise ScannerUnavailable("dev scanner is down")
        if EICAR in data:
            return ScanResult(False, "Eicar-Test-Signature")
        return ScanResult(True)


class ClamdScanner:
    def __init__(self, host: str, port: int = 3310, timeout: float = 30) -> None:
        self.host, self.port, self.timeout = host, port, timeout

    async def scan(self, data: bytes) -> ScanResult:
        try:
            return await asyncio.wait_for(self._scan(data), self.timeout)
        except (OSError, TimeoutError, asyncio.IncompleteReadError) as exc:
            raise ScannerUnavailable(f"clamd: {exc!r}") from exc

    async def _scan(self, data: bytes) -> ScanResult:
        reader, writer = await asyncio.open_connection(self.host, self.port)
        try:
            writer.write(b"zINSTREAM\0")
            for i in range(0, len(data), CHUNK):
                part = data[i : i + CHUNK]
                writer.write(struct.pack("!I", len(part)) + part)
            writer.write(struct.pack("!I", 0))
            await writer.drain()
            reply = (await reader.readuntil(b"\0"))[:-1].decode(errors="replace").strip()
        finally:
            writer.close()
        return parse_reply(reply)


def parse_reply(reply: str) -> ScanResult:
    """``stream: OK`` · ``stream: Win.Test.EICAR_HDB-1 FOUND`` · ``... ERROR``."""
    _, _, verdict = reply.partition(": ")
    if verdict == "OK":
        return ScanResult(True)
    if verdict.endswith(" FOUND"):
        return ScanResult(False, verdict[: -len(" FOUND")])
    raise ScannerUnavailable(f"clamd: {reply[:200]}")


def build_scanner(settings: Settings) -> Scanner:
    if settings.malware_scanner == "clamd":
        if not settings.clamd_host:
            raise RuntimeError("SYNTEGRA_CLAMD_HOST is required for clamd")
        return ClamdScanner(settings.clamd_host, settings.clamd_port)
    if settings.env not in ("dev", "test"):
        raise RuntimeError("a malware scanner (clamd) is required outside dev/test")
    return DevScanner()
