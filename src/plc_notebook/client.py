"""Connection from a notebook to the PLC runtime; starts the runtime when needed."""
import json
import os
import socket
import subprocess
import sys
import threading
import time

from . import __version__
from .runtime import RuntimeFault, runtime_dir

START_TIMEOUT_S = 15


class Client:
    def __init__(self, owner):
        self.owner = owner
        self._lock = threading.Lock()
        self._sock = self._file = None

    # -- connection ----------------------------------------------------------------
    def _try_connect(self):
        try:
            state = json.loads((runtime_dir() / "plc-runtime.json").read_text())
            sock = socket.create_connection(("127.0.0.1", state["port"]), timeout=5)
        except (OSError, ValueError, KeyError):
            return False
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            file = sock.makefile("rwb")
            hello = self._exchange(file, dict(token=state["token"], owner=self.owner))
        except (OSError, ValueError):                # stale file: the port belongs to something else now
            sock.close()
            return False
        sock.settimeout(120)
        version = hello["result"]["version"]
        if version != __version__:
            sock.close()
            raise RuntimeFault(f"The running PLC runtime is version {version}, this notebook uses {__version__}. "
                               f"Stop it with: python -m plc_notebook stop")
        self._sock, self._file = sock, file
        return True

    @staticmethod
    def _exchange(file, obj):
        file.write(json.dumps(obj).encode() + b"\n")
        file.flush()
        line = file.readline()
        if not line:
            raise ConnectionError("The PLC runtime closed the connection")
        return json.loads(line)

    def _connect(self):
        if self._try_connect():
            return
        _spawn_runtime()
        deadline = time.monotonic() + START_TIMEOUT_S
        while time.monotonic() < deadline:
            if self._try_connect():
                return
            time.sleep(0.05)
        raise RuntimeFault(f"The PLC runtime did not start. Details: {runtime_dir() / 'plc-runtime.log'}")

    def close(self):
        with self._lock:
            self._drop()

    def _drop(self):
        if self._sock:
            for f in (self._file, self._sock):
                try:
                    f.close()
                except OSError:
                    pass
        self._sock = self._file = None

    # -- requests ------------------------------------------------------------------
    def call(self, op, **args):
        with self._lock:
            fresh = self._sock is None
            if fresh:
                self._connect()
            try:
                reply = self._exchange(self._file, dict(args, op=op))
            except (OSError, ValueError) as e:
                self._drop()
                # Only repeat requests that change nothing: a lost STEP must not run twice.
                if fresh or op not in ("list", "snapshot", "read", "values", "compare", "setpoints", "trace", "download", "networks", "network",
                                       "telegrams", "telegram", "pcap", "plug"):
                    raise RuntimeFault(f"Lost the connection to the PLC runtime ({e})") from None
                self._connect()
                try:
                    reply = self._exchange(self._file, dict(args, op=op))
                except (OSError, ValueError) as e2:
                    self._drop()
                    raise RuntimeFault(f"Lost the connection to the PLC runtime ({e2})") from None
        if not reply["ok"]:
            raise RuntimeFault(reply["error"])
        return reply["result"]


# A Jupyter kernel terminates all its child processes when it shuts down. The runtime must outlive the
# notebook that started it, so a launcher starts it and exits: then it is nobody's child.
_LAUNCHER = """
import os, subprocess, sys
cmd = [sys.executable, "-m", "plc_notebook.runtime"]
kw = dict(stdin=subprocess.DEVNULL, stdout=sys.stdout, stderr=sys.stderr)
if os.name != "nt":
    subprocess.Popen(cmd, start_new_session=True, **kw)
else:
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(cmd, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kw)
    except OSError:
        subprocess.Popen(cmd, creationflags=flags, **kw)
os._exit(0)
"""


def _spawn_runtime():
    folder = runtime_dir()
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    with open(folder / "plc-runtime.log", "ab") as log:
        subprocess.run([sys.executable, "-c", _LAUNCHER], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                       cwd=str(folder), env=dict(os.environ, PYTHONIOENCODING="utf-8"), creationflags=flags,
                       timeout=START_TIMEOUT_S)


def stop_runtime():
    """Shut the runtime down and wait until it has ended. Returns False when none is running."""
    path = runtime_dir() / "plc-runtime.json"
    try:
        state = json.loads(path.read_text())
        with socket.create_connection(("127.0.0.1", state["port"]), timeout=5) as s, s.makefile("rwb") as f:
            Client._exchange(f, dict(token=state["token"], owner="stop"))
            Client._exchange(f, dict(op="shutdown"))
        deadline = time.monotonic() + 5
        while path.exists() and time.monotonic() < deadline:     # it removes the file at the very end
            time.sleep(0.02)
        return True
    except (OSError, ValueError, KeyError):
        return False
