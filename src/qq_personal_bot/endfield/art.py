"""只从公开素材域下载缩略图。独立客户端，绝不附带账号请求头。"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import re
import time
from io import BytesIO
from pathlib import Path

import httpx
from PIL import Image, UnidentifiedImageError

from qq_personal_bot.image_utils import validate_dimensions

SPRITES = "https://data.akedata.wiki/public/images/assets/beyond/dynamicassets/gameplay/ui/sprites/"
SKLAND_ART = "https://assets.skland.com/_static_assets/game-tools/"
EXPLORE_TABLE = SKLAND_ART + "RegionExploreTable-D36RE3Dz.js"
CURRENCY_ICONS = {
    1: "item_originium_recharge",
    2: "item_diamond",
    3: "item_gachabyproducts_weapongold",
}


def item_icon(key):
    return f"{SPRITES}itemiconbig/{key}.png"


def trusted(url):
    if not isinstance(url, str) or not url.startswith("https://") or len(url) > 2048:
        return False
    try:
        target = httpx.URL(url)
    except httpx.InvalidURL:
        return False
    if target.userinfo or target.port:
        return False
    return (
        target.host.endswith(".hycdn.cn")
        or target.host == "assets.skland.com"
        or url.startswith(SPRITES)
    )


def _thumbnail(data, hero):
    with Image.open(BytesIO(data)) as src:
        validate_dimensions(src, max_pixels=14_000_000)
        if src.format not in ("PNG", "JPEG", "WEBP", "GIF"):
            raise ValueError("unsupported asset")
        size = 960 if hero else 184
        src.thumbnail((size, size), Image.Resampling.LANCZOS)
        return src.convert("RGBA")


def _save(img, path):
    tmp = path.with_suffix(".tmp")
    img.save(tmp, "PNG", compress_level=2)
    os.replace(tmp, path)


def _region_tiles():
    # 没有立体图标的地区使用公开地图的低分辨率图块，原点在左下角。
    grids = {}
    for level, cols, rows in (("map02_lv010", 4, 3), ("map02_lv011", 2, 2), ("indie_dg005", 1, 1)):
        base = f"{SPRITES}levelmap/levelmapchunks/{level.replace('_', '')}/l_{level}"
        grids[level] = {
            (x - 1, rows - y): f"{base}_{x}_{y}.png"
            for x in range(1, cols + 1)
            for y in range(1, rows + 1)
        }
    return grids


class Artwork:
    def __init__(self, directory: Path, http: httpx.AsyncClient):
        self.root = directory
        self.http = http
        self.limit = asyncio.Semaphore(12)
        self.locks = [asyncio.Lock() for _ in range(64)]
        self.region_lock = asyncio.Lock()
        self.region_images = {}

    async def regions(self):
        """从固定版本的公开探索表读取图标，不执行脚本。"""
        async with self.region_lock:
            if self.region_images:
                return self.region_images
            try:
                response = await self.http.get(EXPLORE_TABLE, timeout=6)
                response.raise_for_status()
                data = re.findall(rb"data:image/png;base64,([a-zA-Z0-9+/=]+)", response.content)
                if len(data) != 24:
                    return {}
                keys = [
                    "blackboxCount",
                    "equipTrchestCount",
                    "pieceCount",
                    "puzzleCount",
                    "trchestCount",
                    "trstarCount",
                    None,
                    *(f"map01_lv{i:03d}" for i in (1, 2, 3, 5, 6, 7)),
                    *(f"map02_lv{i:03d}" for i in range(1, 9)),
                ]
                images = {
                    key: _thumbnail(base64.b64decode(data[i]), False)
                    for i, key in enumerate(keys)
                    if key
                }
                images["indie_dg007"] = images["map02_lv004"]
                more = {
                    "map02_lv009": SKLAND_ART + "map02_lv009-B3rAi7DN.png",
                    "indie_dg016": SKLAND_ART + "indie_dg016-D6fVQI6a.png",
                }
                grids = _region_tiles()
                external = await self.collect(
                    [*more.values(), *(url for grid in grids.values() for url in grid.values())]
                )
                images.update({k: external[u] for k, u in more.items() if u in external})
                for key, grid in grids.items():
                    if not all(u in external for u in grid.values()):
                        continue
                    width, height = (max(axis) + 1 for axis in zip(*grid))
                    tile = Image.new("RGBA", (width * 48, height * 48))
                    for (x, y), url in grid.items():
                        tile.paste(external[url].resize((48, 48)), (x * 48, y * 48))
                    images[key] = tile
                self.region_images = images
            except (httpx.HTTPError, OSError, ValueError, Image.DecompressionBombError):
                return {}
            return self.region_images

    async def _one(self, url, hero):
        digest = hashlib.sha256((str(hero) + url).encode()).hexdigest()
        path = self.root / (digest + ".png")
        async with self.locks[int(digest[:2], 16) % len(self.locks)]:
            if path.is_file() and time.time() - path.stat().st_mtime < 7 * 86400:
                try:
                    return await asyncio.to_thread(_thumbnail, path.read_bytes(), hero)
                except (OSError, ValueError):
                    pass
            async with self.limit:
                headers = {"Referer": "https://cf.akedata.top/"} if url.startswith(SPRITES) else {}
                async with self.http.stream(
                    "GET", url, headers=headers, timeout=12 if hero else 6, follow_redirects=False
                ) as response:
                    response.raise_for_status()
                    buf = bytearray()
                    async for block in response.aiter_bytes():
                        buf.extend(block)
                        if len(buf) > (12_000_000 if hero else 5_000_000):
                            return None
            icon = await asyncio.to_thread(_thumbnail, buf, hero)
            await asyncio.to_thread(_save, icon, path)
            return icon

    async def collect(self, urls, covers=()):
        results = {}
        banners = {url for url in covers if trusted(url)}

        async def fetch(key):
            try:
                icon = await self._one(key, key in banners)
                if icon:
                    results[key] = icon
            except (
                httpx.HTTPError,
                OSError,
                UnidentifiedImageError,
                Image.DecompressionBombError,
                ValueError,
                SyntaxError,
            ):
                return

        try:
            self.root.mkdir(parents=True, exist_ok=True)
            keys = dict.fromkeys(k for k in [*urls, *banners] if trusted(k))
            async with asyncio.timeout(18):
                await asyncio.gather(*(fetch(k) for k in keys))
        except (TimeoutError, OSError):
            pass
        return results
