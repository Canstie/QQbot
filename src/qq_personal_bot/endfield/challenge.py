"""战争回响与影拓丰碑，兼容两档与多档关卡。"""

import asyncio
import math
import re
import time

from .graphics import BLUE, INK, MUTED, PAPER, SOFT, WHITE, Canvas
from .localization import matches as matches_name
from .roster import num
from .store import Notice
from .views import DARK_BAR, WIDTH, date, footer, header, identity, paginate, section, show

ORANGE = "#ffb306"
RED = "#a6313d"
ROMAN = ("", "Ⅰ", "Ⅱ", "Ⅲ", "Ⅳ", "Ⅴ", "Ⅵ", "Ⅶ", "Ⅷ", "Ⅸ", "Ⅹ")


def stamp(ts):
    t = num(ts)
    return t // 1000 if t > 10**12 else t


def active(row, start, end):
    return row.get("isInActivity") or stamp(row.get(start)) <= time.time() < stamp(row.get(end))


def select(kind, data, selector):
    war = kind == "回响"
    start, end = ("startTs", "endTs") if war else ("activityStartTs", "activityEndTs")
    rows = sorted(
        data.get("seasons" if war else "indieHardGroups") or [],
        key=lambda r: stamp(r.get(start)),
        reverse=True,
    )
    if not rows:
        raise Notice("森空岛暂无可展示的挑战记录。")
    if selector == "历史":
        return rows, None
    if not selector:
        current = next((row for row in rows if active(row, start, end)), None)
        recent = next((row for row in rows if stamp(row.get(start)) <= time.time()), rows[0])
        return rows, current or recent
    if selector.isdecimal() and len(selector) <= 4:
        matches = rows[int(selector) - 1 : int(selector)] if int(selector) > 0 else []
    else:
        matches = [r for r in rows if matches_name(r, selector)]
    if len(matches) != 1:
        raise Notice(f"请用 /ef {kind} 历史 查看序号后再查询。")
    return rows, matches[0]


def tiers(group, war=False):
    if not war and group.get("dungeons"):
        flags = {num(v) for v in group.get("keyDifficultyLevels") or []}
        result = []
        for i, row in enumerate(group["dungeons"], 1):
            level = num(row.get("difficultyLevel")) or i
            result.append(
                (level, ROMAN[level] if 0 < level < len(ROMAN) else str(level), level in flags, row)
            )
        return [r[1:] for r in sorted(result, key=lambda v: v[0])]
    return [
        (name, i > 0, group[key])
        for i, (key, name) in enumerate(
            [
                ("normalDungeon", "普通"),
                ("hardDungeon", "困难" if war else "苦难"),
                ("cruelDungeon", "残酷"),
            ]
        )
        if group.get(key)
    ]


def passed(dungeon):
    record = dungeon.get("bestRecord") or {}
    return bool(
        dungeon.get("isPass")
        or record.get("passTs")
        or record.get("chars")
        or dungeon.get("firstPassTs")
    )


def best(group):
    levels = tiers(group, True)
    return next((t for t in reversed(levels) if passed(t[2])), ("", False, {}))


def progress(row):
    levels = [t for group in row.get("dungeonGroups") or [] for t in tiers(group)]
    return sum(passed(d) for _, _, d in levels), len(levels)


def duration(row):
    seconds = num((row.get("bestRecord") or {}).get("passTs"))
    if seconds > 0:
        return f"{seconds // 60:02d}:{seconds % 60:02d}"
    return "已通关" if passed(row) else "未通关"


def team(row, roster):
    result = []
    for char in (row.get("bestRecord") or {}).get("chars") or []:
        info = roster.get(char.get("charId")) or {}
        name = char.get("name") or info.get("name") or "干员"
        avatar = info.get("avatarSqUrl") or char.get("avatarUrl") or info.get("avatarRtUrl")
        result.append((name, avatar, char.get("level")))
    return result


