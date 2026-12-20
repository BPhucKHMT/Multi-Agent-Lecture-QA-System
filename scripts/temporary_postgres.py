"""Start a temporary PostgreSQL instance on loopback for local testing."""

import socket
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from secrets import token_hex

from sqlalchemy.engine import URL


@contextmanager
def temporary_postgres(bin_dir, data):
    bin_dir = Path(bin_dir).resolve()
    url = URL.create(
        "postgresql+psycopg2", username="test", password=token_hex(32),
        host="127.0.0.1", database="postgres",
    )
    subprocess.run(
        [
            bin_dir / "initdb", "-D", data, "-U", "test", "--no-locale",
            "-E", "UTF8", "--auth-local=peer", "--auth-host=scram-sha-256",
            "--pwfile=/dev/stdin",
        ],
        input=f"{url.password}\n".encode(),
        stdout=subprocess.DEVNULL,
        check=True,
        timeout=20,
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    def pg_ctl(*args):
        subprocess.run(
            [bin_dir / "pg_ctl", "-D", data, "-w", *args],
            stdout=subprocess.DEVNULL, check=True, timeout=20,
        )

    log = data / "server.log"
    try:
        try:
            pg_ctl(
                "-l", log, "-t", "10",
                "-o", f"-h 127.0.0.1 -p {port} -k '' -c statement_timeout=10000",
                "start",
            )
        except (OSError, subprocess.SubprocessError):
            if log.exists():
                print(log.read_text(errors="replace"), file=sys.stderr)
            raise
        yield url.set(port=port)
    finally:
        if (data / "postmaster.pid").exists():
            pg_ctl("-m", "immediate", "stop")
