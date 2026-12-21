import json
from unittest.mock import patch

import tempfile
import unittest
from pathlib import Path

from core.repository import Repository, RepositoryError


class RepositoryTests(unittest.TestCase):
    def test_restore_preserves_recreated_untracked_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            note = root / "note.txt"
            note.write_text("first", encoding="utf-8")

            repo = Repository.init(root)
            repo.add(["note.txt"])
            repo.commit("Первый снимок")

            note.unlink()
            repo.add(["note.txt"])
            deletion = repo.commit("Удаление файла")

            note.write_text("new file", encoding="utf-8")
            repo.restore(deletion)

            self.assertTrue(note.exists())
            self.assertEqual(
                note.read_text(encoding="utf-8"), "new file"
            )

    def test_commit_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "note.txt").write_text("first", encoding="utf-8")
            repo = Repository.init(root)
            repo.add(["note.txt"])
            first = repo.commit("Первый снимок")

            (root / "note.txt").write_text("second", encoding="utf-8")
            repo.add(["note.txt"])
            repo.commit("Второй снимок")

            repo.restore(first)
            self.assertEqual(
                (root / "note.txt").read_text(encoding="utf-8"), "first"
            )
            self.assertEqual(len(repo.history()), 2)

    def test_new_commit_contains_previous_tracked_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "one.txt").write_text("one", encoding="utf-8")
            (root / "two.txt").write_text("two-v1", encoding="utf-8")

            repo = Repository.init(root)
            repo.add(["one.txt", "two.txt"])
            repo.commit("Первый")

            (root / "two.txt").write_text("two-v2", encoding="utf-8")
            repo.add(["two.txt"])
            second = repo.commit("Изменён второй файл")

            manifest = next(
                c for c in repo.history() if c["id"] == second
            )["manifest"]

            self.assertEqual(set(manifest), {"one.txt", "two.txt"})
            self.assertEqual(
                (repo.objects / manifest["one.txt"]).read_text(), "one"
            )
            self.assertEqual(
                (repo.objects / manifest["two.txt"]).read_text(), "two-v2"
            )

    def test_restore_removes_tracked_file_added_in_later_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "one.txt").write_text("one", encoding="utf-8")

            repo = Repository.init(root)
            repo.add(["one.txt"])
            first = repo.commit("Первый")

            (root / "two.txt").write_text("two", encoding="utf-8")
            repo.add(["two.txt"])
            repo.commit("Второй")

            repo.restore(first)
            self.assertFalse((root / "two.txt").exists())

    def test_empty_commit_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Repository.init(tmp)

            with self.assertRaises(RepositoryError):
                repo.commit("Пустой коммит")

    def test_modified_file_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "note.txt").write_text("first", encoding="utf-8")

            repo = Repository.init(root)
            repo.add(["note.txt"])
            repo.commit("Первый")

            (root / "note.txt").write_text("changed", encoding="utf-8")

            statuses = repo.file_statuses()
            self.assertEqual(statuses["note.txt"], "[M]")

    def test_deleted_file_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "note.txt").write_text("first", encoding="utf-8")

            repo = Repository.init(root)
            repo.add(["note.txt"])
            repo.commit("Первый")

            (root / "note.txt").unlink()

            statuses = repo.file_statuses()
            self.assertEqual(statuses["note.txt"], "[-]")

    def test_deleted_file_can_be_committed_and_restored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "note.txt").write_text("first", encoding="utf-8")

            repo = Repository.init(root)
            repo.add(["note.txt"])
            first = repo.commit("Первый")

            (root / "note.txt").unlink()
            repo.add(["note.txt"])
            deletion = repo.commit("Удаление файла")

            latest = repo.history()[0]
            self.assertEqual(latest["id"], deletion)
            self.assertNotIn("note.txt", latest["manifest"])

            repo.restore(first)
            self.assertTrue((root / "note.txt").exists())
            self.assertEqual(
                (root / "note.txt").read_text(encoding="utf-8"), "first"
            )

    def test_json_persists_after_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "note.txt").write_text("hello", encoding="utf-8")
            repo = Repository.init(root)
            repo.add(["note.txt", "note.txt"])
            repo = Repository.open(root)
            self.assertEqual(repo.indexed_files(), ["note.txt"])
            cid = repo.commit("Снимок")
            state = json.loads(repo.state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["index"], [])
            self.assertEqual(state["commits"][0]["id"], cid)
            self.assertEqual(Repository.open(root).read_commit_file(cid, "note.txt"), b"hello")

    def test_invalid_json_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Repository.init(tmp)
            repo.state_path.write_text("{", encoding="utf-8")
            with self.assertRaises(RepositoryError):
                Repository.open(tmp)

    def test_failed_replace_preserves_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "note.txt").write_text("hello", encoding="utf-8")
            repo = Repository.init(root)
            before = repo.state_path.read_bytes()
            with patch("core.repository.os.replace", side_effect=OSError("test")):
                with self.assertRaises(RepositoryError):
                    repo.add(["note.txt"])
            self.assertEqual(repo.state_path.read_bytes(), before)
            self.assertEqual(set(p.name for p in repo.meta.iterdir()), {"objects", "repository.json"})

    def test_restore_deleted_file_again_preserves_untracked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            note = root / "note.txt"
            note.write_text("first", encoding="utf-8")

            repo = Repository.init(root)
            repo.add(["note.txt"])
            first = repo.commit("Первый снимок")

            note.unlink()
            repo.add(["note.txt"])
            deletion = repo.commit("Удаление файла")

            repo.restore(first)
            self.assertTrue(note.exists())
            self.assertEqual(
                note.read_text(encoding="utf-8"), "first"
            )

            other = root / "other.txt"
            other.write_text("other", encoding="utf-8")

            repo.restore(deletion)

            self.assertFalse(note.exists())
            self.assertTrue(other.exists())
            self.assertEqual(
                other.read_text(encoding="utf-8"), "other"
            )


    def test_restore_preserves_file_recreated_after_restoring_old_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "one.txt").write_text("one", encoding="utf-8")
            repo = Repository.init(root)
            repo.add(["one.txt"])
            first = repo.commit("Первый")

            note = root / "note.txt"
            note.write_text("tracked", encoding="utf-8")
            repo.add(["note.txt"])
            repo.commit("Второй")

            repo.restore(first)
            self.assertFalse(note.exists())
            note.write_text("untracked", encoding="utf-8")

            repo = Repository.open(root)
            repo.restore(first)
            self.assertEqual(note.read_text(encoding="utf-8"), "untracked")

    def test_commit_updates_tracked_paths_after_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            note = root / "note.txt"
            note.write_text("first", encoding="utf-8")
            repo = Repository.init(root)
            repo.add(["note.txt"])
            first = repo.commit("Первый")

            note.unlink()
            repo.add(["note.txt"])
            deletion = repo.commit("Удаление")

            repo.restore(first)
            (root / "other.txt").write_text("other", encoding="utf-8")
            repo.add(["other.txt"])
            repo.commit("Другой файл")

            state = json.loads(repo.state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["tracked_paths"], ["note.txt", "other.txt"])

            repo = Repository.open(root)
            repo.restore(deletion)
            self.assertFalse(note.exists())
            self.assertFalse((root / "other.txt").exists())

    def test_commit_deletion_of_previously_restored_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            note = root / "note.txt"
            note.write_text("first", encoding="utf-8")
            repo = Repository.init(root)
            repo.add(["note.txt"])
            first = repo.commit("Первый")

            note.unlink()
            repo.add(["note.txt"])
            repo.commit("Удаление")

            repo.restore(first)
            note.unlink()
            self.assertEqual(repo.file_statuses()["note.txt"], "[-]")
            repo.add(["note.txt"])
            deletion = repo.commit("Повторное удаление")
            note.write_text("untracked", encoding="utf-8")

            repo.restore(deletion)
            self.assertEqual(note.read_text(encoding="utf-8"), "untracked")

    def test_restore_rejects_untracked_file_conflict_before_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            note = root / "note.txt"
            note.write_text("first", encoding="utf-8")
            repo = Repository.init(root)
            repo.add(["note.txt"])
            first = repo.commit("Первый")

            note.unlink()
            (root / "other.txt").write_text("other", encoding="utf-8")
            repo.add(["note.txt", "other.txt"])
            repo.commit("Замена файла")
            note.write_text("untracked", encoding="utf-8")

            before = repo.state_path.read_bytes()
            with self.assertRaises(RepositoryError):
                repo.restore(first)
            self.assertEqual(note.read_text(encoding="utf-8"), "untracked")
            self.assertEqual(
                (root / "other.txt").read_text(encoding="utf-8"), "other"
            )
            self.assertEqual(repo.state_path.read_bytes(), before)

    def test_restore_checks_missing_object_before_deleting_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            note = root / "note.txt"
            note.write_text("first", encoding="utf-8")
            repo = Repository.init(root)
            repo.add(["note.txt"])
            first = repo.commit("Первый")
            digest = repo.history()[0]["manifest"]["note.txt"]

            (root / "other.txt").write_text("other", encoding="utf-8")
            repo.add(["other.txt"])
            repo.commit("Второй")
            (repo.objects / digest).unlink()

            with self.assertRaises(RepositoryError):
                repo.restore(first)
            self.assertTrue((root / "other.txt").exists())

    def test_legacy_state_without_tracked_paths_is_supported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            note = root / "note.txt"
            note.write_text("first", encoding="utf-8")
            repo = Repository.init(root)
            repo.add(["note.txt"])
            first = repo.commit("Первый")
            state = json.loads(repo.state_path.read_text(encoding="utf-8"))
            state.pop("tracked_paths")
            repo.state_path.write_text(
                json.dumps(state), encoding="utf-8"
            )

            repo = Repository.open(root)
            repo.restore(first)
            state = json.loads(repo.state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["tracked_paths"], ["note.txt"])


if __name__ == "__main__":
    unittest.main()
