"""按版本缓存 AKEData 公开表。只请求静态资源，不发送角色信息。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections import Counter
from pathlib import Path

import httpx

from .store import Notice

ROOT = "https://data.akedata.wiki/"
GROWTH = (
    "CharGrowthTable",
    "CharLevelUpTable",
    "WeaponBasicTable",
    "WeaponUpgradeTemplateSumTable",
    "WeaponBreakThroughTemplateTable",
    "ItemTable",
    "I18nTextTable_CN",
)
VARIANTS = {"nar_sm1l1m4_hatman", "nar_sm1l1m5_hatman", "nar_sm1l1m5_Alexander", "nar_sm1l1m5_Hans"}


def alias(key):
    # 游戏与社区接口之间的静态资源 ID 映射。
    return hashlib.md5(key.encode(), usedforsecurity=False).hexdigest()


def translated(row, strings, default):
    name = row.get("name") or {}
    return strings.get(str(name.get("id"))) or name.get("text") or default


def archive_ids(table):
    ids = set()
    for key, row in table.items():
        if row["type"] not in ("text", "multi_media", "document"):
            continue
        base, _, suffix = key.rpartition("_")
        ids.add(base if base in VARIANTS and suffix in ("1", "2", "3") else key)
    return ids


def medals(tables, detail=None, old=None):
    strings = tables["I18nTextTable_CN"]
    items = tables["AchievementTable"]
    if detail is None:
        lines = [
            f"全库 {len(items)} 枚    可镀层 {sum(bool(i.get('canBePlated')) for i in items.values())} 枚"
        ]
        if old:
            new = [translated(v, strings, k) for k, v in items.items() if k not in old]
            lines += [f"本版本新增 {len(new)} 枚", *new]
        else:
            lines += ["暂无上一版本对照"]
        return lines
    achieve = detail.get("achieve") or {}
    records = achieve.get("achieveMedals")
    if not isinstance(records, list) or (not records and int(achieve.get("count") or 0)):
        raise Notice("森空岛未提供完整奖章列表。")
    owned = {str((r.get("achievementData") or {}).get("id")): r for r in records}
    missing = []
    upgrade = []
    plating = []
    for k, row in items.items():
        name = translated(row, strings, k)
        entry = owned.get(alias(k)) or owned.get(k)
        if not entry:
            missing.append(name)
            continue
        current = int(entry.get("level") or 1) + int(row.get("initLevel") or 1) - 1
        highest = max(map(int, row.get("levelInfos") or [current]))
        if row.get("canBeUpgraded") and current < highest:
            upgrade.append(f"{name}  {current} / {highest}")
        if row.get("canBePlated") and not entry.get("isPlated"):
            plating.append(name)
    matched = len(items) - len(missing)
    if matched < len(records):
        raise Notice("部分奖章无法匹配当前版本，暂不列出缺章，请稍后重试。")
    return [
        f"已有 {matched} / {len(items)}    待升级 {len(upgrade)}    未镀层 {len(plating)}",
        f"未获得 {len(missing)} 枚",
        *missing,
        *[f"待升级  {x}" for x in upgrade],
        *[f"未镀层  {x}" for x in plating],
    ]


def _lookup(table, *ids):
    for raw in ids:
        if raw:
            key = str(raw)
            match = table.get(key) or next((v for k, v in table.items() if alias(k) == key), None)
            if match:
                return match
    return None


def _nodes(person, spec):
    nodes = spec.get("talentNodeMap") or {}
    chosen = set()
    skipped = 0
    stage = int(person.get("evolvePhase") or 0)
    for key, row in spec.get("charBreakCostMap", {}).items():
        if key.startswith("charBreak") and row["breakStage"] <= stage:
            chosen.add(key)
    talent = person.get("talent") or {}
    lookup = {}
    for key in nodes:
        lookup[key] = lookup[alias(key)] = key
        match = re.fullmatch(r"fac_(.+)_(\d+)_(\d+)", key)
        if match:
            ship = f"spaceship_skill_{match[1]}_{int(match[2]) + 1}_{match[3]}"
            lookup[ship] = lookup[alias(ship)] = key
    for field in (
        "attrNodes",
        "latestPassiveSkillNodes",
        "latestFactorySkillNodes",
        "latestSpaceshipSkillNodes",
        "latestBreakNode",
    ):
        values = talent.get(field) or []
        for node in values if isinstance(values, list) else [values]:
            raw = str(
                (node.get("id") or node.get("nodeId") or node.get("key"))
                if isinstance(node, dict)
                else node
            )
            if not raw or raw.startswith("default_"):
                continue
            key = lookup.get(raw)
            if not key:
                skipped += 1
                continue
            if key.startswith("charBreak"):
                continue
            chosen.add(key)
            if field != "attrNodes":
                for name in ("passiveSkillNodeInfo", "factorySkillNodeInfo"):
                    target = nodes[key].get(name) or {}
                    if not target.get("level"):
                        continue
                    for other, row in nodes.items():
                        data = row.get(name) or {}
                        if (
                            data.get("index") == target["index"]
                            and 0 < data.get("level", 0) < target["level"]
                        ):
                            chosen.add(other)
            if key.startswith("equipBreakT"):
                chosen.update(k for k in nodes if k.startswith("equipBreakT") and k < key)
    return [nodes.get(k) or spec["charBreakCostMap"][k] for k in chosen], skipped


def investment(tables, detail):
    chars = detail.get("chars") or []
    if not chars:
        raise Notice("森空岛暂未提供干员数据。")
    materials = Counter()
    exp = weapon_exp = skipped = 0
    totals = []

    def add(bundle, gold=0):
        materials["item_gold"] += gold
        for item in bundle:
            materials[item["id"]] += item["count"]

    for person in chars:
        before = materials["item_gold"]
        info = person.get("charData") or {}
        spec = _lookup(
            tables["CharGrowthTable"],
            info.get("id"),
            info.get("charId"),
            person.get("charId"),
            person.get("id"),
        )
        for lv in range(1, min(90, int(person.get("level") or 1))):
            step = tables["CharLevelUpTable"][str(lv)]
            exp += step["exp"]
            materials["item_gold"] += step["gold"]
        if spec:
            nodes, miss = _nodes(person, spec)
            skipped += miss
            for node in nodes:
                add(node.get("requiredItem") or [])
            groups = {}
            for key, row in spec["skillGroupMap"].items():
                for sid in [key, *row.get("skillIdList", [])]:
                    groups[sid] = groups[alias(sid)] = key
            levels = {}
            for key, skill in (person.get("userSkills") or {}).items():
                group = groups.get(key) or groups.get(skill.get("skillId"))
                level = int(skill.get("level") or 1)
                if group:
                    levels[group] = max(levels.get(group, 0), level)
                elif level > 1:
                    skipped += 1
            for step in spec["skillLevelUp"]:
                if step["level"] <= levels.get(step["skillGroupId"], 0):
                    add(step["itemBundle"], step["goldCost"])
        else:
            skipped += 1
        weapon = person.get("weapon") or {}
        weapon_info = weapon.get("weaponData") or {}
        base = _lookup(
            tables["WeaponBasicTable"],
            weapon_info.get("id"),
            weapon_info.get("weaponId"),
            weapon.get("weaponId"),
            weapon.get("id"),
        )
        if base:
            level = int(weapon.get("level") or 1)
            upgrades = (
                tables["WeaponUpgradeTemplateSumTable"]
                .get(base["levelTemplateId"], {})
                .get("list", [])
            )
            step = next((r for r in upgrades if r["weaponLv"] == level), None)
            if step:
                weapon_exp += step["lvUpExpSum"]
                materials["item_gold"] += step["lvUpGoldSum"]
            elif level > 1:
                skipped += 1
            breaks = (
                tables["WeaponBreakThroughTemplateTable"]
                .get(base["breakthroughTemplateId"], {})
                .get("list", [])
            )
            for row in breaks:
                if 0 < row["breakthroughShowLv"] <= int(weapon.get("breakthroughLevel") or 0):
                    add(row["breakItemList"], row["breakthroughGold"])
        elif weapon:
            skipped += 1
        totals.append((materials["item_gold"] - before, info.get("name") or "未知干员"))
    lines = [
        f"干员 {len(chars)} 人    折金票 {materials.pop('item_gold', 0):,}",
        f"干员经验 {exp:,}    武器经验 {weapon_exp:,}",
        "按现有等级、突破、节点、技能与在用武器估算",
        "不含库存、潜能、精炼、装备和等级内溢出经验",
    ]
    if skipped:
        lines.append(f"有 {skipped} 项未匹配，未计入相应材料")
    for key, amount in materials.most_common():
        if amount:
            lines.append(
                f"{translated(tables['ItemTable'].get(key, {}), tables['I18nTextTable_CN'], key)}   × {amount:,}"
            )
    return lines + [f"{name}    折金票 {amount:,}" for amount, name in sorted(totals, reverse=True)]


def _load(path):
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict) or not data:
        raise ValueError("empty table")
    return data


class Catalog:
    def __init__(self, root: Path, http: httpx.AsyncClient):
        self.root = root
        self.http = http
        self.lock = asyncio.Lock()

    async def fetch(self, relative):
        if not re.fullmatch(r"[a-zA-Z0-9_./@-]+", relative) or ".." in relative:
            raise ValueError("invalid table path")
        path = self.root / relative
        manifest = relative == "manifest.json"
        if path.exists() and (not manifest or time.time() - path.stat().st_mtime < 21600):
            return await asyncio.to_thread(_load, path)
        try:
            resp = await self.http.get(
                ROOT + relative, headers={"Referer": "https://cf.akedata.top/"}, timeout=45
            )
            resp.raise_for_status()
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            await asyncio.to_thread(tmp.write_bytes, resp.content)
            data = await asyncio.to_thread(_load, tmp)
            if manifest and not data.get("versions"):
                raise ValueError("manifest missing")
            tmp.replace(path)
            return data
        except (httpx.HTTPError, ValueError):
            if path.exists():
                return await asyncio.to_thread(_load, path)
            raise

    async def report(self, kind, detail=None):
        async with self.lock:
            manifest = await self.fetch("manifest.json")
            latest = manifest["latest"]
            version = latest.split("@")[0]
            versions = {row["id"]: row["tableCfgPath"].strip("/") for row in manifest["versions"]}
            base = versions[latest]
            prefix = [f"AKEData  ·  v{version}"]
            if kind == "档案":
                count = (detail.get("base") or {}).get("docNum")
                if count is None:
                    raise Notice("森空岛未提供档案收集数量。")
                total = len(archive_ids(await self.fetch(base + "/PrtsAllItem.json")))
                return prefix + [
                    f"已收集 {count} 篇    参考总量 {total} 篇",
                    "已合并已知互斥版本，尚无个人逐篇明细。",
                ]
            names = GROWTH if kind == "养成统计" else ("AchievementTable", "I18nTextTable_CN")
            tables = {}
            for i in range(0, len(names), 3):
                batch = names[i : i + 3]
                values = await asyncio.gather(
                    *(self.fetch(f"{base}/{n}.json") for n in batch), return_exceptions=True
                )
                for name, value in zip(batch, values):
                    if isinstance(value, BaseException):
                        raise value
                    tables[name] = value
            if kind == "养成统计":
                return prefix + await asyncio.to_thread(investment, tables, detail)
            old = None
            if detail is None:

                def series(k):
                    return tuple(map(int, k.split("@")[0].split(".")[:2]))

                previous = max(
                    (k for k in versions if series(k) < series(latest)),
                    key=lambda k: (series(k), [int(n) for n in re.findall(r"\d+", k)]),
                    default=None,
                )
                if previous:
                    try:
                        old = await self.fetch(versions[previous] + "/AchievementTable.json")
                    except (httpx.HTTPError, ValueError):
                        pass
            return prefix + medals(tables, detail, old)
