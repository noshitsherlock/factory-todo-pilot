from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection, RemoteDisconnected
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from app import Handler, make_server, PROJECT_NAME, TODOS_PATH


class StarterHTTPTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data_path = Path(directory.name) / "todos.sqlite3"
        self.server = make_server(data_path=self.data_path)
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        self.thread.start()
        self.addCleanup(self.cleanup_server)

    def cleanup_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.assertFalse(self.thread.is_alive(), "Test server must stop")

    def request(self, method, path, value=None, headers=None):
        connection = HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=3)
        try:
            headers = dict(headers or {})
            body = None
            if value is not None:
                body = json.dumps(value)
                headers["Content-Type"] = "application/json"
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def get(self, path):
        return self.request("GET", path)

    def request_json(self, method, path, expected_status, value=None):
        status, body = self.request(method, path, value)
        self.assertEqual(status, expected_status, body)
        return json.loads(body)

    def add_todo(self, title):
        return self.request_json("POST", TODOS_PATH, 201, {"title": title})

    def test_home_is_html(self):
        status, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn(b"<html", body.lower())

    def test_home_serves_hidden_incomplete_count_above_list(self):
        status, body = self.get("/")
        self.assertEqual(status, 200)
        counter = b'<p id="incomplete-count" hidden></p>'
        self.assertIn(counter, body)
        self.assertLess(body.index(counter), body.index(b'<ul id="todos"'))

    def test_health_names_this_project(self):
        with patch.dict(os.environ):
            os.environ.pop("DELIVERY_SMOKE_TOKEN", None)
            body = self.request_json("GET", "/health", 200)
        self.assertEqual(body, {"status": "ok", "project": PROJECT_NAME})

    def test_health_echoes_supplied_token_without_creating_data(self):
        token = secrets.token_hex(24)
        with patch.dict(os.environ, {"DELIVERY_SMOKE_TOKEN": token}):
            body = self.request_json("GET", "/health", 200)
        self.assertEqual(body["smoke_token"], token)
        self.assertFalse(self.data_path.exists())

    def test_unknown_path_is_not_a_file_reader(self):
        self.assertEqual(self.get("/../../app.py")[0], 404)
        self.add_todo("Local only")
        self.assertEqual(self.get("/.local/todos.sqlite3")[0], 404)
        self.assertEqual(self.get(f"/{self.data_path.name}")[0], 404)

    def test_todo_crud_preserves_literal_title_and_isolates_items(self):
        self.assertEqual(self.request_json("GET", TODOS_PATH, 200), {"todos": []})
        title = "  <strong>Todo</strong> & <tag> café  "
        first = self.add_todo(title)
        second = self.add_todo("Second todo")
        first_path = f"{TODOS_PATH}/{first['id']}"
        second_path = f"{TODOS_PATH}/{second['id']}"
        self.assertEqual(first["title"], title)

        for completed in (True, False, True):
            self.request_json("PATCH", first_path, 200, {"completed": completed})
            saved = self.request_json("GET", TODOS_PATH, 200)["todos"]
            self.assertEqual(saved, [{**first, "completed": completed}, second])

        self.request_json("DELETE", second_path, 200)
        self.request_json("DELETE", second_path, 404)
        self.request_json("PATCH", second_path, 404, {"completed": True})
        self.assertEqual(self.request_json("GET", TODOS_PATH, 200)["todos"],
                         [{**first, "completed": True}])

    def test_duplicate_post_preserves_rows_and_title_can_be_reused_after_completion(self):
        first = self.add_todo("Pilot active title")
        second = self.add_todo("Another todo")
        draft = "  pILOT ACTIVE TITLE  "
        error = self.request_json("POST", TODOS_PATH, 400, {"title": draft})
        self.assertEqual(error, {"error": "An incomplete todo already has that title."})
        self.assertEqual(self.request_json("GET", TODOS_PATH, 200), {"todos": [first, second]})

        self.request_json("PATCH", f"{TODOS_PATH}/{first['id']}", 200, {"completed": True})
        added = self.add_todo(draft)
        self.assertEqual(added["title"], draft)
        self.assertFalse(added["completed"])
        self.assertEqual(self.request_json("GET", TODOS_PATH, 200), {
            "todos": [{**first, "completed": True}, second, added],
        })

    def test_overlapping_duplicate_posts_save_one_row(self):
        store = self.server.todo_store
        add = store.add
        both_requests = threading.Barrier(2, timeout=2)

        def add_together(title):
            both_requests.wait()
            return add(title)

        titles = ("Straße", "\u2003STRASSE\u00a0")
        with patch.object(store, "add", side_effect=add_together):
            with ThreadPoolExecutor(max_workers=2) as pool:
                requests = [pool.submit(self.request, "POST", TODOS_PATH, {"title": title})
                            for title in titles]
                responses = [request.result() for request in requests]

        self.assertEqual(sorted(status for status, _ in responses), [201, 400])
        by_status = {status: json.loads(body) for status, body in responses}
        self.assertEqual(by_status[400], {"error": "An incomplete todo already has that title."})
        self.assertIn(by_status[201]["title"], titles)
        self.assertEqual(self.request_json("GET", TODOS_PATH, 200), {"todos": [by_status[201]]})

    def test_invalid_requests_leave_todos_unchanged(self):
        todo = self.add_todo("Keep this")
        for title in ("", " \t\n", "\u0085"):
            with self.subTest(title=title):
                result = self.request_json("POST", TODOS_PATH, 400, {"title": title})
                self.assertEqual(result, {"error": "Enter a todo title."})
        for title in (42, "\ud800"):
            with self.subTest(title=title):
                result = self.request_json("POST", TODOS_PATH, 400, {"title": title})
                self.assertIn("error", result)
        self.request_json("PATCH", f"{TODOS_PATH}/{todo['id']}", 400, {"completed": 1})
        self.assertEqual(self.request_json("GET", TODOS_PATH, 200)["todos"], [todo])

    def test_todo_routes_require_local_host_and_listener_port(self):
        todo = self.add_todo("Keep this")
        item_path = f"{TODOS_PATH}/{todo['id']}"
        port = self.server.server_port
        for method, path, value in (
            ("GET", TODOS_PATH, None),
            ("POST", TODOS_PATH, {"title": "Unexpected add"}),
            ("PATCH", item_path, {"completed": True}),
            ("DELETE", item_path, None),
        ):
            with self.subTest(method=method):
                status, _ = self.request(method, path, value, {"Host": f"example.test:{port}"})
                self.assertEqual(status, 403)
        wrong_port = 1 if port != 1 else 2
        self.assertEqual(self.request("GET", TODOS_PATH, headers={
            "Host": f"127.0.0.1:{wrong_port}",
        })[0], 403)
        status, body = self.request("GET", TODOS_PATH, headers={"Host": f"localhost:{port}"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"todos": [todo]})

    def test_idle_request_body_connection_closes_without_creating_data(self):
        headers = {"Content-Type": "application/json", "Content-Length": "1"}
        with patch.object(Handler, "timeout", 0.2):
            with self.assertRaises(RemoteDisconnected):
                self.request("POST", TODOS_PATH, headers=headers)
        self.assertFalse(self.data_path.exists())
        self.assertEqual(self.get("/health")[0], 200)

    def test_storage_errors_are_reported_without_changing_saved_items(self):
        todo = self.add_todo("Keep this")
        item_path = f"{TODOS_PATH}/{todo['id']}"
        with patch.object(self.server.todo_store, "path", self.data_path.parent):
            for method, path, value in (
                ("GET", TODOS_PATH, None),
                ("POST", TODOS_PATH, {"title": "Failed add"}),
                ("PATCH", item_path, {"completed": True}),
                ("DELETE", item_path, None),
            ):
                with self.subTest(method=method):
                    result = self.request_json(method, path, 500, value)
                    self.assertIn("error", result)
        self.assertEqual(self.request_json("GET", TODOS_PATH, 200)["todos"], [todo])


if __name__ == "__main__":
    unittest.main()
