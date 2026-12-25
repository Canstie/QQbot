import asyncio
import base64
import importlib
import json
from io import BytesIO
from unittest.mock import AsyncMock, Mock

import httpx
import nonebot
import pytest
import pytest_asyncio
from nonebot.adapters.onebot.v11 import Message, MessageSegment, PrivateMessageEvent
from PIL import Image

from qq_personal_bot.endfield import akegf, gacha, gacha_views
from qq_personal_bot.endfield.localization import Names, key
from qq_personal_bot.endfield.service import Service
from qq_personal_bot.endfield.store import Account, Notice, Role, Store
from qq_personal_bot.settings import AppSettings
from qq_personal_bot.weizhu.store import Chat

nonebot.init()
plugin = importlib.import_module("qq_personal_bot.plugins.endfield")
ROLE = Role("1114", "12345678123456789", "1", "测试员", "国服")
ACCOUNT = Account(ROLE, "mock-access-token")
DM = Chat(10, 90)
GROUP = Chat(10, 90, 80)
TS = 1780000000100
DRAW = {
    "kind": "draw",
    "pool_id": "special_a",
    "pool_name": "特许池",
    "record_type": "char",
    "item_name": "陈千语",
    "rarity": 5,
    "gacha_ts": TS,
    "seq_id": "90071992547409931",
    "is_free": False,
}
WEAPON = {
    "kind": "draw",
    "pool_id": "weapon_a",
    "record_type": "weapon",
    "item_name": "玉中身",
    "rarity": 6,
    "gacha_ts": TS,
    "seq_id": DRAW["seq_id"],
}
GIFT = {"kind": "gift_weapon", "item_name": "赠礼", "record_type": "weapon", "seq_id": "0123"}


@pytest_asyncio.fixture
async def svc(tmp_path):
    svc = Service(
        AppSettings(db_path=tmp_path / "main.db", admins=()),
        AsyncMock(),
        lambda _: True,
        AsyncMock(),
    )
    svc.art.collect = AsyncMock(return_value={})
    svc.db.bind(DM, ACCOUNT)
    yield svc
    await svc.stop()


def check_png(svc):
    chat, text, png = svc.send.await_args.args
    assert not text and chat in (GROUP, DM)
    with Image.open(BytesIO(png)) as img:
        assert img.width == 1600 and img.height > 720
        img.verify()


def test_akegf_scope_roundtrip_and_same_millisecond():
    src = [DRAW, WEAPON, GIFT, dict(DRAW, seq_id="90071992547409930"), {"kind": "unknown"}]
    doc = json.loads(akegf.write(ROLE, src))
    assert doc["info"]["version"] == "v1.1"
    group = doc["endfield"][0]
    assert group["uid"] == ROLE.role and group["account_uid"] == ROLE.uid
    assert group["list"] == src
    doc["endfield"].extend(
        [dict(group, uid="someone"), dict(group, region="global", server_id="2")]
    )
    rows = akegf.read(json.dumps(doc).encode(), ROLE)
    assert len(rows) == 5 and all(r["_imported"] for r in rows)
    assert json.loads(akegf.write(ROLE, rows))["endfield"][0]["list"] == src
    assert gacha.merge(rows, rows)[1:] == (0, 0)
    assert gacha_views.stats(rows) == {
        "total": 3,
        "six": 1,
        "five": 2,
        "free": 0,
        "gifts": 1,
        "rate": "33.33%",
        "imported": 5,
    }
    assert gacha.filter_rows(rows, "武器") == rows[1:3]
    assert len(gacha.filter_rows(rows, "特许")) == 2
    assert gacha.options("抽卡记录", "2 --池 特许", 1) == (False, "特许", 2)


