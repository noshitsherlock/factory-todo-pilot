from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from app import TodoStore


class TodoStoreTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "data" / "todos.sqlite3"
        self.store = TodoStore(self.path)

    def test_completion_and_deletion_persist_when_reopened(self):
        first = self.store.add("First todo")
        second = self.store.add("Second todo")
        self.assertTrue(self.store.set_completed(first["id"], True))
        self.assertTrue(self.store.delete(second["id"]))

        reopened = TodoStore(self.path)
        self.assertEqual(reopened.list(), [{**first, "completed": True}])
        self.assertGreater(reopened.add("Third todo")["id"], second["id"])

    def test_blank_titles_do_not_create_records(self):
        for title in ("", " \t\n", "\u2003"):
            with self.subTest(title=title):
                with self.assertRaisesRegex(ValueError, "Enter a todo title"):
                    self.store.add(title)
        self.assertEqual(self.store.list(), [])

    def test_failed_write_rolls_back(self):
        todo = self.store.add("Keep this")
        with self.assertRaises(sqlite3.OperationalError):
            with self.store.connect() as db:
                db.execute("UPDATE todos SET completed = 1")
                db.execute("DELETE FROM missing_table")
        self.assertEqual(TodoStore(self.path).list(), [todo])
