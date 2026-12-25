"""终末地卡片的公共布局、指令与公告。"""

from __future__ import annotations

import asyncio
import math
from datetime import datetime

from .api import CN
from .art import CURRENCY_ICONS, item_icon
from .graphics import BLUE, DARK, GOLD, INK, MUTED, PAPER, SOFT, WHITE, Canvas
from .store import Notice

WIDTH = 1600
DARK_BAR = "#41474c"


def show(value):
    if isinstance(value, dict):
        value = value.get("value") or value.get("name")
    return "—" if value is None or value == "" else str(value)


def date(value, fmt="%m-%d %H:%M"):
    ts = int(value or 0)
    if ts > 10**12:
        ts //= 1000
    return datetime.fromtimestamp(ts, CN).strftime(fmt) if ts else "—"


def masked_uid(role):
    return "****" + (role.role[-4:] if len(role.role) > 4 else "")


def identity(role):
    return f"{role.name}  ·  {role.channel or '国服'}  ·  角色编号 {masked_uid(role)}"


def paginate(rows, page, size):
    pages = max(1, math.ceil(len(rows) / size))
    if not 1 <= page <= pages:
        raise Notice(f"共 {pages} 页，请选择有效页码。")
    return rows[(page - 1) * size : page * size], pages


def percent(n, total):
    if n is None or not total or n > total:
        return "—"
    return "100%" if n == total else f"{min(99, round(n * 100 / total))}%"


def header(c, title, subtitle, word, label="", value="", color=GOLD, height=212, source="森空岛"):
    c.box(34, 44, c.w - 68, height - 10, color, 22)
    c.box(34, 34, c.w - 68, height - 9, DARK, 22)
    c.text(c.w - 70, 34 + height - 73, word, 96, "#333435", True, "rm")
    c.text(79, 80, "明日方舟：终末地  /  " + source, 19, "#a4a7aa", True)
    c.text(78, 134, title, 52, WHITE, True, limit=c.w - 485)
    c.text(80, 190, subtitle, 24, "#c1c5c7", limit=c.w - 410)
    c.text(c.w - 82, 84, label, 20, "#b6bbbd", anchor="rm")
    c.text(c.w - 80, 136, value, 65, WHITE, True, "rm", 285)


def section(c, y, title, note="", x=68, right=None):
    right = right or c.w - 68
    end = right - 26 - min(460, len(note) * 21) if note else right
    start = x + min(640, len(title) * 33) + 24
    c.text(x, y, title, 33, INK, True, limit=min(640, end - x - 20))
    if end > start:
        c.d.line((start, y + 2, end, y + 2), fill="#dce2e7", width=2)
    c.text(right, y, note, 21, SOFT, anchor="rm", limit=460)


def footer(c, source="数据来源  森空岛", note="", page=1, pages=1, command=""):
    c.text(44, c.h - 33, source, 18, MUTED, limit=c.w - 640)
    if pages > 1:
        note = f"{page} / {pages}" + (
            f"     下一页  /ef {command} 第{page + 1}页" if page < pages else ""
        )
    c.text(c.w - 44, c.h - 33, note, 18, MUTED, anchor="rm", limit=575)


def metrics(c, y, values, height=126):
    c.box(64, y, c.w - 128, height, PAPER, 15)
    step = (c.w - 128) / len(values)
    for i, (label, value) in enumerate(values):
        x = 64 + round(i * step)
        if i:
            c.d.line((x, y + 4, x, y + height - 5), fill="#dce2e7")
        c.text(x + 24, y + 32, label, 21, MUTED, True, limit=step - 46)
        c.text(x + 23, y + 78, value, 43, INK, True, limit=step - 46)


def guide(page):
    paginate([], page, 1)
    groups = [
        (
            "账号管理",
            "每个 QQ 绑定一个角色",
            [
                ("绑定", "在当前群聊或好友私聊扫码"),
                ("状态  /  解绑", "仅好友私聊，解绑会清除抽卡记录，请先导出"),
            ],
        ),
        (
            "个人数据",
            "绑定后可查询自己的角色",
            [
                ("账号", "全干员配装长图，群聊也显示三种余额"),
                ("日常", "理智、活跃度、每周事务与通行证"),
                ("探索", "分地区查看六类收集进度"),
                ("干员 [名字]", "也可用 武器、装备、技能 加干员名查询"),
                ("养成统计", "累计经验、折金票与材料估算"),
                ("流水 [-d 天数 | -a]", "默认近 30 天，群聊查询会公开自己的余额和收支"),
                ("影拓 [历史 | 主题]", "影拓丰碑关卡、通关时间与队伍"),
                ("回响 [历史 | 赛季]", "战争回响轮换、队伍与荣誉记录"),
                ("奖章 缺章", "未获得、未升满、未镀层"),
                ("档案 收集", "个人总进度与全库分类"),
            ],
        ),
        (
            "抽卡记录",
            "仅查本人 · 文件仅限好友私聊",
            [
                ("抽卡", "同步并生成分析图，免费抽取计入总数，赠礼单列"),
                ("抽卡同步 [--full]", "默认增量同步，--full 重新读取鹰角可查的全部记录"),
                ("抽卡分析 [页码] [--池 名称]", "查看六星间隔和保底估算，例如 --池 特许"),
                ("抽卡记录 [页码] [--池 名称]", "逐条查看获得时间、星级和来源，每页 18 条"),
                ("抽卡导入", "5 分钟内发送 AKEGF 文件，个人记录标为未验证"),
                ("抽卡导出", "导出当前角色全部记录，文件包含完整游戏编号"),
            ],
        ),
        (
            "公共信息",
            "无需绑定",
            [
                ("奖章", "蚀刻章总量和版本新增"),
                ("版本日历", "官网简中日程"),
                ("公告 [订阅 | 取消 | 状态]", "最新公告和链接，群订阅由管理员设置"),
            ],
        ),
    ]
    c = Canvas(1320, 270 + sum(116 + len(rows) * 69 for _, _, rows in groups) + 52, {})
    header(c, "终末地指令手册", "/ef 与 /zmd、/终末地 等价", "指令手册")
    y = 266
    for group, note, rows in groups:
        h = 95 + 69 * len(rows)
        c.panel(y, h)
        section(c, y + 40, group, note)
        for i, (cmd, desc) in enumerate(rows):
            top = y + 76 + i * 69
            c.box(61, top, 1198, 62, PAPER if not i % 2 else WHITE, 8)
            c.text(80, top + 30, "/ef " + cmd, 24, BLUE, True, limit=404)
            c.text(510, top + 30, desc, 24, limit=730)
        y += h + 21
    footer(c, "长图翻页可在指令末尾加 第2页", "/ef 帮助")
    return c.png()


