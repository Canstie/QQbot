"""个人寻访统计和逐条流水。统计仅描述当前可见记录，不推测保底。"""

import asyncio
import re
from collections import Counter, defaultdict

from .art import SPRITES, item_icon
from .gacha import POOLS, category, filter_rows, pool_key, pool_name
from .graphics import BLUE, DARK, GOLD, INK, MUTED, PAPER, SOFT, WHITE, Canvas
from .views import WIDTH, date, footer, header, identity, metrics, paginate, section

ORANGE = "#d97926"
PURPLE = "#8568bb"
COLORS = {6: ORANGE, 5: "#b39636", 4: PURPLE}
GIFTS = {
    "gift_intel_book": "情报书",
    "gift_operator_token": "干员信物",
    "gift_weapon_box": "武库箱",
    "gift_weapon": "赠送武器",
}


def icon(row):
    code = row.get("item_id", "")
    if re.fullmatch(r"chr_[a-zA-Z0-9_]{1,56}", code):
        return SPRITES + "charremoteicon/icon_" + code + ".png"
    if re.fullmatch(r"wpn_[a-zA-Z0-9_]{1,56}", code):
        return item_icon(code)
    return ""


def title(row):
    return row.get("item_name") or row.get("name_text") or GIFTS.get(row["kind"], "其他记录")


