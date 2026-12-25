from __future__ import annotations

import asyncio
import logging
import re
import time
from io import BytesIO

import httpx
import qrcode

from qq_personal_bot.settings import AppSettings
from qq_personal_bot.weizhu import skland
from qq_personal_bot.weizhu.store import Chat

from . import akegf, challenge, collections, exploration, gacha, gacha_views, roster, views
from .api import Client
from .art import Artwork
from .catalog import Catalog
from .official import Official, article
from .store import Account, Notice, Store

log = logging.getLogger(__name__)
ALIASES = {
    "日常任务": "日常",
    "活跃度": "日常",
    "理智": "日常",
    "通行证": "日常",
    "影拓丰碑": "影拓",
    "战争回响": "回响",
    "资源流水": "流水",
    "缺章": "奖章 缺章",
    "日历": "版本日历",
    "查询": "账号",
    "总览": "账号",
    "档案收集": "档案",
    "养成": "养成统计",
    "收集进度": "探索",
    "地图探索": "探索",
    "账号总览": "账号",
    "帮助": "帮助",
    "help": "帮助",
}
PROFILE = {"账号", "日常", "干员", "武器", "装备", "技能", "探索"}
GACHA = {"抽卡", "抽卡分析", "抽卡记录", "抽卡同步", "抽卡导入", "抽卡导出"}
PERSONAL = PROFILE | GACHA | {"养成统计", "影拓", "回响", "流水", "档案", "奖章"}
PRIVATE = {"解绑", "状态", "抽卡导入", "抽卡导出"}


def parse(raw):
    parts = raw.split()
    page = None
    if parts and (m := re.fullmatch(r"第(\d{1,4})页", parts[-1])):
        page = int(m[1])
        parts.pop()
    cmd = parts.pop(0) if parts else "帮助"
    expanded = ALIASES.get(cmd, cmd).split() + parts
    if len(expanded) > 1 and expanded[0] == "抽卡" and "抽卡" + expanded[1] in GACHA:
        expanded = ["抽卡" + expanded[1], *expanded[2:]]
    kind = expanded[0]
    args = " ".join(expanded[1:])
    # 账号默认输出一张全员长图，显式指定页码时只发该页。
    if page is None and kind != "账号":
        page = 1
    if kind in ("影拓", "回响") and (m := re.fullmatch(r"历史 (\d{1,4})", args)):
        page = int(m[1])
        args = "历史"
    return kind, args, page


def days_for(args):
    if args == "-a":
        return None
    if not args:
        return 30
    match = re.fullmatch(r"(?:-d )?([0-9]{1,4})", args)
    if not match or not 1 <= int(match[1]) <= 3650:
        raise Notice("用法 /ef 流水 -d 7 或 /ef 流水 -a 查看全部可用历史。")
    return int(match[1])


