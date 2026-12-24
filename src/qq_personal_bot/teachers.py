from __future__ import annotations

import asyncio
import json
import logging
import re
import tempfile
import unicodedata
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)
SITE = "https://zxhyczx.github.io/huoshui-scraper/"
CACHE_PATH = Path("data/huoshui-teachers.json")
CHECK_INTERVAL = 3600
QUERY_TIMEOUT = 25.0
REFRESH_TIMEOUT = 300.0
RETRY_DELAY = 0.25
_RETRY_STATUSES = {408, 500, 502, 503, 504}
FAILURE = "教师查询失败，请稍后再试"
USAGE = "用法：~查老师 <姓名> [课程]，例如 ~查老师 吴晓 或 ~查老师 龙 模拟电子技术"
COURSE_USAGE = "用法：~查课程 <课程名>，例如 ~查课程 高等数学"
COURSE_COMMENT_LIMIT = 2
COURSE_COMMENT_LENGTH = 120
SEPARATOR = "━━━━━━━━━━━━━━━"


def parse_teacher_command(message: str) -> tuple[str, str] | None:
    parts = message.strip().split(maxsplit=1)
    if not parts or parts[0] != "查老师":
        return None
    args = parts[1].split(maxsplit=1) if len(parts) > 1 else []
    return (args[0], args[1].strip() if len(args) > 1 else "") if args else ("", "")


def parse_course_command(message: str) -> str | None:
    parts = message.strip().split(maxsplit=1)
    if not parts or parts[0] != "查课程":
        return None
    return parts[1] if len(parts) > 1 else ""


def _course_key(title: str) -> str:
    return "".join(unicodedata.normalize("NFKC", title).split()).casefold()


def _course_pattern(keyword: str) -> re.Pattern[str]:
    # NFKC maps Ⅰ/Ⅱ to i/ii. Keep a requested volume from matching later volumes.
    suffix = "(?![ivx])" if keyword.endswith(("i", "v", "x")) else ""
    return re.compile(re.escape(keyword) + suffix)


@dataclass
class Course:
    title: str
    count: int
    score: float
    comments: list[tuple[str, float, str]] = field(default_factory=list)

    def message(self) -> str:
        rating = f"{self.score:.1f}/5 · {self.count}条评价" if self.count else "暂无评价"
        lines = [f"《{self.title}》 {rating}"]
        for date, score, text in self.comments:
            excerpt = " ".join(text.split())
            if len(excerpt) > COURSE_COMMENT_LENGTH:
                excerpt = excerpt[:COURSE_COMMENT_LENGTH] + "…"
            lines.append(f"• {date[:10]} · {score:.1f}分 “{excerpt}”")
        if self.count and not self.comments:
            lines.append("暂无文字评论")
        return "\n".join(lines)


@dataclass
class Teacher:
    name: str
    dept: str
    courses: list[Course] = field(default_factory=list)
    count: int = 0
    totals: dict[str, float] = field(default_factory=dict)
    comments: list[tuple[str, str, float, str]] = field(default_factory=list)

    def score(self, key: str) -> str:
        return f"{self.totals[key] / self.count:.1f}" if self.count else "暂无"

    def message(self, course: str) -> str:
        lines = [f"🧬 教师画像：{self.name}", f"🏫 院系：{self.dept or '未知'}"]
        if course:
            lines.append(f"📚 查询课程：{course}（仅用于查找，以下为教师总体评价）")
        lines.extend([
            SEPARATOR,
            f"⭐ 综合评分：{self.score('r0')} / 5",
            f"专业水平：{self.score('r1')} | 友善程度：{self.score('r3')}",
            SEPARATOR,
            f"💬 最新评论 (共{self.count}条，展示{len(self.comments)}条)：",
        ])
        for date, title, score, text in self.comments:
            lines.append(f"• [{score:.1f}分] {title} · {date[:10]}\n“{text}”")
        if not self.comments:
            lines.append("暂无评论")
        lines.extend([SEPARATOR, f"🌐 完整评价：{SITE}"])
        return "\n".join(lines)


def _version(stats: dict) -> str:
    version = stats.get("dataVersion") or stats.get("lastUpdated")
    if (not isinstance(version, str) or not version
            or type(stats.get("totalCourses")) is not int
            or type(stats.get("totalReviews")) is not int):
        raise ValueError("missing dataset version")
    return version