@pytest.mark.parametrize(
    "patch",
    [
        {"uid": "1114"},
        {"account_uid": "a"},
        {"server_id": "2"},
        {"region": "global"},
        {"list": [dict(DRAW, seq_id=1)]},
        {"list": [dict(DRAW, rarity=True)]},
        {"list": [DRAW, dict(DRAW, gacha_ts=0)]},
        {"list": [dict(WEAPON, is_free=True)]},
        {"list": [dict(DRAW, _imported=False)]},
        {"list": [{"kind": "draw"}]},
    ],
)
def test_akegf_reject_invalid_group_or_event(patch):
    doc = json.loads(akegf.write(ROLE, [DRAW]))
    doc["endfield"][0].update(patch)
    with pytest.raises(Notice):
        akegf.read(json.dumps(doc).encode(), ROLE)


def test_akegf_compatible_read_does_not_trust_signature():
    doc = json.loads(akegf.write(ROLE, [DRAW]))
    doc["info"].update(
        version="v1.2", export_provider="sample", rsa_signature="A" * 43 + "." + "A" * 342
    )
    rows = akegf.read(json.dumps(doc).encode(), ROLE)
    assert rows[0]["_imported"]
    assert "rsa_signature" not in akegf.write(ROLE, rows).decode()
    with pytest.raises(Notice):
        akegf.read(b'{"info":0,"info":1}', ROLE)


def test_partial_id_overlap_and_same_draw_multiplicity():
    partial = {k: v for k, v in DRAW.items() if k not in ("seq_id", "record_type")}
    old = akegf.read(akegf.write(ROLE, [partial] * 10), ROLE)
    assert len(gacha.merge(old, old)[0]) == 10
    official = [dict(DRAW, seq_id=str(i)) for i in range(10)]
    rows, added, verified = gacha.merge(old, official)
    assert (len(rows), added, verified) == (10, 0, 10)
    assert all("_imported" not in r for r in rows)
    assert gacha.merge(rows, old) == (rows, 0, 0)
    altered = akegf.read(akegf.write(ROLE, [dict(DRAW, rarity=6, seq_id="2")]), ROLE)
    assert gacha.merge(rows, altered) == (rows, 0, 0)


def test_split_archives_are_importable(monkeypatch):
    original = [dict(DRAW, seq_id=str(i)) for i in range(7)]
    monkeypatch.setattr(akegf, "MAX_BYTES", len(akegf.write(ROLE, original[:2])))
    parts = akegf.files(ROLE, original)
    assert len(parts) == 4
    assert [r["seq_id"] for part in parts for r in akegf.read(part, ROLE)] == [
        str(i) for i in range(7)
    ]


@pytest.mark.asyncio
async def test_draw_localization_only_affects_display(svc):
    original = dict(DRAW, item_id="chr_0005_chen", item_name="Chen Qianyu", pool_name="Limited")
    svc.db.save_history(DM, ACCOUNT, [original])
    svc.catalog.names = Names({key("Limited"): "特许池"}, {"chr_0005_chen": "陈千语"})
    svc.catalog.check_names_at = float("inf")
    view = svc.db.history(DM, ACCOUNT)
    await svc.catalog.localize_draws(view)
    assert (view[0]["item_name"], view[0]["pool_name"]) == ("陈千语", "特许池")
    assert gacha.filter_rows(view, "Limited") == gacha.filter_rows(view, "特许池")
    await svc.handle(DM, "抽卡导出")
    assert json.loads(svc.send_file.await_args.args[1])["endfield"][0]["list"] == [original]


