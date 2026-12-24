import asyncio
from collections import Counter

import httpx
import pytest
import pytest_asyncio

from qq_personal_bot import teachers


@pytest_asyncio.fixture(autouse=True)
async def clean_clients(monkeypatch, tmp_path):
    monkeypatch.setattr(teachers, "CACHE_PATH", tmp_path / "teachers.json")
    monkeypatch.setattr(teachers, "RETRY_DELAY", 0)
    yield
    await teachers.close_teacher_client()


def course(cid, name="吴晓", title="程序设计", dept="计算机", count=0, score=0):
    return {"id": cid, "prof": name, "name": title, "dept": dept, "cnt": count,
            "r0": score, "r1": score, "r3": score}


def review(i, cid="1:1", name="吴晓", score=4):
    return {"id": str(i), "cid": cid, "p": name, "t": f"评价{i}", "r0": score,
            "time": f"2026-01-{i:02} 08:00"}


def dataset(courses=None, reviews=None, version="v1"):
    courses = courses if courses is not None else [course("1:1")]
    reviews = reviews or []
    return {
        "stats": {"totalCourses": len(courses), "totalReviews": len(reviews),
                  "dataVersion": version, "lastUpdated": "2026-12-12 08:39"},
        "courses": courses, "reviews": reviews,
    }


def install_client(monkeypatch, data, failure=None):
    requests = Counter()
    factory = httpx.AsyncClient

    def handler(request):
        assert request.url.scheme == "https" and request.url.host == "zxhyczx.github.io"
        key = request.url.path.split("/")[-1].removesuffix(".json")
        assert request.url.path == f"/huoshui-scraper/data/{key}.json"
        version = data["stats"].get("dataVersion") or data["stats"]["lastUpdated"]
        assert dict(request.url.params) == ({} if key == "stats" else {"v": version})
        requests[key] += 1
        if failure and (response := failure(key, requests[key])) is not None:
            return response
        return httpx.Response(200, json=data[key])

    monkeypatch.setattr(teachers.httpx, "AsyncClient", lambda **kw: factory(
        **kw, transport=httpx.MockTransport(handler)))
    return requests


@pytest.mark.parametrize("text,expected", [
    ("查老师", ("", "")), ("查老师 吴晓", ("吴晓", "")),
    ("查老师 龙 模拟 电子技术", ("龙", "模拟 电子技术")),
    ("查老师   龙   模拟电子技术  ", ("龙", "模拟电子技术")),
    ("查老师吴晓", None), ("其他指令", None),
])
def test_parse(text, expected):
    assert teachers.parse_teacher_command(text) == expected


@pytest.mark.asyncio
async def test_course_search_groups_by_teacher_and_rates_only_matched_courses(monkeypatch):
    data = dataset([
        course("1:1", title="高等数学Ⅰ", count=1, score=4),
        course("2:1", title="高等数学Ⅱ"),
        course("3:1", title="程序设计", count=1, score=1),
        course("1:2", title="高等数学Ⅰ", dept="数学", count=2, score=5),
        course("4:3", name="其他老师", title="化学"),
    ], [review(1), review(2, "3:1"), review(3, "1:2"), review(4, "1:2")])
    requests = install_client(monkeypatch, data)
    assert teachers.parse_course_command("查课程表") is None
    assert teachers.parse_course_command("查课程  高等 数学 ") == "高等 数学"
    assert await teachers.query_courses("") == [teachers.COURSE_USAGE]
    assert not requests
    first, second = await teachers.query_courses("高等 数学")
    assert "吴晓（数学）" in first and "5.0/5 · 2条评价" in first
    assert "吴晓（计算机）" in second and "4.0/5 · 1条评价" in second
    assert first.index("“评价4”") < first.index("“评价3”")
    assert "“评价1”" not in first and "“评价1”" in second
    assert "“评价2”" not in second and "“评价3”" not in second
    assert "《高等数学Ⅱ》 暂无评价" in second and "程序设计" not in second
    assert await teachers.query_courses("高等数学ii") == ["吴晓（计算机）\n《高等数学Ⅱ》 暂无评价"]
    assert "没有找到" in (await teachers.query_courses("不存在"))[0]
    assert len(await teachers.query_teachers("吴晓")) == 2
    assert sum(requests.values()) == 3


