"""账号总览默认一张完整长图，指定页码时按 10 人分图。"""

from __future__ import annotations

import asyncio
import math
import re
import time
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image, ImageDraw

from qq_personal_bot.weizhu.renderer import font

from .graphics import BLUE, DARK, GOLD, INK, MUTED, PAPER, SOFT, WHITE, Canvas, plain
from .localization import matches
from .store import Notice
from .views import date, masked_uid, paginate, show

ACCOUNT_PAGE_SIZE = 10
DETAIL_PAGE_SIZE = 48
ELEMENTS = {
    "natural": ("自然", "#76c62d"),
    "fire": ("灼热", "#ef634c"),
    "cryst": ("寒冷", "#358acf"),
    "pulse": ("电磁", "#f2ce2c"),
    "physical": ("物理", "#969c9c"),
    "alien": ("异质", "#b3609d"),
}
RARITY = {6: "#e67d13", 5: "#cc9c0d", 4: "#8157b8", 3: "#4289c7"}
SKILL_TYPES = ("普攻", "战技", "连携", "终结")
GEAR = ("护甲", "护手", "配件Ⅰ", "配件Ⅱ", "道具")
SLOTS = ("bodyEquip", "armEquip", "firstAccessory", "secondAccessory", "tacticalItem")


def num(value, default=0):
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


def semantic(data):
    if isinstance(data, dict):
        return plain(data.get("value") or data.get("key"))
    return plain(data)


def rarity(data):
    raw = data.get("rarity")
    m = re.search(r"[1-6]", semantic(raw))
    if not m and isinstance(raw, dict):
        m = re.search(r"[1-6]", plain(raw.get("key")))
    return int(m.group()) if m else 0


def element(prop):
    key = prop.get("key") if isinstance(prop, dict) else prop
    val = semantic(prop)
    return next(
        (v for k, v in ELEMENTS.items() if str(key).endswith(k) or val == v[0]),
        (val or "—", "#929b9f"),
    )


def _skills(info, learned):
    slots = [None] * 4
    others = []
    for skill in info.get("skills") or []:
        typ = skill.get("type") or {}
        code = str(typ).lower()
        index = next(
            (
                i
                for i, labels in enumerate(
                    (
                        ("普攻", "普通攻击", "normal_attack", "basic_attack"),
                        ("战技", "normal_skill", "battle_skill"),
                        ("连携", "combo"),
                        ("终结", "ultimate"),
                    )
                )
                if any(tag in code for tag in labels)
            ),
            None,
        )
        sid = skill.get("id")
        level = (
            learned.get(sid)
            or next((v for v in learned.values() if sid and v.get("skillId") == sid), {})
        ).get("level")
        data = skill, level
        if index is None:
            others.append(data)
        else:
            slots[index] = data
    if not any(slots) and not others:
        others = [({}, v.get("level")) for v in learned.values()]
    pending = iter(others)
    return [pair or next(pending, ({}, None)) for pair in slots]


@dataclass
class Operator:
    raw: dict
    info: dict
    avatar: str
    weapon: dict
    gear: list
    skills: list

    @classmethod
    def read(cls, row):
        info = row.get("charData") or {}
        gear = [
            (row.get(slot) or {}).get("tacticalItemData" if slot == "tacticalItem" else "equipData")
            or {}
            for slot in SLOTS
        ]
        return cls(
            row,
            info,
            info.get("avatarSqUrl") or info.get("avatarRtUrl") or "",
            (row.get("weapon") or {}).get("weaponData") or {},
            gear,
            _skills(info, row.get("userSkills") or {}),
        )

    def icons(self):
        return [
            self.avatar,
            self.weapon.get("iconUrl"),
            *[s.get("iconUrl") for s, _ in self.skills],
            *[g.get("iconUrl") for g in self.gear],
        ]


