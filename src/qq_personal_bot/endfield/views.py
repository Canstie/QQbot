"""角色卡与挑战记录的视图。"""

from __future__ import annotations

import re
import time
from datetime import datetime
from io import BytesIO

from PIL import Image, ImageDraw

from qq_personal_bot.drawing import wrap_text
from qq_personal_bot.weizhu.renderer import font

from .api import CN
from .store import Notice

HELP = [
    "账号绑定    /ef 绑定    群聊或好友私聊扫码",
    "每个 QQ 限一个角色，/ef 状态 和 /ef 解绑 仅限私聊",
    "个人数据    需绑定，可在已启用的群里查自己",
    "/ef 账号    等级、主线、干员及武器概览",
    "/ef 日常    理智、每日与每周进度、通行证",
    "/ef 探索    各地区六类收集进度",
    "/ef 干员 [名字]    武器、装备、技能也可单查",
    "/ef 养成统计    经验、折金票与材料估算",
    "/ef 流水 [-d 天数 | -a]    默认近 30 天，仅私聊",
    "/ef 影拓 [历史 | 主题]    影拓丰碑",
    "/ef 回响 [历史 | 赛季]    战争回响",
    "/ef 奖章 缺章    未获得、未升满、未镀层",
    "/ef 档案 收集    查看已收集数量",
    "公共信息    无需绑定",
    "/ef 奖章    全库数量和本版本新增",
    "/ef 版本日历    官网简中日程",
    "/ef 公告 [订阅 | 取消 | 状态]    群订阅由管理员设置",
    "/终末地、/zmd 同用，翻页在命令末尾加 第2页",
]


def show(value):
    if isinstance(value, dict):
        value = value.get("value") or value.get("name")
    return "—" if value is None or value == "" else str(value)


def date(value, fmt="%m-%d %H:%M"):
    ts = int(value or 0)
    if ts > 10**12:
        ts //= 1000
    return datetime.fromtimestamp(ts, CN).strftime(fmt) if ts else "—"


def daily(data):
    stamina = data.get("dungeon") or {}
    day = data.get("dailyMission") or {}
    week = data.get("weeklyMission") or {}
    bp = data.get("bpSystem") or {}
    return [
        f"理智    {show(stamina.get('curStamina'))} / {show(stamina.get('maxStamina'))}      预计回满  {date(stamina.get('maxTs'))}",
        f"每日活跃    {show(day.get('dailyActivation'))} / {show(day.get('maxDailyActivation'))}",
        f"每周事务    {show(week.get('score'))} / {show(week.get('total'))}",
        f"通行证    Lv.{show(bp.get('curLevel'))} / {show(bp.get('maxLevel'))}",
        "数据更新    " + date(data.get("currentTs") or (data.get("base") or {}).get("saveTime")),
    ]


def char_name(char):
    return show((char.get("charData") or {}).get("name"))


def character_rows(char, kind):
    info = char.get("charData") or {}
    weapon = char.get("weapon") or {}
    lines = [
        f"{char_name(char)}    Lv.{show(char.get('level'))}    突破 {show(char.get('evolvePhase'))}    潜能 {show(char.get('potentialLevel'))}"
    ]
    if kind in ("干员", "武器"):
        wname = show((weapon.get("weaponData") or {}).get("name"))
        gem = show(((weapon.get("gem") or {}).get("gemData") or {}).get("name"))
        lines.append(
            f"武器    {wname}   Lv.{show(weapon.get('level'))}    精炼 {show(weapon.get('refineLevel'))}    基质 {gem}"
        )
    if kind in ("干员", "装备"):
        slots = ("bodyEquip", "armEquip", "firstAccessory", "secondAccessory")
        equips = [show(((char.get(k) or {}).get("equipData") or {}).get("name")) for k in slots]
        lines.append("装备    " + " · ".join(equips))
    if kind in ("干员", "技能"):
        names = {s.get("id"): s.get("name") for s in info.get("skills") or []}
        skills = []
        for key, item in (char.get("userSkills") or {}).items():
            label = names.get(key) or names.get(item.get("skillId")) or f"技能{len(skills) + 1}"
            skills.append(f"{label} Lv.{show(item.get('level'))}")
        lines.append("技能    " + ("  ·  ".join(skills) or "暂无数据"))
    return lines


