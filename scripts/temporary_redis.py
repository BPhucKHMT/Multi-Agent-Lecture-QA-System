"""Start a temporary Redis instance over a Unix socket for local testing."""

import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

STARTUP_TIMEOUT = 3


@contextmanager
def temporary_redis(executable):
    executable = Path(executable).absolute()
    with TemporaryDirectory(prefix="puq-r-") as directory:
        socket_path = Path(directory).resolve() / "r.sock"
        with subprocess.Popen(
            [
                executable, "--port", "0", "--unixsocket", socket_path.name,
                "--unixsocketperm", "700", "--daemonize", "no", "--save", "",
                "--appendonly", "no", "--maxmemory-policy", "noeviction",
            ],
            cwd=directory,
            stdout=subprocess.DEVNULL,
        ) as process:
            try:
                deadline = monotonic() + STARTUP_TIMEOUT
                with Redis(
                    unix_socket_path=str(socket_path), socket_timeout=0.2, socket_connect_timeout=0.2,
                ) as client:
                    while monotonic() < deadline:
                        if process.poll() is not None:
                            raise RuntimeError("Redis exited before becoming ready.")
                        try:
                            client.ping()
                        except (RedisConnectionError, RedisTimeoutError):
                            sleep(0.02)
                        else:
                            break
                    else:
                        raise RuntimeError("Timed out waiting for test Redis.")
                yield socket_path
            finally:
                process.kill()
