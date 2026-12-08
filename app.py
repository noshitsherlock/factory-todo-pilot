"""Dependency-free local todo application."""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sqlite3

PROJECT_NAME = "Factory Todo"
ROOT = Path(__file__).resolve().parent
DEFAULT_DATA_PATH = ROOT / ".local" / "todos.sqlite3"
TODOS_PATH = "/api/todos"
TODO_PATH = re.compile(r"/api/todos/([1-9][0-9]{0,18})")
MAX_BODY_SIZE = 1024 * 1024


class TodoStore:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS todos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    completed INTEGER NOT NULL DEFAULT 0
                )
            """)
            yield db

    def list(self):
        with self.connect() as db:
            rows = db.execute("SELECT id, title, completed FROM todos ORDER BY id")
            return [
                {"id": todo_id, "title": title, "completed": bool(completed)}
                for todo_id, title, completed in rows
            ]

    def add(self, title: str):
        trimmed_title = title.strip()
        if not trimmed_title:
            raise ValueError("Enter a todo title.")
        title.encode("utf-8")
        title_key = trimmed_title.casefold()
        with self.connect() as db:
            # Serialize the duplicate check and insert with other writers.
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT title FROM todos WHERE completed = 0")
            for (saved_title,) in rows:
                if saved_title.strip().casefold() == title_key:
                    raise ValueError("An incomplete todo already has that title.")
            row = db.execute("INSERT INTO todos (title) VALUES (?)", (title,))
            return {"id": row.lastrowid, "title": title, "completed": False}

    def set_completed(self, todo_id: int, completed: bool):
        with self.connect() as db:
            row = db.execute(
                "UPDATE todos SET completed = ? WHERE id = ?", (completed, todo_id)
            )
            return row.rowcount == 1

    def delete(self, todo_id: int):
        with self.connect() as db:
            row = db.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
            return row.rowcount == 1


class RequestError(ValueError):
    pass


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, format, *args):
        pass

    def send_bytes(self, status: int, data: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, status, value):
        self.send_bytes(status, json.dumps(value).encode(), "application/json")

    def read_json_object(self):
        if self.headers.get_content_type() != "application/json":
            raise RequestError("Send an application/json request.")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY_SIZE:
                raise ValueError
            value = json.loads(self.rfile.read(size))
        except (ValueError, RecursionError):
            raise RequestError("Send a valid JSON object.") from None
        if not isinstance(value, dict):
            raise RequestError("Send a JSON object.")
        return value

    def do_GET(self):
        files = {"/": ("index.html", "text/html; charset=utf-8"),
                 "/static/style.css": ("style.css", "text/css; charset=utf-8"),
                 "/static/app.js": ("app.js", "text/javascript; charset=utf-8")}
        if self.path == "/health":
            health = {"status": "ok", "project": PROJECT_NAME}
            if os.environ.get("DELIVERY_SMOKE_TOKEN"):
                health["smoke_token"] = os.environ["DELIVERY_SMOKE_TOKEN"]
            self.send_json(200, health)
        elif self.path == TODOS_PATH:
            self.serve_todos()
        elif self.path in files:
            name, content_type = files[self.path]
            self.send_bytes(200, (ROOT / "static" / name).read_bytes(), content_type)
        else:
            self.send_bytes(404, b"Not found", "text/plain; charset=utf-8")

    def do_POST(self):
        self.serve_todos()

    def do_PATCH(self):
        self.serve_todos()

    def do_DELETE(self):
        self.serve_todos()

    def serve_todos(self):
        port = self.server.server_port
        loopback_names = ("127.0.0.1", "localhost")
        allowed_hosts = {f"{name}:{port}" for name in loopback_names}
        if port == 80:
            allowed_hosts.update(loopback_names)
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0].lower() not in allowed_hosts:
            self.send_json(403, {"error": "Use the local app address."})
            return

        try:
            status, value = self.todo_response()
        except RequestError as error:
            status, value = 400, {"error": str(error)}
        except TimeoutError:
            raise  # Let the HTTP handler close an idle connection.
        except (OSError, sqlite3.Error):
            status, value = 500, {"error": "Local todo storage is unavailable."}
        self.send_json(status, value)

    def todo_response(self):
        store = self.server.todo_store
        if self.path == TODOS_PATH:
            if self.command == "GET":
                return 200, {"todos": store.list()}
            if self.command == "POST":
                title = self.read_json_object().get("title")
                if not isinstance(title, str):
                    raise RequestError("Enter a todo title.")
                try:
                    return 201, store.add(title)
                except UnicodeEncodeError:
                    raise RequestError("Enter a valid text title.") from None
                except ValueError as error:
                    raise RequestError(str(error)) from None

        match = TODO_PATH.fullmatch(self.path)
        if match:
            todo_id = int(match[1])
            if todo_id <= 2**63 - 1:
                if self.command == "PATCH":
                    completed = self.read_json_object().get("completed")
                    if type(completed) is not bool:
                        raise RequestError("Completion must be true or false.")
                    if store.set_completed(todo_id, completed):
                        return 200, {"completed": completed}
                elif self.command == "DELETE" and store.delete(todo_id):
                    return 200, {"deleted": True}

        return 404, {"error": "Not found."}


def make_server(port: int = 0, data_path: Path = DEFAULT_DATA_PATH) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.todo_store = TodoStore(data_path)
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run this project locally.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--data-path", type=Path, default=DEFAULT_DATA_PATH)
    args = parser.parse_args()
    server = make_server(args.port, args.data_path)
    print(json.dumps({"port": server.server_address[1]}), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