def profile(kind, data, keyword=""):
    base = data.get("base") or {}
    chars = sorted(data.get("chars") or [], key=lambda c: int(c.get("level") or 0), reverse=True)
    if kind == "日常":
        return daily(data)
    if kind == "账号":
        mission = base.get("mainMission") or {}
        return [
            f"权限等级 {show(base.get('level'))}    探索等级 {show(base.get('worldLevel'))}",
            "主线    " + show(mission.get("description") if isinstance(mission, dict) else mission),
            f"干员 {show(base.get('charNum'))}    武器 {show(base.get('weaponNum'))}    档案 {show(base.get('docNum'))}",
            *daily(data),
            *[
                f"{char_name(c)}   Lv.{show(c.get('level'))}   潜能 {show(c.get('potentialLevel'))}    "
                + show(((c.get("weapon") or {}).get("weaponData") or {}).get("name"))
                for c in chars
            ],
        ]
    if kind == "探索":
        columns = {
            "trchestCount": "储藏箱",
            "puzzleCount": "醚质",
            "blackboxCount": "工业点数",
            "pieceCount": "维修灵感点",
            "equipTrchestCount": "装备模板箱",
            "trstarCount": "塔晶",
        }
        lines = []
        for area in data.get("domain") or []:
            actual = {
                row["levelId"]: row for row in area.get("collections") or [] if row.get("levelId")
            }
            for level in area.get("levels") or []:
                lines.append(
                    show(area.get("name"))
                    + "    "
                    + show(level.get("name") or level.get("levelId"))
                )
                values = []
                for k, label in columns.items():
                    pair = level.get(k) or {}
                    count = pair.get("count")
                    if count is None:
                        count = actual.get(level.get("levelId"), {}).get(k)
                    values.append(f"{label} {show(count)}/{show(pair.get('total'))}")
                lines += ["    ".join(values[:3]), "    ".join(values[3:])]
        return lines or ["暂无已同步的地区探索记录"]
    matches = [c for c in chars if keyword.casefold() in char_name(c).casefold()]
    if not matches:
        raise Notice("未找到匹配的已拥有干员，请检查干员名称或角色展示设置。")
    return [line for c in matches for line in character_rows(c, kind)]


def _active(section, start, end):
    now = time.time()
    return int(section.get(start) or 0) <= now < int(section.get(end) or 0)


def challenge(kind, data, selector, names):
    war = kind == "回响"
    start, end = ("startTs", "endTs") if war else ("activityStartTs", "activityEndTs")
    sections = sorted(
        data.get("seasons" if war else "indieHardGroups") or [],
        key=lambda x: int(x.get(start) or 0),
        reverse=True,
    )
    if not sections:
        raise Notice("森空岛暂无可展示的挑战记录。")
    if selector == "历史":
        return [
            f"{i}. {show(s.get('name'))}    {date(s.get(start), '%Y-%m-%d')}    "
            + (
                f"{show(s.get('stars'))} 星 · {len(s.get('weeks') or [])} 轮"
                if war
                else f"{len(s.get('dungeonGroups') or [])} 关"
            )
            for i, s in enumerate(sections, 1)
        ] + [f"查看详情    /ef {kind} 序号或名称"]
    if not selector:
        selected = next(
            (s for s in sections if s.get("isInActivity") or _active(s, start, end)), None
        )
        if not selected:
            selected = next(
                (s for s in sections if int(s.get(start) or 0) <= time.time()), sections[0]
            )
    else:
        if selector.isdecimal() and len(selector) <= 4:
            matches = [sections[int(selector) - 1]] if 0 < int(selector) <= len(sections) else []
        else:
            matches = [s for s in sections if selector in str(s.get("name") or "")]
        if len(matches) != 1:
            raise Notice(f"请用 /ef {kind} 历史 查看序号后再查询。")
        selected = matches[0]
    lines = [f"{show(selected.get('name'))}    {date(selected.get(start), '%Y-%m-%d')} 起"]
    if war:
        lines.append(f"赛季总星数    {show(selected.get('stars'))}")
        weeks = sorted(
            selected.get("weeks") or [], key=lambda w: int(w.get("startTs") or 0), reverse=True
        )
    else:
        weeks = [selected]
    for week in weeks:
        if war:
            lines.append(
                f"{show(week.get('name'))}    {date(week.get('startTs'), '%m-%d')}   {show(week.get('stars'))} 星"
            )
        for group in week.get("dungeonGroups") or []:
            for key, label in (
                ("normalDungeon", "普通"),
                ("hardDungeon", "困难" if war else "苦难"),
                ("cruelDungeon", "残酷"),
            ):
                dungeon = group.get(key)
                if not dungeon:
                    continue
                record = dungeon.get("bestRecord") or {}
                status = "已通关" if dungeon.get("isPass") or record else "未通关"
                if record.get("passTs"):
                    status += f"  {record['passTs']} 秒"
                lines.append(
                    f"{show(dungeon.get('name') or group.get('name'))}    {label} · {status}"
                )
                team = [
                    f"{names.get(c.get('charId')) or c.get('name') or '干员'} Lv.{show(c.get('level'))}"
                    for c in record.get("chars") or []
                ]
                if team:
                    lines.append("  /  ".join(team))
    return lines


