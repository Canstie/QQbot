from functools import lru_cache

from nonebot import get_bot, get_driver, on_command
from nonebot.adapters.onebot.v11 import GroupMessageEvent, Message, MessageEvent, MessageSegment
from nonebot.exception import AdapterException
from nonebot.params import CommandArg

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


async def send_account_pages(bot, chat: Chat, pages: list[bytes]):
    nodes = [
        {
            "type": "node",
            "data": {
                "user_id": str(chat.bot_id),
                "nickname": "终末地助手",
                "content": [
                    {"type": "text", "data": {"text": f"终末地账号 · 第 {i}/{len(pages)} 页\n"}},
                    {"type": "image", "data": {"file": MessageSegment.image(png).data["file"]}},
                ],
            },
        }
        for i, png in enumerate(pages, 1)
    ]
    if chat.group_id:
        api, target = "send_group_forward_msg", {"group_id": chat.group_id}
    else:
        api, target = "send_private_forward_msg", {"user_id": chat.user_id}
    try:
        result = await bot.call_api(api, **target, messages=nodes, _timeout=120)
    except (AdapterException, TimeoutError):
        result = None
    if not isinstance(result, dict) or not (result.get("message_id") or result.get("forward_id")):
        raise Notice("未收到合并转发的发送确认。如未收到聊天记录，可用 /ef 账号 第1页 单独查看。")


async def send(chat: Chat, text: str, image: bytes | list[bytes] | None):
    bot = get_bot(str(chat.bot_id))
    if isinstance(image, list):
        await send_account_pages(bot, chat, image)
        return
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


@lru_cache(maxsize=1)
def service():
    return Service(get_settings(), send, allowed)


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
