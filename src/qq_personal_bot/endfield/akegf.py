"""AKEGF v1.1 交换。导入的个人资料始终标记为未验证，不继承文件自报的来源。"""

import json
import re
import time

from .store import Notice, Role

MAX_BYTES = 10 * 1024 * 1024
MAX_EVENTS = 50000
TEXT = {
    "kind",
    "pool_id",
    "item_id",
    "item_name",
    "seq_id",
    "pool_name",
    "pool_type",
    "name_text",
    "weapon_type",
    "gift_reward_label",
}
FLAGS = {"is_free", "is_new"}
FIELDS = TEXT | FLAGS | {"record_type", "seq_id_source", "rarity", "gacha_ts"}


def _require(condition):
    if not condition:
        raise ValueError("invalid AKEGF field")


def _text(value):
    return (
        isinstance(value, str) and 0 < len(value) <= 512 and value.strip() and value.isprintable()
    )


def _timestamp(value):
    return type(value) is int and 10**12 <= value < 10**13


def validate(event):
    _require(isinstance(event, dict) and event.keys() <= FIELDS and "kind" in event)
    if event["kind"] == "draw":
        _require({"pool_id", "item_name", "rarity", "gacha_ts"} <= event.keys())
    for field in event.keys() & TEXT:
        _require(_text(event[field]))
    for field in event.keys() & FLAGS:
        _require(type(event[field]) is bool)
    if "gacha_ts" in event:
        _require(_timestamp(event["gacha_ts"]))
    if "rarity" in event:
        _require(type(event["rarity"]) is int and 1 <= event["rarity"] <= 99)
    if "record_type" in event:
        _require(event["record_type"] in ("char", "weapon"))
        _require(("is_free" if event["record_type"] == "weapon" else "weapon_type") not in event)
    if "seq_id_source" in event:
        _require(event["seq_id_source"] == "batch_end" and "seq_id" in event)


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs))
    return obj


def _metadata(info):
    _require(isinstance(info, dict))
    version = info.get("version")
    _require(version in ("v1.1", "v1.2"))
    fields = {"version", "export_timestamp", "export_app", "export_app_version"}
    if version == "v1.2":
        # 以 v1.1 兼容模式读取，不把外部签名当作本机同步凭据。
        fields.update(("export_provider", "rsa_signature"))
        _require(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?", info["export_provider"]))
        _require(
            re.fullmatch(
                r"[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]\.(?:[A-Za-z0-9_-]{341}[AQgw]|[A-Za-z0-9_-]{512}|[A-Za-z0-9_-]{682}[AEIMQUYcgkosw048])",
                info["rsa_signature"],
            )
        )
    _require(info.keys() <= fields)
    for field in ("export_app", "export_app_version"):
        if field in info:
            _require(_text(info[field]))
    if "export_timestamp" in info:
        _require(_timestamp(info["export_timestamp"]))


def read(raw: bytes, role: Role):
    if len(raw) > MAX_BYTES:
        raise Notice("文件超过 10 MB，请按日期拆分后导入。")
    try:
        doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
        _require(isinstance(doc, dict) and doc.keys() == {"info", "endfield"})
        _metadata(doc["info"])
        groups = doc["endfield"]
        _require(isinstance(groups, list) and groups)
        matched = False
        result = []
        for group in groups:
            _require(isinstance(group, dict))
            _require(group.keys() <= {"uid", "account_uid", "lang", "region", "server_id", "list"})
            _require(_text(group["uid"]) and isinstance(group["list"], list))
            for field in ("account_uid", "server_id", "lang"):
                if field in group:
                    _require(_text(group[field]))
            _require(group.get("region", "cn") in ("cn", "global"))
            _require(group.get("region") != "global" or "server_id" in group)
            if (group.get("region", "cn"), group.get("server_id", "1"), group["uid"]) != (
                "cn",
                role.server,
                role.role,
            ):
                continue
            if role.uid and group.get("account_uid", role.uid) != role.uid:
                raise Notice("文件的绑定账号与当前角色不一致，未导入。")
            matched = True
            for row in group["list"]:
                validate(row)
                result.append({**row, "_imported": True})
        if not matched:
            raise Notice("文件中没有当前绑定角色的国服记录，请核对游戏角色编号和区服。")
        if not result:
            raise Notice("文件中当前角色的记录为空。")
        if len(result) > MAX_EVENTS:
            raise Notice("单次导入最多 5 万条，请分批导入。")
        return result
    except (ValueError, TypeError, KeyError, RecursionError):
        raise Notice("文件格式错误，请发送完整的 AKEGF v1.1 或 v1.2 JSON 文件。") from None


def write(role: Role, rows):
    group = {
        "region": "cn",
        "server_id": role.server,
        "uid": role.role,
        "list": [{k: v for k, v in row.items() if k in FIELDS} for row in rows],
    }
    if role.uid:
        group["account_uid"] = role.uid
    doc = {
        "info": {
            "version": "v1.1",
            "export_app": "QQbot",
            "export_timestamp": time.time_ns() // 10**6,
        },
        "endfield": [group],
    }
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def files(role, rows):
    """每个分卷都是可独立导入的完整档案。"""
    if len(rows) <= MAX_EVENTS:
        data = write(role, rows)
        if len(data) <= MAX_BYTES:
            return [data]
        if len(rows) <= 1:
            raise Notice("单条记录超过文件大小限制，无法导出。")
    mid = len(rows) // 2
    return files(role, rows[:mid]) + files(role, rows[mid:])
