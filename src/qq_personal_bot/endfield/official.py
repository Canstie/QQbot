"""终末地官网简中日历与公告。"""

import asyncio
import re
import time
from datetime import datetime
from io import BytesIO

import httpx
from PIL import Image

from .api import CN
from .store import Notice

HOME = "https://endfield.hypergryph.com/"
CDN = "https://web.hycdn.cn/endfield/"
NEWS = "https://web-news.hypergryph.com/api/bulletin"


def calendar_urls(script):
    assets = {}
    for module in re.finditer(r"[,{}](\d+):\(", script):
        url = re.search(
            r'src:"(https://web\.hycdn\.cn/endfield/[^"]+)"',
            script[module.end() : module.end() + 300],
        )
        if url:
            assets[module[1]] = url[1]
    for match in re.finditer(
        r'"calendar\.title":\w+\((\d+)\).{0,32}?"calendar\.timeline":\w+\((\d+)\).{0,32}?"calendar\.content":\w+\((\d+)\)',
        script,
    ):
        nearby = script[max(0, match.start() - 1400) : match.start()]
        ids = re.findall(r"\w+\((\d+)\)\.A\.src", nearby)
        locale = next(
            (
                path
                for i in reversed(ids)
                if re.search(r"/[a-z]{2}-[a-z]{2}\.", path := assets.get(i, ""))
            ),
            "",
        )
        if "/zh-cn." in locale:
            urls = [assets.get(i, "") for i in match.groups()]
            if all(url.startswith(CDN) and "/static/media/" in url for url in urls):
                return urls
    raise Notice("官网日历暂时无法识别，请查看 " + HOME)


def join_calendar(images):
    layers = []
    for data in images:
        im = Image.open(BytesIO(data))
        if im.width * im.height > 18_000_000 or im.format not in ("JPEG", "WEBP", "PNG"):
            raise ValueError("unexpected calendar image")
        layers.append(im.convert("RGBA"))
    width = max(layer.width for layer in layers)
    canvas = Image.new("RGB", (width, sum(i.height for i in layers)), "#f5f5ef")
    y = 0
    for im in layers:
        canvas.paste(im, ((width - im.width) // 2, y), im)
        y += im.height
    buf = BytesIO()
    canvas.save(buf, "JPEG", quality=92, subsampling=0)
    return buf.getvalue()


def article(item):
    stamp = datetime.fromtimestamp(int(item["displayTime"]), CN)
    return f"{stamp:%m-%d}  {item['title']}\n{HOME}news/{item['cid']}"


class Official:
    def __init__(self, http: httpx.AsyncClient):
        self.http = http
        self.cache = {}
        self.locks = {"calendar": asyncio.Lock(), "news": asyncio.Lock()}

    async def cached(self, name, ttl, fetch):
        async with self.locks[name]:
            until, value = self.cache.get(name, (0, None))
            if time.monotonic() >= until:
                value = await fetch()
                self.cache[name] = time.monotonic() + ttl, value
            return value

    async def _file(self, url, limit):
        async with self.http.stream("GET", url) as response:
            response.raise_for_status()
            data = bytearray()
            async for block in response.aiter_bytes():
                data.extend(block)
                if len(data) > limit:
                    raise ValueError("unexpected size")
        return bytes(data)

    async def calendar(self):
        return await self.cached("calendar", 1800, self._calendar)

    async def _calendar(self):
        html = (await self._file(HOME, 2_000_000)).decode()
        choices = re.findall(r'<script[^>]+src="([^"]+/layout-[^"]+\.js)"', html)
        for url in choices:
            if not url.startswith(CDN) or "/chunks/app/" not in url:
                continue
            script = (await self._file(url, 5_000_000)).decode()
            if "calendar.title" not in script:
                continue
            urls = await asyncio.to_thread(calendar_urls, script)
            parts = await asyncio.gather(*(self._file(url, 10_000_000) for url in urls))
            return await asyncio.to_thread(join_calendar, parts)
        raise Notice("官网暂未提供版本日历，请查看 " + HOME)

    async def news(self, refresh=False):
        if refresh:
            self.cache.pop("news", None)
        return await self.cached("news", 240, self._news)

    async def _news(self):
        response = await self.http.get(
            NEWS, params={"lang": "zh-cn", "code": "endfield_web", "page": 1, "pageSize": 30}
        )
        response.raise_for_status()
        rows = response.json()["data"]["list"]
        items = {
            str(r["cid"]): r
            for r in rows
            if r.get("title")
            and str(r.get("cid", "")).isdigit()
            and 0 < int(r.get("displayTime") or 0) <= time.time()
        }
        if not items:
            raise Notice("官网当前没有可用的公告。")
        return dict(sorted(items.items(), key=lambda v: int(v[1]["displayTime"]), reverse=True))