@pytest.mark.asyncio
async def test_sync_api_cursor_gift_incremental_and_full(svc):
    paths = []

    def request(req):
        paths.append(req.url.path)
        if req.url.path.endswith("/grant"):
            assert json.loads(req.content)["token"] == ACCOUNT.token
            return httpx.Response(200, json={"status": 0, "data": {"token": "web"}})
        if req.url.path.endswith("/u8_token_by_uid"):
            assert json.loads(req.content) == {"uid": ROLE.uid, "token": "web"}
            return httpx.Response(200, json={"status": 0, "data": {"token": "role"}})
        assert req.url.host == "ef-webview.hypergryph.com"
        q = req.url.params
        assert q["server_id"] == "1" and q["token"] == "role" and q["lang"] == "zh-cn"
        more = False
        rows = []
        if req.url.path.endswith("/weapon"):
            assert "pool_type" not in q
            rows = [
                {
                    "poolId": "weapon_a",
                    "seqId": "102",
                    "rarity": 6,
                    "gachaTs": str(TS),
                    "weaponName": "玉中身",
                }
            ]
        elif q["pool_type"].endswith("_Special"):
            base = {
                "poolId": "special_a",
                "kind": "draw",
                "gachaTs": str(TS),
                "charName": "洛茜",
                "rarity": 6,
            }
            if "seq_id" not in q:
                rows = [
                    dict(base, seqId="102", isFree=True, isNew=True),
                    {
                        "seqId": "101",
                        "poolId": "special_a",
                        "kind": "gift_intel_book",
                        "nameText": "情报书",
                        "gachaTs": TS,
                    },
                ]
                more = True
            else:
                assert q["seq_id"] == "101"
                rows = [dict(base, seqId="100", rarity=5)]
        else:
            assert q["pool_type"].startswith("E_CharacterGachaPoolType_")
        return httpx.Response(200, json={"code": 0, "data": {"hasMore": more, "list": rows}})

    await svc.client.http.aclose()
    svc.client.http = httpx.AsyncClient(transport=httpx.MockTransport(request))
    await svc.handle(GROUP, "抽卡")
    check_png(svc)
    rows = svc.db.history(DM, ACCOUNT)
    assert len(rows) == 4 and len(paths) == 9
    assert gacha_views.stats(rows) == {
        "total": 3,
        "six": 2,
        "five": 1,
        "free": 1,
        "gifts": 1,
        "rate": "66.67%",
        "imported": 0,
    }
    paths.clear()
    await svc.handle(DM, "抽卡 同步")
    check_png(svc)
    assert len(paths) == 8 and svc.db.history(DM, ACCOUNT) == rows
    paths.clear()
    await svc.handle(GROUP, "抽卡同步 --full")
    check_png(svc)
    assert len(paths) == 9 and svc.db.history(DM, ACCOUNT) == rows
    paths.clear()
    await svc.handle(GROUP, "抽卡记录 --池 武器")
    check_png(svc)
    await svc.handle(DM, "抽卡分析")
    check_png(svc)
    assert not paths
    await svc.handle(GROUP, "抽卡记录 第2页")
    assert "共 1 页" in svc.send.await_args.args[1]


@pytest.mark.asyncio
async def test_partial_page_failure_not_saved_and_cursor_not_poisoned(svc):
    svc.client.role_token = AsyncMock(return_value="token")

    async def stuck(token, server, pool, cursor):
        if pool == "Special":
            return [{"seqId": "234", "poolId": "special", "kind": "gift_intel_book"}], True
        if pool == "Weapon":
            return [{"seqId": "256", "poolId": "weapon", "kind": "gift_weapon"}], False
        return [], False

    svc.client.gacha_page = AsyncMock(side_effect=stuck)
    rows, failed = await gacha.sync(svc.client, ACCOUNT, [])
    assert failed == ["特许寻访"] and len(rows) == 1 and rows[0]["seq_id"] == "256"
    svc.db.save_history(DM, ACCOUNT, [DRAW])
    svc.client.gacha_page.side_effect = httpx.ReadError("sensitive-token")
    await svc.handle(GROUP, "抽卡同步")
    assert (
        "同步失败" in svc.send.await_args.args[1] and "sensitive" not in svc.send.await_args.args[1]
    )
    assert svc.db.history(DM, ACCOUNT) == [DRAW]


