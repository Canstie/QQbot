from __future__ import annotations

import asyncio
import time
from collections import Counter
from datetime import timedelta, timezone

import httpx

from qq_personal_bot.weizhu import skland

from .store import Account, Notice, Role

CN = timezone(timedelta(hours=8))
BIND = "https://binding-api-account-prod.hypergryph.com/account/binding/v1"
SUPPORT = "https://customer-service.hypergryph.com"
RECORD = "https://ef-webview.hypergryph.com/api/record/"
CARD = "/api/v1/game/endfield/card/"
EXPIRED = "鹰角授权已失效，请在好友私聊 /ef 解绑 后重新绑定。"
REASONS = {
    "0": "其他",
    "2": "邮件",
    "3": "源石交易所",
    "4": "组合包",
    "5": "月卡购买",
    "6": "源石配给",
    "7": "兑换嵌晶玉",
    "8": "兑换武库配额",
    "9": "恢复理智",
    "10": "干员寻访",
    "11": "寻访结余",
    "12": "通行证",
    "13": "任务",
    "14": "世界探索",
    "15": "副本",
    "16": "活动",
    "17": "提交醚质",
    "18": "行动手册",
    "19": "日常活跃",
    "20": "权限等级",
    "21": "月卡日领",
    "22": "商店兑换",
    "23": "通行证升级",
    "24": "系统奖励",
    "25": "武库交易所",
}


def roles(data: dict) -> list[Role]:
    available = {}
    for app in data.get("list") or []:
        if app.get("appCode") != "endfield":
            continue
        for binding in app.get("bindingList") or []:
            if binding.get("isDelete"):
                continue
            for item in binding.get("roles") or [binding.get("defaultRole") or {}]:
                if not item.get("roleId") or item.get("serverId") is None or item.get("isDelete"):
                    continue
                r = Role(
                    str(binding.get("uid") or ""),
                    str(item["roleId"]),
                    str(item["serverId"]),
                    str(
                        item.get("nickname")
                        or item.get("nickName")
                        or binding.get("nickName")
                        or "管理员"
                    ),
                    str(binding.get("channelName") or item.get("serverName") or "国服"),
                )
                available[r.uid, r.role, r.server] = r
    return list(available.values())


