"""抽卡分析长图。统计全量计算，展示按左右两栏的实际高度分页。"""

import asyncio
import re
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageOps

from qq_personal_bot.weizhu.renderer import font as _font

from .art import SPRITES, item_icon
from .gacha_analysis import Pool, pools, totals
from .graphics import DARK, GOLD, INK, MUTED, PAPER, SOFT, WHITE, Canvas
from .store import Notice
from .views import date, masked_uid

WIDTH = 2880
COLUMN = 1384
TOP = 897
RED = "#dc453b"
BAR = "#40464c"
TRACK = "#e3e8ec"
# 原始立绘中面部焦点与横幅取景高度，比例以 220 为基准。新干员可直接使用卡池缩略图。
FOCUS = {
    "laevat": (107, 69, 20),
    "zhuangfy": (102, 75, 18),
    "yvonne": (106, 88, 18),
    "aglina": (100, 78, 20),
    "tangtang": (110, 81, 18),
    "wulfa": (111, 83, 20),
    "mifu": (118, 80, 21),
    "camille": (108, 72, 19),
    "lizhiyan": (110, 64, 18),
    "minghe": (110, 57, 17),
    "liino": (142, 80, 20),
    "typhoea": (95, 88, 19),
    "jsspsi": (93, 70, 17),
    "sweetpie": (97, 73, 17),
}


def icon(row):
    code = row.get("item_id") or row.get("_icon_id", "")
    if re.fullmatch(r"chr_[a-zA-Z0-9_]{1,56}", code):
        return SPRITES + "charremoteicon/icon_" + code + ".png"
    if re.fullmatch(r"wpn_[a-zA-Z0-9_]{1,56}", code):
        return item_icon(code)
    return ""


def _art(pool):
    code = next(iter(pool.up), "")
    if pool.weapon:
        return "", icon({"item_id": code}), None
    focus = FOCUS.get(code.split("_")[-1])
    cover = f"{SPRITES}characterportrait/{code}.png" if focus else ""
    tab = f"{SPRITES}gachapool/{pool.tab}.png" if pool.tab else ""
    return cover, tab, focus


def _banner(c, pool, x, y):
    cover, tab, focus = _art(pool)
    if pool.weapon:
        c.box(x + 16, y + 16, 132, 115, PAPER, 15)
        if not c.picture(tab, x + 22, y + 19, 120, 110):
            c.text(x + 82, y + 73, "武器", 27, MUTED, True, "mm")
        return 157
    src = c.images.get(cover)
    if src and focus:
        cx, cy, h = (n * src.width / 220 for n in focus)
        w = h * 552 / 144
        src = src.crop((round(cx - w / 2), round(cy - h / 2), round(cx + w / 2), round(cy + h / 2)))
    else:
        src = c.images.get(tab)
    if not src:
        return 22
    banner = ImageOps.fit(src, (552, 144), method=Image.Resampling.LANCZOS)
    # 右侧向白底渐隐，避免横幅遮挡卡池标题。
    alpha = Image.new("L", (552, 1))
    alpha.putdata([max(0, min(255, round((550 - i) * 255 / 209))) for i in range(552)])
    base = Image.new("RGB", banner.size, WHITE)
    base.paste(banner, mask=banner.getchannel("A"))
    mask = alpha.resize(banner.size)
    ImageDraw.Draw(mask).bitmap((0, 0), _corner(), fill=0)
    c.image.paste(base, (x + 1, y + 1), mask)
    return 470


def _corner():
    corner = Image.new("L", (18, 18), 255)
    ImageDraw.Draw(corner).ellipse((0, 0, 35, 35), fill=0)
    return corner


def _panel(c, x, y, w, h, r=22):
    c.box(x, y + 5, w, h, "#e5e9ea", r)
    c.box(x, y, w, h, WHITE, r, "#d9dfe2")


def _head(c, role, stamp, failed, query):
    c.box(45, 60, 2790, 365, GOLD, 27)
    c.box(45, 45, 2790, 365, DARK, 27)
    c.text(2780, 304, "干员寻访", 183, "#303132", True, "rm")
    c.text(126, 128, "明日方舟：终末地   /   寻访档案", 34, "#929496", True)
    c.text(123, 212, role.name + " · 抽卡分析", 96, WHITE, True, limit=1790)
    c.text(
        126,
        317,
        f"{role.channel or '国服'}  ·  {masked_uid(role)}" + ("  ·  " + query if query else ""),
        42,
        "#b4b6b7",
        limit=1650,
    )
    status = "部分更新" if failed else ("同步正常" if stamp else "本地记录")
    x = 2157 if stamp else 2538
    c.box(x, 116, 217, 72, DARK, 14, "#656565")
    c.text(x + 108, 151, status, 34, "#e4e4e4", True, "mm")
    if stamp:
        c.text(2753, 150, "同步 " + date(stamp, "%Y-%m-%d %H:%M"), 33, "#b4b6b7", anchor="rm")


