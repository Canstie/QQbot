import asyncio
import base64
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

from qq_personal_bot.endfield import api, art, catalog, exploration, official, roster, views
from qq_personal_bot.endfield import challenge as battles
from qq_personal_bot.endfield.graphics import Canvas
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
            assert req.headers["Accept-Language"].startswith("zh-CN")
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
            api.CARD + "detail": {"detail": {**DETAIL, "chars": [CHAR] * 36}},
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
    bot.call_api = AsyncMock(return_value={"message_id": 9})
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
    route.reset_mock()
    await run("/ef 账号", private)
    bot.call_api.assert_not_awaited()
    route.assert_awaited_once()
    sent = route.await_args.kwargs
    assert sent["user_id" if private else "group_id"] == (DM.user_id if private else GROUP.group_id)
    (image,) = sent["message"]
    assert image.type == "image"
    raw = base64.b64decode(image.data["file"].removeprefix("base64://"), validate=True)
    assert Image.open(BytesIO(raw)).size == (1824, 5541)
    bot.send_group_msg.reset_mock()
    await run("/zmd 日常")
    assert paths.count(api.CARD + "detail") == 2
    assert bot.send_group_msg.await_count == 1
    assert bot.send_group_msg.await_args.kwargs["message"][0].type == "image"
    policy.is_group_enabled.return_value = False
    await run("/ef 日常")
    await run("/ef 绑定")
    assert bot.send_group_msg.await_count == 1
    policy.is_feature_enabled.return_value = False
    await run("/ef 解绑", True)
    assert svc.db.get(DM)
    policy.is_feature_enabled.return_value = True
    await run("/ef 解绑", True)
    assert svc.db.get(DM) is None


@pytest.mark.asyncio
async def test_single_role_selection_cancel_private_and_redaction(svc, monkeypatch):
    for cmd in ("解绑", "状态"):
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
    assert len(result) == 3
    assert all(
        r["income"] - r["expense"] == 4 and r["count"] == 2 and r["balance"] == 20 for r in result
    )
    assert await svc.client.balances(ACCOUNT) == {1: 20, 2: 20, 3: 20}
    assert all(q["limit"] == 1 for q in calls[-3:])
    assert days_for("-d 7") == 7 and days_for("-a") is None
    with pytest.raises(Notice):
        days_for("-d 0")


def test_views_fields_and_pagination():
    values = roster.stats(DETAIL, {2: 0})
    assert [v for _, v, _ in values] == ["0 / 240", "80 / 100", "5 / 10", "3 / 50", "0", "—", "—"]
    rows = exploration.areas(DETAIL)
    assert rows[0][-1][0] == (5, 20) and rows[0][-1][-1] == (0, 3)
    assert exploration.summary(rows)[1] == "22%"
    op = roster.Operator.read(CHAR)
    assert op.weapon["name"] == "长剑" and op.gear[0]["name"] == "护甲"
    assert op.skills[0][0]["name"] == "归燕" and op.skills[0][1] == 3
    assert parse("影拓 历史 第2页") == ("影拓", "历史", 2)
    assert parse("缺章") == ("奖章", "缺章", 1)
    assert parse("账号") == ("账号", "", None)
    assert parse("总览 第1页") == ("账号", "", 1)
    assert views.paginate([CHAR] * 49, 2, 48) == ([CHAR], 2)
    with pytest.raises(Notice):
        views.paginate(rows, 5, 42)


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
    assert battles.select(kind, payload, "历史") == ([challenge], None)
    for selector in ("", "1", "主题一"):
        assert battles.select(kind, payload, selector)[1] is challenge
    assert battles.progress(challenge) == (1, 1)
    dungeon = battles.best(group)[2]
    assert battles.duration(dungeon) == "01:12"
    assert battles.team(dungeon, {"a": CHAR["charData"]}) == [("陈千语", None, 90)]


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
    assert rows["gold"] == 35 and rows["weapon_exp"] == 50
    assert rows["materials"] == [(10, "稀有材料", art.item_icon("m"))]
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
    assert result["total"] == 2 and result["ranks"] == {2: 1}
    assert result["groups"]["未获得"][0]["name"] == "b"
    assert result["groups"]["未镀层"][0]["name"] == "a"
    assert "2 / 3" in result["groups"]["未升满"][0]["tags"]
    variants = {f"nar_sm1l1m4_hatman_{n}": {"type": "text"} for n in (1, 2, 3)}
    assert len(catalog.archive_groups(variants, {})) == 1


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
    assert svc.send.await_args.args[2].startswith(b"\x89PNG")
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
            assert data["count"] == 7 and sum(data["groups"].values()) == 2
        assert calls == [
            "/manifest.json",
            "/public/table/PrtsAllItem.json",
            "/public/table/PrtsFirstLv.json",
        ]
    svc.db.bind(DM, ACCOUNT)
    svc.client.card = AsyncMock(return_value=DETAIL)
    svc.catalog.report = AsyncMock(side_effect=httpx.ConnectError("offline"))
    await svc.handle(GROUP, "档案 收集")
    assert svc.send.await_args.args[2].startswith(b"\x89PNG")


