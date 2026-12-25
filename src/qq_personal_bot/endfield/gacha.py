"""鹰角寻访记录。按类别增量同步，原始赠礼也参与分页，但不计入抽数。"""

import asyncio
import re
from collections import defaultdict

import httpx

from . import akegf
from .store import Notice

POOLS = {
    "Special": "特许寻访",
    "Joint": "辉光庆典",
    "Rerun": "重构寻访",
    "Standard": "基础寻访",
    "Beginner": "启程寻访",
    "Weapon": "武库申领",
}
ALIASES = {
    "限定": "Special",
    "常驻": "Standard",
    "新手": "Beginner",
    "联合": "Joint",
    "复刻": "Rerun",
    "武器": "Weapon",
}


def category(row):
    pid = row.get("pool_id", "").lower()
    if row.get("record_type") == "weapon" or pid.startswith(("weapon", "wepon", "rerun_wpn")):
        return "Weapon"
    pool = row.get("pool_type", "").split("_")[-1].lower()
    for key in POOLS:
        if pool == key.lower() or pid.startswith(key.lower()):
            return key
    return ""


def pool_name(row):
    name = row.get("pool_name")
    return name or POOLS.get(category(row)) or row.get("pool_id") or "其他"


def pool_key(row):
    return category(row), row.get("pool_id", ""), row.get("_version", "")


def filter_rows(rows, query, *, names=None):
    if not query:
        return rows
    term = query.casefold()
    result = []
    for row in rows:
        pool = category(row)
        if (pool and pool == ALIASES.get(term)) or term in " ".join(
            (
                POOLS.get(pool, ""),
                pool,
                pool_name(row),
                row.get("pool_id", ""),
                row.get("_pool_en", ""),
                names.get(pool_key(row), "") if names else "",
            )
        ).casefold():
            result.append(row)
    if not result:
        raise Notice("没有匹配的卡池，请检查名称，或先发 /ef 抽卡同步。")
    return result


def options(kind, args, page):
    full = kind == "抽卡同步" and args == "--full"
    if kind == "抽卡同步":
        if args and not full:
            raise Notice("用法 /ef 抽卡同步 [--full]，完整同步会重新读取接口可查的全部记录。")
        return full, "", page
    query = ""
    parts = args.split()
    if parts and re.fullmatch(r"[0-9]{1,4}", parts[0]) and page == 1:
        page = int(parts.pop(0))
    if parts:
        if parts[0] in ("--池", "--pool") and len(parts) > 1:
            query = " ".join(parts[1:])
        else:
            raise Notice(f"用法 /ef {kind} [页码] [--池 名称]，例如 /ef {kind} --池 特许 第2页。")
    return False, query, page


def from_api(raw, pool):
    weapon = pool == "Weapon"
    prefix = "weapon" if weapon else "char"
    event = {"kind": raw.get("kind") or "draw", "record_type": prefix}
    if not weapon:
        event["pool_type"] = "E_CharacterGachaPoolType_" + pool
    for field, source in (
        ("pool_id", "poolId"),
        ("pool_name", "poolName"),
        ("item_id", prefix + "Id"),
        ("item_name", prefix + "Name"),
        ("name_text", "nameText"),
        ("gift_reward_label", "giftRewardLabel"),
        ("seq_id", "seqId"),
    ):
        value = raw.get(source)
        if value is not None and str(value).strip():
            event[field] = str(value).strip()
    if "item_name" not in event and event.get("name_text"):
        event["item_name"] = event["name_text"]
    if raw.get("gachaTs"):
        ts = int(raw["gachaTs"])
        event["gacha_ts"] = ts * 1000 if ts < 10**11 else ts
    if raw.get("rarity"):
        event["rarity"] = int(raw["rarity"])
    if weapon and raw.get("weaponType"):
        event["weapon_type"] = str(raw["weaponType"])
    for field, source in (("is_new", "isNew"), ("is_free", "isFree")):
        if raw.get(source) is not None and not (weapon and source == "isFree"):
            event[field] = raw[source]
    akegf.validate(event)
    if raw.get("poolVersion") and category(event) == "Rerun":
        event["_version"] = str(raw["poolVersion"])
    return event


def identity(row):
    if row.get("record_type") and row.get("seq_id"):
        return row["record_type"], row["seq_id"]
    return None


def order(row):
    seq = row.get("seq_id", "")
    return row.get("gacha_ts", 0), len(seq), seq


def merge(existing, incoming):
    """精确流水优先。无流水号按同毫秒同物品的出现次数匹配，保留十连中的重数。"""
    rows = list(existing)
    index = {identity(r): i for i, r in enumerate(rows) if identity(r)}
    loose = defaultdict(list)
    unnumbered = defaultdict(list)

    def fingerprint(row):
        return tuple(row.get(k) for k in ("kind", "pool_id", "gacha_ts", "item_name", "rarity"))

    for i, row in enumerate(rows):
        loose[fingerprint(row)].append(i)
        if not identity(row):
            unnumbered[fingerprint(row)].append(i)
    used = set()
    verified = 0
    # 有序号的明细先精确匹配，避免同一事件同时占用两个位置。
    for row in sorted(incoming, key=lambda r: identity(r) is None):
        key = identity(row)
        i = index.get(key)
        if i is None:
            candidates = (unnumbered if key else loose).get(fingerprint(row))
            while candidates and candidates[-1] in used:
                candidates.pop()
            if candidates:
                i = candidates.pop()
        if i is None:
            i = len(rows)
            rows.append(row)
        elif not row.get("_imported"):
            verified += bool(rows[i].get("_imported"))
            rows[i] = row
        elif rows[i].get("_imported") and not identity(rows[i]) and key:
            rows[i] = row
        used.add(i)
        if key:
            index[key] = i
    rows.sort(key=order, reverse=True)
    return rows, len(rows) - len(existing), verified


async def _pool(client, token, server, pool, known):
    cursor = None
    seen = set()
    result = []
    for _ in range(300):
        raw, more = await client.gacha_page(token, server, pool, cursor)
        if not all(isinstance(r, dict) for r in raw):
            raise ValueError("invalid page")
        batch = [from_api(r, pool) for r in raw]
        result.extend(batch)
        if not more or any(identity(row) in known for row in batch):
            return result
        cursor = str(raw[-1].get("seqId") or "") if raw else ""
        if not cursor or cursor in seen:
            raise ValueError("invalid cursor")
        seen.add(cursor)
        await asyncio.sleep(0.2)
    raise ValueError("too many pages")


async def sync(client, account, rows, full=False):
    token = await client.role_token(account)
    known = defaultdict(set)
    if not full:
        for row in rows:
            if not row.get("_imported") and identity(row):
                known[category(row)].add(identity(row))
    limit = asyncio.Semaphore(2)

    async def fetch(pool):
        async with limit:
            try:
                async with asyncio.timeout(90):
                    return await _pool(client, token, account.role.server, pool, known[pool])
            except (httpx.HTTPError, Notice, TimeoutError, ValueError, TypeError, KeyError) as exc:
                return exc

    results = await asyncio.gather(*(fetch(pool) for pool in POOLS))
    events, failed = [], []
    for label, batch in zip(POOLS.values(), results):
        if isinstance(batch, Exception):
            failed.append(label)
        else:
            events.extend(batch)
    if len(failed) == len(POOLS):
        if isinstance(results[0], Notice):
            raise results[0]
        raise Notice("寻访同步失败，已保留本地记录。请稍后重试或用 /ef 抽卡分析 查看。")
    return events, failed