def _breakdown(s):
    label = f"付费 {s['paid']}  ·  免费 {s['free']}"
    if s["unknown"]:
        label += f"  ·  未标 {s['unknown']}"
    return label


def _average(s, key):
    return f"{s['total'] / s[key]:.1f} 抽" if s[key] else "—"


def _overview(c, groups):
    chars = [p for p in groups if not p.weapon]
    weapons = [p for p in groups if p.weapon]
    all_, ch, sp, wp = (
        totals(part) for part in (groups, chars, [p for p in chars if p.kind == "Special"], weapons)
    )
    permanent = sum(p.total for p in weapons if "constant" in p.pid)
    # 参考图所列的固定期望值，仅用于对照。账号均值始终来自当前筛选范围。
    cards = [
        (
            "全部卡池",
            "卡池总数",
            all_,
            _breakdown(all_),
            [
                ("角色寻访", "全部角色池", "累计", f"{ch['total']} 抽", "六星", f"{ch['six']} 个"),
                ("武器申领", "全部武器池", "累计", f"{wp['total']} 抽", "六星", f"{wp['six']} 个"),
            ],
        ),
        (
            "角色池",
            "特许寻访",
            sp,
            _breakdown(sp),
            [
                ("UP角色", "含 120 抽保底", "参考期望", "86.7 抽", "账号当前", _average(sp, "up")),
                (
                    "六星角色",
                    "首个 UP 前 → 后",
                    "参考期望",
                    "51.9 → 46.8 抽",
                    "账号当前",
                    _average(sp, "six"),
                ),
            ],
        ),
        (
            "武器池",
            "武器申领",
            wp,
            f"付费 {wp['paid']}  ·  含常驻 {permanent}",
            [
                (
                    "UP武器",
                    "首个 UP 前 → 后",
                    "参考期望",
                    "54.0 → 53.5 抽",
                    "账号当前",
                    _average(wp, "up"),
                ),
                (
                    "六星武器",
                    "首个 UP 前 → 后",
                    "参考期望",
                    "18.7 → 16.1 抽",
                    "账号当前",
                    _average(wp, "six"),
                ),
            ],
        ),
    ]
    for i, (tag, name, s, sub, lines) in enumerate(cards):
        x = 45 + 938 * i
        _panel(c, x, 448, 915, 435, 26)
        c.text(x + 33, 490, tag + "  ·  累计抽数", 21, SOFT, True)
        c.text(x + 33, 528, name, 33, INK, True)
        c.text(x + 882, 514, f"{s['total']:,}", 66, INK, True, "rm")
        c.d.line((x + 33, 567, x + 882, 567), fill=TRACK, width=2)
        c.text(x + 33, 596, sub, 22, MUTED)
        for j, (label, hint, k1, v1, k2, v2) in enumerate(lines):
            y = 636 + 114 * j
            c.box(x + 33, y, 849, 102, PAPER, 14)
            c.text(x + 54, y + 30, label, 24, INK, True)
            c.text(x + 54, y + 68, hint, 21, SOFT)
            for dy, key, value in ((29, k1, v1), (68, k2, v2)):
                width = int(c.d.textlength(value, font=_font(24, True)))
                c.text(x + 858 - width - 10, y + dy, key, 21, MUTED, anchor="rm")
                c.text(x + 858, y + dy, value, 24, INK, True, "rm")


@dataclass
class Block:
    pool: Pool
    rows: list
    first: bool

    @property
    def height(self):
        return (
            168 + 94 * max(1, len(self.rows)) + (122 if self.first and self.pool.progress() else 0)
        )


def _blocks(pool):
    lines = []
    if pool.current:
        lines.append(("now", None))
    lines += [("six", hit) for hit in reversed(pool.hits)]
    for end in range(len(pool.free), 0, -10):
        lines.append(("free", pool.free[max(0, end - 10) : end]))
    return [Block(pool, lines[i : i + 36], i == 0) for i in range(0, max(1, len(lines)), 36)]


def _pages(sections):
    pages = [[]]
    y = TOP
    for name, note, group in sections:
        if not group:
            continue
        if pages[-1]:
            y += 30
        heading = True
        for pool in group:
            for block in _blocks(pool):
                if y + block.height + 20 + (114 if heading else 0) > 5500:
                    pages.append([])
                    heading = True
                    y = TOP
                if heading:
                    pages[-1].append((y, name, note, group))
                    y += 114
                    heading = False
                pages[-1].append((y, block))
                y += block.height + 20
    return pages


