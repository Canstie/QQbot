import asyncio
import importlib
import json
import time
from io import BytesIO
from unittest.mock import AsyncMock, Mock

import httpx
import nonebot
import pytest
import pytest_asyncio
from nonebot.adapters.onebot.v11 import GroupMessageEvent, Message, PrivateMessageEvent
from nonebot.rule import TrieRule
from PIL import Image

from qq_personal_bot.endfield import api, catalog, official, views
from qq_personal_bot.endfield.service import Service, days_for, parse
from qq_personal_bot.endfield.store import Account, Notice, Role, Store
from qq_personal_bot.settings import AppSettings
from qq_personal_bot.weizhu import skland
from qq_personal_bot.weizhu.store import Chat

nonebot.init()
plugin = importlib.import_module("qq_personal_bot.plugins.endfield")
DM = Chat(10, 23)
GROUP = Chat(10, 23, 56)
ROLE = Role("654321", "12345678", "1", "测试员", "官服")
TOKEN = "mock-account-secret"
ACCOUNT = Account(ROLE, TOKEN)
CHAR = {
    "charData": {"name": "陈千语", "id": "a", "skills": [{"id": "skill", "name": "归燕"}]},
    "userSkills": {"skill": {"level": 3}},
    "level": 40,
    "evolvePhase": 1,
    "weapon": {"weaponData": {"name": "长剑", "id": "sword"}, "level": 20},
    "bodyEquip": {"equipData": {"name": "护甲"}},
}
DETAIL = {
    "base": {"level": 60, "docNum": 7},
    "dungeon": {"curStamina": 0, "maxStamina": 240},
    "chars": [CHAR],
    "dailyMission": {"dailyActivation": 80, "maxDailyActivation": 100},
    "weeklyMission": {"score": 5, "total": 10},
    "bpSystem": {"curLevel": 3, "maxLevel": 50},
    "domain": [
        {
            "name": "武陵",
            "levels": [
                {
                    "levelId": "lv",
                    "name": "试验园区",
                    "trstarCount": {"count": 0, "total": 3},
                    "trchestCount": {"total": 20},
                }
            ],
            "collections": [{"levelId": "lv", "trchestCount": 5}],
        }
    ],
}


@pytest_asyncio.fixture
async def svc(tmp_path):
    obj = Service(
        AppSettings(db_path=tmp_path / "main.db", admins=()), AsyncMock(), lambda chat: True
    )
    yield obj
    await obj.stop()


def test_store_encrypted_unique_reload_unbind(tmp_path):
    db = Store(tmp_path)
    db.bind(DM, ACCOUNT)
    assert db.get(GROUP) == ACCOUNT
    assert db.get(Chat(10, 99)) is None
    with pytest.raises(Notice):
        db.bind(DM, Account(ROLE, "second"))
    assert TOKEN.encode() not in db.path.read_bytes()
    assert TOKEN not in repr(ACCOUNT)
    assert Store(tmp_path).get(DM) == ACCOUNT
    with db.db() as con:
        con.execute("UPDATE accounts SET qq=99")
    with pytest.raises(Notice):
        db.get(Chat(10, 99))
    assert db.unbind(Chat(10, 99))