def _rating(value: float) -> float:
    if type(value) not in (float, int) or not 0 < value <= 5:
        raise ValueError("invalid rating")
    return value


def _build_catalog(stats: dict, courses: list, reviews: list) -> list[Teacher]:
    if (not isinstance(courses, list) or not isinstance(reviews, list)
            or not courses or len(courses) != stats["totalCourses"]
            or len(reviews) != stats["totalReviews"]):
        raise ValueError("incomplete Huoshui dataset")
    teachers: dict[str, Teacher] = {}
    by_course: dict[str, tuple[Teacher, Course]] = {}
    remaining = {}
    for row in courses:
        # Huoshui's course key is <course ID>:<teacher ID>. Names are not unique.
        cid, name, title, count = row["id"], row["prof"], row["name"], row["cnt"]
        _, _, uid = cid.partition(":")
        if (not uid or cid in by_course or not name.strip() or not title.strip()
                or not isinstance(row.get("dept", ""), str)
                or type(count) is not int or count < 0):
            raise ValueError("invalid course")
        teacher = teachers.setdefault(uid, Teacher(name, row.get("dept", "")))
        if teacher.name != name:
            raise ValueError("inconsistent teacher ID")
        course = Course(title, count, _rating(row["r0"]) if count else 0)
        teacher.courses.append(course)
        teacher.count += count
        if count:
            for key in ("r0", "r1", "r3"):
                teacher.totals[key] = teacher.totals.get(key, 0) + _rating(row[key]) * count
        by_course[cid] = teacher, course
        remaining[cid] = count

    seen = set()
    for row in reviews:
        cid = row["cid"]
        teacher, course = by_course[cid]
        if row["id"] in seen or row["p"] != teacher.name:
            raise ValueError("inconsistent review")
        seen.add(row["id"])
        remaining[cid] -= 1
        text = row["t"].strip()
        if text:
            score = row["r0"]
            if score > 5:
                score /= 3  # The site also normalizes legacy 15-point reviews.
            date = datetime.fromisoformat(row["time"]).isoformat()
            score = _rating(score)
            teacher.comments.append((date, course.title, score, text))
            course.comments.append((date, score, text))
    if any(remaining.values()):
        raise ValueError("review counts do not match courses")
    for teacher in teachers.values():
        for course in teacher.courses:
            course.comments.sort(key=lambda item: item[0], reverse=True)
            del course.comments[COURSE_COMMENT_LIMIT:]
        teacher.comments.sort(key=lambda item: item[0], reverse=True)
        del teacher.comments[4:]
    return sorted(teachers.values(), key=lambda item: item.count, reverse=True)


def _search(catalog: list[Teacher], name: str, course: str) -> list[str]:
    keyword = _course_key(course)
    pattern = _course_pattern(keyword)
    matches = [
        teacher for teacher in catalog if name.casefold() in teacher.name.casefold()
        and (not keyword or any(pattern.search(_course_key(c.title)) for c in teacher.courses))
    ]
    if not matches:
        return ["当前老师没有数据"]
    matches = [t for t in matches if t.name.casefold() == name.casefold()] or matches
    if len(matches) > 5:
        candidates = "、".join(f"{t.name}（{t.dept}）" for t in matches[:24])
        return [
            f"匹配到多位老师（共{len(matches)}位），请补全姓名或添加课程后重试。\n"
            + "候选姓名：" + candidates
            + ("\n还有更多结果未列出。" if len(matches) > 24 else "")
        ]
    return [teacher.message(course) for teacher in matches]


def _search_courses(catalog: list[Teacher], course: str) -> list[str]:
    keyword = _course_key(course)
    if not keyword:
        return [COURSE_USAGE]
    pattern = _course_pattern(keyword)
    results = []
    for teacher in catalog:
        matches = [c for c in teacher.courses if pattern.search(_course_key(c.title))]
        if not matches:
            continue
        matches.sort(key=lambda c: c.count, reverse=True)
        lines = [f"{teacher.name}（{teacher.dept or '院系未知'}）"]
        lines.extend(item.message() for item in matches)
        results.append((sum(c.count for c in matches), "\n".join(lines)))
    results.sort(key=lambda row: row[0], reverse=True)
    return [text for _, text in results] or ["没有找到匹配的课程，请换个关键词试试。"]


