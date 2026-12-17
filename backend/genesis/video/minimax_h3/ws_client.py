"""Small stdlib-only receiver for the owned Comfy websocket (no binary previews)."""
import base64
import hashlib
import json
import os
import socket
import struct


class Events:
    def __init__(self, port, client_id):
        self.socket = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.buffer = b""
        self.fragments = b""
        key = base64.b64encode(os.urandom(16)).decode()
        request = (f"GET /ws?clientId={client_id} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                   f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        try:
            self.socket.sendall(request.encode("ascii"))
            while b"\r\n\r\n" not in self.buffer:
                chunk = self.socket.recv(8192)
                if not chunk:
                    raise ConnectionError("H3 websocket handshake closed")
                self.buffer += chunk
                if len(self.buffer) > 65536:
                    raise ValueError("H3 websocket handshake too large")
            headers, self.buffer = self.buffer.split(b"\r\n\r\n", 1)
            expected = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
            if b" 101 " not in headers.split(b"\r\n", 1)[0] or expected.lower() not in headers.lower():
                raise ConnectionError("H3 websocket handshake rejected")
            self.socket.settimeout(0.25)
        except BaseException:
            self.socket.close()
            raise

    def _pong(self, payload):
        mask = os.urandom(4)
        self.socket.sendall(bytes([0x8A, 0x80 | len(payload)]) + mask +
                            bytes(value ^ mask[i % 4] for i, value in enumerate(payload)))

    def poll(self):
        events = []
        try:
            chunk = self.socket.recv(65536)
            if not chunk:
                raise ConnectionError("H3 progress connection closed")
            self.buffer += chunk
        except socket.timeout:
            pass
        while len(self.buffer) >= 2:
            first, second = self.buffer[:2]
            size, offset = second & 127, 2
            if size in (126, 127):
                count = 2 if size == 126 else 8
                if len(self.buffer) < offset + count:
                    break
                size = int.from_bytes(self.buffer[offset:offset + count], "big")
                offset += count
            mask = None
            if second & 128:
                if len(self.buffer) < offset + 4:
                    break
                mask = self.buffer[offset:offset + 4]
                offset += 4
            if size > 16 * 1024 * 1024:
                raise ValueError("H3 progress frame too large")
            if len(self.buffer) < offset + size:
                break
            payload, self.buffer = self.buffer[offset:offset + size], self.buffer[offset + size:]
            if mask:
                payload = bytes(value ^ mask[i % 4] for i, value in enumerate(payload))
            opcode = first & 15
            if opcode == 8:
                raise ConnectionError("H3 progress connection closed")
            if opcode == 9:
                self._pong(payload)
            if opcode == 1 or opcode == 0:
                self.fragments += payload
                if first & 128:
                    events.append(json.loads(self.fragments.decode("utf-8")))
                    self.fragments = b""
        return events

    def close(self):
        self.socket.close()