@pytest.mark.asyncio
@pytest.mark.parametrize("private", [True, False], ids=["friend", "group"])
async def test_onebot_login_and_query(svc, monkeypatch, private):
    paths = []

    def upstream(req):
        path = req.url.path
        paths.append(path)
        if path.startswith("/api/v1/game"):
            assert req.headers["cred"] == "cred"
            assert req.headers["sign"] and req.headers["platform"] == "3"
            assert "sk-game-role" not in req.headers
        if path.endswith("/detail"):
            assert dict(req.url.params) == {"roleId": ROLE.role, "serverId": ROLE.server}
        data = {
            "/general/v1/gen_scan/login": {"scanId": "id"},
            "/general/v1/scan_status": {"scanCode": "code"},
            "/user/auth/v1/token_by_scan_code": {"token": TOKEN},
            "/user/oauth2/v2/grant": {"code": "grant"},
            "/api/v1/user/auth/generate_cred_by_code": {"cred": "cred"},
            "/web/v1/auth/refresh": {"token": "salt"},
            "/api/v1/game/player/binding": {
                "list": [
                    {"appCode": "arknights", "bindingList": [{"uid": "wrong"}]},
                    {
                        "appCode": "endfield",
                        "bindingList": [
                            {
                                "uid": ROLE.uid,
                                "channelName": ROLE.channel,
                                "roles": [
                                    {"roleId": ROLE.role, "serverId": 1, "nickname": ROLE.name}
                                ],
                            }
                        ],
                    },
                ]
            },
            api.CARD + "detail": {"detail": DETAIL},
        }[path]
        return httpx.Response(200, json={"code": 0, "status": 0, "data": data})

    def mock_client(_):
        return httpx.AsyncClient(transport=httpx.MockTransport(upstream))

    monkeypatch.setattr(skland, "_make_client", mock_client)
    await svc.client.http.aclose()
    svc.client.http = mock_client("")
    policy = Mock()
    policy.get_mode.return_value = "allowlist"
    policy.is_feature_enabled.return_value = True
    policy.is_group_enabled.return_value = True
    engine = Mock()
    engine.rate_limiter.allow.return_value = True, "ok"
    bot = Mock()
    bot.send_group_msg = AsyncMock(return_value={"message_id": 5})
    bot.send_private_msg = AsyncMock(return_value={"message_id": 7})
    monkeypatch.setattr(plugin, "get_store", lambda: policy)
    monkeypatch.setattr(plugin, "get_policy_engine", lambda: engine)
    monkeypatch.setattr(plugin, "get_settings", lambda: Mock(admins=()))
    monkeypatch.setattr(plugin, "get_bot", lambda _: bot)
    monkeypatch.setattr(plugin, "service", lambda: svc)
    svc.send = plugin.send
    svc.allowed = plugin.allowed

    async def run(cmd, private=False):
        attrs = {
            "time": 1,
            "self_id": 10,
            "post_type": "message",
            "user_id": 23,
            "message_id": 10,
            "message": Message(cmd),
            "raw_message": cmd,
            "font": 0,
            "sender": {"user_id": 23},
        }
        ev = (
            PrivateMessageEvent(**attrs, message_type="private", sub_type="friend")
            if private
            else GroupMessageEvent(**attrs, message_type="group", sub_type="normal", group_id=56)
        )
        state = {}
        TrieRule.get_value(bot, ev, state)
        assert await plugin.endfield.check_rule(bot, ev, state)
        await plugin.endfield().run(bot, ev, state)

    await run("/终末地 绑定" if private else "/ef 绑定", private)
    await svc.logins[DM.owner]
    assert svc.db.get(DM).role == ROLE
    route = bot.send_private_msg if private else bot.send_group_msg
    other = bot.send_group_msg if private else bot.send_private_msg
    other.assert_not_awaited()
    qr, result = [call.kwargs for call in route.await_args_list]
    for reply in (qr, result):
        assert reply["user_id" if private else "group_id"] == (
            DM.user_id if private else GROUP.group_id
        )
        assert f"QQ {DM.user_id}" in reply["message"].extract_plain_text()
        assert TOKEN not in str(reply)
    assert qr["message"][1].type == "image"
    assert qr["message"][1].data["file"].startswith("base64://iVBOR")
    assert ROLE.name in result["message"].extract_plain_text()
    bot.send_group_msg.reset_mock()
    await run("/ef 账号")
    await run("/zmd 日常")
    assert paths.count(api.CARD + "detail") == 2
    assert bot.send_group_msg.await_count == 2
    assert bot.send_group_msg.await_args.kwargs["message"][0].type == "image"
    policy.is_group_enabled.return_value = False
    await run("/ef 日常")
    await run("/ef 绑定")
    assert bot.send_group_msg.await_count == 2
    policy.is_feature_enabled.return_value = False
    await run("/ef 解绑", True)
    assert svc.db.get(DM)
    policy.is_feature_enabled.return_value = True
    await run("/ef 解绑", True)
    assert svc.db.get(DM) is None