def portrait(c, row, x, y, size):
    color = COLORS.get(row.get("rarity"), SOFT)
    c.box(x, y, size, size, WHITE, 12, "#dce2e6")
    if not c.picture(icon(row), x + 1, y + 1, size - 2, r=11):
        c.text(x + size // 2, y + size // 2, title(row)[:1], size // 2, color, True, "mm")
    c.box(x + 6, y + size - 5, size - 12, 5, color, 2)


def stats(rows):
    draws = [r for r in rows if r["kind"] == "draw"]
    counts = Counter(r["rarity"] for r in draws)
    return {
        "total": len(draws),
        "six": counts[6],
        "five": counts[5],
        "free": sum(r.get("is_free") is True for r in draws),
        "gifts": sum(r["kind"].startswith("gift_") for r in rows),
        "imported": sum(bool(r.get("_imported")) for r in rows),
        "rate": f"{counts[6] / len(draws):.2%}" if draws else "—",
    }


def group_pools(rows):
    groups = defaultdict(list)
    for row in rows:
        if row["kind"] == "draw":
            groups[pool_key(row)].append(row)
    return list(groups.values())


def _top(c, role, rows, detailed, note, failed):
    s = stats(rows)
    header(
        c,
        "抽卡记录" if detailed else "寻访分析",
        identity(role),
        "寻访",
        "已记录抽数",
        f"{s['total']:,}",
        source="寻访档案",
    )
    c.panel(266, 216)
    metrics(
        c,
        288,
        [
            ("六星", s["six"]),
            ("五星", s["five"]),
            ("六星占比", s["rate"]),
            ("已标免费", s["free"]),
            ("赠礼 · 不计抽数", s["gifts"]),
        ],
        116,
    )
    c.text(72, 443, note, 23, BLUE, True, limit=900)
    label = f"含个人导入 {s['imported']} 条 · 未验证" if s["imported"] else "全部来自鹰角同步"
    c.text(WIDTH - 75, 443, label, 21, "#a76c29" if s["imported"] else MUTED, True, "rm", 500)
    if failed:
        c.box(35, 503, WIDTH - 70, 64, "#fff3dc")
        c.text(
            72, 535, "以下卡池未更新，已保留旧记录  ·  " + "、".join(failed), 22, "#965616", True
        )


def _summary(c, y, groups, recent, count):
    c.panel(y, 118 + 142 * max(1, len(groups)))
    section(c, y + 54, "卡池统计", f"共 {count} 个卡池  ·  含免费抽取")
    y += 96
    if not groups:
        c.box(65, y, WIDTH - 130, 124, PAPER)
        c.text(
            WIDTH // 2,
            y + 61,
            "暂无抽取记录，可稍后同步或在好友私聊导入历史。",
            25,
            MUTED,
            anchor="mm",
        )
        return
    for i, pool in enumerate(groups):
        row = pool[0]
        s = stats(pool)
        sixes = [r for r in pool if r["rarity"] == 6]
        c.box(65, y, WIDTH - 130, 130, PAPER, 14)
        c.box(65, y, 7, 130, (BLUE, "#409f96", "#dca738", PURPLE)[i % 4], 4)
        name = pool_name(row)
        if row.get("_version"):
            name += " · 第" + row["_version"] + "期"
        c.text(98, y + 38, name, 29, INK, True, limit=350)
        caption = POOLS.get(category(row), "其他寻访")
        c.text(98, y + 86, caption + "  ·  " + date(row["gacha_ts"], "%m-%d"), 20, MUTED)
        gap = pool.index(sixes[0]) if sixes else None
        for x, label, value, color in (
            (490, "抽数", len(pool), INK),
            (648, "六星", s["six"], ORANGE),
            (792, "五星", s["five"], INK),
            (936, "六星占比", s["rate"], INK),
            (1126, "上次六星后", f"{gap} 抽" if gap is not None else "—", BLUE),
        ):
            c.text(x, y + 38, label, 19, MUTED, True)
            c.text(x, y + 84, value, 31, color, True, limit=142)
        if sixes:
            portrait(c, sixes[0], 1387, y + 12, 73)
            c.text(1423, y + 103, title(sixes[0]), 19, INK, True, "mm", 184)
        else:
            c.text(1423, y + 65, "暂无六星", 21, SOFT, anchor="mm")
        y += 142
    if not recent:
        return
    y += 46
    c.panel(y, 325)
    section(c, y + 52, "最近六星", "全部匹配卡池 · 按时间倒序")
    for i, row in enumerate(recent):
        x = 65 + i * 184
        c.box(x, y + 94, 172, 202, PAPER, 13)
        portrait(c, row, x + 33, y + 105, 106)
        c.text(x + 86, y + 238, title(row), 23, INK, True, "mm", 152)
        c.text(x + 86, y + 273, date(row["gacha_ts"], "%m-%d %H:%M"), 18, MUTED, anchor="mm")


def _records(c, y, rows, count):
    c.panel(y, 142 + 88 * max(1, len(rows)))
    section(c, y + 45, "寻访明细", f"共 {count:,} 条  ·  最新在前")
    for x, name in (
        (82, "获得物品"),
        (470, "星级 / 类型"),
        (697, "卡池"),
        (1125, "获得时间"),
        (1370, "来源"),
    ):
        c.text(x, y + 96, name, 19, MUTED, True)
    y += 122
    if not rows:
        c.text(
            WIDTH // 2, y + 39, "暂无记录，请尝试 /ef 抽卡同步 或私聊导入。", 23, MUTED, anchor="mm"
        )
    for i, row in enumerate(rows):
        c.box(65, y, WIDTH - 130, 82, PAPER if i % 2 == 0 else "#fafbfc", 10)
        portrait(c, row, 80, y + 8, 66)
        mid = y + 41
        c.text(166, mid, title(row), 25, INK, True, limit=288)
        if row["kind"] == "draw":
            x = c.badge(470, mid, f"{row['rarity']}★", COLORS.get(row["rarity"], DARK), WHITE, 18)
            if row.get("is_free"):
                x = c.badge(x, mid, "免费", "#e1f3ed", "#267564")
            if row.get("is_new"):
                c.badge(x, mid, "首次", "#e1eafa", BLUE)
        else:
            c.badge(470, mid, GIFTS.get(row["kind"], "其他"), GOLD, INK, 18)
        c.text(697, mid, pool_name(row), 23, limit=399)
        c.text(1125, mid, date(row.get("gacha_ts"), "%Y-%m-%d %H:%M"), 21, MUTED)
        c.text(
            1370,
            mid,
            "未验证" if row.get("_imported") else "鹰角",
            20,
            "#a76c29" if row.get("_imported") else MUTED,
        )
        y += 88


async def card(art, role, rows, detailed, query, page, note, failed=()):
    rows = filter_rows(rows, query)
    groups = rows if detailed else group_pools(rows)
    selected, pages = paginate(groups, page, 18 if detailed else 12)
    recent = [] if detailed else [r for r in rows if r["kind"] == "draw" and r["rarity"] == 6][:8]
    pictures = (
        selected
        if detailed
        else recent + [next((r for r in pool if r["rarity"] == 6), {}) for pool in selected]
    )
    images = await art.collect([icon(r) for r in pictures if icon(r)])
    y = 586 if failed else 504
    height = (
        (142 + 88 * max(1, len(selected)))
        if detailed
        else (118 + 142 * max(1, len(selected)) + (349 if recent else 0))
    )

    def draw():
        c = Canvas(WIDTH, y + height + 68, images)
        _top(c, role, rows, detailed, note + ("  ·  筛选 " + query if query else ""), failed)
        if detailed:
            _records(c, y, selected, len(groups))
        else:
            _summary(c, y, selected, recent, len(groups))
        command = ("抽卡记录" if detailed else "抽卡分析") + (" --池 " + query if query else "")
        footer(
            c,
            "仅统计已保存记录  ·  含免费抽取，武器按件计数  ·  不代表保底进度",
            "查看逐条明细  /ef 抽卡记录" if not detailed else "查看分析  /ef 抽卡分析",
            page,
            pages,
            command,
        )
        return c.png()

    return await asyncio.to_thread(draw)