def render(title, subtitle, lines, page, command):
    """固定宽度卡，按内容高度分页，不裁掉长名称。"""
    scratch = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    body = font(30)
    pages = [[]]
    heights = [0]
    for line in lines:
        clean = re.sub(r"[\r\n\t]", " ", str(line))[:380]
        parts = (clean,) if body.getlength(clean) <= 962 else wrap_text(scratch, clean, body, 962)
        h = 42 * len(parts) + 27
        if heights[-1] + h > 1490:
            pages.append([])
            heights.append(0)
        heights[-1] += h
        pages[-1].append((parts, h))
    if not 1 <= page <= len(pages):
        raise Notice(f"共 {len(pages)} 页，请选择有效页码。")
    height = heights[page - 1] + 280
    image = Image.new("RGB", (1080, height), "#e8ebe8")
    draw = ImageDraw.Draw(image)
    ink = "#18201f"
    yellow = "#f9e34a"
    draw.rectangle((0, 0, 1080, 169), fill=ink)
    draw.rectangle((0, 0, 14, 169), fill=yellow)
    for x in range(835, 1100, 25):
        draw.polygon([(x, 0), (x + 9, 0), (x - 76, 169), (x - 85, 169)], fill="#2e3835")
    draw.text((44, 25), "ENDFIELD    /    终末地", font=font(23, True), fill=yellow)
    draw.text((42, 67), title, font=font(53, True), fill="white")
    draw.text(
        (1038, 104),
        str(subtitle)[:19],
        font=font(28, True),
        anchor="rm",
        fill="#ffffff",
        stroke_width=2,
        stroke_fill=ink,
    )
    y = 190
    for i, (parts, h) in enumerate(pages[page - 1]):
        draw.rectangle((28, y, 1052, y + h - 1), fill="#ffffff" if i % 2 == 0 else "#f5f7f6")
        heading = title == "指令手册" and parts[0].startswith(("账号绑定", "公共信息", "个人数据"))
        if heading:
            draw.rectangle((28, y, 1052, y + h - 1), fill="#d9e2de")
        if not i or heading:
            draw.rectangle((28, y, 36, y + h - 1), fill=yellow)
        for j, part in enumerate(parts):
            draw.text(
                (57, y + 32 + j * 42),
                part,
                anchor="lm",
                font=font(30, True) if heading else body,
                fill=ink,
            )
        y += h
    footer = (
        f"下一页   /ef {command[:22]} 第{page + 1}页"
        if page < len(pages)
        else "明日方舟 · 终末地    /ef 帮助"
    )
    draw.text((40, height - 44), footer, anchor="lm", font=font(24), fill="#475758")
    draw.text(
        (1038, height - 44),
        f"{page:02d} / {len(pages):02d}",
        anchor="rm",
        font=font(25, True),
        fill=ink,
    )
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()