@pytest.mark.asyncio
async def test_single_role_selection_cancel_private_and_redaction(svc, monkeypatch):
    for cmd in ("解绑", "流水", "状态"):
        await svc.handle(GROUP, cmd)
        assert "私聊" in svc.send.await_args.args[1]
    assert not svc.logins
    monkeypatch.setattr(skland, "qr_start", AsyncMock(return_value={"url": "qr", "scan_id": "id"}))
    monkeypatch.setattr(skland, "qr_poll", AsyncMock(return_value="scan-code"))
    monkeypatch.setattr(skland, "exchange_scan", AsyncMock(return_value=TOKEN))
    svc.client.discover = AsyncMock(return_value=[Role("a", "123", "2", "其他", "国服"), ROLE])
    await svc.handle(DM, "绑定")
    task = svc.logins[DM.owner]
    await asyncio.sleep(0)
    assert svc.choices and not svc.db.get(DM)
    await svc.handle(DM, "选择 3")
    assert not svc.db.get(DM)
    await svc.handle(DM, "选择 2")
    await task
    assert svc.db.get(DM).role == ROLE
    await svc.handle(DM, "绑定")
    assert not svc.logins
    await svc.handle(DM, "解绑")
    await svc.handle(DM, "绑定")
    await asyncio.sleep(0)
    await svc.handle(DM, "解绑")
    assert not svc.choices and not svc.logins and not svc.db.get(DM)
    svc.client.discover = AsyncMock(side_effect=ValueError(TOKEN))
    await svc.handle(DM, "绑定")
    await svc.logins[DM.owner]
    assert TOKEN not in str(svc.send.await_args_list)


@pytest.mark.asyncio
async def test_group_selection_scoped_to_initiator_and_original_chat(svc, monkeypatch):
    monkeypatch.setattr(skland, "qr_start", AsyncMock(return_value={"url": "qr", "scan_id": "id"}))
    monkeypatch.setattr(skland, "qr_poll", AsyncMock(return_value="scan-code"))
    monkeypatch.setattr(skland, "exchange_scan", AsyncMock(return_value=TOKEN))
    svc.client.discover = AsyncMock(return_value=[Role("a", "123", "2", "其他", "国服"), ROLE])
    await svc.handle(GROUP, "绑定")
    task = svc.logins[GROUP.owner]
    await asyncio.sleep(0)
    prompt = svc.send.await_args.args[1]
    assert ROLE.name in prompt and ROLE.role[-4:] not in prompt
    for wrong in (DM, Chat(10, 23, 99), Chat(10, 24, 56)):
        await svc.handle(wrong, "选择 1")
        assert not svc.choices[GROUP][1].done()
    await svc.handle(GROUP, "选择 2")
    await task
    assert not svc.choices and svc.db.get(DM).role == ROLE
    assert svc.send.await_args.args[0] == GROUP
    assert not svc.db.get(Chat(10, 24, 56))


@pytest.mark.asyncio
async def test_group_disabled_during_scan(svc, monkeypatch):
    async def disable(*args):
        svc.allowed = lambda chat: False
        return "scan-code"

    monkeypatch.setattr(skland, "qr_start", AsyncMock(return_value={"url": "qr", "scan_id": "id"}))
    monkeypatch.setattr(skland, "qr_poll", disable)
    monkeypatch.setattr(skland, "exchange_scan", AsyncMock())
    await svc.handle(GROUP, "绑定")
    await svc.logins[GROUP.owner]
    skland.exchange_scan.assert_not_awaited()
    assert svc.db.get(DM) is None and not svc.logins
    svc.send.assert_awaited_once()


@pytest.mark.asyncio
async def test_unbound_in_flight(svc):
    svc.db.bind(DM, ACCOUNT)

    async def fetch(acc):
        svc.db.unbind(DM)
        svc.db.bind(DM, Account(ROLE, "different-token"))
        return DETAIL

    svc.client.card = fetch
    await svc.handle(GROUP, "日常")
    svc.send.assert_not_awaited()


@pytest.mark.asyncio
async def test_currency_uses_binding_uid_date_filter_and_cursor(svc):
    calls = []

    def respond(req):
        body = json.loads(req.content)
        calls.append(body)
        if req.url.path.endswith("grant"):
            assert body["type"] == 1
            data = {"token": "oauth"}
        elif req.url.path.endswith("u8_token_by_uid"):
            assert body == {"token": "oauth", "uid": ROLE.uid}
            data = {"token": "role-token"}
        else:
            assert (
                req.headers["x-account-token"] == TOKEN
                and req.headers["x-role-token"] == "role-token"
            )
            assert TOKEN not in str(req.url)
            r = {
                "changeType": 1,
                "changeNum": 12,
                "changeReason": "2",
                "changeTime": int(time.time()),
                "seqId": 42,
                "after": 20,
            }
            if "seqId" not in body:
                data = {"list": [r], "hasNext": True}
            else:
                assert body["seqId"] == 42
                data = {
                    "list": [
                        r,
                        {**r, "changeType": 2, "changeNum": -8, "seqId": 41},
                        {**r, "changeTime": 10, "seqId": 40},
                    ],
                    "hasMore": True,
                }
        return httpx.Response(200, json={"data": data, "status": 0})

    await svc.client.http.aclose()
    svc.client.http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    result = await svc.client.currency(ACCOUNT, 7)
    assert len(calls) == 8
    assert sum("净变动 +4" in line for line in result) == 3
    assert days_for("-d 7") == 7 and days_for("-a") is None
    with pytest.raises(Notice):
        days_for("-d 0")