def status(role, waiting=False):
    c = Canvas(1280, 490, {})
    header(
        c,
        "账号绑定",
        identity(role) if role else "终末地 · 国服",
        "账号管理",
        "当前状态",
        "已绑定" if role else ("扫码中" if waiting else "未绑定"),
    )
    c.panel(268, 154)
    c.text(74, 321, "/ef 账号" if role else "/ef 绑定", 32, BLUE, True)
    c.text(
        74,
        373,
        "解绑会删除本地抽卡记录，请先私聊 /ef 抽卡导出。"
        if role
        else "请用本人森空岛客户端扫码，每个 QQ 仅绑定一个角色。",
        24,
        MUTED,
    )
    footer(c, "终末地 · 账号管理", "好友私聊")
    return c.png()


def subscription(enabled):
    c = Canvas(1280, 490, {})
    header(
        c, "公告订阅", "终末地 · 官网公告", "公告", "当前会话", "已订阅" if enabled else "未订阅"
    )
    c.panel(268, 154)
    c.text(74, 321, "/ef 公告 取消" if enabled else "/ef 公告 订阅", 32, BLUE, True)
    c.text(74, 373, "每 10 分钟检查新公告，不补发历史消息。群订阅由管理员设置。", 24, MUTED)
    footer(c, "终末地 · 公告管理", "/ef 公告")
    return c.png()


async def news(art, items):
    images = await art.collect([], [item.get("cover") for item in items])

    def render():
        c = Canvas(1376, 320 + len(items) * 230, images)
        header(c, "终末地公告", "明日方舟 · 终末地官网", "公告")
        for i, item in enumerate(items):
            y = 266 + 230 * i
            c.panel(y, 210)
            if not c.picture(item.get("cover"), 54, y + 17, 345, 176, cover=True):
                c.box(54, y + 17, 345, 176, DARK_BAR)
                c.text(226, y + 105, date(item["displayTime"], "%m / %d"), 41, GOLD, True, "mm")
            c.text(433, y + 50, date(item["displayTime"], "%Y-%m-%d"), 23, BLUE, True)
            title = item["title"]
            c.text(432, y + 106, title[:25], 33, INK, True, limit=867)
            c.text(432, y + 154, title[25:], 30, INK, True, limit=867)
        footer(c, "来源  终末地官网", "原文链接见随图消息")
        return c.png()

    return await asyncio.to_thread(render)


async def ledger(art, role, reports, title, page, command):
    blocks = [
        (report, offset)
        for report in reports
        for offset in range(0, max(1, len(report["changes"])), 18)
    ]
    rows, pages = paginate(blocks, page, 3)
    icons = {code: item_icon(key) for code, key in CURRENCY_ICONS.items()}
    images = await art.collect(icons.values())

    def render():
        heights = [
            258 + math.ceil(len(r["changes"][offset : offset + 18]) / 2) * 56 for r, offset in rows
        ]
        c = Canvas(WIDTH, 315 + sum(heights), images)
        header(c, title, identity(role), "资源流水")
        y = 266
        for (r, offset), h in zip(rows, heights):
            c.panel(y, h - 20)
            c.picture(icons[r["code"]], 65, y + 11, 65)
            c.text(145, y + 44, r["name"], 32, INK, True)
            note = (
                f"自 {date(r['oldest'], '%Y-%m-%d')} 起共 {r['count']} 笔"
                if r["count"]
                else "所选时段无记录"
            )
            c.text(1528, y + 44, note, 22, MUTED, anchor="rm")
            metrics(
                c,
                y + 92,
                [
                    ("余额", show(r["balance"])),
                    ("收入", f"+{r['income']:,}"),
                    ("支出", f"-{r['expense']:,}"),
                    ("净变动", f"{r['income'] - r['expense']:+,}"),
                ],
            )
            for i, (reason, value) in enumerate(r["changes"][offset : offset + 18]):
                x, cy = 85 + i % 2 * 735, y + 250 + i // 2 * 56
                c.text(x, cy, reason, 23, limit=435)
                c.text(
                    x + 663,
                    cy,
                    f"{value:+,}",
                    24,
                    "#b64943" if value < 0 else "#22816c",
                    True,
                    "rm",
                )
            y += h
        footer(c, "数据来源  鹰角客服", "按变动原因汇总", page, pages, command)
        return c.png()

    return await asyncio.to_thread(render)
