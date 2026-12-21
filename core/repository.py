
import hashlib
import json
import os
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

META_DIR = ".localvcs"
STATE_NAME = "repository.json"
OBJECTS_DIR = "objects"


class RepositoryError(Exception):
    pass


class Repository:
    def __init__(self, path):
        self.root = Path(path).expanduser().resolve()
        self.meta = self.root / META_DIR
        self.state_path = self.meta / STATE_NAME
        self.objects = self.meta / OBJECTS_DIR

    @classmethod
    def init(cls, path):
        repo = cls(path)
        if not repo.root.exists() or not repo.root.is_dir():
            raise RepositoryError("Выбранная папка не существует.")
        if repo.meta.exists():
            raise RepositoryError("В этой папке уже есть LocalVCS-репозиторий.")
        repo.objects.mkdir(parents=True)
        repo._save_state({"commits": [], "index": []})
        return repo

    @classmethod
    def open(cls, path):
        repo = cls(path)
        if not repo.state_path.is_file():
            raise RepositoryError("В выбранной папке нет JSON-репозитория LocalVCS.")
        repo._load_state()
        return repo

    def _load_state(self):
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(state, dict):
                raise ValueError("Invalid state")
            if not isinstance(state.get("commits"), list) or not isinstance(state.get("index"), list):
                raise ValueError("Invalid state")
            if not all(isinstance(p, str) for p in state["index"]):
                raise ValueError("Invalid index")
            for commit in state["commits"]:
                if not isinstance(commit, dict) or not all(isinstance(commit.get(k), str) for k in ("id", "message", "created_at")):
                    raise ValueError("Invalid commit")
                manifest = commit.get("manifest")
                if not isinstance(manifest, dict) or not all(isinstance(v, str) and len(v) == 64 and all(c in "0123456789abcdef" for c in v) for v in manifest.values()):
                    raise ValueError("Invalid manifest")
            return state
        except (OSError, ValueError) as exc:
            raise RepositoryError("Не удалось прочитать метаданные репозитория.") from exc

    def _save_state(self, state):
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.meta, delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(state, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.state_path)
        except OSError as exc:
            raise RepositoryError("Не удалось сохранить метаданные репозитория.") from exc
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def list_files(self):
        result = []
        for p in self.root.rglob("*"):
            if not p.is_file():
                continue
            try:
                rel = p.relative_to(self.root)
            except ValueError:
                continue
            if META_DIR in rel.parts:
                continue
            result.append(rel.as_posix())
        return sorted(result)

    def file_statuses(self):
        """Возвращает статусы файлов относительно последнего коммита."""
        current = set(self.list_files())
        indexed = set(self.indexed_files())

        history = self.history()
        latest = history[0]["manifest"] if history else {}
        tracked = set(latest)

        result = {}
        for rel in sorted(current | tracked):
            if rel in indexed:
                status = "[+]"
            elif rel not in current:
                status = "[-]"
            elif rel in latest:
                data = (self.root / rel).read_bytes()
                digest = hashlib.sha256(data).hexdigest()
                status = "[M]" if digest != latest[rel] else "   "
            else:
                status = "   "

            result[rel] = status

        return result

    def add(self, relative_paths):
        state = self._load_state()
        valid = set(self.list_files())
        if state["commits"]:
            valid.update(state["commits"][0]["manifest"])
        indexed = set(state["index"])
        for item in relative_paths:
            if item not in valid:
                raise RepositoryError(f"Файл не найден в проекте: {item}")
            indexed.add(item)
        state["index"] = sorted(indexed)
        self._save_state(state)

    def indexed_files(self):
        return sorted(self._load_state()["index"])

    def _store_object(self, data):
        digest = hashlib.sha256(data).hexdigest()
        target = self.objects / digest
        if not target.exists():
            target.write_bytes(data)
        return digest

    def commit(self, message):
        message = message.strip()
        if not message:
            raise RepositoryError("Введите описание коммита.")

        state = self._load_state()
        indexed = state["index"]
        if not indexed:
            raise RepositoryError("Сначала добавьте файлы в индекс.")

        previous = state["commits"]
        manifest = dict(previous[0]["manifest"]) if previous else {}

        # Применяем только изменения, добавленные в индекс.
        for rel in indexed:
            path = self.root / rel
            if path.is_file():
                manifest[rel] = self._store_object(path.read_bytes())
            else:
                manifest.pop(rel, None)

        commit_id = uuid.uuid4().hex[:12]
        created = datetime.now().astimezone().isoformat(timespec="seconds")

        state["commits"].insert(0, {
            "id": commit_id, "message": message, "created_at": created,
            "manifest": manifest,
        })
        state["index"] = []
        self._save_state(state)
        return commit_id

    def history(self):
        return self._load_state()["commits"]

    def restore(self, commit_id):
        history = self.history()
        selected = next(
            (c for c in history if c["id"] == commit_id), None
        )

        if selected is None:
            raise RepositoryError("Коммит не найден.")

        tracked_paths = set()

        for commit in history:
            tracked_paths.update(commit["manifest"])

        target_manifest = selected["manifest"]

        for rel in tracked_paths - set(target_manifest):
            target = (self.root / rel).resolve()
            if self.root not in target.parents:
                raise RepositoryError("Недопустимый путь в снимке.")
            if target.is_file() and not target.is_symlink():
                target.unlink()

        for rel, digest in target_manifest.items():
            target = (self.root / rel).resolve()
            if self.root not in target.parents:
                raise RepositoryError("Недопустимый путь в снимке.")

            source = self.objects / digest
            if not source.is_file():
                raise RepositoryError(f"Объект данных повреждён: {digest}")

            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())

    def read_commit_file(self, commit_id, relative_path):
        selected = next(
            (c for c in self.history() if c["id"] == commit_id), None
        )

        if selected is None or relative_path not in selected["manifest"]:
            raise RepositoryError("Файл отсутствует в выбранном коммите.")

        return (
            self.objects / selected["manifest"][relative_path]
        ).read_bytes()