def stats(detail, balances):
    d = detail.get("dungeon") or {}
    current = num(d.get("curStamina"))
    max_sp = num(d.get("maxStamina"))
    deadline = num(d.get("maxTs"))
    now = num(detail.get("currentTs")) or int(time.time())
    minutes = math.ceil(
        (
            (deadline // 1000 if deadline > 10**12 else deadline)
            - (now // 1000 if now > 10**12 else now)
        )
        / 60
    )
    recovery = "已回满" if max_sp and current >= max_sp else "回满时间未知"
    if minutes > 0 and not (max_sp and current >= max_sp):
        recovery = f"{minutes // 60} 小时 {minutes % 60} 分回满"

    def ratio(section, a, b):
        raw = detail.get(section) or {}
        return f"{show(raw.get(a))} / {show(raw.get(b))}"

    return [
        ("理智", ratio("dungeon", "curStamina", "maxStamina"), recovery),
        ("日常", ratio("dailyMission", "dailyActivation", "maxDailyActivation"), "活跃度"),
        ("周常", ratio("weeklyMission", "score", "total"), "分数"),
        ("通行证", ratio("bpSystem", "curLevel", "maxLevel"), "等级"),
        *[
            (name, show(balances.get(code)), "当前持有" if code in balances else "暂未获取")
            for code, name in ((2, "嵌晶玉"), (1, "源石"), (3, "武库配额"))
        ],
    ]


def _header(c, role, detail, total, balances, kind):
    base = detail.get("base") or {}
    name = base.get("name") or role.name
    c.box(34, 45, 1756, 231, GOLD, 21)
    c.box(34, 34, 1756, 232, DARK, 21)
    c.text(1740, 199, "管理员", 109, "#313233", True, "rm")
    c.box(82, 80, 144, 144, "#414346", 24, "#525557")
    if not c.picture(base.get("avatarUrl"), 86, 84, 136, r=21, cover=True):
        c.text(154, 149, plain(name)[:1], 66, WHITE, True, "mm")
    c.text(257, 86, "明日方舟：终末地  /  森空岛", 22, "#a1a4a6", True)
    c.text(255, 141, name, 62, WHITE, True, limit=950)
    line = f"角色编号 {masked_uid(role)}  ·  国服  ·  权限等级 {show(base.get('level'))}  ·  探索等级 {show(base.get('worldLevel'))}"
    c.text(257, 208, line, 27, "#c2c4c6", limit=960)
    c.box(1575, 77, 164, 48, DARK, 8, "#595b5b")
    count = base.get("charNum") if kind == "账号" else None
    c.text(1657, 100, f"{count if count is not None else total} 位干员", 23, "#dadcdd", True, "mm")
    if kind != "账号":
        return
    c.panel(294, 158)
    c.box(52, 312, 1720, 122, PAPER, 16)
    for i, (label, value, note) in enumerate(stats(detail, balances)):
        x = 52 + round(i * 1720 / 7)
        if i:
            c.d.line((x, 314, x, 431), fill="#dce2e6")
        c.text(x + 21, 337, label, 18, MUTED, True)
        c.text(x + 20, 373, value, 34, INK, True, limit=207)
        c.text(x + 20, 407, note, 16, SOFT, limit=209)


@lru_cache(maxsize=4)
def _mastery(lit):
    """左一、右二的蜂巢。9 级全暗，专精 1 至 3 依次点亮。"""
    scale = 4
    icon = Image.new("RGBA", (56 * scale, 29 * scale))
    draw = ImageDraw.Draw(icon)
    draw.rounded_rectangle(
        (0, 0, icon.width - 1, icon.height - 1), radius=14 * scale, fill="#b6babc"
    )
    for index, (cx, cy) in enumerate(((20, 14.5), (30.5, 8.5), (30.5, 20.5))):
        draw.regular_polygon(
            (cx * scale, cy * scale, 6.6 * scale), 6, fill=WHITE if index < lit else "#595e60"
        )
    return icon.resize((56, 29), Image.Resampling.LANCZOS)


def _skill(c, x, y, slot, skill, level, fallback):
    color = element(skill["property"])[1] if skill.get("property") else fallback
    c.d.ellipse((x - 31, y - 31, x + 31, y + 31), fill=WHITE, outline="#e2e6e8")
    circle = (x - 27, y - 27, x + 27, y + 27)
    c.d.ellipse(circle, fill="#45494e")
    c.d.pieslice(circle, 34 if slot != 3 else 0, 146 if slot != 3 else 360, fill=color)
    if not c.picture(skill.get("iconUrl"), x - 22, y - 22, 44, r=0):
        c.text(
            x, y, SKILL_TYPES[slot][0] if skill or level is not None else "—", 21, WHITE, True, "mm"
        )
    if num(level) >= 9:
        icon = _mastery(min(3, num(level) - 9))
        c.image.paste(icon, (x - 28, y + 35), icon)
    else:
        c.box(x - 28, y + 35, 56, 28, "#485157" if level is not None else "#ced4d7", 14)
        c.text(x, y + 48, f"{level}级" if level is not None else "—", 15, WHITE, True, "mm")


def _operator(c, op, y, kind, height):
    raw, info = op.raw, op.info
    name = plain(info.get("name")) or "未知干员"
    elem, color = element(info.get("property"))
    c.box(66, y, 1680, height, color, 17)
    c.box(73, y, 1685, height, PAPER, 14)
    c.box(92, y + 21, 80, 80, WHITE, 14, "#e2e5e6")
    if not c.picture(op.avatar, 94, y + 23, 76, r=13, cover=True):
        c.text(132, y + 61, name[:2], 24, INK, True, "mm")
    c.text(187, y + 27, name, 29, INK, True, limit=196)
    x = min(389, 198 + int(font(29, True).getlength(name)))
    stars = rarity(info)
    if stars:
        x = c.badge(x, y + 29, f"{stars}★", RARITY.get(stars, BLUE), WHITE)
    c.badge(x, y + 29, show(raw.get("level")) + "级", "#41474c", WHITE)
    c.box(187, y + 52, 76, 28, WHITE, 7)
    c.d.regular_polygon((199, y + 66, 7), 4, rotation=45, fill=color)
    c.text(213, y + 65, elem, 16, MUTED, True, limit=45)
    x = 267
    x = c.badge(x + 3, y + 66, semantic(info.get("profession")) or "—", limit=94)
    c.badge(x, y + 66, semantic(info.get("weaponType")) or "—", limit=119)
    c.text(187, y + 98, "潜能", 16, MUTED, True)
    for i in range(5):
        c.box(
            228 + i * 18,
            y + 91,
            15,
            15,
            BLUE if num(raw.get("potentialLevel")) > i else "#dfe5e8",
            4,
        )
    c.text(326, y + 98, show(raw.get("potentialLevel")), 18, BLUE, True)
    weapon = raw.get("weapon") or {}
    wname = op.weapon.get("name")
    c.box(518, y + 26, 72, 72, RARITY.get(rarity(op.weapon), "#dfe4e6"), 11)
    c.box(518, y + 26, 72, 68, WHITE, 11, "#e2e6e7")
    if not c.picture(op.weapon.get("iconUrl"), 521, y + 28, 66):
        c.text(554, y + 60, "武" if wname else "—", 23, SOFT, True, "mm")
    c.text(604, y + 47, wname or "未装备", 20, INK, True, limit=178)
    c.text(
        604,
        y + 76,
        f"{show(weapon.get('level'))}级 · 潜能 {show(weapon.get('refineLevel'))}",
        16,
        MUTED,
        True,
    )
    for slot, (skill, level) in enumerate(op.skills):
        _skill(c, 827 + slot * 73, y + 45, slot, skill, level, color)
    suits = Counter()
    for i, g in enumerate(op.gear):
        x = 1210 + i * 77
        if g:
            c.box(x, y + 27, 70, 71, RARITY.get(rarity(g), "#d6ad30") if i < 4 else "#dde2e5", 11)
            c.box(x, y + 30, 70, 68, WHITE, 11, "#e0e4e6")
            if not c.picture(g.get("iconUrl"), x + 3, y + 32, 64):
                c.text(
                    x + 35, y + 62, plain(g.get("name"))[:3] or GEAR[i], 16, MUTED, True, "mm", 66
                )
            suit = (g.get("suit") or {}).get("name")
            if suit and i < 4:
                suits[suit] += 1
        else:
            c.box(x, y + 27, 70, 71, "#edf0f2", 11, "#e0e5e8")
            c.text(x + 35, y + 62, GEAR[i], 15, SOFT, True, "mm")
    tags = [f"{s} ×{n}" for s, n in suits.most_common()] or ["未成套"]
    for i, tag in enumerate(tags):
        c.badge(1605, y + 62 + int((i - (len(tags) - 1) / 2) * 27), tag, limit=142, h=24)
    if kind != "账号":
        text = []
        if kind in ("装备", "干员"):
            text.append("  /  ".join(show(g.get("name")) for g in op.gear))
        if kind in ("技能", "干员"):
            text.append(
                "  /  ".join(
                    f"{s.get('name') or SKILL_TYPES[i]} "
                    + (f"专精{num(lv) - 9}" if num(lv) > 9 else f"{show(lv)}级")
                    for i, (s, lv) in enumerate(op.skills)
                )
            )
        if kind in ("干员", "武器"):
            text.append(
                f"武器突破 {show(weapon.get('breakthroughLevel'))}    基质 {show(((weapon.get('gem') or {}).get('gemData') or {}).get('name'))}"
            )
        text.insert(0, "干员突破 " + show(raw.get("evolvePhase")))
        c.text(187, y + 135, "     ·     ".join(text), 18, MUTED, limit=1520)


def render(role, detail, ops, images, balances, total, kind, page, pages, command):
    full = kind == "账号"
    start = 470 if full else 294
    step = 135 if full else 174
    height = 145 + max(len(ops), 1) * step
    c = Canvas(1824, start + height + 66, images)
    _header(c, role, detail, total, balances, kind)
    c.panel(start, height)
    c.text(66, start + 46, "干员数据" if full else kind + "详情", 32, INK, True)
    base = detail.get("base") or {}
    counts = "    ·    ".join(
        f"{name} {base[key]}"
        for key, name in [("weaponNum", "武器"), ("docNum", "档案")]
        if full and base.get(key) is not None
    )
    c.d.line((220, start + 49, 1450 if counts else 1751, start + 49), fill="#d9dfe3", width=2)
    c.text(1751, start + 46, counts, 20, MUTED, True, "rm", 275)
    for x, label in [(116, "干员"), (187, "属性 / 等级"), (539, "武器"), (1605, "套装")]:
        c.text(x, start + 92, label, 16, SOFT, True)
    for i, label in enumerate(SKILL_TYPES):
        c.text(827 + 73 * i, start + 92, label, 16, SOFT, True, "mm")
    for i, label in enumerate(GEAR):
        c.text(1245 + 77 * i, start + 92, label, 16, SOFT, True, "mm")
    for i, op in enumerate(ops):
        _operator(c, op, start + 114 + i * step, kind, step - 11)
    if not ops:
        c.text(912, start + 166, "森空岛暂未返回可展示的干员", 26, MUTED, True, "mm")
    updated = date(base.get("saveTime") or detail.get("currentTs"), "%Y-%m-%d %H:%M")
    mission = base.get("mainMission") or {}
    note = (mission.get("description") if isinstance(mission, dict) else mission) or ""
    c.text(
        41,
        c.h - 36,
        "数据来源  森空岛"
        + (" · 鹰角客服" if balances else "")
        + ("     主线  " + str(note) if note else ""),
        17,
        SOFT,
        limit=735,
    )
    if full and pages > 1:
        first = (page - 1) * ACCOUNT_PAGE_SIZE + 1
        c.text(
            912,
            c.h - 36,
            f"第 {page} / {pages} 页  ·  干员 {first}–{first + len(ops) - 1}",
            19,
            MUTED,
            True,
            "mm",
        )
    elif pages > 1:
        tip = f"   /ef {command} 第{page + 1}页" if page < pages else ""
        c.text(912, c.h - 36, f"{page} / {pages}" + tip, 18, MUTED, True, "mm", 485)
    c.text(1783, c.h - 36, "数据更新  " + updated, 17, SOFT, anchor="rm")
    return c.png()


async def card(art, client, account, detail, kind, args, page):
    rows = [
        Operator.read(row)
        for row in detail.get("chars") or []
        if not args or matches(row.get("charData") or {}, args)
    ]
    if args and not rows:
        raise Notice("未找到匹配的已拥有干员，请检查干员名称。")
    rows.sort(key=lambda op: (num(op.raw.get("level")), rarity(op.info)), reverse=True)
    size = ACCOUNT_PAGE_SIZE if kind == "账号" else DETAIL_PAGE_SIZE
    if page is None:
        selected = rows
        page = pages = 1
    else:
        selected, pages = paginate(rows, page, size)
    icons = [
        (detail.get("base") or {}).get("avatarUrl"),
        *(url for op in selected for url in op.icons()),
    ]
    if kind == "账号":
        images, balances = await asyncio.gather(art.collect(icons), client.balances(account))
    else:
        images, balances = await art.collect(icons), {}

    return await asyncio.to_thread(
        render,
        account.role,
        detail,
        selected,
        images,
        balances,
        len(rows),
        kind,
        page,
        pages,
        (kind + " " + args).strip(),
    )
