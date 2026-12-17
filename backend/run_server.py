from __future__ import annotations

import argparse
import atexit
import json
import logging
import multiprocessing
import os
import signal
import socket
import sys
from pathlib import Path
from typing import Any

from resource_governor import configure_single_thread_env

configure_single_thread_env()

import uvicorn

from config import get_app_version, get_data_dir
from main import app

_log = logging.getLogger("soony.run_server")


def resolve_requested_port(cli_port: int | None = None) -> int:
    """Resolves port from CLI arg -> SOONY_PORT env var -> default 8765 (0 means ephemeral)."""
    if cli_port is not None:
        return max(0, min(65535, int(cli_port)))
    env_raw = (os.environ.get("SOONY_PORT") or "").strip()
    if env_raw:
        try:
            return max(0, min(65535, int(env_raw)))
        except ValueError:
            _log.warning("Invalid SOONY_PORT=%r; falling back to 8765", env_raw)
    return 8765


def _bind_server_socket(host: str, requested_port: int) -> tuple[socket.socket, int]:
    """Binds requested_port (default 8765); if busy, binds ephemeral free port 0."""

    def _new_socket() -> socket.socket:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        elif sys.platform != "win32":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        return s

    sock = _new_socket()
    try:
        sock.bind((host, requested_port))
    except OSError as exc:
        sock.close()
        if requested_port == 0:
            raise
        _log.info("Port %s unavailable (%s); binding ephemeral free port", requested_port, exc)
        sock = _new_socket()
        sock.bind((host, 0))
    sock.listen(2048)
    sock.set_inheritable(True)
    bound_port = int(sock.getsockname()[1])
    return sock, bound_port


def _runtime_file_path(data_dir: Path | None = None) -> Path:
    return (data_dir or get_data_dir()) / ".runtime.json"


def _write_runtime_file(
    runtime_path: Path,
    *,
    port: int,
    token: str,
    pid: int,
    version: str,
) -> None:
    runtime_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        {
            "port": int(port),
            "token": str(token),
            "pid": int(pid),
            "version": str(version),
        },
        ensure_ascii=False,
        indent=2,
    )
    tmp_path = runtime_path.with_suffix(".json.tmp")
    tmp_path.write_text(payload, encoding="utf-8")
    try:
        os.chmod(tmp_path, 0o600)
    except Exception:
        pass
    os.replace(tmp_path, runtime_path)
    try:
        os.chmod(runtime_path, 0o600)
    except Exception:
        pass


def _cleanup_runtime_file(runtime_path: Path, expected_pid: int | None = None) -> None:
    pid_target = os.getpid() if expected_pid is None else int(expected_pid)
    try:
        if not runtime_path.exists():
            return
        data = json.loads(runtime_path.read_text(encoding="utf-8"))
        if int((data or {}).get("pid") or -1) == pid_target:
            runtime_path.unlink(missing_ok=True)
    except Exception as exc:
        _log.debug("Runtime file cleanup skipped for %s: %s", runtime_path, exc)


class _SoonyServer(uvicorn.Server):
    def __init__(
        self,
        config: uvicorn.Config,
        *,
        runtime_path: Path,
        bound_port: int,
        token: str,
        version: str,
    ) -> None:
        super().__init__(config)
        self._runtime_path = runtime_path
        self._bound_port = bound_port
        self._token = token
        self._version = version

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if self.started:
            _write_runtime_file(
                self._runtime_path,
                port=self._bound_port,
                token=self._token,
                pid=os.getpid(),
                version=self._version,
            )
            if sys.stdout is not None:
                print(f"SOONY_READY port={self._bound_port}", flush=True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Soony Backend Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=None)
    args, _unknown = parser.parse_known_args(argv)

    requested_port = resolve_requested_port(args.port)
    sock, bound_port = _bind_server_socket(args.host, requested_port)

    token = str(getattr(app.state, "api_token", "") or "")
    version = str(getattr(app, "version", "") or get_app_version())
    runtime_path = _runtime_file_path()
    my_pid = os.getpid()

    _write_runtime_file(
        runtime_path,
        port=bound_port,
        token=token,
        pid=my_pid,
        version=version,
    )

    def _cleanup() -> None:
        _cleanup_runtime_file(runtime_path, expected_pid=my_pid)

    atexit.register(_cleanup)
    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                prev_handler = signal.getsignal(sig)

                def _on_sig(signum: int, frame: Any, _prev: Any = prev_handler) -> None:
                    _cleanup()
                    if callable(_prev):
                        _prev(signum, frame)
                    elif _prev == signal.SIG_DFL:
                        raise SystemExit(0)

                signal.signal(sig, _on_sig)
            except Exception:
                pass

    config = uvicorn.Config(app, host=args.host, port=bound_port, log_level="warning")
    server = _SoonyServer(
        config,
        runtime_path=runtime_path,
        bound_port=bound_port,
        token=token,
        version=version,
    )
    try:
        server.run(sockets=[sock])
    finally:
        _cleanup()
        try:
            sock.close()
        except Exception:
            pass


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
