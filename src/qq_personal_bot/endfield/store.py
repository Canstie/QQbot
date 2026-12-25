from __future__ import annotations

import json
import os
import sqlite3
import time
import zlib
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path

from Crypto.Cipher import AES

from qq_personal_bot.weizhu.store import Chat


class Notice(Exception):
    """可安全发送到 QQ 的提示。"""


@dataclass(frozen=True)
class Role:
    uid: str
    role: str
    server: str
    name: str
    channel: str


@dataclass(frozen=True)
class Account:
    role: Role
    token: str = field(repr=False)
    revision: int = field(default_factory=time.time_ns)


class Store:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = directory / "endfield.sqlite3"
        key = directory / "account.key"
        if not key.exists() and not self.path.exists():
            with os.fdopen(os.open(key, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as f:
                f.write(os.urandom(32))
        self.key = key.read_bytes() if key.exists() else b""
        self.path.touch(mode=0o600, exist_ok=True)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS accounts(
                    bot INTEGER, qq INTEGER, rev INTEGER, secret BLOB NOT NULL,
                    PRIMARY KEY(bot,qq));
                CREATE TABLE IF NOT EXISTS subscriptions(
                    bot INTEGER, target INTEGER, seen TEXT NOT NULL, PRIMARY KEY(bot,target));
                CREATE TABLE IF NOT EXISTS gacha(
                    bot INTEGER, qq INTEGER, rev INTEGER, history BLOB NOT NULL,
                    PRIMARY KEY(bot,qq));
                """)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            yield db

    def cipher(self, chat: Chat, rev: int, nonce: bytes):
        if len(self.key) != 32:
            raise Notice("终末地密钥不可用，请联系管理员检查 account.key。")
        cipher = AES.new(self.key, AES.MODE_GCM, nonce=nonce)
        cipher.update(f"{chat.bot_id}:{chat.user_id}:{rev}".encode())
        return cipher

    def bind(self, chat: Chat, account: Account):
        payload = json.dumps([asdict(account.role), account.token]).encode()
        nonce = os.urandom(12)
        ciphertext, tag = self.cipher(chat, account.revision, nonce).encrypt_and_digest(payload)
        with self.db() as db:
            if not db.execute(
                "INSERT OR IGNORE INTO accounts VALUES(?,?,?,?)",
                (*chat.owner, account.revision, nonce + tag + ciphertext),
            ).rowcount:
                raise Notice("此 QQ 已绑定终末地角色，换号请先 /ef 解绑。")

    def get(self, chat: Chat) -> Account | None:
        with self.db() as db:
            row = db.execute(
                "SELECT rev,secret FROM accounts WHERE bot=? AND qq=?", chat.owner
            ).fetchone()
        if not row:
            return None
        rev, raw = row
        try:
            plain = self.cipher(chat, rev, raw[:12]).decrypt_and_verify(raw[28:], raw[12:28])
            role, token = json.loads(plain)
            return Account(Role(**role), token, rev)
        except ValueError:
            raise Notice("无法读取绑定，请检查密钥或私聊解绑后重新绑定。") from None

    def current(self, chat: Chat, account: Account) -> bool:
        with self.db() as db:
            return bool(
                db.execute(
                    "SELECT 1 FROM accounts WHERE bot=? AND qq=? AND rev=?",
                    (*chat.owner, account.revision),
                ).fetchone()
            )

    def unbind(self, chat: Chat):
        with self.db() as db:
            db.execute("DELETE FROM gacha WHERE bot=? AND qq=?", chat.owner)
            return db.execute("DELETE FROM accounts WHERE bot=? AND qq=?", chat.owner).rowcount

    def history(self, chat: Chat, account: Account):
        return self.history_snapshot(chat, account)[0]

    def history_snapshot(self, chat: Chat, account: Account):
        with self.db() as db:
            row = db.execute(
                "SELECT history FROM gacha WHERE bot=? AND qq=? AND rev=?",
                (*chat.owner, account.revision),
            ).fetchone()
        if not row:
            return [], None, []
        raw = row[0]
        cipher = self.cipher(chat, account.revision, raw[:12])
        cipher.update(b"gacha-v1")
        try:
            data = cipher.decrypt_and_verify(raw[28:], raw[12:28])
            snapshot = json.loads(zlib.decompress(data))
            if isinstance(snapshot, list):  # 旧版仅保存流水，无同步时间。
                return snapshot, None, []
            return snapshot["rows"], snapshot["synced_at"], snapshot["failed"]
        except (ValueError, zlib.error):
            raise Notice("无法读取本地寻访记录，请联系管理员检查数据和密钥。") from None

    def save_history(self, chat: Chat, account: Account, rows, synced_at=None, failed=()):
        snapshot = {"rows": rows, "synced_at": synced_at, "failed": failed}
        data = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode()
        nonce = os.urandom(12)
        cipher = self.cipher(chat, account.revision, nonce)
        cipher.update(b"gacha-v1")
        ciphertext, tag = cipher.encrypt_and_digest(zlib.compress(data, 2))
        with self.db() as db:
            # 仅当发起同步时的绑定仍然有效时写入。下载期间可能已解绑或换号。
            if not db.execute(
                """INSERT OR REPLACE INTO gacha(bot,qq,rev,history)
                   SELECT bot,qq,rev,? FROM accounts WHERE bot=? AND qq=? AND rev=?""",
                (nonce + tag + ciphertext, *chat.owner, account.revision),
            ).rowcount:
                raise Notice("绑定已变更，本次未写入寻访记录。")

    @staticmethod
    def target(chat: Chat):
        return chat.bot_id, -chat.group_id if chat.group_id else chat.user_id

    def seen(self, chat: Chat) -> list[str] | None:
        with self.db() as db:
            row = db.execute(
                "SELECT seen FROM subscriptions WHERE bot=? AND target=?", self.target(chat)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def subscribe(self, chat: Chat, ids: list[str]):
        with self.db() as db:
            db.execute(
                "INSERT OR IGNORE INTO subscriptions VALUES (?,?,?)",
                (*self.target(chat), json.dumps(ids)),
            )

    def delivered(self, chat: Chat, ids: list[str], previous: list[str]):
        with self.db() as db:
            db.execute(
                "UPDATE subscriptions SET seen=? WHERE bot=? AND target=? AND seen=?",
                (json.dumps(ids[:120]), *self.target(chat), json.dumps(previous)),
            )

    def unsubscribe(self, chat: Chat):
        with self.db() as db:
            db.execute("DELETE FROM subscriptions WHERE bot=? AND target=?", self.target(chat))

    def subscribers(self):
        with self.db() as db:
            return [
                Chat(bot, max(target, 0), group_id=-target if target < 0 else None)
                for bot, target in db.execute("SELECT bot,target FROM subscriptions")
            ]
