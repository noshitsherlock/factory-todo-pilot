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

    def test_duplicate_comparison_casefolds_unicode_and_only_trims_outer_whitespace(self):
        first = self.store.add("Straße")
        with self.assertRaisesRegex(ValueError, "An incomplete todo already has that title"):
            self.store.add("\u2003STRASSE\u00a0")
        self.assertEqual(self.store.list(), [first])

        spaced_title = "\u2003STRAS SE\u00a0"
        second = self.store.add(spaced_title)
        self.assertEqual(second["title"], spaced_title)
        self.assertEqual(self.store.list(), [first, second])

    def test_preexisting_matches_block_add_until_all_are_completed(self):
        # Seed rows directly to represent duplicates accepted before this rule.
        titles = [" Pilot active title ", "PILOT ACTIVE TITLE"]
        with self.store.connect() as db:
            db.executemany("INSERT INTO todos (title) VALUES (?)", [(title,) for title in titles])

        reopened = TodoStore(self.path)
        draft = "  pILOT ACTIVE TITLE  "
        original_rows = reopened.list()
        for todo in original_rows:
            with self.assertRaisesRegex(ValueError, "An incomplete todo already has that title"):
                reopened.add(draft)
            self.assertTrue(reopened.set_completed(todo["id"], True))

        added = reopened.add(draft)
        self.assertEqual(added["title"], draft)
        completed_rows = [{**todo, "completed": True} for todo in original_rows]
        self.assertEqual(reopened.list(), [*completed_rows, added])

        self.assertTrue(reopened.set_completed(original_rows[0]["id"], False))
        self.assertEqual(reopened.list()[0], original_rows[0])

    def test_failed_write_rolls_back(self):
        todo = self.store.add("Keep this")
        with self.assertRaises(sqlite3.OperationalError):
            with self.store.connect() as db:
                db.execute("UPDATE todos SET completed = 1")
                db.execute("DELETE FROM missing_table")
        self.assertEqual(TodoStore(self.path).list(), [todo])