def portraits(c, x, y, width, size, row, roster):
    members = team(row, roster)
    if not members:
        c.text(x + width // 2, y + size // 2, "暂无阵容记录", 19, SOFT, True, "mm")
        return
    step = width // max(4, len(members))
    size = min(size, step - 7)
    for i, (name, avatar, level) in enumerate(members):
        left = x + i * step + (step - size) // 2
        c.box(left, y, size, size, "#e4e9ed", 11, "#d6dce0")
        if not c.picture(avatar, left + 1, y + 1, size - 2, cover=True):
            c.text(left + size // 2, y + size // 2, name, 18, MUTED, True, "mm", size - 5)
        if level is not None:
            c.badge(left + 1, y + size - 9, str(level) + "级", DARK_BAR, WHITE, 13, 58, 20)


def stars(c, x, y, n, lit="#fff89c"):
    if n is None:
        c.text(x + 28, y, "—", 19, SOFT, True, "mm")
        return
    for i in range(3):
        cx = x + 22 * i
        c.d.polygon(
            [
                (cx, y - 11),
                (cx + 4, y - 4),
                (cx + 11, y),
                (cx + 4, y + 4),
                (cx, y + 11),
                (cx - 4, y + 4),
                (cx - 11, y),
                (cx - 4, y - 4),
            ],
            fill=lit if i < num(n) else "#61656a",
        )


def medal(row):
    achieve = row.get("achieve") or {}
    info = achieve.get("achievementData") or {}
    return (info.get("platedIcon") if achieve.get("isPlated") else None) or info.get("initIcon")


def history(kind, role, rows, images, page, pages):
    war = kind == "回响"
    c = Canvas(WIDTH, 384 + len(rows) * 157, images)
    header(
        c,
        "战争回响 · 历史" if war else "影拓丰碑 · 历史",
        identity(role),
        "历史记录",
        color=BLUE if war else ORANGE,
    )
    c.panel(266, c.h - 332)
    section(c, 312, "历届赛季" if war else "历届主题", f"查看详情  /ef {kind} 序号或名称")
    for i, row in enumerate(rows):
        y = 350 + 157 * i
        c.box(65, y, 1470, 144, PAPER)
        c.text(122, y + 70, f"{(page - 1) * 22 + i + 1:02d}", 33, SOFT, True, "mm")
        c.picture(row.get("kvImage") if war else row.get("pic"), 176, y + 8, 172, 128)
        c.text(378, y + 45, show(row.get("name")), 31, INK, True, limit=776)
        start, end = ("startTs", "endTs") if war else ("activityStartTs", "activityEndTs")
        c.text(
            378,
            y + 97,
            date(row.get(start), "%Y-%m-%d") + "  —  " + date(row.get(end), "%Y-%m-%d"),
            21,
            MUTED,
        )
        done, total = progress(row)
        text = (
            f"{show(row.get('stars'))} 星 · {len(row.get('weeks') or [])} 轮"
            if war
            else f"{done} / {total} 已通关"
        )
        c.text(1494, y + 70, text, 28, BLUE if war else INK, True, "rm")
    footer(c, "数据来源  森空岛 · 个人挑战档案", "", page, pages, kind + " 历史")
    return c.png()


def war_panel(c, y, week, roster, rounds):
    groups = week.get("dungeonGroups") or []
    h = 116 + math.ceil(len(groups) / 3) * 225
    c.panel(y, h - 20)
    section(
        c,
        y + 42,
        show(week.get("name")),
        f"{len(groups)} 关卡组 · {show(week.get('stars'))} 星 · 共 {rounds} 期轮换",
    )
    for i, group in enumerate(groups):
        x, t = 65 + 494 * (i % 3), y + 86 + 225 * (i // 3)
        label, _, row = best(group)
        c.box(x, t, 480, 201, PAPER, 16, "#dce1e5")
        c.box(x, t, 480, 59, "#2a2d31", 14)
        c.box(x, t + 32, 480, 24, "#2a2d31", 0)
        c.box(x, t + 57, 480, 3, BLUE, 0)
        c.text(
            x + 18, t + 28, show(group.get("name") or row.get("name")), 22, WHITE, True, limit=195
        )
        if label:
            c.badge(x + 220, t + 29, label, RED if label == "残酷" else DARK_BAR, WHITE, 17)
        stars(c, x + 297, t + 29, group.get("star"))
        c.text(x + 463, t + 29, duration(row), 23, WHITE, True, "rm", 96)
        portraits(c, x + 12, t + 78, 456, 103, row, roster)
    return h


def echoes(role, row, weeks, awards, images, roster, page, pages, command):
    h = sum(116 + math.ceil(len(w.get("dungeonGroups") or []) / 3) * 225 for w in weeks)
    honor_h = 111 + math.ceil(len(awards) / 4) * 58 if awards else 0
    c = Canvas(WIDTH, 315 + (h or 177) + honor_h, images)
    state = (
        "赛季进行中"
        if active(row, "startTs", "endTs")
        else date(row.get("startTs"), "%Y-%m-%d") + " 起"
    )
    if row.get("allPlusTasks") is not None:
        state += " · 追加目标" + ("已完成" if row["allPlusTasks"] else "未完成")
    header(
        c,
        "战争回响 · " + show(row.get("name")),
        state + " · " + identity(role),
        "战争回响",
        "赛季星数",
        show(row.get("stars")),
        BLUE,
    )
    y = 266
    for week in weeks:
        y += war_panel(c, y, week, roster, len(row.get("weeks") or []))
    if not weeks:
        c.panel(y, 157)
        c.text(800, y + 76, "暂无轮换关卡记录", 26, MUTED, True, "mm")
        y += 177
    if awards:
        c.panel(y, honor_h - 20)
        section(c, y + 42, "荣誉记录", f"{len(awards)} 项")
        for i, entry in enumerate(awards):
            x, t = 64 + 368 * (i % 4), y + 75 + 58 * (i // 4)
            c.box(x, t, 368, 58, "#2a2d31" if i // 4 % 2 else "#34383c", 2)
            c.text(x + 18, t + 28, show(entry.get("name")), 21, WHITE, limit=242)
            stars(c, x + 284, t + 29, entry.get("star"), WHITE)
    footer(
        c,
        "数据来源  森空岛 · 各关卡组展示最高已通关难度 · 荣誉为账号记录",
        "",
        page,
        pages,
        command,
    )
    return c.png()


def boss_name(group):
    levels = tiers(group)
    first = levels[0][2] if levels else {}
    return re.sub(r"[\s·\-]*[Ⅰ-Ⅹ]+$", "", show(group.get("name") or first.get("name")))


def checkpoints(levels):
    return [
        (label, key, d)
        for label, key, d in levels
        if d.get("bestRecord") and (key or len(levels) <= 2 or not any(t[1] for t in levels))
    ]


def boss(c, y, i, group, levels, records, roster):
    done = sum(passed(d) for _, _, d in levels)
    highest = next((tag for tag, _, d in reversed(levels) if passed(d)), None)
    status = (f"最高 {highest}  ·  " if highest else "") + f"{done} / {len(levels)}"
    if stamp(group.get("openAtTs")) > time.time():
        status = date(group["openAtTs"], "%m-%d") + " 开放"
    c.text(490, y + 23, f"{i:02}", 24, SOFT, True)
    c.text(544, y + 23, boss_name(group), 26, INK, True, limit=646)
    c.text(1532, y + 23, status, 22, MUTED, True, "rm")
    recommended = [num(d.get("recommendLevel")) for _, _, d in levels if d.get("recommendLevel")]
    if recommended:
        c.text(543, y + 57, f"推荐等级 {min(recommended)} – {max(recommended)}", 18, SOFT)
    step = 1049 // max(1, len(levels))
    for j, (name, key, d) in enumerate(levels):
        x = 490 + step * j
        ok = passed(d)
        color = (RED if key else DARK_BAR) if ok else ("#f4e9ec" if key else PAPER)
        c.box(x, y + 82, step - 7, 74, color, 11)
        enemy = max([num(e.get("level")) for e in d.get("enemies") or []], default=0)
        c.text(x + step // 2 - 4, y + 103, name, 24, WHITE if ok else SOFT, True, "mm", step - 9)
        detail = f"{enemy}级" if enemy else ("已通关" if ok else "未通关")
        c.text(
            x + step // 2 - 4, y + 135, detail, 16, "#dbe0e3" if ok else SOFT, False, "mm", step - 9
        )
    for j, (label, key, row) in enumerate(records):
        x, t = 490 + (j % 3) * 350, y + 173 + (j // 3) * 151
        c.box(x, t, 340, 139, "#f7f9fa", 12, "#dfe5e8")
        right = c.badge(x + 13, t + 27, label, RED if key else DARK_BAR, WHITE, 17)
        c.text(right + 4, t + 26, duration(row), 24, INK, True)
        portraits(c, x + 7, t + 51, 326, 72, row, roster)


def monument(role, row, groups, themes, images, roster, page, pages, command):
    plans = []
    for group in groups:
        levels = tiers(group)
        records = checkpoints(levels)
        plans.append((group, levels, records, 189 + 151 * math.ceil(len(records) / 3)))
    top = 99 + sum(entry[-1] for entry in plans)
    history_height = 112 + math.ceil(len(themes) / 3) * 108
    h = max(267 + top + 22 + history_height, 1060 + len(groups) * 63)
    c = Canvas(WIDTH, h + 67, images)
    start, end = "activityStartTs", "activityEndTs"
    desc = f"{date(row.get(start), '%Y-%m-%d')} — {date(row.get(end), '%Y-%m-%d')}"
    if row.get("activityName"):
        desc = show(row["activityName"]) + " · " + desc
    if active(row, start, end):
        desc += " · 活动中"
    header(
        c,
        "影拓丰碑 · " + show(row.get("name")),
        desc + " · " + identity(role),
        "影拓丰碑",
        color=ORANGE,
    )
    c.picture(medal(row), 1375, 72, 134, 134, 0)
    c.box(34, 266, 396, h - 266, WHITE, 20, "#dfe3e3")
    if not c.picture(row.get("pic"), 60, 290, 344, 520):
        c.box(61, 294, 342, 510, "#303438")
        c.picture(medal(row), 139, 369, 184, 184, 0)
        c.text(231, 609, show(row.get("name")), 32, WHITE, True, "mm", 309)
    section(c, 858, "通关进度", x=63, right=402)
    done, total = progress(row)
    c.text(61, 931, f"{done} / {total}", 41, INK, True)
    if total:
        c.text(401, 932, f"{done * 100 // total}%", 28, "#c68a00", True, "rm")
        c.bar(62, 975, 340, 13, done / total, ORANGE)
    for i, (group, levels, _, _) in enumerate(plans):
        t = 1015 + i * 63
        c.box(61, t, 342, 54, PAPER, 9)
        c.text(79, t + 26, boss_name(group).split("·")[-1], 19, INK, True, limit=194)
        c.text(
            383,
            t + 26,
            f"{sum(passed(d) for _, _, d in levels)} / {len(levels)}",
            20,
            MUTED,
            True,
            "rm",
        )
    c.box(450, 266, 1116, top, WHITE, 20, "#dfe3e3")
    section(c, 307, "关卡记录", f"{len(plans)} 个关卡组 · {total} 档", 484, 1531)
    y = 350
    for i, (group, levels, records, step) in enumerate(plans, 1):
        boss(c, y, i, group, levels, records, roster)
        y += step
    y = 266 + top + 22
    c.box(450, y, 1116, h - y, WHITE, 20, "#dfe3e3")
    section(c, y + 41, "历届主题", "/ef 影拓 历史", 484, 1531)
    for i, theme in enumerate(themes):
        x, t = 483 + (i % 3) * 354, y + 83 + i // 3 * 108
        c.box(x, t, 341, 92, ORANGE if theme is row else "#ccd5db", 12)
        c.box(x + 7, t, 335, 92, PAPER, 10)
        a, b = progress(theme)
        c.text(x + 23, t + 26, show(theme.get("name")), 22, INK, True, limit=218)
        c.text(x + 323, t + 26, f"{a}/{b}", 20, MUTED, True, "rm")
        c.text(
            x + 23,
            t + 65,
            "当前查看" if theme is row else date(theme.get(start), "%Y-%m-%d"),
            18,
            MUTED,
        )
        if b:
            c.bar(x + 162, t + 63, 155, 6, a / b, ORANGE if theme is row else DARK_BAR)
    footer(c, "数据来源  森空岛 · 个人挑战档案", "关键难度展示最佳队伍", page, pages, command)
    return c.png()


async def card(art, role, kind, data, selector, detail, page):
    rows, current = select(kind, data, selector)
    if current is None:
        chosen, pages = paginate(rows, page, 22)
        images = await art.collect([r.get("pic") or r.get("kvImage") for r in chosen])
        return await asyncio.to_thread(history, kind, role, chosen, images, page, pages)
    roster = {}
    for char in detail.get("chars") or []:
        info = char.get("charData") or {}
        for key in (char.get("id"), info.get("id"), char.get("charId")):
            if key:
                roster[key] = info
    war = kind == "回响"
    covers = []
    icons = []
    if war:
        weeks = sorted(
            current.get("weeks") or [], key=lambda w: stamp(w.get("startTs")), reverse=True
        )
        chosen, pages = paginate(weeks, page, 8)
        dungeons = [best(g)[2] for w in chosen for g in w.get("dungeonGroups") or []]
        extra = data.get("achieves") or []
    else:
        chosen, pages = paginate(current.get("dungeonGroups") or [], page, 8)
        dungeons = [d for g in chosen for _, _, d in checkpoints(tiers(g))]
        icons.append(medal(current))
        covers.append(current.get("pic"))
        extra = rows[:12]
    for d in dungeons:
        icons.extend(portrait for _, portrait, _ in team(d, roster))
    images = await art.collect(icons, covers)
    return await asyncio.to_thread(
        echoes if war else monument,
        role,
        current,
        chosen,
        extra,
        images,
        roster,
        page,
        pages,
        (kind + " " + selector).strip(),
    )
