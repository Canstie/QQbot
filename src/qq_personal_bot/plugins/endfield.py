import asyncio
import base64
from functools import lru_cache
from pathlib import Path

from nonebot import get_bot, get_driver, on_command, on_message
from nonebot.adapters.onebot.v11 import GroupMessageEvent, Message, MessageEvent, MessageSegment
from nonebot.exception import AdapterException
from nonebot.params import CommandArg

from qq_personal_bot.endfield.akegf import MAX_BYTES
from qq_personal_bot.endfield.service import Service
from qq_personal_bot.endfield.store import Notice
from qq_personal_bot.runtime import get_policy_engine, get_settings, get_store
from qq_personal_bot.weizhu.store import Chat

endfield = on_command(
    "终末地", aliases={"ef", "zmd"}, force_whitespace=True, priority=6, block=True
)


def allowed(chat: Chat):
    store = get_store()
    if not store.is_feature_enabled("endfield.master"):
        return False
    if chat.group_id is None:
        return chat.temporary_group is None
    if store.get_mode() == "allowlist":
        return store.is_group_enabled(chat.group_id)
    return not store.is_group_blocked(chat.group_id)


async def send(chat: Chat, text: str, image: bytes | None):
    bot = get_bot(str(chat.bot_id))
    msg = Message()
    if text:
        msg.append(MessageSegment.text(text))
    if image:
        msg.append(MessageSegment.image(image))
    if chat.group_id:
        result = await bot.send_group_msg(group_id=chat.group_id, message=msg)
    else:
        result = await bot.send_private_msg(user_id=chat.user_id, message=msg)
    if not isinstance(result, dict) or not result.get("message_id"):
        raise RuntimeError("OneBot 未确认终末地消息送达")


async def send_file(chat: Chat, raw: bytes, suffix=""):
    if chat.group_id is not None or chat.temporary_group is not None:
        raise Notice("抽卡文件只能发送给本人好友私聊。")
    try:
        await get_bot(str(chat.bot_id)).call_api(
            "upload_private_file",
            user_id=chat.user_id,
            file="base64://" + base64.b64encode(raw).decode("ascii"),
            name=f"终末地-抽卡记录-AKEGF-v1.1{suffix}.json",
            _timeout=90,
        )
    except (AdapterException, TimeoutError):
        raise Notice("未收到文件发送确认，请检查私聊文件或稍后重试。") from None


def _read_file(result):
    if result.get("base64"):
        encoded = result["base64"].removeprefix("base64://")
        if len(encoded) > (MAX_BYTES + 2) // 3 * 4:
            raise Notice("文件超过 10 MB，未导入。")
        return base64.b64decode(encoded, validate=True)
    # 只读同机 OneBot 通过文件 ID 下载后的文件，绝不打开消息中的路径或链接。
    path = Path(result.get("file") or "")
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise Notice("当前 OneBot 未返回可读取的文件，请联系管理员。")
    with path.open("rb") as f:
        return f.read(MAX_BYTES + 1)


async def download(chat, file):
    name = str(file.get("file_name") or file.get("file") or "")
    file_id = file.get("file_id") or file.get("id")
    if not file_id or not name.lower().endswith(".json"):
        raise Notice("请重新发送 /ef 抽卡导入，然后上传 AKEGF 的 .json 文件。")
    try:
        if int(file.get("file_size") or file.get("size") or 0) > MAX_BYTES:
            raise Notice("文件超过 10 MB，未导入。")
        result = await get_bot(str(chat.bot_id)).call_api(
            "get_file", file_id=str(file_id), _timeout=60
        )
        if not isinstance(result, dict) or result.get("file_name") not in (None, name):
            raise Notice("返回的文件信息不匹配，未导入。")
        return await asyncio.to_thread(_read_file, result)
    except (AdapterException, TimeoutError, ValueError, OSError):
        raise Notice("读取文件失败，请重新发送 /ef 抽卡导入 后再试。") from None


@lru_cache(maxsize=1)
def service():
    return Service(get_settings(), send, allowed, send_file)


async def pending_file(event: MessageEvent) -> bool:
    if event.message_type != "private" or event.sub_type != "friend":
        return False
    if not any(s.type == "file" for s in event.original_message):
        return False
    chat = Chat(event.self_id, event.user_id)
    return allowed(chat) and service().waiting_for_file(chat)


import_file = on_message(rule=pending_file, priority=6, block=True)


@import_file.handle()
async def receive(event: MessageEvent):
    chat = Chat(event.self_id, event.user_id)
    files = [s.data for s in event.original_message if s.type == "file"]
    if len(files) != 1:
        await send(chat, "请一次只发送一份抽卡记录文件。", None)
        return
    await service().handle(chat, "", attachment=lambda: download(chat, files[0]))


@get_driver().on_startup
async def start():
    service().start()


@get_driver().on_shutdown
async def stop():
    await service().stop()
    service.cache_clear()


@endfield.handle()
async def handle(event: MessageEvent, args: Message = CommandArg()):  # noqa: B008
    admin = event.user_id in get_settings().admins
    if isinstance(event, GroupMessageEvent):
        if any(
            s.type == "at" and str(s.data.get("qq")) != str(event.self_id)
            for s in event.original_message
        ):
            return
        chat = Chat(event.self_id, event.user_id, group_id=event.group_id)
        admin = admin or event.sender.role in ("admin", "owner")
    elif event.message_type == "private" and event.sub_type == "friend":
        chat = Chat(event.self_id, event.user_id)
    else:
        return
    if not allowed(chat) or any(not s.is_text() for s in args):
        return
    store = get_store()
    limiter = get_policy_engine().rate_limiter
    limiter.update_limits(store.get_per_group_seconds(), store.get_per_user_per_minute())
    if limiter.allow(chat.group_id, chat.user_id)[0]:
        await service().handle(chat, args.extract_plain_text().strip(), admin)
