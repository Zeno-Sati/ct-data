"""课程与互动：从甘露雨网站读每月线上禅修指导和四念处课程，给觉知 App 用。

GitHub 的云端 Mac 定时跑（.github/workflows/courses.yml）：读通知公告和「本年课程」→ 海报上的字和二维码用 macOS 自带的识别读出来
→ 核对（日期和星期要对得上）→ 有变化才写 courses/index.json。
读不准的一律写 null，不猜；网站读不到就不写，保留上一次的。只用公开信息，不碰任何报名资料。
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

SITE = "https://www.ganluyu.net"
TARGET = Path(__file__).resolve().parents[1] / "courses" / "index.json"
POSTER_OCR = Path(__file__).with_name("poster_ocr.swift")
CACHE = Path(__file__).with_name(".posters-cache.json")
BANGKOK, BEIJING = "+07:00", "+08:00"
TEACHERS = {"阿姜纳": "Ajahn Nat", "阿姜沃伊": "Ajahn Oy", "阿姜妮": "Ajahn Nitiya", "阿姜松": "Ajahn Song",
            "阿姜巴山": "Ajahn Prasan", "阿姜给": "Ajahn Krit", "阿姜宋猜": "Ajahn Somchai"}
PLACES = {"马来西亚": ("Malaysia", BEIJING), "大马": ("Malaysia", BEIJING), "新加坡": ("Singapore", BEIJING),
          "台湾": ("Taiwan", BEIJING), "香港": ("Hong Kong", BEIJING), "泰国": ("Thailand", BANGKOK)}
SIMPLE = str.maketrans("屆馬灣處禪課報開啟時間線國臺", "届马湾处禅课报开启时间线国台")
GUIDANCE = re.compile(r"(20\d\d)年(\d{1,2})月.*?禅修指导")
RETREAT = re.compile(r"四念处.*(课程|之旅)|觉性之旅")
NOT_SIGNUP = re.compile(r"录取|问卷|取消|提醒|说明|日程|承诺|手册|提示|告知|公告：")
DIGITS = "零一二三四五六七八九"


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; courses)"})
    for wait in (3, 10, None):  # 网络断一下就再试，三次都不行才算读不到
        try:
            with urllib.request.urlopen(request, timeout=40) as reply:
                return reply.read()
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)


def plain(markup: str) -> str:
    markup = re.sub(r"(?s)<(script|style).*?</\1>", " ", markup)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", markup))).strip()


def web_url(raw: str) -> str | None:
    """只收 http(s) 网址，中文字转成网址能用的写法。"""
    raw = html.unescape(raw or "").strip()
    parts = urllib.parse.urlsplit(raw)
    if parts.scheme not in ("http", "https") or not re.fullmatch(r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}", parts.netloc):
        return None
    return urllib.parse.quote(raw, safe=":/?#[]@!$&'()*+,;=%-._~")


def posters_of(markup: str) -> list[str]:
    found = [web_url(re.sub(r"-\d+x\d+(?=\.\w+$)", "", raw)) for raw in re.findall(r'<img[^>]+src="([^"]+)"', markup)]
    return list(dict.fromkeys(url for url in found if url))


def make_date(year: int, month: int, day: int) -> dt.date | None:
    try:
        return dt.date(year, month, day)
    except ValueError:
        return None


def weekday_of(text: str) -> int | None:
    found = re.search(r"(?:星期|周)([一二三四五六日天])", text)
    return "一二三四五六日天".index(found[1]) % 7 if found and found[1] != "天" else (6 if found else None)


def tidy(text: str) -> str:
    """识别时数字中间多出来的点：1.5:30、1.1日。"""
    text = re.sub(r"(?<=\d)\.(?=\d)", "", text)
    return re.sub(r"(?<=\d)\.(?=日)", "", text).replace("：", ":").replace("一-", "—").replace("一ー", "—")


def poster_offset(text: str) -> str | None:
    if re.search(r"曼谷时间|Bangkok", text):
        return BANGKOK
    return BEIJING if "北京时间" in text else None


def times_of(text: str) -> tuple[str, str | None] | None:
    found = re.search(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?:\s*[-–—~至]\s*([01]?\d|2[0-3]):([0-5]\d))?", text)
    if not found:
        return None
    return f"{int(found[1]):02}:{found[2]}", f"{int(found[3]):02}:{found[4]}" if found[3] else None


def session(day: dt.date, times: tuple[str, str | None], offset: str, teacher: str) -> dict:
    start, end = times
    return {"start": f"{day}T{start}:00{offset}", "end": f"{day}T{end}:00{offset}" if end and end > start else None,
            "teacher": teacher, "teacher_en": TEACHERS.get(teacher)}


def read_sessions(lines: list, year: int, month: int) -> list[dict] | None:
    """总表：每位老师一行，旁边是几号、星期几、几点。任何一行读不全、或日期和星期对不上，整张都不用。"""
    lines = [(x, y, tidy(text)) for x, y, text in lines]
    offset = poster_offset(" ".join(text for _, _, text in lines))
    rows = [(y, found[0]) for _, y, text in lines if (found := re.search(r"阿姜[\u4e00-\u9fff]{1,2}", text))]
    rows = sorted({name: (y, name) for y, name in reversed(rows)}.values())
    if not rows or not offset:
        return None
    result = []
    for index, (y, name) in enumerate(rows):
        gap = rows[index + 1][0] - y if index + 1 < len(rows) else (y - rows[index - 1][0] if index else 0.1)
        near = [text for _, at, text in sorted(lines, key=lambda line: line[0]) if y - 0.03 <= at < y + min(gap - 0.03, 0.09)] if gap > 0.08 \
            else [text for _, at, text in sorted(lines, key=lambda line: line[0]) if abs(at - y) <= 0.025]
        joined = " ".join(near)
        days = re.findall(r"(?<!\d)(\d{1,2})日", joined) or [text for text in near if re.fullmatch(r"\d{1,2}", text)]
        day = make_date(year, month, int(days[0])) if len(set(days)) == 1 else None
        times = times_of(joined)
        if not day or not times or weekday_of(joined) != day.weekday():
            return None
        result.append(session(day, times, offset, name))
    return sorted(result, key=lambda item: item["start"])


def read_single(lines: list) -> dict | None:
    """单张：一位老师，写全了年月日。"""
    text = tidy(" ".join(line[2] for line in lines))
    teachers = set(re.findall(r"阿姜[\u4e00-\u9fff]{1,2}", text.replace("线上互动", " ")))
    day = re.search(r"(20\d\d)年(\d{1,2})月(\d{1,2})日", text)
    when = make_date(int(day[1]), int(day[2]), int(day[3])) if day else None
    times, offset = times_of(text), poster_offset(text)
    if len(teachers) != 1 or not when or not times or not offset or weekday_of(text[day.end():]) != when.weekday():
        return None
    return session(when, times, offset, teachers.pop())


def clock24(text: str) -> str:
    """上午 12:00AM → 00:00；下午 3:00 → 15:00；晚上 23:59PM → 23:59。"""
    hour, minute = map(int, re.search(r"(\d{1,2}):(\d{2})", text).groups())
    if re.search(r"下午|晚上|[Pp][Mm]", text) and hour < 12:
        hour += 12
    elif re.search(r"上午|[Aa][Mm]", text) and hour == 12:
        hour = 0
    return f"{min(hour, 23):02}:{minute:02}"


def read_window(text: str, posted: dt.date, offset: str) -> tuple[str | None, str | None]:
    """报名从哪天到哪天。只写了日期的，截止算到那天结束。和发布日期差得离谱的不用。"""
    text = tidy(text)
    clock = r"\s*((?:上午|下午|晚上)?\s*\d{1,2}:\d{2}\s*(?:[AaPp][Mm])?)?"
    full = r"(20\d\d)[年-](\d{1,2})[月-](\d{1,2})日?"
    opened = closed = None
    both = re.search(rf"报名(?:表单)?(?:开放)?的?时间\D{{0,28}}(?:20\d\d\s*)?(\d{{1,2}})月(\d{{1,2}})日{clock}\s*[^\d月日]{{1,6}}\s*(\d{{1,2}})月(\d{{1,2}})日{clock}", text)
    if both:
        def near(month: str, day: str) -> dt.date | None:
            options = [make_date(posted.year + add, int(month), int(day)) for add in (-1, 0, 1)]
            return min((one for one in options if one), key=lambda one: abs((one - posted).days), default=None)
        first, last = near(both[1], both[2]), near(both[4], both[5])
        if first and last:
            opened, closed = (first, both[3] or "00:00"), (last, both[6] or "23:59")
    start = re.search(rf"报名开放\s*:\s*{full}{clock}", text)
    stop = re.search(rf"(?:报名)?截止(?:时间|时闲)?\s*:?\s*(?:Application\s*Deadline\s*:?)?\s*{full}{clock}", text)
    if start and (day := make_date(int(start[1]), int(start[2]), int(start[3]))):
        opened = (day, start[4] or "00:00")
    if stop and (day := make_date(int(stop[1]), int(stop[2]), int(stop[3]))):
        closed = (day, stop[4] or "23:59")
    if closed and not -1 <= (closed[0] - posted).days <= 120:
        closed = None
    if opened and (abs((opened[0] - posted).days) > 45 or (closed and opened[0] > closed[0])):
        opened = None
    stamp = lambda one: f"{one[0]}T{clock24(one[1])}:00{offset}" if one else None
    return stamp(opened), stamp(closed)


def ordinal(word: str) -> int | None:
    if word.isdigit():
        return int(word)
    tens, _, ones = word.partition("十") if "十" in word else ("零", "", word)
    try:
        return (DIGITS.index(tens) if tens else 1) * 10 + (DIGITS.index(ones) if ones else 0)
    except ValueError:
        return None


def editions(title: str) -> set[int]:
    found = re.findall(r"第([一二三四五六七八九十\d、]+)届", title.translate(SIMPLE))
    return {number for group in found for word in group.split("、") if (number := ordinal(word))}


def place_of(text: str) -> tuple[str, str, str] | None:
    return next(((zh, *known) for zh, known in PLACES.items() if zh in text), None)


def english_name(title: str, place: tuple[str, str, str] | None) -> str | None:
    numbers = editions(title)
    remote = "远程" in title
    if len(numbers) != 1 or not (place or remote):
        return None
    number = numbers.pop()
    tail = "th" if 10 <= number % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    where = "Online" if remote else place[1]
    return f"{number}{tail} {where} Satipatthana Retreat (in Chinese)" + (" · returning students" if "旧生" in title else "")


def parse_retreats(page: str) -> list[dict]:
    """首页「本年课程」。"""
    page = re.sub(r"\s+", " ", page)  # 网站的压缩方式会变，标签里有时换行（2026-12-31）
    year = re.search(r'medi-ret-header-prefix">\s*(20\d\d)年', page)
    cards = re.split(r'<div class="medi-ret-card[^"]*">', page.split("<style", 1)[0] if 'medi-ret-card' in page.split("<style", 1)[0] else page)[1:]
    if not year or not cards:
        raise ValueError("甘露雨首页的「本年课程」样子变了")
    items = []
    for card in cards:
        card = card.split("<style", 1)[0]
        days = re.search(r'medi-ret-date-badge">\s*(\d{1,2})月(\d{1,2})日\s*[-–—]\s*(\d{1,2})月(\d{1,2})日', card)
        title = re.search(r'medi-ret-name">([\s\S]*?)</h3>', card)
        if not days or not title:
            raise ValueError("看不懂「本年课程」里的一项：" + plain(card)[:60])
        name = plain(title[1])
        first = make_date(int(year[1]), int(days[1]), int(days[2]))
        last = make_date(int(year[1]) + (int(days[3]) < int(days[1])), int(days[3]), int(days[4]))
        if not first or not last or not 0 <= (last - first).days <= 40:
            raise ValueError(f"课程日期不对：{name}")
        notes = [plain(one) for one in re.findall(r'<p class="medi-ret-meta">([\s\S]*?)</p>', card)]
        where = next((found[1].strip() for note in notes if (found := re.search(r"(?:地点|形式)：(.+)", note))), None)
        notes = [part.strip() for note in notes for part in note.split("|")]
        need = re.search(r'medi-ret-requirement[^>]*>([\s\S]*?)</div>', card)
        link = re.search(r'<a href="([^"]+)"', card)
        place = place_of(name)
        english = [place[1]] if place else []
        if where and "线上" in where:
            english.append("Online")
        items.append({"id": f"retreat-{first}", "kind": "retreat", "title": name, "title_en": english_name(name, place),
                      "source_url": f"{SITE}/#kecheng", "posters": [], "register_url": None, "register_open": None, "register_close": None,
                      "notice_at": None, "sessions": None, "start_date": str(first), "end_date": str(last), "place": where,
                      "place_en": " · ".join(english) or None, "online": bool(where and "线上" in where),
                      "note": " ".join([note for note in notes if note and not re.match(r"(地点|形式)：", note)] + ([plain(need[1])] if need else [])) or None,
                      "_link": web_url(link[1]) if link else None})
    return items


def guidance_items(posts: list[dict], read, today: dt.date) -> list[dict]:
    items = {}
    for post in posts:
        found = GUIDANCE.search(post["title"])
        if not found:
            continue
        year, month = int(found[1]), int(found[2])
        key = f"guidance-{year}-{month:02}"
        if key in items or (year, month) < (today.year, today.month):
            continue
        posted = dt.date.fromisoformat(post["at"][:10])
        # 有的月份每位老师另发一篇「线上互动」，和总表同一天
        single = [other for other in posts if "线上互动" in other["title"] and not GUIDANCE.search(other["title"])
                  and abs((dt.date.fromisoformat(other["at"][:10]) - posted).days) <= 1]
        posters = list(dict.fromkeys(url for one in [post, *single] for url in one["posters"]))
        sessions, seen_singles, link, text, main = None, [], None, post["text"], []
        for url in posters:
            seen = read(url)
            if not seen:
                continue
            words = " ".join(line[2] for line in seen["lines"])
            codes = [code for raw in seen["codes"] if (code := web_url(raw))]
            if codes or "报名" in words:
                main.append(url)
                link = link or (codes[0] if len(set(codes)) == 1 else None)
                text += " " + words
                sessions = sessions or read_sessions(seen["lines"], year, month)
            elif (one := read_single(seen["lines"])) and one["start"].startswith(f"{year}-{month:02}-"):
                seen_singles.append(one)
        if sessions and seen_singles:  # 两处都写了，要对得上
            spots = {(one["teacher"], one["start"][:16]) for one in sessions}
            if any((one["teacher"], one["start"][:16]) not in spots for one in seen_singles):
                sessions = None
        links = [found_url for raw in re.findall(r"https?://[^\s<>\"'，。）]+", post["text"]) if (found_url := web_url(raw))]
        opened, closed = read_window(text, posted, poster_offset(text) or BANGKOK)
        english = re.search(r"[A-Z][a-z]+ 20\d\d [A-Za-z ]+$", post["title"].strip(" )）"))
        items[key] = {"id": key, "kind": "guidance", "title": f"{year}年{month}月线上禅修指导",
                      "title_en": english[0].strip() if english else f"{dt.date(year, month, 1):%B %Y} Online Meditation Guidance",
                      "source_url": post["link"], "posters": main + [url for url in posters if url not in main],
                      "register_url": links[0] if links else link, "register_open": opened, "register_close": closed,
                      "notice_at": post["at"], "sessions": sessions, "start_date": sessions[0]["start"][:10] if sessions else None,
                      "end_date": sessions[-1]["start"][:10] if sessions else None, "place": "线上", "place_en": "Online", "online": True, "note": None}
    return list(items.values())


def join_notices(retreats: list[dict], posts: list[dict], read, page, today: dt.date) -> list[dict]:
    """课程的报名通知：和「本年课程」里的同一期对上；对不上的（比如别处主办的）单独列一项。"""
    yearly = next((post for post in posts if re.search(r"^20\d\d年.*四念处.*课程", post["title"])), None)
    extra = []
    for post in reversed(posts):  # 从旧到新，最新的通知说了算
        title = post["title"].translate(SIMPLE)
        posted = dt.date.fromisoformat(post["at"][:10])
        if post is yearly or "报名" not in title + post["text"].translate(SIMPLE) or not RETREAT.search(title) or NOT_SIGNUP.search(title) or (today - posted).days > 200:
            continue
        place, numbers = place_of(title), editions(title)
        links = [url for url in post["links"] if not url.startswith(SITE + "/wp-content")]
        same = [item for item in retreats if posted < dt.date.fromisoformat(item["start_date"]) and (
            (item["_link"] and item["_link"].rstrip("/") in [url.rstrip("/") for url in links])
            or (place and numbers & editions(item["title"]) and (found := place_of(item["title"])) and found[1] == place[1]))]
        offset = place[2] if place else BANGKOK
        text, codes = post["text"], []
        for url in post["posters"][:2]:
            if seen := read(url):
                text += " " + " ".join(line[2] for line in seen["lines"])
                codes += [code for raw in seen["codes"] if (code := web_url(raw))]
        if links and not links[0].startswith(SITE):
            try:
                text += " " + plain(page(links[0]))
            except Exception as error:  # 详情页打不开不影响其他
                print("详情页读不到", links[0], error, file=sys.stderr)
        text = text.translate(SIMPLE)
        opened, closed = read_window(text, posted, offset)
        news = {"posters": post["posters"], "source_url": post["link"], "notice_at": post["at"], "register_open": opened, "register_close": closed,
                "register_url": links[0] if links else (codes[0] if len(set(codes)) == 1 else None)}
        for item in same:
            item.update(news)
        if not same and (today - posted).days <= 45:
            english = re.search(r"[A-Z][A-Za-z0-9 ]{12,}$", post["title"])
            extra = [one for one in extra if one["title"] != post["title"]]
            extra.append({"id": f"notice-{post['id']}", "kind": "retreat", "title": post["title"], "title_en": english[0].strip() if english else None,
                          **news, "sessions": None, "start_date": None, "end_date": None, "place": place[0] if place else None,
                          "place_en": place[1] if place else None, "online": "Zoom" in text or "线上" in title, "note": None})
    for item in retreats:
        item.pop("_link", None)
        if not item["posters"] and yearly:
            item["posters"] = yearly["posters"]
    return retreats + extra


def load_posts(raw: bytes) -> list[dict]:
    posts = []
    for post in json.loads(raw):
        markup = post["content"]["rendered"]
        posts.append({"id": post["id"], "at": post["date_gmt"] + "+00:00", "link": web_url(post["link"]),
                      "title": re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", post["title"]["rendered"]))).strip(), "text": plain(markup),
                      "posters": posters_of(markup), "links": [url for one in re.findall(r'href="(https?://[^"]+)"', markup) if (url := web_url(one))]})
    if not posts:
        raise ValueError("甘露雨的通知公告是空的")
    return sorted(posts, key=lambda post: post["at"], reverse=True)


def ocr_result(output: str) -> dict:
    """系统自己的提示会混在前后，只取结果那一行。"""
    return json.loads(next(line for line in output.splitlines() if line.startswith("{")))


def poster_reader(failed: set[str]):
    """读过的海报记在缓存里，同一张不重读；没读成的记进 failed。"""
    try:
        cache = json.loads(CACHE.read_text())
    except (OSError, ValueError):
        cache = {}

    def read(url: str) -> dict | None:
        if url not in cache:
            try:
                with tempfile.NamedTemporaryFile(suffix=".img") as image:
                    image.write(fetch(url))
                    image.flush()
                    done = subprocess.run(["swift", str(POSTER_OCR), image.name], capture_output=True, text=True, timeout=120, check=True)
                cache[url] = ocr_result(done.stdout)
            except Exception as error:  # 这张下次再读
                print("海报没读成", url, str(error)[:120], (getattr(error, "stderr", None) or "")[:300], file=sys.stderr)
                failed.add(url)
                return None
            CACHE.write_text(json.dumps(cache, ensure_ascii=False))
        return cache[url]
    return read


def home_retreats(load, old: list[dict]) -> tuple[list[dict], bool]:
    """首页读不到、读不懂：本年课程先用上次的，每月互动和通知照常更新。第二个值：首页这次读成了没有。"""
    try:
        return parse_retreats(load()), True
    except Exception as error:
        kept = [{**item, "_link": None} for item in old if item["id"].startswith("retreat-")]
        if not kept:
            raise
        print("首页没读成，本年课程用上次的：", error, file=sys.stderr)
        return kept, False


def build(posts: list[dict], retreats: list[dict], read, page, today: dt.date) -> list[dict]:
    items = guidance_items(posts, read, today) + join_notices(retreats, posts, read, page, today)
    return sorted(items, key=lambda item: item["start_date"] or (item["notice_at"] or "9")[:10])


def keep_read(items: list[dict], old: list[dict], failed: set[str]) -> list[dict]:
    """这次有海报或报名网页没读成、而海报还是那几张：用上次读好的，不拿空的盖掉。"""
    before = {item["id"]: item for item in old}
    return [before[item["id"]] if failed & {*item["posters"], item["register_url"]} and item["id"] in before
            and set(before[item["id"]]["posters"]) == set(item["posters"]) else item for item in items]


def recent_notices(posts: list[dict], items: list[dict], now: dt.datetime) -> list[dict]:
    """最近两周、课程里没有的通知：只给标题和原文网址，不解读。临时取消、改期、加场都在这里看得到。
    已经读成课程（有日期）的那篇不再说一遍；没读出日期的照样放，免得漏掉。"""
    listed = {item["source_url"] for item in items if item["start_date"]}
    return [{"id": post["id"], "title": post["title"], "at": post["at"], "url": post["link"]} for post in posts
            if post["title"] and post["link"] and post["link"] not in listed and now - dt.datetime.fromisoformat(post["at"]) <= dt.timedelta(days=14)]


def save(items: list[dict], notices: list[dict], now: dt.datetime, target: Path = TARGET, complete: bool = True) -> str:
    """有变化才写；没变化也每天写一次，网站靠这个时间知道这里还在读。
    首页没读成时时间不动：三天还没好，App 就请大家去甘露雨看。"""
    old = json.loads(target.read_text()) if target.is_file() else {}
    if old.get("items") == items and old.get("notices") == notices and now - dt.datetime.fromisoformat(old["checked_at"]) < dt.timedelta(hours=20):
        return "没有变化"
    checked = now.isoformat(timespec="seconds") if complete else old["checked_at"]
    data = {"version": 1, "source": SITE + "/", "checked_at": checked, "items": items, "notices": notices}
    target.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    return "已更新"


def main() -> None:
    now = dt.datetime.now(dt.timezone.utc)
    query = "per_page=50&categories=1&_fields=id,date_gmt,link,title,content"
    posts = load_posts(fetch(f"{SITE}/wp-json/wp/v2/posts?{query}"))
    failed: set[str] = set()

    def page(url: str) -> str:
        try:
            return fetch(url).decode("utf-8", "replace")
        except Exception:
            failed.add(url)
            raise
    old = json.loads(TARGET.read_text()).get("items", []) if TARGET.is_file() else []
    retreats, complete = home_retreats(lambda: fetch(SITE + "/").decode("utf-8", "replace"), old)
    items = build(posts, retreats, poster_reader(failed), page, now.astimezone(dt.timezone(dt.timedelta(hours=7))).date())
    if failed:
        items = keep_read(items, old, failed)
    notices = recent_notices(posts, items, now)
    if "--dry" in sys.argv:
        print(json.dumps({"items": items, "notices": notices}, ensure_ascii=False, indent=1))
        return
    print(now.isoformat(timespec="minutes"), len(items), "项", save(items, notices, now, complete=complete))


if __name__ == "__main__":
    main()