@pytest.mark.asyncio
async def test_course_reviews_survive_newer_unrelated_reviews_and_skip_blank_text(monkeypatch):
    reviews = [review(3, score=12), review(1), review(4), review(2)]
    reviews[2]["t"] = "  "
    reviews[3]["t"] = "长" * 121
    reviews.extend(review(i, "2:1") for i in range(5, 10))
    data = dataset([
        course("1:1", title="英语Ⅰ", count=4, score=4),
        course("2:1", title="英语Ⅱ", count=5, score=5),
    ], reviews)
    install_client(monkeypatch, data)
    text, = await teachers.query_courses("英语Ⅰ")
    assert "2026-01-03 · 4.0分 “评价3”" in text
    assert "长" * 120 + "…" in text
    assert "评价1" not in text and "评价9" not in text
    both, = await teachers.query_courses("英语")
    assert both.index("《英语Ⅱ》") < both.index("评价9") < both.index("评价8")
    assert both.index("评价8") < both.index("《英语Ⅰ》") < both.index("评价3")
    teacher, = await teachers.query_teachers("吴晓")
    assert "评价6" in teacher and "评价3" not in teacher


@pytest.mark.asyncio
async def test_weighted_teacher_scores_latest_comments_and_course_filter(monkeypatch):
    data = dataset([
        course("1:1", title="基础", count=4, score=4),
        course("2:1", title="模拟电子技术", count=1, score=1),
        course("3:1", title="实验"),
        course("4:2", name="吴晓青"),
    ], [review(i) for i in (2, 4, 1, 3)] + [review(5, "2:1", score=12)])
    data["courses"][0].update(r1=5, r3=3)
    install_client(monkeypatch, data)
    text, = await teachers.query_teachers("吴", "模拟 电子")
    assert "教师画像：吴晓\n" in text and "以下为教师总体评价" in text
    assert "综合评分：3.4 / 5" in text
    assert "专业水平：4.2 | 友善程度：2.6" in text
    assert "共5条，展示4条" in text
    assert "[4.0分] 模拟电子技术 · 2026-01-05" in text
    assert text.index("评价5") < text.index("评价4") < text.index("评价3") < text.index("评价2")
    assert "评价1" not in text
    assert "完整评价：https://zxhyczx.github.io/huoshui-scraper/" in text
    assert await teachers.query_teachers("吴晓", "不存在") == ["当前老师没有数据"]


@pytest.mark.asyncio
async def test_same_name_different_ids_never_mix_reviews(monkeypatch):
    data = dataset([
        course("1:1", count=1, score=4),
        course("1:2", dept="数学", title="高数", count=1, score=2),
        course("1:3", name="吴晓青"),
    ], [review(1), review(2, "1:2", score=2)])
    install_client(monkeypatch, data)
    first, second = await teachers.query_teachers("吴晓")
    assert "计算机" in first and "评价1" in first and "评价2" not in first
    assert "数学" in second and "评价2" in second and "评价1" not in second
    selected, = await teachers.query_teachers("吴晓", "高数")
    assert "数学" in selected and "评价1" not in selected
    assert len(await teachers.query_teachers("吴")) == 3


@pytest.mark.asyncio
async def test_exact_name_priority_many_and_empty(monkeypatch):
    data = dataset([course(f"1:{i}", f"吴晓{i}") for i in range(26)] + [course("1:99")])
    install_client(monkeypatch, data)
    text, = await teachers.query_teachers("吴晓")
    assert "暂无评论" in text and "综合评分：暂无" in text
    many, = await teachers.query_teachers("吴")
    assert "共27位" in many and "还有更多" in many and "吴晓24" not in many
    assert await teachers.query_teachers("龙") == ["当前老师没有数据"]
    assert await teachers.query_teachers("") == [teachers.USAGE]


