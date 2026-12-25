"""将森空岛返回的游戏名词按国服文本表还原。玩家昵称和原始标识不参与转换。"""

import re
from dataclasses import dataclass
from unicodedata import normalize

HAN = re.compile(r"[\u3400-\u9fff]")
LATIN = re.compile("[a-zA-Z]")
# 仅遍历出图使用的游戏对象，避免翻译玩家姓名、凭证、链接或技能说明。
CHILDREN = {
    "chars",
    "charData",
    "skills",
    "weapon",
    "weaponData",
    "gem",
    "gemData",
    "bodyEquip",
    "armEquip",
    "firstAccessory",
    "secondAccessory",
    "equipData",
    "tacticalItem",
    "tacticalItemData",
    "suit",
    "domain",
    "levels",
    "indieHardGroups",
    "seasons",
    "weeks",
    "dungeonGroups",
    "dungeons",
    "normalDungeon",
    "hardDungeon",
    "cruelDungeon",
    "bestRecord",
    "achieves",
}
ENUMS = {
    "property": {
        "heat": "灼热",
        "fire": "灼热",
        "physical": "物理",
        "cryo": "寒冷",
        "cryst": "寒冷",
        "electric": "电磁",
        "pulse": "电磁",
        "nature": "自然",
        "natural": "自然",
        "alien": "异质",
    },
    "profession": {
        "guard": "近卫",
        "caster": "术师",
        "striker": "突击",
        "defender": "重装",
        "supporter": "辅助",
        "support": "辅助",
        "vanguard": "先锋",
    },
    "weaponType": {
        "greatsword": "双手剑",
        "sword": "单手剑",
        "polearm": "长柄武器",
        "handcannon": "手铳",
        "handgun": "手铳",
        "artsunit": "施术单元",
    },
    "type": {
        "basicattack": "普攻",
        "normalattack": "普攻",
        "battleskill": "战技",
        "normalskill": "战技",
        "comboskill": "连携技",
        "combo": "连携技",
        "ultimate": "终结技",
        "ultimateskill": "终结技",
    },
}


def key(text):
    # Unicode 罗马数字、全角标点与英文接口常见的大小写、空白差异。
    return "".join(normalize("NFKC", text).casefold().replace("’", "'").split())


def matches(row, query):
    return any(
        query.casefold() in str(row.get(field) or "").casefold() for field in ("name", "nameEn")
    )


def _fields(row, kind=""):
    if not isinstance(row, dict):
        return
    if kind == "skills" and isinstance(row.get("name"), str):
        label = ENUMS["type"].get(key(row["name"]))
        if label:
            row["name"] = label
    if kind:
        yield row, "name"
    if kind == "indieHardGroups":
        yield row, "activityName"
    if kind in ("skills", "charData"):
        for field, labels in ENUMS.items():
            value = row.get(field)
            if isinstance(value, dict):
                source = value.get("value") or value.get("key")
            else:
                source = value
            if not isinstance(source, str) or HAN.search(source):
                continue
            token = key(source).replace("_", "").replace("-", "")
            label = labels.get(token)
            if label:
                if isinstance(value, dict):
                    value["value"] = label
                else:
                    row[field] = label
            elif isinstance(value, dict):
                yield value, "value"
            else:
                yield row, field
    for field, child in row.items():
        if field in CHILDREN:
            for record in child if isinstance(child, list) else (child,):
                yield from _fields(record, field)


def pending(data):
    fields = list(_fields(data))
    base = data.get("base") or {}
    mission = base.get("mainMission")
    if isinstance(mission, dict):
        fields.append((mission, "description"))
    elif isinstance(mission, str):
        fields.append((base, "mainMission"))
    return [
        (row, field)
        for row, field in fields
        if isinstance(value := row.get(field), str)
        and LATIN.search(value)
        and not HAN.search(value)
    ]


@dataclass
class Names:
    labels: dict
    ids: dict

    @classmethod
    def build(cls, tables, alias):
        cn = tables["I18nTextTable_CN"]
        en = tables.get("I18nTextTable_EN", {})
        labels = {}
        ids = {}
        for id_, original in en.items():
            if not original or len(original) > 96 or not LATIN.search(original):
                continue
            chinese = cn.get(id_)
            if not chinese or not HAN.search(chinese):
                continue
            token = key(original)
            # 同名异义的词条留给具体道具、干员表判断。
            if labels.setdefault(token, chinese) != chinese:
                labels[token] = None
        for table in ("ItemTable", "CharGrowthTable"):
            for id_, row in tables[table].items():
                code = str((row.get("name") or {}).get("id"))
                name = cn.get(code)
                if not name or not HAN.search(name):
                    continue
                ids[id_] = ids[alias(id_)] = name
                for source in (en.get(code), row.get("engName")):
                    if source:
                        labels[key(source)] = name
                for skill in (row.get("skillGroupMap") or {}).values():
                    title = cn.get(str((skill.get("name") or {}).get("id")))
                    if title:
                        for sid in skill.get("skillIdList") or []:
                            ids[sid] = ids[alias(sid)] = title
        return cls(labels, ids)

    def apply(self, fields):
        for row, field in fields:
            source = row[field]
            name = self.ids.get(row.get("id") or row.get("charId")) if field == "name" else None
            if field == "item_name":
                name = self.ids.get(row.get("item_id"))
            name = name or self.labels.get(key(source))
            if name:
                if field == "name":
                    row["nameEn"] = source
                row[field] = name
