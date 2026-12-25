"""地区六类收集进度。"""

import asyncio
from collections import defaultdict

from .graphics import BLUE, INK, MUTED, PAPER, SOFT, WHITE, Canvas
from .roster import num, stats
from .views import WIDTH, date, footer, header, identity, paginate, percent, section, show

COLUMNS = {
    "trchestCount": "储藏箱",
    "puzzleCount": "醚质",
    "blackboxCount": "工业点数",
    "pieceCount": "维修灵感点",
    "equipTrchestCount": "装备模板箱",
    "trstarCount": "塔晶",
}

# 森空岛公开地图树的国服名称，兼容角色详情返回英文名或裸 ID。
LEVELS = {
    **{
        f"map01_lv{i:03d}": name
        for i, name in zip(
            (1, 2, 3, 5, 6, 7),
            ("枢纽区", "谷地通道", "阿伯莉采石场", "源石研究园", "矿脉源区", "供能高地"),
        )
    },
    **{
        f"map02_lv{i:03d}": name
        for i, name in enumerate(
            (
                "景玉谷",
                "武陵城",
                "清波寨",
                "首墩",
                "试验园区",
                "藏剑谷",
                "应龙关",
                "北部禁区",
                "雪松林",
                "祀的画",
                "旧水坝",
            ),
            1,
        )
    },
    "indie_dg007": "首墩内部",
    "indie_dg016": "遂明",
    "indie_dg005": "总桩办公室",
}


def daily(role, data, page):
    paginate([], page, 1)
    c = Canvas(1280, 816, {})
    header(c, "日常进度", identity(role), "DAILY")
    c.panel(266, 484)
    section(c, 312, "今日概览", "预计回满  " + date((data.get("dungeon") or {}).get("maxTs")))
    for i, (name, value, note) in enumerate(stats(data, {})[:4]):
        x, y = 65 + 580 * (i % 2), 360 + 188 * (i // 2)
        c.box(x, y, 567, 173, PAPER)
        c.text(x + 26, y + 33, name, 24, MUTED, True)
        c.text(x + 535, y + 34, note, 20, MUTED, anchor="rm")
        c.text(x + 25, y + 88, value, 46, INK, True)
        a, b = (num(v, None) for v in value.split(" / "))
        if a is not None and b:
            c.bar(x + 26, y + 137, 515, 12, a / b, ("#3478b8", "#2e9c8b", "#e0a219", "#795eb3")[i])
            c.text(x + 536, y + 91, percent(a, b), 26, MUTED, True, "rm")
    footer(
        c,
        note="档案更新  "
        + date((data.get("base") or {}).get("saveTime") or data.get("currentTs"), "%Y-%m-%d %H:%M"),
    )
    return c.png()


def areas(data):
    rows = []
    for i, area in enumerate(data.get("domain") or []):
        fallback = {r["levelId"]: r for r in area.get("collections") or [] if r.get("levelId")}
        for level in area.get("levels") or []:
            key = level.get("levelId")
            cells = []
            for column in COLUMNS:
                pair = level.get(column) or {}
                count = num(pair.get("count"), None)
                if count is None:
                    count = num(fallback.get(key, {}).get(column), None)
                total = num(pair.get("total"), None)
                cells.append((count, total) if total or count else (None, None))
            domain = {"domain_1": "四号谷地", "domain_2": "武陵"}.get(
                area.get("domainId"), show(area.get("name"))
            )
            rows.append((i, domain, key, LEVELS.get(key) or show(level.get("name") or key), cells))
    return rows


def summary(rows):
    totals = []
    for col in range(len(COLUMNS)):
        pairs = [r[-1][col] for r in rows if r[-1][col] != (None, None)]
        totals.append(
            tuple(sum(v) if all(n is not None for n in v) else None for v in zip(*pairs))
            if pairs
            else (None, None)
        )
    known = [(a, b) for a, b in totals if b or a is not None]
    rate = "—"
    if known and all(a is not None and b for a, b in known):
        rate = percent(sum(a for a, b in known), sum(b for a, b in known))
    return totals, rate


def _value(c, x, y, pair, big=False):
    a, b = pair
    if pair == (None, None):
        c.text(x, y, "—", 30 if big else 19, SOFT, True, "mm")
        return
    color = BLUE if not big and a is not None and b and a < b else INK
    c.text(x - 6, y, show(a), 38 if big else 25, color, True, "rm", 88)
    c.text(x, y + 3, "/ " + show(b), 21 if big else 17, SOFT, limit=85)


async def explore(art, role, data, page):
    rows = areas(data)
    portion, pages = paginate(rows, page, 42)
    images = await art.regions() if portion else {}
    return await asyncio.to_thread(_render, role, data, images, rows, portion, page, pages)


def _render(role, data, images, rows, portion, page, pages):
    by_area = defaultdict(list)
    for index, domain, key, name, cells in portion:
        by_area[(index, domain)].append((key, name, cells))
    totals, rate = summary(rows)
    height = 710 + 93 * len(portion) + 74 * len(by_area) if portion else 820
    c = Canvas(WIDTH, height, images)
    header(c, "地区探索", identity(role), "EXPLORE", "总体收集度", rate)
    c.panel(266, 240)
    section(c, 317, "探索总览", "6 类收集要素")
    c.box(66, 361, 1468, 119, PAPER, 16)
    for i, (column, label) in enumerate(COLUMNS.items()):
        x = 66 + round(i * 1468 / 6)
        if i:
            c.d.line((x, 366, x, 475), fill="#dae0e5")
        c.picture(column, x + 19, 380, 25, r=0)
        c.text(x + 52, 392, label, 21, MUTED, True)
        _value(c, x + 111, 441, totals[i], True)
    c.panel(526, height - 592)
    section(c, 578, "地区明细", f"共 {len(rows)} 个地区")
    y = 621
    if not rows:
        c.text(800, y + 47, "暂无已同步的地区探索记录", 26, MUTED, True, "mm")
    for (index, domain), group in by_area.items():
        color = ("#49b5b4", "#89b644", "#548cca", "#c89a36")[index % 4]
        c.box(66, y, 1468, 58, "#e9edf0", 12)
        c.box(85, y + 16, 7, 26, color, 3)
        c.text(106, y + 28, domain, 24, INK, True, limit=212)
        c.badge(325, y + 29, f"{len(group)} 个地区", WHITE, MUTED, 17)
        for i, (column, label) in enumerate(COLUMNS.items()):
            center = 538 + i * 181
            start = center - 16 - 10 * len(label)
            c.picture(column, start, y + 17, 23, r=0)
            c.text(start + 29, y + 29, label, 20, INK, True)
        y += 62
        for j, (key, name, cells) in enumerate(group):
            if j % 2:
                c.box(66, y, 1468, 89, PAPER, 12)
            c.box(85, y + 10, 68, 68, "#30363c", 11)
            if not c.picture(key, 85, y + 10, 68):
                c.text(119, y + 43, f"{j + 1:02}", 25, WHITE, True, "mm")
            c.text(173, y + 43, name, 23, INK, True, limit=267)
            for i, pair in enumerate(cells):
                _value(c, 538 + 181 * i, y + 43, pair)
            y += 93
        y += 12
    updated = date(
        (data.get("base") or {}).get("saveTime") or data.get("currentTs"), "%Y-%m-%d %H:%M"
    )
    footer(c, "数据来源  森空岛", "档案更新  " + updated, page, pages, "探索")
    return c.png()
