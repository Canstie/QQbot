"""档案、蚀刻章与养成统计图。"""

import asyncio
import math
from itertools import groupby

from .art import SPRITES
from .graphics import BLUE, INK, MUTED, PAPER, SOFT, WHITE, Canvas
from .views import (
    DARK_BAR,
    WIDTH,
    footer,
    header,
    identity,
    metrics,
    paginate,
    percent,
    section,
    show,
)

ARCHIVES = {
    "text": (
        "见闻辑录",
        "knowledge",
        {"paper": "纸质记录", "digital": "电子档案", "collection": "藏品"},
    ),
    "multi_media": ("音像存档", "audio", {"media": "多媒体"}),
    "document": ("中枢档案", "pivot", {"document": "中枢档案", "report": "调查报告"}),
}


async def archive(art, role, report, page):
    paginate([], page, 1)
    groups = report.get("groups") or {}
    icons = {
        kind: f"{SPRITES}prts/icon_entrance_{key}.png" for kind, (_, key, _) in ARCHIVES.items()
    }
    images = await art.collect(icons.values()) if groups else {}

    def render():
        n, total = report["count"], sum(groups.values())
        c = Canvas(WIDTH, 950 if total else 600, images)
        header(c, "档案收集进度", identity(role), "ARCHIVE", "完成率", percent(n, total))
        c.panel(266, 267)
        metrics(
            c,
            296,
            [
                ("已获得", n),
                ("全库总数", total or "—"),
                ("尚缺", total - n if n <= total and total else "—"),
            ],
        )
        c.box(64, 440, 1472, 65, PAPER)
        if total and n <= total:
            c.text(89, 471, "收集进度", 22, MUTED, True)
            c.bar(226, 466, 1090, 12, n / total, DARK_BAR)
            c.text(1508, 471, f"{n} / {total}", 24, INK, True, "rm")
        else:
            c.text(
                89,
                471,
                "全库数量与角色数据不一致，暂不计算进度。"
                if total
                else "档案目录暂不可用，仅展示森空岛已收集数。",
                22,
                MUTED,
            )
        if total:
            c.panel(553, 331)
            section(c, 602, "全库分类", f"共 {total} 条")
            for i, (kind, (title, _, labels)) in enumerate(ARCHIVES.items()):
                x = 65 + 497 * i
                c.box(x, 649, 475, 204, PAPER, 16)
                if not c.picture(icons[kind], x + 28, 673, 85, tint=DARK_BAR):
                    c.box(x + 33, 689, 67, 55, DARK_BAR, 5)
                    c.box(x + 33, 680, 31, 15, DARK_BAR, 4)
                c.text(x + 140, 686, title, 22, MUTED, True)
                cnt = sum(v for (k, _), v in groups.items() if k == kind)
                c.text(x + 140, 735, f"{cnt} 条", 40, INK, True)
                c.d.line((x + 23, 792, x + 452, 792), fill="#d8dde2")
                parts = [f"{name} {groups.get((kind, key), 0)}" for key, name in labels.items()]
                other = cnt - sum(groups.get((kind, key), 0) for key in labels)
                if other:
                    parts.append(f"其他 {other}")
                c.text(x + 23, 821, "   ·   ".join(parts), 19, MUTED, True, limit=431)
        footer(
            c,
            "已获得  森空岛 · 全库分类为公开目录，暂无个人逐篇记录",
            "AKEData  v" + report["version"] if total else "",
        )
        return c.png()

    return await asyncio.to_thread(render)


async def medals(art, role, report, page):
    rows = [(key, item) for key, items in report["groups"].items() for item in items]
    chosen, pages = paginate(rows, page, 24)
    images = await art.collect([*report["icons"], *(m["icon"] for _, m in chosen)])
    return await asyncio.to_thread(_medals, role, report, page, pages, chosen, images)


