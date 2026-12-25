"""终末地图卡共用画布和排版。"""

from __future__ import annotations

import re
from io import BytesIO

from PIL import Image, ImageDraw, ImageOps

from qq_personal_bot.weizhu.renderer import font

INK = "#25292d"
MUTED = "#657078"
SOFT = "#86929c"
PAPER = "#f3f5f7"
GOLD = "#f6d632"
BLUE = "#326caf"
DARK = "#272828"
WHITE = "#ffffff"


def plain(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()[:160]


class Canvas:
    def __init__(self, width, height, images, *, grid=46):
        self.w, self.h = width, height
        self.image = Image.new("RGB", (width, height), "#f7f8f6")
        self.d = ImageDraw.Draw(self.image)
        self.images = images
        for pos in range(0, width, grid):
            self.d.line((pos, 0, pos, height), fill="#eaedeb")
        for pos in range(0, height, grid):
            self.d.line((0, pos, width, pos), fill="#eaedeb")

    def box(self, x, y, w, h, color=WHITE, r=14, outline=None):
        self.d.rounded_rectangle(
            (x, y, x + w - 1, y + h - 1), radius=r, fill=color, outline=outline
        )

    def panel(self, y, h, margin=34):
        self.box(margin, y + 4, self.w - margin * 2, h, "#e6eae9", 21)
        self.box(margin, y, self.w - margin * 2, h, WHITE, 21, "#dfe3e3")

    def text(self, x, y, value, size=24, color=INK, bold=False, anchor="lm", limit=0):
        s = plain(str(value))
        face = font(size, bold)
        if limit and face.getlength(s) > limit:
            while size > 14 and face.getlength(s) > limit:
                size -= 1
                face = font(size, bold)
            if face.getlength(s) > limit:
                while s and face.getlength(s + "…") > limit:
                    s = s[:-1]
                s += "…"
        self.d.text((x, y), s, font=face, fill=color, anchor=anchor)

    def badge(self, x, y, label, bg=WHITE, fg=MUTED, size=16, limit=140, h=28):
        label = plain(label)
        w = min(limit, int(font(size, True).getlength(label)) + 17)
        self.box(x, y - h // 2, w, h, bg, 7)
        self.text(x + w // 2, y, label, size, fg, True, "mm", w - 10)
        return x + w + 7

    def picture(self, key, x, y, w, h=None, r=10, cover=False, tint=None):
        src = self.images.get(key)
        if src is None:
            return False
        h = h or w
        resized = (ImageOps.fit if cover else ImageOps.contain)(
            src, (w, h), method=Image.Resampling.LANCZOS
        )
        if tint:
            alpha = resized.getchannel("A")
            resized = Image.new("RGBA", resized.size, tint)
            resized.putalpha(alpha)
        if r:
            mask = Image.new("L", resized.size)
            ImageDraw.Draw(mask).rounded_rectangle(
                (0, 0, resized.width - 1, resized.height - 1), r, 255
            )
            from PIL import ImageChops

            resized.putalpha(ImageChops.multiply(mask, resized.getchannel("A")))
        self.image.paste(
            resized, (x + (w - resized.width) // 2, y + (h - resized.height) // 2), resized
        )
        return True

    def bar(self, x, y, width, height, ratio, color=BLUE):
        self.box(x, y, width, height, "#dfe5ea", height // 2)
        done = round(width * max(0, min(1, ratio)))
        if done:
            self.box(x, y, done, height, color, min(height, done) // 2)

    def png(self):
        buf = BytesIO()
        self.image.save(buf, "PNG", compress_level=3)
        return buf.getvalue()
