"""A tiny authoritative-style DNS responder for TXT lookups in E2E tests.

The edge host resolves "_superserver.<domain>" TXT records through a nameserver
given by DOMAIN_VERIFY_NAMESERVER=ip:port. Tests point it here and control the
records with set_txt / clear / set_failure:

    dns = FakeDNS().start()
    dns.set_txt("_superserver.example.test", ["tok_abc"])   # published
    dns.set_failure("_superserver.broken.test")              # SERVFAIL
    dns.stop()

Names with no record answer NXDOMAIN, which is how an absent TXT looks.
"""

from __future__ import annotations

import socket
import struct
import threading

TYPE_TXT = 16
CLASS_IN = 1


def _parse_question(data: bytes):
    """Returns (qname, qtype, question_end_offset) for the first question."""
    labels = []
    pos = 12
    while True:
        length = data[pos]
        if length == 0:
            pos += 1
            break
        labels.append(data[pos + 1 : pos + 1 + length].decode("ascii").lower())
        pos += 1 + length
    qtype, _qclass = struct.unpack("!HH", data[pos : pos + 4])
    return ".".join(labels), qtype, pos + 4


def _txt_rdata(values: list[str]) -> bytes:
    out = b""
    for value in values:
        raw = value.encode("ascii")
        # Each character-string is length-prefixed and at most 255 bytes.
        for start in range(0, max(len(raw), 1), 255):
            chunk = raw[start : start + 255]
            out += bytes([len(chunk)]) + chunk
    return out


class FakeDNS:
    def __init__(self, host: str = "127.0.0.1"):
        self.host = host
        self.records: dict[str, list[str]] = {}
        self.failures: set[str] = set()
        self._lock = threading.Lock()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind((host, 0))
        self._sock.settimeout(0.2)
        self.port = self._sock.getsockname()[1]
        self._running = False
        self._thread: threading.Thread | None = None

    def start(self) -> "FakeDNS":
        self._running = True
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=2)
        self._sock.close()

    def set_txt(self, name: str, values: list[str]) -> None:
        with self._lock:
            self.records[name.lower()] = list(values)

    def clear(self, name: str) -> None:
        with self._lock:
            self.records.pop(name.lower(), None)

    def set_failure(self, name: str) -> None:
        with self._lock:
            self.failures.add(name.lower())

    def clear_failure(self, name: str) -> None:
        with self._lock:
            self.failures.discard(name.lower())

    def _answer(self, query: bytes) -> bytes:
        qid = query[:2]
        qname, qtype, question_end = _parse_question(query)
        question = query[12:question_end]
        with self._lock:
            failing = qname in self.failures
            values = self.records.get(qname)
        if failing:
            rcode, answers = 2, b""  # SERVFAIL
            count = 0
        elif values is None:
            rcode, answers, count = 3, b"", 0  # NXDOMAIN
        elif qtype != TYPE_TXT:
            rcode, answers, count = 0, b"", 0
        else:
            rdata = _txt_rdata(values)
            # Name is a pointer to the question name at offset 12.
            answers = struct.pack("!HHHIH", 0xC00C, TYPE_TXT, CLASS_IN, 60, len(rdata)) + rdata
            rcode, count = 0, 1
        flags = 0x8180 | rcode  # response, recursion available
        header = qid + struct.pack("!HHHHH", flags, 1, count, 0, 0)
        return header + question + answers

    def _serve(self) -> None:
        while self._running:
            try:
                query, addr = self._sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                self._sock.sendto(self._answer(query), addr)
            except Exception:
                continue