def test_views_fields_and_pagination():
    assert "80 / 100" in views.daily(DETAIL)[1]
    assert "0 / 240" in views.daily(DETAIL)[0]
    assert "3 / 50" in views.daily(DETAIL)[3]
    assert "5 / 10" in views.daily(DETAIL)[2]
    lines = views.profile("探索", DETAIL)
    assert "储藏箱 5/20" in lines[1] and "塔晶 0/3" in lines[2]
    lines = views.profile("干员", DETAIL, "千语")
    assert all(x in " ".join(lines) for x in ("长剑", "护甲", "归燕", "Lv.3"))
    assert parse("影拓 历史 第2页") == ("影拓", "历史", 2)
    assert parse("缺章") == ("奖章", "缺章", 1)
    assert Image.open(BytesIO(views.render("列表", "玩家", lines * 10, 2, "干员"))).width == 1080
    with pytest.raises(Notice):
        views.render("列表", "玩家", lines, 5, "干员")


@pytest.mark.parametrize("kind", ["影拓", "回响"])
def test_challenge_current_history_named(kind):
    group = {
        "name": "试炼",
        "hardDungeon": {
            "isPass": True,
            "bestRecord": {"passTs": 72, "chars": [{"charId": "a", "level": 90}]},
        },
    }
    challenge = {
        "name": "主题一",
        "stars": 3,
        "weeks": [{"dungeonGroups": [group]}],
        "dungeonGroups": [group],
    }
    payload = {"seasons" if kind == "回响" else "indieHardGroups": [challenge]}
    assert "主题一" in views.challenge(kind, payload, "历史", {})[0]
    for selector in ("", "1", "主题一"):
        result = views.challenge(kind, payload, selector, {"a": "陈千语"})
        assert "陈千语 Lv.90" in result[-1] and "72 秒" in result[-2]


def test_akedata_materials_archive_medals():
    material = {"id": "m", "count": 5}
    step = {"breakStage": 1, "requiredItem": [material]}
    spec = {
        "charBreakCostMap": {"charBreak20": step},
        "talentNodeMap": {"charBreak20": step},
        "skillGroupMap": {"group": {"skillIdList": ["skill"]}},
        "skillLevelUp": [
            {"level": 2, "skillGroupId": "group", "goldCost": 5, "itemBundle": [material]}
        ],
    }
    data = {
        "I18nTextTable_CN": {"1": "稀有材料"},
        "CharGrowthTable": {"a": spec},
        "CharLevelUpTable": {"1": {"exp": 30, "gold": 10}},
        "ItemTable": {"m": {"name": {"id": 1}}},
        "WeaponBasicTable": {"sword": {"levelTemplateId": "a", "breakthroughTemplateId": "b"}},
        "WeaponUpgradeTemplateSumTable": {
            "a": {"list": [{"weaponLv": 20, "lvUpExpSum": 50, "lvUpGoldSum": 20}]}
        },
        "WeaponBreakThroughTemplateTable": {"b": {"list": []}},
    }
    rows = catalog.investment(
        data, {"chars": [{**CHAR, "charData": {"id": catalog.alias("a")}, "level": 2}]}
    )
    assert "折金票 35" in rows[0] and "武器经验 50" in rows[1] and "稀有材料   × 10" in rows
    data["AchievementTable"] = {
        "a": {
            "initLevel": 2,
            "canBeUpgraded": True,
            "canBePlated": True,
            "levelInfos": {"2": {}, "3": {}},
        },
        "b": {},
    }
    result = catalog.medals(
        data,
        {
            "achieve": {
                "achieveMedals": [{"achievementData": {"id": catalog.alias("a")}, "level": 1}]
            }
        },
    )
    assert "已有 1 / 2" in result[0] and "未镀层 1" in result[0] and "b" in result
    assert "2 / 3" in result[-2]
    assert (
        len(catalog.archive_ids({f"nar_sm1l1m4_hatman_{n}": {"type": "text"} for n in (1, 2, 3)}))
        == 1
    )