def _section(c, x, y, name, note, group):
    s = totals(group)
    c.text(x + 7, y + 20, note, 21, SOFT)
    c.text(x + 6, y + 59, name, 41, INK, True)
    c.text(x + COLUMN - 8, y + 39, _breakdown(s), 21, SOFT, anchor="rm")
    c.text(
        x + COLUMN - 8, y + 74, f"{s['six']} 个六星  ·  {len(group)} 个卡池", 21, SOFT, anchor="rm"
    )
    c.d.line((x, y + 106, x + COLUMN - 1, y + 106), fill=BAR, width=3)


def _strip(c, x, y, fields):
    width = (COLUMN - 32) // len(fields)
    c.box(x + 16, y, COLUMN - 32, 121, PAPER, 14)
    for i, (title, value, note) in enumerate(fields):
        left = x + 16 + i * width
        if i:
            c.d.line((left, y + 2, left, y + 118), fill=TRACK, width=2)
        c.text(left + 18, y + 25, title, 21, MUTED, True)
        c.text(left + 18, y + 58, value, 28, INK, True)
        c.text(left + 18, y + 90, note, 20, SOFT, limit=width - 36)


def _portrait(c, row, x, y):
    c.box(x, y, 66, 66, WHITE, 12, "#dde2e5")
    if not c.picture(icon(row), x + 1, y + 1, 64):
        c.text(x + 33, y + 32, row["item_name"][:1], 28, BAR, True, "mm")


def _bar(c, x, y, n, limit, active):
    x += 501
    total = COLUMN - 516
    filled = min(total, max(114, round(total * n / limit)))
    c.box(x, y - 25, total, 51, TRACK, 8)
    c.box(x, y - 25, filled, 51, GOLD if active else BAR, 8)
    if filled < total - 8:
        c.box(x + filled - 10, y - 25, 10, 51, GOLD if active else BAR, 0)
    c.text(x + 29, y, f"{n} 抽", 26, INK if active else WHITE, True, limit=filled - 32)


def _line(c, x, y, pool, tag, data):
    if tag == "free":
        for i in range(x + 20, x + COLUMN - 20, 10):
            c.d.line((i, y - 48, i + 5, y - 48), fill="#d7dfe5")
        count = len(data)
        rare = [r for r in data if r["rarity"] == 6]
        c.box(x + 30, y - 29, 66, 66, "#edf1f3", 13)
        c.text(x + 63, y - 12, "免费", 16, MUTED, True, "mm")
        c.text(x + 63, y + 14, f"×{count}", 22, INK, True, "mm")
        label = "免费十连" if count == 10 else f"免费 {count} 抽"
        names = "、".join(r["item_name"] for r in rare)
        c.text(x + 117, y - 15, label + " · " + (names or "未出六星"), 25, INK, True, limit=980)
        when = date(data[-1]["gacha_ts"], "%Y-%m-%d")
        unlock = "  ·  累计 30 抽解锁" if pool.kind == "Special" and count == 10 else ""
        c.text(x + 117, y + 23, when + unlock + "  ·  不计保底", 22, SOFT)
        for i, row in enumerate(rare[:3]):
            _portrait(c, row, x + COLUMN - 118 - i * 74, y - 33)
        if not rare:
            c.badge(x + COLUMN - 161, y, label, "#edf1f3", MUTED, 19, 145, 32)
        return
    limit = 40 if pool.weapon else 80
    if tag == "now":
        c.box(x + 16, y - 33, 66, 66, "#edf1f3", 13, "#d8dfe3")
        c.text(x + 49, y, "至今", 21, MUTED, True, "mm")
        c.text(x + 98, y - 18, "当前累计", 26, INK, True)
        c.text(
            x + 98, y + 18, "距最近六星" if not pool.shared_unknown else "免费标记不全", 21, SOFT
        )
        _bar(c, x, y, pool.tail, limit, True)
    else:
        item = data.item
        _portrait(c, item, x + 16, y - 33)
        name = item["item_name"]
        c.text(x + 98, y - 18, name, 26, INK, True, limit=313)
        if data.up is False:
            w = min(313, int(c.d.textlength(name, font=_font(26, True))))
            c.badge(x + 110 + w, y - 17, "歪", RED, WHITE, 19, 52, 30)
        when = date(item["gacha_ts"], "%Y-%m-%d")
        c.text(x + 98, y + 18, f"第{data.position}抽  ·  {when}", 21, SOFT)
        _bar(c, x, y, data.gap, limit, False)