class Service:
    def __init__(self, settings: AppSettings, send, allowed, send_file=None):
        directory = settings.db_path.parent / "endfield"
        self.db = Store(directory)
        self.client = Client(settings.weizhu_proxy_url)
        self.timeout = settings.weizhu_qr_timeout
        self.public = httpx.AsyncClient(
            timeout=25, trust_env=False, headers={"User-Agent": skland.WEB_UA}
        )
        self.art = Artwork(directory / "art", self.public)
        self.catalog = Catalog(directory / "tables", self.public)
        self.official = Official(self.public)
        self.send = send
        self.send_file = send_file
        self.imports = {}
        self.syncing = set()
        self.allowed = allowed
        self.logins = {}
        self.choices = {}
        self.worker = None

    def start(self):
        if not self.worker or self.worker.done():
            self.worker = asyncio.create_task(self._watch())

    async def stop(self):
        tasks = list(self.logins.values())
        if self.worker:
            tasks.append(self.worker)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.choices.clear()
        self.imports.clear()
        await self.client.close()
        await self.public.aclose()

    async def handle(self, chat: Chat, raw: str, admin=False, *, attachment=None):
        if chat.temporary_group or not self.allowed(chat):
            return
        try:
            if attachment is None:
                await self._command(chat, raw, admin)
            elif self.waiting_for_file(chat):
                rev, _ = self.imports.pop(chat.owner)
                account = self.db.get(chat)
                if account and rev == account.revision:
                    await self._gacha(chat, account, "抽卡导入", "", 1, attachment)
            return
        except Notice as exc:
            message = str(exc)
        except (httpx.TimeoutException, TimeoutError):
            message = "终末地请求超时，请稍后重试。"
        except Exception as exc:  # noqa: BLE001 - Never expose request URLs or credentials.
            log.warning("终末地指令失败 (%s)", type(exc).__name__)
            message = "终末地数据暂时不可用，请稍后重试。"
        if self.allowed(chat):
            await self.send(chat, message, None)

    async def _command(self, chat, raw, admin):
        kind, args, page = parse(raw)
        if chat.group_id and kind in PRIVATE:
            raise Notice("请在好友私聊使用 /ef " + kind + "，请勿在群内发送账号凭证。")
        if kind in {"绑定", "选择", "解绑", "状态"}:
            await self._manage(chat, kind, args)
            return
        account = None
        if kind == "帮助":
            image = await asyncio.to_thread(views.guide, page)
        elif kind == "版本日历":
            image = await self.official.calendar()
            if self.allowed(chat):
                await self.send(chat, "终末地 · 官网版本日历", image)
            return
        elif kind == "公告":
            await self._news(chat, args, admin)
            return
        elif kind == "奖章" and not args:
            image = await collections.medals(self.art, None, await self.catalog.report(kind), page)
        elif kind in PERSONAL:
            account = self.db.get(chat)
            if not account:
                raise Notice("尚未绑定终末地角色，请发送 /ef 绑定，用森空岛 App 扫码。")
            if kind in GACHA:
                await self._gacha(chat, account, kind, args, page)
                return
            image = await self._personal(account, kind, args, page)
        else:
            raise Notice("暂不支持该指令，请查看 /ef 帮助。")
        if self.allowed(chat) and (not account or self.db.current(chat, account)):
            await self.send(chat, "", image)

    def waiting_for_file(self, chat):
        if chat.group_id is not None or chat.temporary_group is not None:
            return False
        if self.imports.get(chat.owner, (0, 0))[1] <= time.monotonic():
            self.imports.pop(chat.owner, None)
            return False
        return True

    async def _gacha(self, chat, account, kind, args, page, attachment=None):
        key = chat.owner
        if key in self.syncing:
            raise Notice("该账号的寻访记录正在处理，请稍后再试。")
        if kind == "抽卡导入" and attachment is None:
            if args == "取消":
                self.imports.pop(key, None)
                raise Notice("已取消本次抽卡导入。")
            if args or page != 1:
                raise Notice("请先发送 /ef 抽卡导入，再单独发送 JSON 文件。")
            self.imports[key] = (account.revision, time.monotonic() + 300)
            raise Notice(
                "请在 5 分钟内发送本人 AKEGF 的 JSON 文件（最多 10 MB）。\n"
                "仅导入当前角色，标记为未验证，与鹰角记录合并统计。\n"
                "请勿发送登录凭证。取消请发 /ef 抽卡导入 取消。"
            )
        self.syncing.add(key)
        try:
            rows, synced_at, failed = await asyncio.to_thread(
                self.db.history_snapshot, chat, account
            )
            update = attachment is not None or kind in {"抽卡", "抽卡同步"} or not rows
            if kind == "抽卡导出":
                if args or page != 1:
                    raise Notice("用法 /ef 抽卡导出，将导出当前角色全部本地记录。")
                if not rows:
                    raise Notice("暂无可导出的记录，请先发送 /ef 抽卡。")
                if not self.send_file:
                    raise Notice("当前连接不支持发送文件。")
                parts = await asyncio.to_thread(akegf.files, account.role, rows)
                for i, data in enumerate(parts, 1):
                    if not self.allowed(chat) or not self.db.current(chat, account):
                        return
                    suffix = f"-{i}共{len(parts)}份" if len(parts) > 1 else ""
                    await self.send_file(chat, data, suffix)
                return
            note = "本地记录  ·  更新请发 /ef 抽卡同步"
            if attachment is not None:
                query = ""
                incoming = await asyncio.to_thread(akegf.read, await attachment(), account.role)
                rows, added, _ = await asyncio.to_thread(gacha.merge, rows, incoming)
                note = f"导入 {added} 条  ·  重复 {len(incoming) - added} 条  ·  个人文件未验证"
            else:
                full, query, page = gacha.options(kind, args, page)
                if page < 1:
                    raise Notice("页码从第 1 页开始。")
                if update:
                    incoming, failed = await gacha.sync(self.client, account, rows, full)
                    synced_at = int(time.time())
                    rows, added, verified = await asyncio.to_thread(gacha.merge, rows, incoming)
                    note = (
                        "完整同步" if full else "同步"
                    ) + f"新增 {added} 条  ·  本地共 {len(rows)} 条"
                    if verified:
                        note += f"  ·  鹰角确认 {verified} 条"
            if not self.allowed(chat) or not self.db.current(chat, account):
                return
            if update:
                await asyncio.to_thread(
                    self.db.save_history, chat, account, rows, synced_at, failed
                )
            await self.catalog.localize_draws(rows)
            image = await gacha_views.card(
                self.art,
                account.role,
                rows,
                kind == "抽卡记录",
                query,
                page,
                note,
                failed,
                catalog=self.catalog,
                synced_at=synced_at,
            )
            if self.allowed(chat) and self.db.current(chat, account):
                await self.send(chat, "", image)
        finally:
            self.syncing.discard(key)

    async def _personal(self, account, kind, args, page):
        role = account.role
        if kind == "流水":
            days = days_for(args)
            title = f"资源流水 · {days} 天" if days else "资源流水 · 全部"
            reports = await self.client.currency(account, days)
            return await views.ledger(
                self.art, role, reports, title, page, ("流水 " + args).strip()
            )
        if kind in ("影拓", "回响"):
            endpoint = "indie-hard" if kind == "影拓" else "war-echoes"
            payload = await self.client.card(account, endpoint)
            detail = {}
            if args != "历史":
                try:
                    detail = await self.client.card(account)
                except (httpx.HTTPError, Notice):
                    pass
            await self.catalog.localize(payload, detail)
            return await challenge.card(self.art, role, kind, payload, args, detail, page)
        if (
            (kind == "奖章" and args != "缺章")
            or (kind == "档案" and args not in ("", "收集", "进度"))
            or (kind in {"日常", "账号", "探索", "养成统计"} and args)
        ):
            raise Notice("每个 QQ 仅查询自己的角色，请查看 /ef 帮助。")
        detail = await self.client.card(account)
        if kind not in {"日常", "档案", "奖章"}:
            await self.catalog.localize(detail)
        if kind == "探索":
            return await exploration.explore(self.art, role, detail, page)
        if kind == "日常":
            return await asyncio.to_thread(exploration.daily, role, detail, page)
        if kind in PROFILE:
            return await roster.card(self.art, self.client, account, detail, kind, args, page)
        try:
            report = await self.catalog.report(kind, detail)
        except (httpx.HTTPError, ValueError, KeyError):
            count = (detail.get("base") or {}).get("docNum")
            if kind == "档案" and count is not None:
                report = {"count": count}
            else:
                raise Notice("暂时无法读取 AKEData 公开表，请稍后再试。") from None
        render = {
            "奖章": collections.medals,
            "档案": collections.archive,
            "养成统计": collections.growth,
        }
        return await render[kind](self.art, role, report, page)

    async def _manage(self, chat, kind, args):
        key = chat.owner
        if kind == "解绑":
            if args:
                raise Notice("解除当前唯一绑定请发送 /ef 解绑。")
            self.imports.pop(key, None)
            task = self.logins.get(key)
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                self.logins.pop(key, None)
            try:
                bound = self.db.get(chat)
            except Notice:
                bound = None
            if bound:
                self.client.drop(bound.revision)
            deleted = self.db.unbind(chat)
            raise Notice(
                "已解除终末地绑定并删除本地抽卡记录。"
                if deleted
                else "已取消扫码。"
                if task
                else "当前未绑定终末地角色。"
            )
        current = self.db.get(chat)
        if kind == "状态":
            image = await asyncio.to_thread(
                views.status, current.role if current else None, key in self.logins
            )
            if self.allowed(chat) and (not current or self.db.current(chat, current)):
                await self.send(chat, "", image)
            return
        if current:
            if chat.group_id:
                raise Notice("你已绑定终末地角色，换号请先在好友私聊发送 /ef 解绑。")
            raise Notice(
                f"已绑定 {current.role.name}（{current.role.channel}）。换号请先 /ef 解绑。"
            )
        if kind == "选择":
            choice = self.choices.get(chat)
            if not choice:
                raise Notice("当前会话没有你的待选角色，请在发起绑定的会话中选择。")
            count, future = choice
            if not re.fullmatch(r"[0-9]{1,3}", args) or not 1 <= int(args) <= count:
                raise Notice(f"请发送 /ef 选择 1 到 /ef 选择 {count} 中的一个序号。")
            if not future.done():
                future.set_result(int(args) - 1)
            return
        if args:
            raise Notice("只需发送 /ef 绑定，使用本人森空岛 App 扫码。")
        if key in self.logins:
            raise Notice("绑定进行中，可在好友私聊发送 /ef 解绑 取消。")
        self.logins[key] = asyncio.create_task(self._login(chat))

    async def _login(self, chat):
        try:
            try:
                proxy = self.client.proxy
                scan = await skland.qr_start(proxy)
                if not self.allowed(chat):
                    return
                buf = BytesIO()
                qrcode.make(scan["url"]).save(buf, "PNG")
                async with asyncio.timeout(self.timeout):
                    await self.send(
                        chat,
                        f"终末地绑定 · QQ {chat.user_id} · {self.timeout} 秒内有效\n"
                        "仅限上述 QQ 本人用森空岛 App 扫码，请勿代扫或转发。\n"
                        "扫码后角色将绑定到该 QQ。群内查询账号或流水会公开相应的余额和收支信息。机器人会加密保存鹰角授权。",
                        buf.getvalue(),
                    )
                    while True:
                        try:
                            code = await skland.qr_poll(scan["scan_id"], proxy)
                        except httpx.TransportError:
                            code = ""
                        if code:
                            break
                        await asyncio.sleep(2)
                if not self.allowed(chat):
                    return
                token = await skland.exchange_scan(code, proxy)
                roles = await self.client.discover(token)
                if not roles:
                    raise Notice("未找到终末地角色，请先在森空岛关联国服角色。")
                index = 0
                if not self.allowed(chat):
                    return
                if len(roles) > 1:
                    future = asyncio.get_running_loop().create_future()
                    self.choices[chat] = (len(roles), future)
                    options = [
                        f"{i}. {r.name} · {r.channel}"
                        + ("" if chat.group_id else f" · 角色尾号 {r.role[-4:]}")
                        for i, r in enumerate(roles, 1)
                    ]
                    await self.send(
                        chat,
                        f"QQ {chat.user_id} 请在本会话 120 秒内发送 /ef 选择 序号，仅绑定一个角色。\n"
                        + "\n".join(options),
                        None,
                    )
                    index = await asyncio.wait_for(future, 120)
                if not self.allowed(chat):
                    return
                role = roles[index]
                self.db.bind(chat, Account(role, token))
                result = f"QQ {chat.user_id} 已绑定终末地角色 {role.name}（{role.channel}）。发送 /ef 账号 查看总览。"
            except Notice as exc:
                result = str(exc)
            except TimeoutError:
                result = "绑定超时，请重新发送 /ef 绑定。"
            except Exception as exc:  # noqa: BLE001 - Redact authentication errors.
                log.warning("终末地授权失败 (%s)", type(exc).__name__)
                result = "绑定失败，请检查森空岛授权后重试。"
            if self.allowed(chat):
                await self.send(chat, result, None)
        except Exception as exc:  # noqa: BLE001 - Background login task.
            log.warning("终末地绑定消息发送失败 (%s)", type(exc).__name__)
        finally:
            self.logins.pop(chat.owner, None)
            self.choices.pop(chat, None)

    async def _news(self, chat, args, admin):
        if args in ("订阅", "取消", "退订", "取消订阅"):
            if chat.group_id and not admin:
                raise Notice("群公告订阅仅群主、群管理员和机器人管理员可修改。")
            if args != "订阅":
                self.db.unsubscribe(chat)
                raise Notice("当前会话的终末地公告订阅已取消。")
            items = await self.official.news(refresh=True)
            if self.allowed(chat):
                self.db.subscribe(chat, list(items))
            raise Notice("已订阅终末地官网新公告，每 10 分钟检查一次。")
        if args == "状态":
            image = await asyncio.to_thread(views.subscription, self.db.seen(chat) is not None)
            if self.allowed(chat):
                await self.send(chat, "", image)
            return
        if args and args != "最新":
            raise Notice("/ef 公告 查看最新公告，末尾加 订阅、取消 或 状态 管理本会话推送。")
        items = await self.official.news()
        latest = list(items.values())[:5]
        image = await views.news(self.art, latest)
        if self.allowed(chat):
            await self.send(
                chat, "终末地 · 最新公告\n" + "\n".join(article(item) for item in latest), image
            )

    async def poll(self):
        targets = [c for c in self.db.subscribers() if self.allowed(c)]
        if not targets:
            return
        items = await self.official.news()
        cards = {}
        for chat in targets:
            previous = self.db.seen(chat)
            if previous is None:
                continue
            fresh = [i for i in items if i not in previous]
            for i in reversed(fresh):
                if not self.allowed(chat) or self.db.seen(chat) != previous:
                    break
                try:
                    if i not in cards:
                        cards[i] = await views.news(self.art, [items[i]])
                    if not self.allowed(chat) or self.db.seen(chat) != previous:
                        break
                    await self.send(chat, "终末地 · 官网公告\n" + article(items[i]), cards[i])
                except Exception as exc:  # noqa: BLE001 - Keep unrelated subscribers running.
                    log.warning("终末地公告发送失败 (%s)", type(exc).__name__)
                    break
                delivered = [i, *previous][:120]
                self.db.delivered(chat, delivered, previous)
                previous = delivered

    async def _watch(self):
        while True:
            try:
                await self.poll()
            except Exception as exc:  # noqa: BLE001 - Retry at the next scheduled poll.
                log.warning("终末地公告获取失败 (%s)", type(exc).__name__)
            await asyncio.sleep(600)