@pytest.mark.asyncio
async def test_subscriptions_separate_retry_restart_and_no_backfill(svc):
    items = {"1": {"cid": 1, "title": "过去", "displayTime": 1}}
    svc.official.news = AsyncMock(return_value=items)
    await svc.handle(GROUP, "公告 订阅")
    assert svc.db.seen(GROUP) is None
    await svc.handle(GROUP, "公告 订阅", True)
    assert svc.db.seen(DM) is None
    svc.send.reset_mock()
    await svc.poll()
    svc.send.assert_not_awaited()
    items["2"] = {"cid": 2, "title": "新版本", "displayTime": 2}
    svc.send.side_effect = RuntimeError("offline")
    await svc.poll()
    assert svc.db.seen(GROUP) == ["1"]
    svc.send.side_effect = None
    await svc.poll()
    assert "新版本" in svc.send.await_args.args[1]
    svc.db = Store(svc.db.path.parent)
    await svc.poll()
    assert svc.send.await_count == 2
    await svc.handle(GROUP, "公告 取消", True)
    assert svc.db.subscribers() == []


def test_calendar_chinese_cdn_only():
    assets = ["zh-cn.png", "title.png", "dates.png", "body.jpg"]
    modules = "".join(
        f',{i}:(e)=>{{src:"{official.CDN}official-v4/_next/static/media/{name}"}}'
        for i, name in enumerate(assets)
    )
    js = (
        modules
        + 'n(0).A.src,"calendar.title":n(1).A.src,"calendar.timeline":n(2).A.src,"calendar.content":n(3).A.src'
    )
    assert official.calendar_urls(js)[-1].endswith("body.jpg")
    with pytest.raises(Notice):
        official.calendar_urls(js.replace(official.CDN, "https://example.invalid/"))


@pytest.mark.asyncio
async def test_session_refresh_and_challenge_apis(svc):
    attempts = []

    def request(req):
        attempts.append(req.url.path)
        if len(attempts) == 1:
            return httpx.Response(401)
        assert dict(req.url.params) == {"serverId": ROLE.server, "roleId": ROLE.role}
        assert req.headers["cred"] == "renewed"
        return httpx.Response(
            200, json={"code": 0, "data": {"indieHard": {"y": 1}, "warEchoes": {"z": 1}}}
        )

    client = svc.client
    await client.http.aclose()
    client.http = httpx.AsyncClient(transport=httpx.MockTransport(request))
    client._login = AsyncMock(side_effect=[("expired", "a", 0), ("renewed", "b", 0)])
    assert await client.card(ACCOUNT, "indie-hard") == {"y": 1}
    assert await client.card(ACCOUNT, "war-echoes") == {"z": 1}
    assert attempts == [api.CARD + "indie-hard", api.CARD + "indie-hard", api.CARD + "war-echoes"]
    assert client._login.await_count == 2


@pytest.mark.asyncio
async def test_public_cache_and_archive_fallback(svc, tmp_path):
    calls = []

    def request(req):
        calls.append(req.url.path)
        assert req.url.host == "data.akedata.wiki"
        assert "cred" not in req.headers and "x-account-token" not in req.headers
        if req.url.path == "/manifest.json":
            result = {
                "latest": "1.7.2@7",
                "versions": [{"id": "1.7.2@7", "tableCfgPath": "public/table"}],
            }
        else:
            result = {"a": {"type": "document"}, "b": {"type": "text"}}
        return httpx.Response(200, json=result)

    async with httpx.AsyncClient(transport=httpx.MockTransport(request)) as client:
        cache = catalog.Catalog(tmp_path / "catalog", client)
        for _ in range(2):
            data = await cache.report("档案", DETAIL)
            assert "已收集 7 篇" in data[1]
        assert calls == ["/manifest.json", "/public/table/PrtsAllItem.json"]
    svc.db.bind(DM, ACCOUNT)
    svc.client.card = AsyncMock(return_value=DETAIL)
    svc.catalog.report = AsyncMock(side_effect=httpx.ConnectError("offline"))
    await svc.handle(GROUP, "档案 收集")
    assert svc.send.await_args.args[2].startswith(b"\x89PNG")