@pytest.mark.asyncio
@pytest.mark.parametrize("target", ["stats", "courses", "reviews"])
@pytest.mark.parametrize("failure", [httpx.ConnectTimeout, httpx.ReadError, 503])
async def test_transient_failures_retry_only_affected_file(monkeypatch, target, failure):
    def fail(key, attempt):
        if key == target and attempt == 1:
            if isinstance(failure, int):
                return httpx.Response(failure)
            raise failure("network failure")

    requests = install_client(monkeypatch, dataset(), fail)
    assert "教师画像" in (await teachers.query_teachers("吴晓"))[0]
    assert requests[target] == 2 and sum(requests.values()) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 403, 404, 429])
async def test_permanent_error_does_not_retry(monkeypatch, status):
    requests = install_client(monkeypatch, dataset(), lambda *_: httpx.Response(status))
    assert await teachers.query_teachers("吴晓") == [teachers.FAILURE]
    assert requests == {"stats": 1}


@pytest.mark.asyncio
async def test_parallel_queries_and_restart_use_one_snapshot(monkeypatch):
    data = dataset()
    data["stats"].pop("dataVersion")
    requests = install_client(monkeypatch, data)
    replies = await asyncio.gather(*(teachers.query_teachers("吴晓") for _ in range(5)))
    assert all("吴晓" in reply[0] for reply in replies)
    assert requests == {"stats": 1, "courses": 1, "reviews": 1}
    client = teachers._mirrors[asyncio.get_running_loop()].client
    await teachers.close_teacher_client()
    assert client.is_closed
    assert "吴晓" in (await teachers.query_teachers("吴晓"))[0]
    await teachers._mirrors[asyncio.get_running_loop()].refresh
    assert requests == {"stats": 2, "courses": 1, "reviews": 1}


@pytest.mark.asyncio
async def test_timeout_does_not_cancel_shared_download(monkeypatch):
    monkeypatch.setattr(teachers, "QUERY_TIMEOUT", 0.05)
    monkeypatch.setattr(teachers, "RETRY_DELAY", 0.15)
    requests = install_client(monkeypatch, dataset(), lambda _, n: httpx.Response(503) if n == 1 else None)
    assert await teachers.query_teachers("吴晓") == [teachers.FAILURE]
    assert requests == {"stats": 1}
    await teachers._mirrors[asyncio.get_running_loop()].refresh
    assert "吴晓" in (await teachers.query_teachers("吴晓"))[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["missing", "mismatch", "duplicate", "offline", "bad_id"])
async def test_failed_update_keeps_previous_cache_then_recovers(monkeypatch, problem):
    data = dataset()
    offline = False
    install_client(monkeypatch, data, lambda *_: httpx.Response(503) if offline else None)
    assert "吴晓" in (await teachers.query_teachers("吴晓"))[0]
    saved = teachers.CACHE_PATH.read_bytes()
    mirror = teachers._mirrors[asyncio.get_running_loop()]
    data.update(dataset([course("1:1", count=2, score=4)], [review(1), review(2)], "v2"))
    if problem == "missing":
        data["reviews"].pop()
    elif problem == "duplicate":
        data["reviews"][1]["id"] = "1"
    elif problem == "mismatch":
        data["reviews"][1]["p"] = "其他人"
    elif problem == "bad_id":
        data["reviews"][1]["cid"] = "2:1"
    else:
        offline = True
    mirror.next_check = 0
    assert "暂无评论" in (await teachers.query_teachers("吴晓"))[0]
    await mirror.refresh
    assert mirror.version == "v1" and teachers.CACHE_PATH.read_bytes() == saved
    offline = False
    data.update(dataset([course("1:1", count=1, score=4)], [review(3)], "v3"))
    mirror.next_check = 0
    await teachers.query_teachers("吴晓")
    await mirror.refresh
    assert "评价3" in (await teachers.query_teachers("吴晓"))[0]
    assert teachers._read_cache()[0] == "v3"