@pytest.mark.asyncio
async def test_artwork_cache_allowlist_and_fallback(svc, tmp_path):
    requests = []

    def fetch(req):
        assert "cred" not in req.headers and "x-account-token" not in req.headers
        requests.append(req.url.path)
        buf = BytesIO()
        Image.new("RGB", (30, 30), "red").save(buf, "PNG")
        return httpx.Response(200, content=b"broken" if req.url.path == "/bad" else buf.getvalue())

    async with httpx.AsyncClient(transport=httpx.MockTransport(fetch)) as client:
        art_cache = art.Artwork(tmp_path / "icons", client)
        url = "https://bbs.hycdn.cn/icon"
        keys = [
            url,
            url,
            "https://bbs.hycdn.cn/bad",
            None,
            "https://bbs.hycdn.cn.example.com/x",
            "http://127.0.0.1",
            "https://example.net@bbs.hycdn.cn/x",
        ]
        assert list(await art_cache.collect(keys)) == [url]
        assert (await art_cache.collect([url]))[url].getpixel((0, 0))[:3] == (255, 0, 0)
        assert sorted(requests) == ["/bad", "/icon"]
        svc.art = art_cache
        svc.db.bind(DM, ACCOUNT)
        hero = {**CHAR, "charData": {**CHAR["charData"], "avatarSqUrl": url}}
        svc.client.card = AsyncMock(return_value={**DETAIL, "chars": [hero] * 36})
        svc.client.balances = AsyncMock(return_value={1: 1, 2: 100, 3: 0})
        await svc.handle(GROUP, "账号")
        svc.send.assert_awaited_once()
        image = Image.open(BytesIO(svc.send.await_args.args[2]))
        assert image.size == (1824, 5541)
        for i in range(36):
            assert image.getpixel((122, 630 + 135 * i)) == (255, 0, 0)
        svc.client.card.assert_awaited_once_with(ACCOUNT)
        svc.client.balances.assert_awaited_once_with(ACCOUNT)
        await svc.handle(DM, "账号 第4页")
        assert Image.open(BytesIO(svc.send.await_args.args[2])).size == (1824, 1491)
        assert svc.client.balances.await_count == 2
        assert svc.send.await_args.args[0] == DM
        assert ROLE.uid not in views.identity(ROLE) and ROLE.role[-4:] in views.identity(ROLE)
        assert ROLE.role not in views.identity(ROLE)
        await svc.handle(GROUP, "账号 第5页")
        assert "共 4 页" in svc.send.await_args.args[1]
        assert svc.client.balances.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [0, 1, 10, 11, 20, 36, 51])