@pytest.mark.asyncio
async def test_onebot_json_import_and_export_file(svc, monkeypatch, tmp_path):
    bot = Mock()
    path = tmp_path / "download.json"
    path.write_bytes(akegf.write(ROLE, [DRAW, WEAPON, GIFT]))
    bot.call_api = AsyncMock(return_value={"file": str(path), "file_name": "history.json"})
    monkeypatch.setattr(plugin, "get_bot", lambda _: bot)
    monkeypatch.setattr(plugin, "service", lambda: svc)
    monkeypatch.setattr(plugin, "allowed", lambda _: True)
    svc.send_file = plugin.send_file
    file = MessageSegment(
        "file", {"file": "history.json", "file_id": "file123", "path": "ignore", "file_size": "128"}
    )
    event = PrivateMessageEvent(
        time=1,
        self_id=10,
        post_type="message",
        user_id=90,
        message_id=12,
        message=Message(file),
        raw_message="",
        font=0,
        sender={"user_id": 90},
        message_type="private",
        sub_type="friend",
    )
    assert not await plugin.pending_file(event)
    for command in ("抽卡导入", "抽卡导出"):
        await svc.handle(GROUP, command)
        assert "好友私聊" in svc.send.await_args.args[1]
    assert not svc.waiting_for_file(DM)
    for _ in range(2):
        await svc.handle(DM, "抽卡导入")
        assert svc.waiting_for_file(DM) and not svc.waiting_for_file(GROUP)
        assert await plugin.import_file.check_rule(bot, event, {})
        await plugin.import_file().run(bot, event, {})
        check_png(svc)
        assert not svc.waiting_for_file(DM)
        assert len(svc.db.history(GROUP, ACCOUNT)) == 3
        bot.call_api.assert_awaited_with("get_file", file_id="file123", _timeout=60)
    await svc.handle(DM, "抽卡 导出")
    call = bot.call_api.await_args
    assert call.args == ("upload_private_file",) and call.kwargs["user_id"] == DM.user_id
    raw = base64.b64decode(call.kwargs["file"].removeprefix("base64://"))
    assert ACCOUNT.token.encode() not in raw and b"_imported" not in raw
    assert akegf.read(raw, ROLE) == svc.db.history(DM, ACCOUNT)
    assert plugin._read_file({"base64": call.kwargs["file"]}) == raw
    assert "陈千语".encode() not in svc.db.path.read_bytes()
    assert Store(svc.db.path.parent).history(DM, ACCOUNT) == svc.db.history(GROUP, ACCOUNT)
    assert not svc.db.history(Chat(10, 91), ACCOUNT)


@pytest.mark.asyncio
async def test_file_scope_expiry_and_rebind(svc):
    attachment = AsyncMock(return_value=akegf.write(ROLE, [DRAW]))
    await svc.handle(DM, "抽卡导入")
    await svc.handle(GROUP, "", attachment=attachment)
    await svc.handle(Chat(10, 91), "", attachment=attachment)
    await svc.handle(DM, "抽卡导入 取消")
    await svc.handle(DM, "", attachment=attachment)
    svc.imports[DM.owner] = (ACCOUNT.revision, 0)
    await svc.handle(DM, "", attachment=attachment)
    attachment.assert_not_awaited()
    svc.db.save_history(DM, ACCOUNT, [DRAW])
    await svc.handle(DM, "抽卡导入")
    await svc.handle(DM, "解绑")
    svc.db.bind(DM, Account(ROLE, "new"))
    await svc.handle(DM, "", attachment=attachment)
    attachment.assert_not_awaited()
    assert not svc.db.history(DM, ACCOUNT)
    with pytest.raises(Notice):
        svc.db.save_history(DM, ACCOUNT, [DRAW])


@pytest.mark.asyncio
async def test_sync_while_unbinding(svc):
    pending = asyncio.Event()

    async def page(*args):
        await pending.wait()
        return [], False

    svc.client.role_token = AsyncMock(return_value="role")
    svc.client.gacha_page = page
    task = asyncio.create_task(svc.handle(GROUP, "抽卡"))
    await asyncio.sleep(0)
    await svc.handle(DM, "抽卡")
    assert "正在处理" in svc.send.await_args.args[1]
    svc.db.unbind(DM)
    pending.set()
    await task
    assert svc.send.await_count == 1 and not svc.db.history(DM, ACCOUNT)