class Client:
    def __init__(self, proxy: str):
        self.proxy = proxy
        self.http = httpx.AsyncClient(
            proxy=proxy or None, trust_env=False, timeout=20, headers={"User-Agent": skland.WEB_UA}
        )
        self.sessions = {}

    async def close(self):
        self.sessions.clear()
        await self.http.aclose()

    def drop(self, revision):
        self.sessions.pop(revision, None)

    async def _login(self, token):
        try:
            auth = await skland.authorize(token, self.proxy)
        except skland.SklandError:
            raise Notice("森空岛授权失败，请稍后重试或重新扫码绑定。") from None
        cred = auth["cred"]
        resp = await self.http.get(skland.ZONAI + "/web/v1/auth/refresh", headers={"cred": cred})
        resp.raise_for_status()
        payload = resp.json()
        key = (payload.get("data") or {}).get("token")
        if not key:
            raise Notice("森空岛签名刷新失败，请稍后再试。")
        return cred, key, int(payload.get("timestamp") or time.time()) - int(time.time())

    async def _get(self, token, revision, path, params):
        query = str(httpx.QueryParams(params))
        for attempt in range(2):
            now = time.monotonic()
            self.sessions = {k: v for k, v in self.sessions.items() if v[0] > now}
            if revision not in self.sessions:
                session = await self._login(token)
                if revision:
                    self.sessions[revision] = now + 240, session
            else:
                session = self.sessions[revision][1]
            cred, key, delta = session
            headers = skland.build_sign(
                key, path, query, cred, web_timestamp=int(time.time()) + delta
            )
            headers["Accept-Language"] = "zh-CN,zh;q=0.9"
            resp = await self.http.get(skland.ZONAI + path, params=params, headers=headers)
            payload = {} if resp.status_code == 401 else resp.json()
            if resp.status_code == 401 or payload.get("code") in skland.AUTH_CODES:
                self.drop(revision)
                if attempt:
                    raise Notice("森空岛未接受本次授权，请检查时间或重新绑定。")
                continue
            resp.raise_for_status()
            if payload.get("code") != 0 or not isinstance(payload.get("data"), dict):
                raise Notice("森空岛暂时无法提供数据，请检查游戏角色授权或稍后重试。")
            return payload["data"]

    async def discover(self, token):
        return roles(await self._get(token, None, "/api/v1/game/player/binding", {}))

    async def card(self, account: Account, endpoint="detail"):
        params = {"roleId": account.role.role, "serverId": account.role.server}
        data = await self._get(account.token, account.revision, CARD + endpoint, params)
        key = {"detail": "detail", "indie-hard": "indieHard", "war-echoes": "warEchoes"}[endpoint]
        if not isinstance(data.get(key), dict) or not data[key]:
            raise Notice("森空岛暂未返回可展示的记录。")
        return data[key]

    async def _post(self, url, body, headers=None):
        response = await self.http.post(url, json=body, headers=headers)
        if response.status_code in (401, 403):
            raise Notice(EXPIRED)
        response.raise_for_status()
        payload = response.json()
        if payload.get("status", payload.get("code", 0)) not in (0, "0") or not isinstance(
            payload.get("data"), dict
        ):
            raise Notice("鹰角暂未提供记录，请检查授权或稍后重试。")
        return payload["data"]

    async def role_token(self, account: Account):
        if not account.role.uid:
            raise Notice("缺少鹰角绑定编号，暂时无法查询记录。")
        oauth = await self._post(
            skland.PASSPORT + "/user/oauth2/v2/grant",
            {"appCode": "be36d44aa36bfb5b", "token": account.token, "type": 1},
        )
        if not oauth.get("token"):
            raise Notice(EXPIRED)
        result = await self._post(
            BIND + "/u8_token_by_uid", {"token": oauth["token"], "uid": account.role.uid}
        )
        role_token = result.get("token") or result.get("u8Token") or result.get("u8_token")
        if not role_token:
            raise Notice(EXPIRED)
        return role_token

    async def gacha_page(self, token, server, pool, cursor):
        weapon = pool == "Weapon"
        params = {"token": token, "server_id": server, "lang": "zh-cn"}
        if not weapon:
            params["pool_type"] = "E_CharacterGachaPoolType_" + pool
        if cursor:
            params["seq_id"] = cursor
        response = await self.http.get(RECORD + ("weapon" if weapon else "char"), params=params)
        if response.status_code in (401, 403):
            raise Notice(EXPIRED)
        response.raise_for_status()
        payload = response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict) or payload.get("code", payload.get("status", 0)) not in (
            0,
            "0",
        ):
            raise Notice("鹰角暂未提供寻访记录，请稍后重试。")
        if not isinstance(data.get("list"), list) or not isinstance(data.get("hasMore"), bool):
            raise Notice("鹰角寻访记录格式有变化，本次未更新该类卡池。")
        return data["list"], data["hasMore"]

    async def _currency_headers(self, account: Account):
        role_token = await self.role_token(account)
        return {
            "x-account-token": account.token,
            "x-role-token": role_token,
            "x-role-server-id": account.role.server,
            "x-hg-language": "zh-cn",
            "Origin": SUPPORT,
            "Referer": SUPPORT + "/app/endfield/gamelogs/2",
        }

    async def _currency_page(self, headers, body):
        return await self._post(
            SUPPORT + "/api/center/open/v1/endfield/game_logs/currency", body, headers
        )

    async def balances(self, account: Account) -> dict[int, int]:
        """只读各币种最新一笔的余额，返回缺项时仍然展示角色卡。"""

        async def latest(code):
            data = await self._currency_page(
                headers, {"currencyType": code, "changeType": 0, "limit": 1}
            )
            items = data.get("list") or []
            if items and items[0].get("after") is not None:
                return int(items[0]["after"])
            return None

        try:
            async with asyncio.timeout(8):
                headers = await self._currency_headers(account)
                values = await asyncio.gather(
                    *(latest(c) for c in (1, 2, 3)), return_exceptions=True
                )
        except (httpx.HTTPError, Notice, ValueError, TimeoutError):
            return {}
        return {c: value for c, value in enumerate(values, 1) if isinstance(value, int)}

    async def currency(self, account: Account, days: int | None):
        headers = await self._currency_headers(account)
        cutoff = time.time() - days * 86400 if days else 0
        reports = []
        for code, name in enumerate(("源石", "嵌晶玉", "武库配额"), 1):
            reports.append(await self._currency_type(headers, code, name, cutoff))
        return reports

    async def _currency_type(self, headers, code, name, cutoff):
        body = {"currencyType": code, "changeType": 0, "limit": 100}
        seen = set()
        changes = Counter()
        balance = None
        oldest = None
        income = expense = 0
        for _ in range(100):
            data = await self._currency_page(headers, body)
            rows = data.get("list")
            if not isinstance(rows, list):
                raise Notice("流水数据格式有变化，暂时无法统计。")
            if not rows:
                break
            if balance is None:
                balance = rows[0].get("after")
            for item in rows:
                stamp = int(item["changeTime"])
                if stamp > 10**12:
                    stamp //= 1000
                if stamp < cutoff or item["seqId"] in seen:
                    continue
                seen.add(item["seqId"])
                oldest = stamp
                value = abs(int(item["changeNum"]))
                if int(item["changeType"]) == 2:
                    expense += value
                    value = -value
                else:
                    income += value
                reason = str(item.get("changeReason") or "未知")
                changes[reason] += value
            more = data.get("hasNext")
            if stamp < cutoff or not (data.get("hasMore") if more is None else more):
                break
            cursor = int(rows[-1]["seqId"])
            if not cursor or cursor == body.get("seqId"):
                raise Notice("流水分页中断，请缩小天数后重试。")
            body["seqId"] = cursor
            await asyncio.sleep(0.25)
        else:
            raise Notice("流水过多，请使用 /ef 流水 -d 7 缩小时间范围。")
        return {
            "code": code,
            "name": name,
            "balance": balance,
            "income": income,
            "expense": expense,
            "oldest": oldest,
            "count": len(seen),
            "changes": [
                (REASONS.get(r, "原因 " + r), v)
                for r, v in sorted(changes.items(), key=lambda x: -abs(x[1]))
            ],
        }