async def _download(client: httpx.AsyncClient, dataset: str, version: str = "") -> bytes:
    for attempt in range(2):
        try:
            response = await client.get(
                f"data/{dataset}.json", params={"v": version} if version else None,
            )
            response.raise_for_status()
            return response.content
        except httpx.HTTPStatusError as exc:
            if attempt or exc.response.status_code not in _RETRY_STATUSES:
                raise
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
            if attempt:
                raise
        await asyncio.sleep(RETRY_DELAY)
    raise RuntimeError("unreachable teacher retry state")


def _read_cache() -> tuple[str, list[Teacher]]:
    stats, courses, reviews = json.loads(CACHE_PATH.read_bytes())
    return _version(stats), _build_catalog(stats, courses, reviews)


def _install(stats: dict, courses: bytes, reviews: bytes) -> list[Teacher]:
    catalog = _build_catalog(stats, json.loads(courses), json.loads(reviews))
    path = None
    try:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=CACHE_PATH.parent, delete=False) as tmp:
            path = Path(tmp.name)
            tmp.writelines([b"[", json.dumps(stats).encode(), b",", courses, b",", reviews, b"]"])
        path.replace(CACHE_PATH)
    except OSError:
        logger.warning("Cannot save Huoshui cache", exc_info=True)
        if path is not None:
            with suppress(OSError):
                path.unlink()
    return catalog


@dataclass
class _Mirror:
    client: httpx.AsyncClient = field(default_factory=lambda: httpx.AsyncClient(
        base_url=SITE, timeout=httpx.Timeout(20, connect=7),
    ))
    version: str = ""
    catalog: list[Teacher] = field(default_factory=list)
    next_check: float = 0
    refresh: asyncio.Task | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def _refresh(self) -> None:
        try:
            async with asyncio.timeout(REFRESH_TIMEOUT):
                stats = json.loads(await _download(self.client, "stats"))
                version = _version(stats)
                if version != self.version:
                    async with asyncio.TaskGroup() as group:
                        courses = group.create_task(_download(self.client, "courses", version))
                        reviews = group.create_task(_download(self.client, "reviews", version))
                    self.catalog = await asyncio.to_thread(
                        _install, stats, courses.result(), reviews.result(),
                    )
                    self.version = version
        except Exception:
            logger.warning("Huoshui refresh failed", exc_info=True)
            self.next_check = asyncio.get_running_loop().time() + 60
        else:
            self.next_check = asyncio.get_running_loop().time() + CHECK_INTERVAL

    async def get(self) -> list[Teacher]:
        async with self.lock:
            if self.refresh is None:
                try:
                    self.version, self.catalog = await asyncio.to_thread(_read_cache)
                except FileNotFoundError:
                    pass
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    logger.warning("Ignoring unreadable Huoshui cache", exc_info=True)
            if self.refresh is None or (
                self.refresh.done() and asyncio.get_running_loop().time() >= self.next_check
            ):
                self.refresh = asyncio.create_task(self._refresh())
        # A slow download may outlive the first query. Other queries share it.
        if not self.catalog:
            await asyncio.shield(self.refresh)
        return self.catalog


_mirrors: dict[asyncio.AbstractEventLoop, _Mirror] = {}


async def close_teacher_client() -> None:
    mirror = _mirrors.pop(asyncio.get_running_loop(), None)
    if mirror is not None:
        if mirror.refresh is not None:
            mirror.refresh.cancel()
            await asyncio.gather(mirror.refresh, return_exceptions=True)
        await mirror.client.aclose()


async def _get_catalog() -> list[Teacher]:
    loop = asyncio.get_running_loop()
    if loop not in _mirrors:
        _mirrors[loop] = _Mirror()
    try:
        async with asyncio.timeout(QUERY_TIMEOUT):
            return await _mirrors[loop].get()
    except TimeoutError:
        return []


async def query_teachers(name: str, course: str = "") -> list[str]:
    if not name:
        return [USAGE]
    catalog = await _get_catalog()
    return _search(catalog, name, course) if catalog else [FAILURE]


async def query_courses(course: str) -> list[str]:
    if not course.strip():
        return [COURSE_USAGE]
    catalog = await _get_catalog()
    return _search_courses(catalog, course) if catalog else ["课程查询失败，请稍后再试"]
