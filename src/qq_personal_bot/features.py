from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class FeatureDefinition:
    id: str
    category: str
    label: str
    description: str
    default_enabled: bool = True

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


STATIC_FEATURES: tuple[FeatureDefinition, ...] = (
    FeatureDefinition("ai.master", "AI", "AI 总开关", "控制所有 AI 回复。"),
    FeatureDefinition("ai.mention", "AI", "@ 回复", "被 @ 时生成 AI 回复。"),
    FeatureDefinition("ai.random", "AI", "随机插话", "在普通群消息中随机生成回复。"),
    FeatureDefinition("ai.turtle_soup", "AI", "海龟汤", "通过 ~海龟汤 开局，@提问，三分钟闲置后恢复普通对话。"),
    FeatureDefinition("ai.roast", "AI", "人物记忆与锐评", "保存指定群消息，提取带证据的人物图谱，供 AI 交流和群友锐评使用。"),
    FeatureDefinition("cards.bilibili", "卡片解析", "B站卡片", "解析 B站小程序和视频直链并发送图片卡片。"),
    FeatureDefinition("cards.xiaohongshu", "卡片解析", "小红书卡片", "提取小红书分享中的图片。"),
    FeatureDefinition("cards.xiaoheihe", "卡片解析", "小黑盒卡片", "提取小黑盒分享中的图片。"),
    FeatureDefinition("cards.twitter", "卡片解析", "推特图片解析", "通过显式代理解析 X/Twitter 推文并发送全部图片。"),
    FeatureDefinition("replies.fixed", "消息回复", "固定回复", "使用 replies.json 中的回复规则。"),
    FeatureDefinition("teacher.lookup", "消息回复", "查老师 / 查课程", "查询教师评价或按课程查授课教师和评分。"),
    FeatureDefinition("gallery.random", "图片功能", "随机图库", "响应涩图命令并发送轮换图片。"),
    FeatureDefinition(
        "activity.record",
        "群数据",
        "群聊速报",
        "记录群消息，并为 ~总结 [昨天] 生成聊天文件、AI 摘要和长图。",
    ),
    FeatureDefinition("classics.forward_all", "图片功能", "典图合并转发", "发送本群全部典图。"),
    FeatureDefinition("downloads.ingest", "图片功能", "下载聊天图片", "下载引用聊天记录中的图片。"),
    FeatureDefinition(
        "downloads.stickers",
        "图片功能",
        "下载 AI 表情包",
        "将引用消息中的图片加入 AI 可发送的表情包库。",
    ),
    FeatureDefinition("downloads.overview", "图片功能", "下载图库概览", "查询已下载图片统计。"),
    FeatureDefinition("flows.menu_add", "菜单与饭店", "添加菜单", "通过群聊分步添加菜单。"),
    FeatureDefinition("flows.restaurant_add", "菜单与饭店", "添加饭店", "通过群聊分步添加饭店。"),
    FeatureDefinition("flows.restaurant_pick", "菜单与饭店", "今日饭店", "随机选择本群饭店。"),
    FeatureDefinition("lua.master", "Lua 指令", "Lua 总开关", "控制全部 Lua 指令。"),
    FeatureDefinition("steam.master", "Steam", "Steam 总开关", "控制全部 Steam 能力。", False),
    FeatureDefinition("steam.commands", "Steam", "Steam 群命令", "允许在群里使用 Steam 指令。"),
    FeatureDefinition("steam.monitoring", "Steam", "玩家状态轮询", "后台查询已订阅玩家状态。"),
    FeatureDefinition("steam.notify.start", "Steam", "开始游戏通知", "玩家开始游戏时通知。"),
    FeatureDefinition("steam.notify.end", "Steam", "结束游戏通知", "退出确认后发送结束通知。"),
    FeatureDefinition("steam.notify.network", "Steam", "网络波动通知", "短暂退出后恢复时通知。"),
    FeatureDefinition("steam.achievements", "Steam", "成就通知", "监控并通知新解锁成就。"),
    FeatureDefinition("steam.player_lookup", "Steam", "玩家查询", "玩家列表、详情和按 QQ 查询。"),
    FeatureDefinition("steam.game_detail", "Steam", "游戏详情", "查询 Steam 游戏详情。"),
    FeatureDefinition("steam.price", "Steam", "价格查询", "查询 Steam 商店价格。"),
    FeatureDefinition("steam.notify.image", "Steam", "图片通知", "发送 Steam 状态图片卡片。"),
    FeatureDefinition("steam.notify.text", "Steam", "文本通知", "发送 Steam 状态文本。"),
    FeatureDefinition("steam.notify.mention", "Steam", "@ 已绑定用户", "通知时提醒绑定的 QQ 用户。", False),
    FeatureDefinition("weizhu.master", "明日方舟", "卫戍协议助手", "控制 /卫戍 绑定、战绩查询与新对局播报。"),
    FeatureDefinition("endfield.master", "明日方舟", "终末地助手", "控制 /终末地、/ef 和 /zmd 查询、绑定及公告推送。"),
    FeatureDefinition("mhwa.master", "怪物猎人荒野", "荒野资料总开关", "控制 /荒野 图片查询。"),
    FeatureDefinition("mhwa.skills", "怪物猎人荒野", "技能查询", "查询技能全部等级并发送图片。"),
    FeatureDefinition("mhwa.quests", "怪物猎人荒野", "任务查询", "发送任务目标、单人血量、肉质与部位数据图片。"),
)


def dynamic_lua_features(lua_dir: Path) -> list[FeatureDefinition]:
    if not lua_dir.is_dir():
        return []
    return [
        FeatureDefinition(
            id=f"lua.command.{path.stem}",
            category="Lua 指令",
            label=path.stem,
            description=f"控制 ~{path.stem} 指令。",
        )
        for path in sorted(lua_dir.glob("*.lua"), key=lambda item: item.stem.casefold())
        if path.stem
    ]


def feature_catalog(lua_dir: Path) -> list[FeatureDefinition]:
    return [*STATIC_FEATURES, *dynamic_lua_features(lua_dir)]


def feature_defaults(lua_dir: Path) -> dict[str, bool]:
    return {item.id: item.default_enabled for item in feature_catalog(lua_dir)}


def feature_id_for_platform(platform: str) -> str | None:
    value = str(platform or "").casefold()
    if "bilibili" in value:
        return "cards.bilibili"
    if "xiaohongshu" in value or value in {"xhs", "rednote"}:
        return "cards.xiaohongshu"
    if "xiaoheihe" in value or "maxjia" in value:
        return "cards.xiaoheihe"
    if value in {"twitter", "x"}:
        return "cards.twitter"
    return None