async def test_account_renders_all_once_in_order(svc, monkeypatch, count):
    heroes = [{**CHAR, "level": i + 1} for i in range(count)]
    detail = {**DETAIL, "chars": heroes}
    svc.art.collect = AsyncMock(return_value={})
    svc.client.balances = AsyncMock(return_value={1: 3})
    drawn = []

    def capture(role, payload, ops, images, balances, total, kind, page, pages, command):
        assert total == count == len(ops)
        assert balances == {1: 3} and payload is detail
        assert page == pages == 1
        drawn.append([op.raw["level"] for op in ops])
        return b"png"

    monkeypatch.setattr(roster, "render", capture)
    result = await roster.card(svc.art, svc.client, ACCOUNT, detail, "账号", "", None)
    assert result == b"png" and len(drawn) == 1
    assert [level for section in drawn for level in section] == list(range(count, 0, -1))
    svc.art.collect.assert_awaited_once()
    svc.client.balances.assert_awaited_once_with(ACCOUNT)


@pytest.mark.asyncio
async def test_card_routes_with_missing_icons(svc):
    svc.db.bind(DM, ACCOUNT)
    svc.art.collect = AsyncMock(return_value={})
    svc.art.regions = AsyncMock(return_value={})
    level = {"isPass": True, "bestRecord": {"passTs": 12, "chars": [{"charId": "a"}]}}
    group = {
        "name": "关卡",
        "star": 3,
        "normalDungeon": level,
        "hardDungeon": level,
        "cruelDungeon": {},
    }
    assert battles.best(group)[0] == "困难"
    ladder = {
        "keyDifficultyLevels": [2],
        "dungeons": [{**level, "difficultyLevel": 2}, {"difficultyLevel": 1}],
    }
    assert battles.checkpoints(battles.tiers(ladder))[0][0] == "Ⅱ"
    theme = {"name": "挑战", "dungeonGroups": [group, ladder]}
    assert battles.progress(theme) == (3, 4)
    season = {"name": "赛季", "weeks": [{"name": "轮换", "dungeonGroups": [group]}]}

    async def card(account, endpoint="detail"):
        return {
            "detail": DETAIL,
            "indie-hard": {"indieHardGroups": [theme]},
            "war-echoes": {"seasons": [season], "achieves": [{"name": "关卡", "star": 2}]},
        }[endpoint]

    svc.client.card = card
    svc.official.news = AsyncMock(
        return_value={"3": {"cid": 3, "title": "新版本", "displayTime": 123}}
    )

    async def report(kind, detail=None):
        if kind == "档案":
            return {"count": 1, "version": "1.0", "groups": {("text", "paper"): 5}}
        if kind == "养成统计":
            return {
                "version": "1.0",
                "gold": 300,
                "exp": 20,
                "weapon_exp": 50,
                "operators": [(300, "测试", "")],
                "materials": [],
                "skipped": 0,
            }
        return {
            "version": "1.0",
            **catalog.medals(
                {"I18nTextTable_CN": {}, "AchievementTable": {"a": {}}},
                {"achieve": {"achieveMedals": []}} if detail else None,
            ),
        }

    svc.catalog.report = report
    for command in (
        "帮助",
        "探索",
        "日常",
        "干员 千语",
        "武器",
        "装备",
        "技能",
        "奖章",
        "缺章",
        "档案 收集",
        "养成统计",
        "回响",
        "回响 历史",
        "影拓",
        "影拓 历史",
        "公告",
        "公告 状态",
    ):
        svc.send.reset_mock()
        await svc.handle(GROUP, command)
        svc.send.assert_awaited_once()
        chat, text, png = svc.send.await_args.args
        assert chat == GROUP and png and Image.open(BytesIO(png)).width >= 1200, (command, text)
        if command == "公告":
            assert "news/3" in text
    await svc.handle(DM, "状态")
    assert svc.send.await_args.args[2].startswith(b"\x89PNG")