def _medals(role, report, page, pages, chosen, images):
    groups = [(title, list(batch)) for title, batch in groupby(chosen, key=lambda pair: pair[0])]
    personal = report["personal"]
    ranks = report["ranks"]
    total = report["total"]
    owned = sum(ranks.values())
    h = 642 + sum(127 + 183 * len(batch) for _, batch in groups)
    c = Canvas(WIDTH, h if groups else 812, images)
    title = "蚀刻章缺章" if personal else "蚀刻章图鉴"
    header(
        c,
        title,
        identity(role) if personal else "全库总览   ·   版本新增",
        "MEDALS",
        color="#b39b57",
        height=307,
    )
    x = 79
    for group, items in report["groups"].items():
        x = c.badge(x, 291, f"{group}  {len(items)}", "#3b3c3e", "#efefef", 21, 186, 43) + 6
    if not personal:
        c.badge(x, 291, f"可镀层  {report['plate']}", "#3b3c3e", WHITE, 21, 200, 43)
    for i, url in enumerate(report["icons"]):
        c.picture(url, 904 + 113 * (i % 5) + 56 * (i // 5), 67 + 99 * (i // 5), 127, 133, 0)
    c.panel(361, 191)
    c.box(64, 388, 1472, 139, PAPER)
    c.text(89, 414, "已拥有" if personal else "全库总数", 20, MUTED, True)
    c.text(89, 462, f"{owned} / {total}" if personal else total, 42, INK, True)
    c.bar(88, 499, 306, 7, owned / max(total, 1), DARK_BAR)
    for i, (rank, color) in enumerate(((3, "#efc044"), (2, "#b2bdca"), (1, "#474c52"))):
        x = 432 + i * 368
        c.d.line((x, 390, x, 526), fill="#dbe1e5")
        for radius, fill in [(42, color), (36, WHITE), (33, color)]:
            c.d.regular_polygon((x + 126, 456, radius), 6, rotation=30, fill=fill)
        c.text(x + 126, 455, ("Ⅰ", "Ⅱ", "Ⅲ")[rank - 1], 28, WHITE, True, "mm")
        c.text(x + 190, 455, ranks[rank], 50, INK, True)
    y = 573
    if not groups:
        c.panel(y, 173)
        c.text(
            800,
            y + 83,
            "全部奖章已获得、升满并完成镀层" if personal else "本版本暂无新增奖章",
            30,
            MUTED,
            True,
            "mm",
        )
    for label, batch in groups:
        c.panel(y, 106 + 183 * len(batch))
        section(c, y + 45, label, f"共 {len(report['groups'][label])} 枚")
        for i, (_, row) in enumerate(batch):
            t = y + 88 + i * 183
            c.box(66, t, 1468, 171, PAPER, 16)
            if not c.picture(row["icon"], 90, t + 20, 132, 132, 0):
                c.d.regular_polygon((157, t + 86, 50), 6, rotation=30, fill="#c5cfd5")
                c.text(157, t + 84, "章", 31, WHITE, True, "mm")
            c.text(240, t + 32, row["name"], 26, INK, True, limit=1230)
            x = 240
            for tag in row["tags"]:
                x = c.badge(
                    x,
                    t + 71,
                    tag,
                    "#e8e5db" if tag == "可镀层" else WHITE,
                    "#836f36" if tag == "可镀层" else MUTED,
                    17,
                )
            c.text(240, t + 106, row["desc"], 21, INK, limit=1264)
            c.text(240, t + 142, row["goal"], 20, MUTED, limit=1264)
        y += 127 + 183 * len(batch)
    footer(
        c,
        ("进度  森空岛  ·  " if personal else "") + "图鉴  AKEData  v" + report["version"],
        "本页展示 " + str(len(chosen)) + " 枚",
        page,
        pages,
        "奖章 缺章" if personal else "奖章",
    )
    return c.png()


async def growth(art, role, report, page):
    cells = [
        (section_name, row)
        for section_name, key in [("养成材料", "materials"), ("干员投入 · 折金票", "operators")]
        for row in report[key]
    ]
    chosen, pages = paginate(cells, page, 84)
    images = await art.collect(row[2] for _, row in chosen)

    def render():
        groups = [(name, list(rows)) for name, rows in groupby(chosen, key=lambda cell: cell[0])]
        h = 575 + sum(116 + math.ceil(len(rows) / 4) * 119 for _, rows in groups)
        c = Canvas(WIDTH, h, images)
        header(
            c, "养成投入统计", identity(role), "GROWTH", "已统计干员", str(len(report["operators"]))
        )
        c.panel(266, 225)
        metrics(
            c,
            290,
            [
                (label, f"{report[key]:,}")
                for key, label in [
                    ("gold", "折金票"),
                    ("exp", "干员经验"),
                    ("weapon_exp", "武器经验"),
                ]
            ],
        )
        c.text(
            80,
            452,
            "按当前等级、突破、技能、节点和在用武器估算，不含库存、潜能、精炼、装备与溢出经验。",
            20,
            MUTED,
        )
        if report["skipped"]:
            c.text(1528, 452, f"{report['skipped']} 项未匹配，未计入", 20, "#ba5c29", True, "rm")
        y = 511
        for title, rows in groups:
            step = 116 + math.ceil(len(rows) / 4) * 119
            c.panel(y, step - 20)
            section(c, y + 45, title)
            for i, (_, (amount, name, url)) in enumerate(rows):
                x, t = 65 + (i % 4) * 370, y + 83 + i // 4 * 119
                c.box(x, t, 358, 107, PAPER)
                if not c.picture(url, x + 12, t + 13, 81):
                    c.text(x + 49, t + 51, show(name)[:1], 32, SOFT, True, "mm")
                c.text(x + 106, t + 31, name, 21, MUTED, True, limit=238)
                c.text(x + 106, t + 71, f"{amount:,}", 28, BLUE, True, limit=232)
            y += step
        footer(c, "数据来源  森空岛 · AKEData  v" + report["version"], "", page, pages, "养成统计")
        return c.png()

    return await asyncio.to_thread(render)