def _block(c, x, y, block):
    p = block.pool
    _panel(c, x, y, COLUMN, block.height, 19)
    left = x + _banner(c, p, x, y)
    if p.current and block.first:
        c.d.ellipse((left, y + 29, left + 12, y + 41), fill=GOLD)
        c.text(left + 22, y + 34, "最近抽取", 21, MUTED, True)
        dy = 72
    else:
        dy = 54
    c.text(
        left,
        y + dy,
        p.name + ("" if block.first else "  ·  续"),
        28,
        INK,
        True,
        limit=x + COLUMN - left - 366,
    )
    hint = ""
    if p.weapon:
        hint = (
            "常驻" if "constant" in p.pid else "重构" if p.pid.startswith("rerun") else "限时"
        ) + "申领  ·  "
    c.text(left, y + dy + 38, hint + date(p.latest, "%Y-%m-%d"), 21, SOFT)
    right = x + COLUMN - 22
    c.text(right, y + 39, f"{p.total:,}", 42, INK, True, "rm")
    c.text(right, y + 79, _breakdown(totals([p])), 21, SOFT, anchor="rm", limit=383)
    c.text(
        right,
        y + 108,
        f"垫抽 {p.tail}" if not p.shared_unknown else "垫抽待确认",
        20,
        SOFT,
        anchor="rm",
    )
    y += 145
    fields = p.progress() if block.first else []
    if fields:
        _strip(c, x, y, fields)
        y += 122
    if not block.rows:
        c.text(x + 20, y + 54, "本地记录中暂无六星", 21, SOFT)
    for tag, data in block.rows:
        _line(c, x, y + 53, p, tag, data)
        y += 94


def _columns(groups):
    left = _pages(
        [
            (
                "特许寻访",
                "角色池  ·  特许间共享 80 抽保底",
                [p for p in groups if p.kind == "Special"],
            ),
            (
                "重构寻访",
                "角色池  ·  重构间共享 80 抽保底",
                [p for p in groups if p.kind == "Rerun"],
            ),
            (
                "其他寻访",
                "角色池  ·  各池独立统计",
                [p for p in groups if p.kind not in ("Special", "Weapon", "Rerun")],
            ),
        ]
    )
    right = _pages([("武器申领", "武器池  ·  限时 / 重构 / 常驻", [p for p in groups if p.weapon])])
    return left, right


async def analysis(art, role, rows, query, page, note, failed, catalog, synced_at):
    rules = (
        await catalog.gacha_pools(rows)
        if catalog
        and any(
            r.get("pool_id") not in ("standard", "beginner", None)
            or (r.get("rarity") == 6 and not r.get("item_id"))
            for r in rows
        )
        else {}
    )
    groups, visible = await asyncio.to_thread(pools, rows, rules, query)
    columns = await asyncio.to_thread(_columns, groups)
    pages = max(map(len, columns))
    if not 1 <= page <= pages:
        raise Notice(f"共 {pages} 页，请选择有效页码。")
    blocks = [col[page - 1] if page <= len(col) else [] for col in columns]
    images, covers = set(), set()
    bottom = TOP + 308
    for col in blocks:
        for entry in col:
            if len(entry) != 2:
                continue
            y, block = entry
            bottom = max(bottom, y + block.height)
            cover, tab, _ = _art(block.pool)
            if cover:
                covers.add(cover)
                images.add(cover)
            if tab:
                images.add(tab)
            for label, data in block.rows:
                if label == "six":
                    images.add(icon(data.item))
                if label == "free":
                    images.update(icon(r) for r in data if r["rarity"] == 6)
    assets = await art.collect(sorted(images - {""}), covers)
    imported = sum(bool(r.get("_imported")) for r in visible)
    gifts = sum(r["kind"].startswith("gift_") for r in visible)
    info = [note]
    if imported:
        info.append(f"含个人导入 {imported} 条（未验证）")
    if gifts:
        info.append(f"赠礼 {gifts} 条")
    if failed:
        info.append("未更新 " + "、".join(failed))

    def draw():
        c = Canvas(WIDTH, bottom + 101, assets, grid=60)
        _head(c, role, synced_at, failed, query)
        _overview(c, groups)
        for i, col in enumerate(blocks):
            x = 45 + 1406 * i
            if not col and pages == 1:
                _section(
                    c, x, TOP, "武器申领" if i else "角色寻访", "武器池" if i else "角色池", []
                )
                _panel(c, x, TOP + 114, COLUMN, 180)
                c.text(x + 692, TOP + 202, "暂无匹配记录", 28, MUTED, anchor="mm")
            for y, *part in col:
                if len(part) == 1:
                    _block(c, x, y, part[0])
                else:
                    _section(c, x, y, *part)
        c.text(
            54,
            bottom + 34,
            "  ·  ".join(info),
            22,
            "#9e5f1e" if imported or failed else MUTED,
            limit=2230,
        )
        c.text(54, bottom + 69, "保底按本地可见记录估算，缺少早期记录时可能有偏差", 21, SOFT)
        c.text(WIDTH - 54, bottom + 69, "免费抽取单列，不计入保底", 21, SOFT, anchor="rm")
        if pages > 1:
            c.text(WIDTH - 54, bottom + 34, f"第 {page} / {pages} 页", 23, MUTED, True, "rm")
        return c.png()

    return await asyncio.to_thread(draw)
