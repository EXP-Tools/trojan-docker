import json
import os
import secrets
import unicodedata
from pathlib import Path
from tempfile import NamedTemporaryFile


DEFAULT_USER = "default"
MAX_USERS = 100


def write_private_json(path, data):
    temporary = NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}-", delete=False,
                                   mode="w", encoding="utf-8")
    pending = Path(temporary.name)
    try:
        with temporary as handle:
            json.dump(data, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


class ProxyUsers:
    def __init__(self, path, name, password):
        self.path = path
        try:
            self.saved = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.saved = {}
            if password:
                self.save({DEFAULT_USER: {"name": name, "password": password, "frozen": False}})

    def active(self, saved=None):
        saved = self.saved if saved is None else saved
        return {key: user for key, user in saved.items() if not user["frozen"]}

    def public(self):
        return [{"id": key, "name": user["name"], "frozen": user["frozen"]}
                for key, user in self.saved.items()]

    def add(self, details):
        name, password = details
        name = name.strip() if isinstance(name, str) else ""
        if not 1 <= len(name) <= 48 or any(unicodedata.category(ch).startswith("C") for ch in name):
            raise ValueError("请输入 1 到 48 个字符的用户名称")
        if any(user["name"].casefold() == name.casefold() for user in self.saved.values()):
            raise ValueError("已有同名代理用户")
        if len(self.saved) >= MAX_USERS:
            raise ValueError(f"代理用户已达 {MAX_USERS} 个")
        if password and any(user["password"] == password for user in self.saved.values()):
            raise ValueError("该密码已被其他代理用户使用")
        key = secrets.token_hex(12)
        user = {"name": name, "password": password or secrets.token_urlsafe(32), "frozen": False}
        return {**self.saved, key: user}, key

    def change(self, details):
        key, action = details
        saved = self.saved.copy()
        if action == "delete":
            del saved[key]
        else:
            saved[key] = {**saved[key], "frozen": action == "freeze"}
        return saved, key

    def save(self, saved):
        write_private_json(self.path, saved)
        self.saved = saved