@pytest.mark.asyncio
async def test_public_ledger_only_uses_senders_binding(svc):
    svc.db.bind(DM, ACCOUNT)
    svc.art.collect = AsyncMock(return_value={})
    svc.client.currency = AsyncMock(
        return_value=[
            {
                "code": 1,
                "balance": 0,
                "name": "源石",
                "income": 1,
                "expense": 0,
                "oldest": 1,
                "count": 1,
                "changes": [("任务", 1)],
            }
        ]
    )
    await svc.handle(Chat(10, 24, 56), "资源流水")
    assert "尚未绑定" in svc.send.await_args.args[1]
    await svc.handle(GROUP, "流水 @其他成员")
    assert "用法" in svc.send.await_args.args[1]
    svc.client.currency.assert_not_awaited()
    for target, command, days in (
        (GROUP, "流水", 30),
        (GROUP, "资源流水 -a", None),
        (GROUP, "流水 -d 7", 7),
        (DM, "流水 -d 7", 7),
    ):
        await svc.handle(target, command)
        svc.client.currency.assert_awaited_with(ACCOUNT, days)
        chat, text, image = svc.send.await_args.args
        assert chat == target and not text and image.startswith(b"\x89PNG")


@pytest.mark.asyncio
async def test_balance_lookup_partial_failure(svc):
    svc.client._currency_headers = AsyncMock(return_value={})

    async def currency(headers, body):
        if body["currencyType"] == 2:
            raise httpx.ConnectError("offline")
        return {"list": [{"after": 0}]} if body["currencyType"] == 1 else {"list": []}

    svc.client._currency_page = currency
    assert await svc.client.balances(ACCOUNT) == {1: 0}


@pytest.mark.parametrize("level", [9, 10, 11, 12])
def test_skill_mastery_three_hexagons(level):
    canvas = Canvas(100, 125, {})
    roster._skill(canvas, 50, 43, 0, {}, str(level), "#959899")
    centers = [(42, 92), (52, 86), (52, 98)]
    colors = [canvas.image.getpixel(xy) for xy in centers]
    assert sum(min(rgb) > 245 for rgb in colors) == level - 9
    assert sum(max(rgb) < 110 for rgb in colors) == 12 - level


@pytest.mark.asyncio
async def test_english_game_labels_render_in_chinese_before_filtering(svc, monkeypatch):
    vocab = {
        "1": ("Rossi", "洛茜"),
        "2": ("Sweet Deal", "甜美交易"),
        "3": ("Bonekrusha", "碾骨"),
        "4": ("The Endministrator", "管理员"),
        "5": ("Cycle of Wariness Ⅱ", "警觉轮换Ⅱ"),
        "6": ("Season of Wariness", "警觉赛季"),
        "7": ("Glaiver File: Yinglung", "长刃记录：应龙"),
        "8": ("Despot Weaponized", "暴君武装"),
        "9": ("Rossi", "洛溪"),
    }
    tables = {
        "manifest.json": {"latest": "1", "versions": [{"id": "1", "tableCfgPath": "cn"}]},
        "cn/CharGrowthTable.json": {"hero": {"name": {"id": 1}, "engName": "Rossi"}},
        "cn/ItemTable.json": {"sword": {"name": {"id": 2}}},
        "cn/I18nTextTable_CN.json": {i: v[1] for i, v in vocab.items()},
        "cn/I18nTextTable_EN.json": {i: v[0] for i, v in vocab.items()},
    }
    svc.catalog.fetch = AsyncMock(side_effect=tables.__getitem__)
    svc.db.bind(DM, ACCOUNT)
    detail = {
        "base": {"name": "Rossi", "mainMission": {"description": "The Endministrator"}},
        "chars": [
            {
                "charData": {
                    "name": "Rossi",
                    "id": catalog.alias("hero"),
                    "profession": {"value": "Vanguard"},
                    "weaponType": "Arts Unit",
                    "property": {"value": "Cryo"},
                    "skills": [{"type": "Battle Skill", "name": "Basic Attack"}],
                },
                "weapon": {
                    "weaponData": {"name": "Alternate weapon", "id": catalog.alias("sword")}
                },
                "bodyEquip": {"equipData": {"suit": {"name": "Bonekrusha"}}},
            }
        ],
    }
    svc.art.collect = AsyncMock(return_value={})
    svc.client.card = AsyncMock(return_value=detail)
    output = []
    draw = Canvas.text

    def capture(c, x, y, value, *args, **kwargs):
        output.append(str(value))
        draw(c, x, y, value, *args, **kwargs)

    monkeypatch.setattr(Canvas, "text", capture)
    await svc.handle(GROUP, "干员 洛茜")
    text = " ".join(output)
    assert all(
        word in text
        for word in (
            "Rossi",
            "洛茜",
            "管理员",
            "碾骨",
            "甜美交易",
            "先锋",
            "施术单元",
            "寒冷",
            "普攻",
        )
    )
    assert not any(
        word in text for word in ("Sweet Deal", "Lv.", "UID", "ENDMIN", "Vanguard", "Cryo")
    )
    assert svc.send.await_args.args[2].startswith(b"\x89PNG")
    await svc.handle(GROUP, "干员 rossi")
    assert svc.send.await_args.args[2].startswith(b"\x89PNG")
    war = {
        "seasons": [{"name": "Season of Wariness", "weeks": [{"name": "Cycle of Wariness II"}]}],
        "achieves": [{"name": "Glaiver File: Yinglung"}],
    }
    monument = {"indieHardGroups": [{"name": "Despot Weaponized"}]}
    await svc.catalog.localize(war, monument)
    assert battles.select("回响", war, "警觉")[1]["weeks"][0]["name"] == "警觉轮换Ⅱ"
    assert war["achieves"][0]["name"] == "长刃记录：应龙"
    assert battles.select("影拓", monument, "暴君")[1]["name"] == "暴君武装"
    assert battles.select("影拓", monument, "despot")[1]["name"] == "暴君武装"
    assert svc.catalog.fetch.await_count == len(tables)


