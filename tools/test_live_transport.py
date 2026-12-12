"""Exercise real loopback connections, two addressed windows, wrong keys, timeout and crash cleanup."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from live_transport import LiveEndpoint, call_session, list_sessions


def check():
    owner = threading.get_ident()
    seen = []

    def handle(action, params):
        assert threading.get_ident() == owner
        seen.append(action)
        if action == "invalid":
            raise ValueError("unknown action")
        return params

    with tempfile.TemporaryDirectory(prefix="窗口连接 ") as folder, patch.dict(
            os.environ, LIVERY_STUDIO_SESSION_DIR=folder), ThreadPoolExecutor(2) as pool:
        first, second = LiveEndpoint(handle), LiveEndpoint(lambda action, params: {"second": True})

        def call(endpoint, action, params):
            future = pool.submit(call_session, endpoint.session_id, action, params)
            deadline = time.monotonic() + 3
            while not future.done() and time.monotonic() < deadline:
                for window in (first, second):
                    window.poll()
                time.sleep(.003)
            return future.result(timeout=.5)

        try:
            first.set_info(title="窗口一", vehicle="样车", project="副本.json")
            rows = {s["session_id"]: s for s in list_sessions()}
            assert set(rows) == {first.session_id, second.session_id}
            assert rows[first.session_id]["vehicle"] == "样车" and "key" not in rows[first.session_id]
            assert call(first, "变更", {"x": 3}) == {"x": 3}
            assert call(second, "变更", {}) == {"second": True} and seen == ["变更"]
            try:
                call(first, "invalid", {})
            except ValueError as error:
                assert str(error) == "unknown action"
            else:
                raise AssertionError("handler error was swallowed")
            # A raw client sees a challenge but cannot authorize an operation.
            record = json.loads((Path(folder) / (first.session_id + ".json")).read_bytes())
            with socket.create_connection(("127.0.0.1", record["port"]),timeout=2) as sock, sock.makefile("rb") as stream:
                assert len(stream.readline().split()) == 2
                sock.sendall(b'bad {"action":"unauthenticated","params":{}}\n')
                assert not stream.read(1)
            try:
                call_session(first.session_id, "expired", {}, timeout=.15)
            except TimeoutError:
                pass
            else:
                raise AssertionError("stalled window accepted mutation")
            first.poll()
            assert seen == ["变更", "invalid"]
            child = "from live_transport import LiveEndpoint; import os; e=LiveEndpoint(None); print(e.session_id,flush=True); os._exit(0)"
            crashed = subprocess.check_output([sys.executable, "-c", child], cwd=Path(__file__).parent,
                                              timeout=5, text=True).strip()
            stale = Path(folder) / (crashed + ".json")
            assert stale.exists()
            assert all(s["session_id"] != crashed for s in list_sessions()) and not stale.exists()
        finally:
            first.close()
            second.close()
        assert list_sessions() == [] and not list(Path(folder).iterdir())
    print("PASS: addressed windows, Tk-thread dispatch, authenticated JSON, stale request and crash cleanup")


if __name__ == "__main__":
    check()
