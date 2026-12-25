"""个人寻访统计和逐条流水。"""

import asyncio
from collections import Counter

from .gacha import filter_rows, pool_name
from .gacha_card import analysis, icon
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


def _top(c, role, rows, note, failed):
    s = stats(rows)
    header(
        c,
        "抽卡记录",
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


async def card(
    art, role, rows, detailed, query, page, note, failed=(), *, catalog=None, synced_at=None
):
    if not detailed:
        return await analysis(art, role, rows, query, page, note, failed, catalog, synced_at)
    rows = filter_rows(rows, query)
    selected, pages = paginate(rows, page, 18)
    images = await art.collect([icon(r) for r in selected if icon(r)])
    y = 586 if failed else 504
    height = 142 + 88 * max(1, len(selected))

    def draw():
        c = Canvas(WIDTH, y + height + 68, images)
        _top(c, role, rows, note + ("  ·  筛选 " + query if query else ""), failed)
        _records(c, y, selected, len(rows))
        command = "抽卡记录" + (" --池 " + query if query else "")
        footer(
            c,
            "仅统计已保存记录  ·  含免费抽取，武器按件计数",
            "查看分析  /ef 抽卡分析",
            page,
            pages,
            command,
        )
        return c.png()

    return await asyncio.to_thread(draw)