@pytest.mark.asyncio
async def test_game_names_offline_keep_originals(svc):
    svc.catalog.fetch = AsyncMock(side_effect=httpx.ConnectError("offline"))
    await svc.catalog.localize(DETAIL)
    svc.catalog.fetch.assert_not_awaited()
    data = {"chars": [{"charData": {"name": "Unknown", "profession": "Guard"}}]}
    await svc.catalog.localize(data)
    assert data["chars"][0]["charData"] == {"name": "Unknown", "profession": "近卫"}


@pytest.mark.asyncio
async def test_game_names_missing_english_table_use_ids_then_retry(svc):
    tables = {
        "manifest.json": {"latest": "1", "versions": [{"id": "1", "tableCfgPath": "cn"}]},
        "cn/CharGrowthTable.json": {"hero": {"name": {"id": 1}}},
        "cn/ItemTable.json": {"sword": {"name": {"id": 2}}},
        "cn/I18nTextTable_CN.json": {"1": "洛茜", "2": "甜美交易", "3": "暴君武装"},
    }

    def fetch(path):
        if path not in tables:
            raise TimeoutError
        return tables[path]

    svc.catalog.fetch = AsyncMock(side_effect=fetch)
    hero = {"id": catalog.alias("hero"), "name": "Rossi"}
    weapon = {"id": "sword", "name": "Sweet Deal"}
    theme = {"name": "Despot Weaponized"}
    data = {
        "chars": [{"charData": hero, "weapon": {"weaponData": weapon}}],
        "indieHardGroups": [theme],
    }
    await svc.catalog.localize(data)
    assert (hero["name"], weapon["name"], theme["name"]) == (
        "洛茜",
        "甜美交易",
        "Despot Weaponized",
    )
    assert svc.catalog.names_version is None
    tables["cn/I18nTextTable_EN.json"] = {"3": "Despot Weaponized"}
    svc.catalog.check_names_at = 0
    await svc.catalog.localize(data)
    assert (theme["name"], svc.catalog.names_version) == ("暴君武装", "1")
