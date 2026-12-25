from __future__ import annotations

import logging

import nonebot
from nonebot.adapters.onebot.v11 import Adapter as OneBotV11Adapter
from nonebot.log import LoguruHandler

from qq_personal_bot.activity import close_group_activity
from qq_personal_bot.ai_transport import close_ai_clients
from qq_personal_bot.runtime import (
    get_memory_graph_worker,
    get_settings,
    get_store,
    get_turtle_soup_service,
)
from qq_personal_bot.teachers import close_teacher_client

settings = get_settings()

nonebot.init(
    driver=settings.nonebot_driver,
    host=settings.host,
    port=settings.port,
    command_start={"/"},
    superusers={str(admin) for admin in settings.admins},
)

for component in (
    "qq_personal_bot.ai_client",
    "qq_personal_bot.ai_transport",
    "qq_personal_bot.dsapi",
    "qq_personal_bot.web_search",
    "qq_personal_bot.web_agent",
    "qq_personal_bot.vision_images",
    "qq_personal_bot.turtle_soup",
):
    component_logger = logging.getLogger(component)
    component_logger.setLevel(logging.INFO)
    component_logger.addHandler(LoguruHandler())
    component_logger.propagate = False

driver = nonebot.get_driver()
driver.register_adapter(OneBotV11Adapter)
memory_worker = get_memory_graph_worker()


async def _send_turtle_soup_notice(game: dict, text: str) -> None:
    await nonebot.get_bot(game["bot_id"]).send_group_msg(group_id=game["group_id"], message=text)


@driver.on_startup
async def _start_memory_graph() -> None:
    memory_worker.start()
    get_turtle_soup_service().start(_send_turtle_soup_notice)


@driver.on_shutdown
async def _flush_activity_on_shutdown() -> None:
    await close_group_activity()
    await memory_worker.stop()
    await get_turtle_soup_service().stop()
    await close_teacher_client()
    close_ai_clients()


get_store()

nonebot.load_plugin("qq_personal_bot.plugins.self_guard")
nonebot.load_plugin("qq_personal_bot.plugins.control")
nonebot.load_plugin("qq_personal_bot.plugins.download")
nonebot.load_plugin("qq_personal_bot.plugins.chat")
nonebot.load_plugin("qq_personal_bot.plugins.steam")
nonebot.load_plugin("qq_personal_bot.plugins.mhwa")
nonebot.load_plugin("qq_personal_bot.plugins.weizhu")
nonebot.load_plugin("qq_personal_bot.plugins.endfield")
nonebot.load_plugin("qq_personal_bot.plugins.web_admin")


if __name__ == "__main__":
    nonebot.run()
