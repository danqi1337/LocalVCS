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
        repo._save_state({"commits": [], "index": [], "tracked_paths": []})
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
            # Поддержка репозиториев, созданных предыдущими версиями.
            if "tracked_paths" not in state:
                restored = next(
                    (c for c in state["commits"]
                     if c["id"] == state.get("restored_commit")), None
                )
                baseline = restored or (
                    state["commits"][0] if state["commits"] else None
                )
                state["tracked_paths"] = (
                    sorted(baseline["manifest"]) if baseline else []
                )

            if not isinstance(state["tracked_paths"], list) or not all(
                isinstance(p, str) for p in state["tracked_paths"]
            ):
                raise ValueError("Invalid tracked paths")

            state.pop("restored_commit", None)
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
        state = self._load_state()
        indexed = set(state["index"])

        history = state["commits"]
        latest = history[0]["manifest"] if history else {}
        tracked = set(latest) | set(state["tracked_paths"])

        result = {}
        for rel in sorted(current | tracked | indexed):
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
        valid = set(self.list_files()) | set(state["tracked_paths"])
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

        tracked_paths = set(state["tracked_paths"])

        # Применяем только изменения, добавленные в индекс.
        for rel in indexed:
            path = self.root / rel
            if path.is_file():
                manifest[rel] = self._store_object(path.read_bytes())
                tracked_paths.add(rel)
            else:
                manifest.pop(rel, None)
                tracked_paths.discard(rel)

        commit_id = uuid.uuid4().hex[:12]
        created = datetime.now().astimezone().isoformat(timespec="seconds")

        state["commits"].insert(0, {
            "id": commit_id, "message": message, "created_at": created,
            "manifest": manifest,
        })
        state["index"] = []
        state["tracked_paths"] = sorted(tracked_paths)
        self._save_state(state)
        return commit_id

    def history(self):
        return self._load_state()["commits"]

    def _restore_path(self, relative_path):
        path = Path(relative_path)
        if (
            path.is_absolute() or path.drive or not path.parts
            or ".." in path.parts or META_DIR in path.parts
        ):
            raise RepositoryError("Недопустимый путь в снимке.")

        target = self.root
        for part in path.parts:
            target = target / part
            if target.is_symlink():
                raise RepositoryError(
                    f"Восстановление через символическую ссылку запрещено: "
                    f"{relative_path}"
                )

        if self.root not in target.resolve().parents:
            raise RepositoryError("Недопустимый путь в снимке.")
        return target

    def restore(self, commit_id):
        state = self._load_state()
        selected = next(
            (c for c in state["commits"] if c["id"] == commit_id), None
        )

        if selected is None:
            raise RepositoryError("Коммит не найден.")

        tracked_paths = set(state["tracked_paths"])
        target_manifest = selected["manifest"]
        target_paths = set(target_manifest)

        # Проверяем пути, объекты и конфликты до изменений файлов.
        to_delete = [
            self._restore_path(rel)
            for rel in sorted(tracked_paths - target_paths)
        ]
        to_restore = []
        for rel, digest in target_manifest.items():
            target = self._restore_path(rel)
            if target.exists() and (
                rel not in tracked_paths or not target.is_file()
            ):
                raise RepositoryError(
                    f"Восстановление перезапишет посторонний файл "
                    f"или папку: {rel}"
                )
            for parent in target.parents:
                if parent == self.root:
                    break
                if parent.exists() and not parent.is_dir():
                    raise RepositoryError(
                        f"Невозможно создать папку для файла: {rel}"
                    )

            source = self.objects / digest
            if not source.is_file():
                raise RepositoryError(f"Объект данных повреждён: {digest}")
            to_restore.append((target, source))

        try:
            # Удаляем только ранее отслеживаемые пути.
            for target in to_delete:
                if target.is_file():
                    target.unlink()

            for target, source in to_restore:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(source.read_bytes())
        except OSError as exc:
            raise RepositoryError(
                "Не удалось восстановить файлы репозитория."
            ) from exc

        # Снимок не создаёт новый коммит, но меняет отслеживаемые пути.
        state["tracked_paths"] = sorted(target_paths)
        self._save_state(state)

    def read_commit_file(self, commit_id, relative_path):
        selected = next(
            (c for c in self.history() if c["id"] == commit_id), None
        )

        if selected is None or relative_path not in selected["manifest"]:
            raise RepositoryError("Файл отсутствует в выбранном коммите.")

        return (
            self.objects / selected["manifest"][relative_path]
        ).read_bytes()
