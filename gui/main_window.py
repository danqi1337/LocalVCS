import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from core.repository import Repository, RepositoryError
from core.diff import text_diff


class LocalVCSApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("LocalVCS")
        self.geometry("850x560")
        self.minsize(700, 450)
        self.repo = None
        self.current_files = []
        self._build_ui()

    def _build_ui(self):
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="LocalVCS", font=("TkDefaultFont", 16, "bold")).pack(side="left")
        ttk.Button(top, text="Открыть папку", command=self.open_repository).pack(side="right", padx=(5, 0))
        ttk.Button(top, text="Создать репозиторий", command=self.create_repository).pack(side="right")

        self.path_label = ttk.Label(self, text="Репозиторий не выбран", padding=(10, 0, 10, 8))
        self.path_label.pack(fill="x")

        body = ttk.Panedwindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=5)

        left = ttk.Frame(body, padding=5)
        right = ttk.Frame(body, padding=5)
        body.add(left, weight=3)
        body.add(right, weight=2)

        ttk.Label(left, text="Файлы проекта").pack(anchor="w")
        self.file_list = tk.Listbox(left, selectmode="extended", height=18, exportselection=False)
        self.file_list.pack(fill="both", expand=True, pady=(5, 8))
        actions = ttk.Frame(left)
        actions.pack(fill="x")
        ttk.Button(actions, text="Обновить", command=self.refresh_files).pack(side="left")
        ttk.Button(actions, text="Добавить выбранные", command=self.add_selected).pack(side="left", padx=5)

        ttk.Label(right, text="История коммитов").pack(anchor="w")
        self.history_list = tk.Listbox(right, height=18, exportselection=False)
        self.history_list.pack(fill="both", expand=True, pady=(5, 8))
        self.history_list.bind("<<ListboxSelect>>", self.show_commit_details)
        ttk.Button(right, text="Обновить историю", command=self.refresh_history).pack(fill="x", pady=2)
        ttk.Button(right, text="Сравнить выбранный коммит", command=self.compare_commit).pack(fill="x", pady=2)
        ttk.Button(right, text="Восстановить выбранный коммит", command=self.restore_commit).pack(fill="x", pady=2)

        bottom = ttk.Frame(self, padding=10)
        bottom.pack(fill="x")
        self.message_var = tk.StringVar()
        self.message_entry = ttk.Entry(bottom, textvariable=self.message_var)
        self.message_entry.pack(side="left", fill="x", expand=True)
        self.message_entry.insert(0, "Описание изменений")
        ttk.Button(bottom, text="Создать коммит", command=self.create_commit).pack(side="left", padx=(8, 0))

        self.status = tk.StringVar(value="Готово")
        ttk.Label(self, textvariable=self.status, relief="sunken", anchor="w", padding=5).pack(fill="x", side="bottom")

    def _require_repo(self):
        if not self.repo:
            messagebox.showinfo("LocalVCS", "Сначала создайте или откройте репозиторий.")
            return False
        return True

    def create_repository(self):
        path = filedialog.askdirectory(title="Выберите папку проекта")
        if not path:
            return
        try:
            self.repo = Repository.init(path)
            self._repo_opened()
            self.status.set("Репозиторий создан")
        except RepositoryError as exc:
            messagebox.showerror("Ошибка", str(exc))

    def open_repository(self):
        path = filedialog.askdirectory(title="Выберите папку с репозиторием")
        if not path:
            return
        try:
            self.repo = Repository.open(path)
            self._repo_opened()
            self.status.set("Репозиторий открыт")
        except RepositoryError as exc:
            messagebox.showerror("Ошибка", str(exc))

    def _repo_opened(self):
        self.path_label.config(text=str(self.repo.root))
        self.refresh_files()
        self.refresh_history()

    def refresh_files(self):
        if not self._require_repo():
            return

        statuses = self.repo.file_statuses()
        self.current_files = list(statuses.keys())

        self.file_list.delete(0, tk.END)

        for item in self.current_files:
            self.file_list.insert(
                tk.END,
                f"{statuses[item]} {item}"
            )

        modified = sum(1 for s in statuses.values() if s == "[M]")
        added = sum(1 for s in statuses.values() if s == "[+]")
        deleted = sum(1 for s in statuses.values() if s == "[-]")

        self.status.set(
            f"Файлов: {len(self.current_files)} | "
            f"Изменено: {modified} | "
            f"В индексе: {added} | "
            f"Удалено: {deleted}"
        )

    def add_selected(self):
        if not self._require_repo():
            return
        selected = self.file_list.curselection()
        if not selected:
            messagebox.showinfo("LocalVCS", "Выберите один или несколько файлов.")
            return
        paths = [self.current_files[i] for i in selected]
        try:
            self.repo.add(paths)
            self.refresh_files()
            self.status.set(f"Добавлено в индекс: {len(paths)}")
        except RepositoryError as exc:
            messagebox.showerror("Ошибка", str(exc))

    def create_commit(self):
        if not self._require_repo():
            return
        try:
            commit_id = self.repo.commit(self.message_var.get())
            self.message_var.set("")
            self.refresh_files()
            self.refresh_history()
            self.status.set(f"Создан коммит {commit_id}")
        except RepositoryError as exc:
            messagebox.showerror("Ошибка", str(exc))

    def refresh_history(self):
        if not self._require_repo():
            return
        self.commits = self.repo.history()
        self.history_list.delete(0, tk.END)
        for c in self.commits:
            self.history_list.insert(tk.END, f'{c["id"]}  |  {c["created_at"]}  |  {c["message"]}')
        self.status.set(f"Коммитов: {len(self.commits)}")

    def _selected_commit(self):
        selection = self.history_list.curselection()
        if not selection:
            messagebox.showinfo("LocalVCS", "Выберите коммит в истории.")
            return None
        return self.commits[selection[0]]

    def show_commit_details(self, _event=None):
        commit = self._selected_commit_silent()
        if commit:
            self.status.set(f'Коммит {commit["id"]}: файлов — {len(commit["manifest"])}')

    def _selected_commit_silent(self):
        selection = self.history_list.curselection()
        if not selection:
            return None
        return self.commits[selection[0]]

    def restore_commit(self):
        if not self._require_repo():
            return
        commit = self._selected_commit()
        if not commit:
            return
        answer = messagebox.askyesno(
            "Подтверждение",
            "Файлы, входящие в выбранный снимок, будут перезаписаны. Продолжить?"
        )
        if not answer:
            return
        try:
            self.repo.restore(commit["id"])
            self.refresh_files()
            self.status.set(f'Восстановлен коммит {commit["id"]}')
            messagebox.showinfo("LocalVCS", "Файлы восстановлены.")
        except RepositoryError as exc:
            messagebox.showerror("Ошибка", str(exc))

    def compare_commit(self):
        if not self._require_repo():
            return
        commit = self._selected_commit()
        if not commit:
            return
        candidates = list(commit["manifest"].keys())
        if not candidates:
            messagebox.showinfo("LocalVCS", "В коммите нет файлов.")
            return
        dialog = tk.Toplevel(self)
        dialog.title("Выбор файла для сравнения")
        dialog.geometry("450x350")
        ttk.Label(dialog, text="Выберите файл:").pack(anchor="w", padx=10, pady=10)
        lb = tk.Listbox(dialog, exportselection=False)
        lb.pack(fill="both", expand=True, padx=10)
        for name in candidates:
            lb.insert(tk.END, name)

        def show_diff():
            sel = lb.curselection()
            if not sel:
                return
            rel = candidates[sel[0]]
            try:
                old = self.repo.read_commit_file(commit["id"], rel)
                path = self.repo.root / rel
                new = path.read_bytes() if path.is_file() else b""
                diff = text_diff(old, new, f'{commit["id"]}/{rel}', f"Текущая/{rel}")
                view = tk.Toplevel(self)
                view.title(f"Сравнение: {rel}")
                view.geometry("750x500")
                txt = tk.Text(view, wrap="none")
                txt.pack(fill="both", expand=True)
                txt.insert("1.0", diff or "Различий нет.")
                txt.config(state="disabled")
            except (OSError, RepositoryError) as exc:
                messagebox.showerror("Ошибка", str(exc), parent=dialog)

        ttk.Button(dialog, text="Сравнить", command=show_diff).pack(pady=10)
