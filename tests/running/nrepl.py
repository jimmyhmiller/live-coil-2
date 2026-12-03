"""A small nREPL client for the tests: bencode over a socket."""
import socket
import time


def encode(value) -> bytes:
    if isinstance(value, dict):
        return b"d" + b"".join(encode(k) + encode(v) for k, v in sorted(value.items())) + b"e"
    if isinstance(value, list):
        return b"l" + b"".join(encode(v) for v in value) + b"e"
    if isinstance(value, int):
        return b"i%de" % value
    data = value if isinstance(value, bytes) else value.encode()
    return b"%d:%s" % (len(data), data)


def decode(data: bytes, at: int = 0):
    """The value at AT and the position after it; raises IndexError when DATA stops short."""
    head = data[at:at + 1]
    if head == b"":
        raise IndexError
    if head == b"d":
        at += 1
        out = {}
        while data[at:at + 1] != b"e":
            if at >= len(data):
                raise IndexError
            key, at = decode(data, at)
            out[key], at = decode(data, at)
        return out, at + 1
    if head == b"l":
        at += 1
        out = []
        while data[at:at + 1] != b"e":
            if at >= len(data):
                raise IndexError
            item, at = decode(data, at)
            out.append(item)
        return out, at + 1
    if head == b"i":
        end = data.index(b"e", at)
        return int(data[at + 1:end]), end + 1
    colon = data.find(b":", at)
    if colon < 0:
        raise IndexError
    n = int(data[at:colon])
    if colon + 1 + n > len(data):
        raise IndexError
    return data[colon + 1:colon + 1 + n].decode(), colon + 1 + n


# A request is answered within this many seconds, or the test fails: a client is
# told every 5 s that its edit waits, so a limit on each read never passes.
LONGEST = 300.0


class Client:
    def __init__(self, port: int, timeout: float = 30.0):
        self.timeout = timeout
        self.socket = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.buffer = b""
        self.count = 0

    def send(self, **message) -> str:
        """Send MESSAGE with a new id, and answer the id."""
        self.count += 1
        message["id"] = str(self.count)
        self.socket.sendall(encode(message))
        return message["id"]

    def receive(self) -> dict:
        """The next reply, whichever request it answers."""
        while True:
            try:
                reply, used = decode(self.buffer)
                self.buffer = self.buffer[used:]
                return reply
            except (IndexError, ValueError):
                more = self.socket.recv(65536)
                if not more:
                    raise ConnectionError("the program closed the connection")
                self.buffer += more

    def request(self, seconds: float = LONGEST, **message) -> dict:
        """Send MESSAGE and answer its reply: the one that says the request is
        done. What the program said meanwhile, an edit that had to wait, is the
        reply's "notes". A TimeoutError once SECONDS pass with no such reply,
        however much the program says meanwhile."""
        wanted = self.send(**message)
        notes = ""
        deadline = time.monotonic() + seconds
        try:
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError(f"no reply in {seconds} s")
                self.socket.settimeout(min(left, self.timeout))
                reply = self.receive()
                if reply.get("id") != wanted:
                    continue
                if "status" in reply:
                    reply["notes"] = notes
                    return reply
                notes += reply.get("err", "")
        finally:
            self.socket.settimeout(self.timeout)

    def eval(self, code: str, seconds: float = LONGEST, **more) -> dict:
        return self.request(seconds=seconds, op="eval", code=code, **more)

    def close(self):
        self.socket.close()
