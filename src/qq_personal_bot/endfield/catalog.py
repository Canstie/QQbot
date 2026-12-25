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

from .art import SPRITES, item_icon
from .localization import HAN, LATIN, Names, pending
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


def archive_groups(table, categories):
    groups = {}
    for key, row in table.items():
        kind = row.get("type")
        if kind not in ("text", "multi_media", "document"):
            continue
        base, _, suffix = key.rpartition("_")
        if base in VARIANTS and suffix in ("1", "2", "3"):
            key = base
        groups[key] = (kind, categories.get(row.get("firstLvId"), {}).get("categoryId"))
    return groups


CATEGORIES = {
    "adv": "地区",
    "bat": "技艺",
    "event": "活动",
    "fac": "建设",
    "growth": "锤炼",
    "hide": "奇想",
    "quest": "章节",
    "social": "社交",
}


def medal_icon(key, level, plated=False):
    suffix = "_plating" if plated else ""
    return f"{SPRITES}medaliconbig/{key}_lv{level:02d}{suffix}.png"


def medals(tables, detail=None, old=None):
    strings = tables["I18nTextTable_CN"]
    items = tables["AchievementTable"]
    personal = detail is not None
    achieve = (detail or {}).get("achieve") or {}
    records = achieve.get("achieveMedals", [] if not personal else None)
    if not isinstance(records, list) or int(achieve.get("count") or 0) > len(records):
        raise Notice("森空岛未提供完整奖章列表。")
    owned = {str((r.get("achievementData") or {}).get("id")): r for r in records}
    groups = (
        {"未获得": [], "未升满": [], "未镀层": []}
        if personal
        else {"本版本新增" if old else "全库奖章": []}
    )
    ranks = Counter()
    icons = []

    def title(field):
        field = field or {}
        return strings.get(str(field.get("id"))) or field.get("text") or ""

    for key, row in items.items():
        entry = owned.get(alias(key)) or owned.get(key)
        init = int(row.get("initLevel") or 1)
        level = init + int((entry or {}).get("level") or 1) - 1
        levels = row.get("levelInfos") or {}
        highest = max(map(int, levels or [init]))
        if entry or not personal:
            ranks[level] += 1
            info = (entry or {}).get("achievementData") or {}
            plated = bool((entry or {}).get("isPlated"))
            url = info.get(
                "platedIcon"
                if plated
                else {2: "reforge2Icon", 3: "reforge3Icon"}.get(level - init + 1, "initIcon")
            )
            icons.append(
                (int((entry or {}).get("obtainTs") or 0), url or medal_icon(key, level, plated))
            )
        targets = []
        if not personal:
            if not old or key not in old:
                targets.append((next(iter(groups)), init))
        elif not entry:
            targets.append(("未获得", init))
        else:
            if row.get("canBeUpgraded") and level < highest:
                targets.append(("未升满", level + 1))
            if row.get("canBePlated") and not entry.get("isPlated"):
                targets.append(("未镀层", level))
        for group, goal in targets:
            step = levels.get(str(goal), {})
            conditions = row.get("plateConditions") if group == "未镀层" else step.get("conditions")
            tags = [CATEGORIES.get(key.split("_")[1] if "_" in key else "", "其他") + "奖章"]
            if row.get("canBePlated"):
                tags.append("可镀层")
            if row.get("canBeUpgraded"):
                tags.append(f"{level} / {highest}" if group == "未升满" else "可升级")
            groups[group].append(
                {
                    "name": translated(row, strings, key),
                    "tags": tags,
                    "desc": title(step.get("completeDesc")) or title(row.get("desc")),
                    "goal": "  ·  ".join(title(c.get("desc")) for c in conditions or []),
                    "icon": medal_icon(key, goal),
                }
            )
    if sum(ranks.values()) < len(records):
        raise Notice("部分奖章无法匹配当前版本，暂不列出缺章，请稍后重试。")
    return {
        "personal": personal,
        "total": len(items),
        "ranks": ranks,
        "groups": groups,
        "plate": sum(bool(v.get("canBePlated")) for v in items.values()),
        "icons": [url for _, url in sorted(icons, reverse=True)[:10]],
    }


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
        totals.append(
            (
                materials["item_gold"] - before,
                info.get("name") or "未知干员",
                info.get("avatarSqUrl") or "",
            )
        )
    gold = materials.pop("item_gold", 0)
    items = []
    for key, amount in materials.most_common():
        if amount:
            row = tables["ItemTable"].get(key, {})
            name = translated(row, tables["I18nTextTable_CN"], key)
            items.append((amount, name, item_icon(row.get("iconId") or key)))
    return {
        "gold": gold,
        "exp": exp,
        "weapon_exp": weapon_exp,
        "materials": items,
        "operators": sorted(totals, reverse=True),
        "skipped": skipped,
    }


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
        self.names = None
        self.names_version = None
        self.check_names_at = 0
        self.pool_rules = {}
        self.gacha_icons = {}
        self.check_pools_at = 0

    async def gacha_pools(self, rows=()):
        """从同版公开表解析提升对象。失败时仍可展示历史，不能用当池首个六星猜测。"""
        async with self.lock:
            if time.monotonic() >= self.check_pools_at:
                try:
                    async with asyncio.timeout(12):
                        latest, versions = await self._versions()
                        tables = await self._tables(
                            versions[latest],
                            (
                                "GachaCharPoolTable",
                                "GachaWeaponPoolTable",
                                "ItemTable",
                                "I18nTextTable_CN",
                            ),
                        )
                    items = tables["ItemTable"]
                    cn = tables["I18nTextTable_CN"]
                    rules = {}
                    for table, field in (
                        ("GachaCharPoolTable", "upCharIds"),
                        ("GachaWeaponPoolTable", "upWeaponIds"),
                    ):
                        for pid, row in tables[table].items():
                            ids = tuple(row.get(field) or ())
                            if ids:
                                rules[pid] = (
                                    translated(row, cn, ""),
                                    {code: translated(items.get(code, {}), cn, "") for code in ids},
                                    row.get("tabImage", ""),
                                )
                    self.gacha_icons = {
                        translated(item, cn, ""): code
                        for code, item in items.items()
                        if code.startswith(("chr_", "wpn_"))
                    }
                    self.pool_rules = rules
                    self.check_pools_at = time.monotonic() + 21600
                except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError, AttributeError):
                    self.check_pools_at = time.monotonic() + 60
        # 导入文件可省略物品编号。仅在出图副本上按中文名补图标，不改原始编号。
        for row in rows:
            if row.get("rarity") == 6 and not row.get("item_id"):
                row["_icon_id"] = self.gacha_icons.get(row.get("item_name"), "")
        return self.pool_rules

    async def _versions(self):
        manifest = await self.fetch("manifest.json")
        return manifest["latest"], {
            row["id"]: row["tableCfgPath"].strip("/") for row in manifest["versions"]
        }

    async def _tables(self, base, names):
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
        return tables

    async def _load_names(self):
        async with asyncio.timeout(25) as deadline:
            latest, versions = await self._versions()
            if self.names_version == latest:
                return
            base = versions[latest]
            tables = await self._tables(base, ("CharGrowthTable", "ItemTable", "I18nTextTable_CN"))
        try:
            async with asyncio.timeout_at(deadline.when()):
                tables["I18nTextTable_EN"] = await self.fetch(f"{base}/I18nTextTable_EN.json")
        except (httpx.HTTPError, OSError, ValueError, KeyError):
            # 首次缺英文表时仍可按资源编号查询中文。已有完整词表时保留上一版。
            if self.names is None:
                self.names = await asyncio.to_thread(Names.build, tables, alias)
            raise
        self.names = await asyncio.to_thread(Names.build, tables, alias)
        self.names_version = latest

    async def _refresh_names(self):
        async with self.lock:
            if time.monotonic() < self.check_names_at:
                return
            try:
                await self._load_names()
                self.check_names_at = time.monotonic() + 21600
            except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError, AttributeError):
                self.check_names_at = time.monotonic() + 60

    async def localize(self, *payloads):
        """仅在出现英文游戏名词时读取同版本国服文本表。"""
        fields = [pair for data in payloads for pair in pending(data)]
        await self._localize_fields(fields)

    async def localize_draws(self, rows):
        """只转换出图副本，文件导出保留历史中的原始名称。"""
        fields = []
        for row in rows:
            for field in ("item_name", "pool_name"):
                name = row.get(field)
                if name and LATIN.search(name) and not HAN.search(name):
                    fields.append((row, field))
                    if field == "pool_name":
                        row["_pool_en"] = name
        await self._localize_fields(fields)

    async def _localize_fields(self, fields):
        if not fields:
            return
        if time.monotonic() >= self.check_names_at:
            await self._refresh_names()
        if self.names:
            self.names.apply(fields)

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
            latest, versions = await self._versions()
            version = latest.split("@")[0]
            base = versions[latest]
            if kind == "档案":
                count = (detail.get("base") or {}).get("docNum")
                if count is None:
                    raise Notice("森空岛未提供档案收集数量。")
                items = await self.fetch(base + "/PrtsAllItem.json")
                categories = await self.fetch(base + "/PrtsFirstLv.json")
                ids = archive_groups(items, categories)
                return {"version": version, "count": int(count), "groups": Counter(ids.values())}
            names = GROWTH if kind == "养成统计" else ("AchievementTable", "I18nTextTable_CN")
            tables = await self._tables(base, names)
            if kind == "养成统计":
                return dict(version=version, **await asyncio.to_thread(investment, tables, detail))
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
            return dict(version=version, **medals(tables, detail, old))
