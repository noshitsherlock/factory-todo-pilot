"""Start, probe and stop the CLI with disposable todo storage."""
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
import time

ROOT = Path(__file__).resolve().parents[1]
PROJECT_NAME = "Factory Todo"
LOOPBACK = "127.0.0.1"


def startup_port(process, output):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        output.seek(0)
        line = output.readline(4097)
        if line.endswith(b"\n"):
            port = json.loads(line)["port"]
            if type(port) is not int or not 1 <= port <= 65535:
                raise RuntimeError("The startup line did not report a valid port.")
            return port
        if len(line) > 4096 or process.poll() is not None:
            break
        time.sleep(0.02)
    raise RuntimeError("The app did not report its port within the startup window.")


def probe(port, token):
    connection = HTTPConnection(LOOPBACK, port, timeout=3)
    try:
        connection.request("GET", "/")
        page = connection.getresponse()
        body = page.read(65537)
        if page.status != 200 or b"<html" not in body.lower() or len(body) > 65536:
            raise RuntimeError("The app did not serve its HTML page.")
        connection.request("GET", "/health")
        health = connection.getresponse()
        body = health.read(4097)
        expected = {"status": "ok", "project": PROJECT_NAME, "smoke_token": token}
        if health.status != 200 or len(body) > 4096 or json.loads(body) != expected:
            raise RuntimeError("Health did not match the started app invocation.")
    finally:
        connection.close()


def smoke():
    token = secrets.token_hex(24)
    with TemporaryDirectory() as directory, TemporaryFile() as output:
        data_path = Path(directory) / "todos.sqlite3"
        process = subprocess.Popen(
            [sys.executable, "app.py", "--port", "0", "--data-path", str(data_path)],
            cwd=ROOT,
            env={**os.environ, "DELIVERY_SMOKE_TOKEN": token},
            stdout=output,
        )
        try:
            port = startup_port(process, output)
            probe(port, token)
            if data_path.exists():
                raise RuntimeError("The startup and health probes created todo data.")
        finally:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)

    with socket.socket() as connection:
        connection.settimeout(0.3)
        if connection.connect_ex((LOOPBACK, port)) == 0:
            raise RuntimeError("The port still accepts connections after shutdown.")
    print("Local startup, health and shutdown verified.")


if __name__ == "__main__":
    smoke()
