import difflib


def text_diff(old_bytes, new_bytes, old_label="Коммит", new_label="Текущая версия"):
    old = old_bytes.decode("utf-8", errors="replace").splitlines()
    new = new_bytes.decode("utf-8", errors="replace").splitlines()
    return "\n".join(difflib.unified_diff(
        old, new, fromfile=old_label, tofile=new_label, lineterm=""
    ))
