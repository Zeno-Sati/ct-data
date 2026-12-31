"""课程与互动：海报读字、报名时间、和本年课程对上，读不准就留空。"""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import courses  # noqa: E402

POSTERS = json.loads((HERE / "fixtures/ganluyu-posters.json").read_text())
HOME = (HERE / "fixtures/ganluyu-courses.html").read_text()
TODAY = dt.date(2026, 12, 27)


def post(number, at, title, text="", posters=(), links=()):
    return {"id": number, "at": at + "+00:00", "link": f"https://www.ganluyu.net/{number}/", "title": title, "text": text, "posters": list(posters), "links": list(links)}


JANUARY = post(1, "2026-12-22T04:49:28", "2027年1月线上禅修指导January 2027 Online Meditation Guidance",
               "截止時間：ApplicationDeadline: 2026-12-25 23:59 (曼谷時間 | Bangkok Time)：https://hk.mikecrm.com/1yHFtpZ", ["2027-01总表"])
MALAYSIA = post(2, "2026-12-15T02:03:19", "报名开始：大馬第五屆四念處禪修課程資訊 The 5th Malaysian Satipatthana Meditation Retreat", "详情", ["海报"], ["https://www.shineling.org/retreat/"])
YEARLY = post(3, "2026-10-22T21:00:00", "2027年中文四念处禅修课程 Satipaṭṭhāna Meditation Retreats 2027", "", ["全年海报"])
DETAIL = "報名開放：2026年12月15日 上午12:00AM 報名截止：2026年12月21日 晚上23:59PM"


def build(posts, read=POSTERS.get, page=lambda url: DETAIL, today=TODAY):
    return {item["id"]: item for item in courses.build(posts, courses.parse_retreats(HOME), read, page, today)}


class CoursesTest(unittest.TestCase):
    def test_overview_posters(self):
        def rows(name, year, month):
            found = courses.read_sessions(POSTERS[name]["lines"], year, month)
            return [(one["teacher"], one["start"], one["end"]) for one in found]
        self.assertEqual(rows("2027-01总表", 2027, 1), [("阿姜纳", "2027-01-04T19:00:00+07:00", "2027-01-04T21:30:00+07:00"),
                         ("阿姜沃伊", "2027-01-16T14:30:00+07:00", "2027-01-16T17:00:00+07:00"), ("阿姜妮", "2027-01-24T14:30:00+07:00", "2027-01-24T17:00:00+07:00")])
        self.assertEqual(rows("2025-12总表", 2025, 12), [("阿姜纳", "2025-12-10T19:30:00+08:00", None), ("阿姜松", "2025-12-10T20:00:00+08:00", None), ("阿姜妮", "2025-12-20T15:30:00+08:00", None)])
        self.assertEqual([row[1][:16] for row in rows("2026-04总表", 2026, 4)], ["2026-04-12T14:30", "2026-04-19T15:30", "2026-04-21T19:00"])

    def test_weekday_must_match(self):
        self.assertIsNone(courses.read_sessions(POSTERS["2027-01总表"]["lines"], 2027, 2), "日期和星期对不上，整张不用")
        lines = [line for line in POSTERS["2027-01总表"]["lines"] if line[2] != "16"]
        self.assertIsNone(courses.read_sessions(lines, 2027, 1), "少读一个日子，整张不用")
        lines = [line for line in POSTERS["2027-01总表"]["lines"] if "Bangkok" not in line[2]]
        self.assertIsNone(courses.read_sessions(lines, 2027, 1), "不知道是哪里的时间，不用")

    def test_single_poster(self):
        self.assertEqual(courses.read_single(POSTERS["2026-09阿姜松"]["lines"])["end"], "2026-09-09T21:30:00+07:00")

    def test_guidance(self):
        item = build([JANUARY, YEARLY])["guidance-2027-01"]
        self.assertEqual(item["register_url"], "https://hk.mikecrm.com/1yHFtpZ")
        self.assertEqual((item["register_open"], item["register_close"]), ("2026-12-22T00:00:00+07:00", "2026-12-25T23:59:00+07:00"))
        self.assertEqual(item["title_en"], "January 2027 Online Meditation Guidance")
        only_poster = build([{**JANUARY, "text": ""}])["guidance-2027-01"]
        self.assertEqual((only_poster["register_url"], only_poster["register_close"]), ("https://hk.mikecrm.com/1yHFtpZ", "2026-12-25T23:59:00+07:00"), "正文没写，从海报读")

    def test_unreadable_poster_stays_empty(self):
        item = build([{**JANUARY, "text": ""}], read=lambda url: None)["guidance-2027-01"]
        self.assertEqual([item[key] for key in ("sessions", "register_url", "register_open", "register_close")], [None] * 4)
        self.assertEqual(item["posters"], ["2027-01总表"])

    def test_disagreeing_posters(self):
        wrong = {"lines": [[0.3, 0.3, "阿姜纳 线上互动"], [0.2, 0.6, "2027年1月5日 星期二19:00（曼谷时间）"]], "codes": []}
        read = {**POSTERS, "单张": wrong}.get
        self.assertIsNone(build([{**JANUARY, "posters": ["2027-01总表", "单张"]}], read=read)["guidance-2027-01"]["sessions"])

    def test_retreats(self):
        items = build([JANUARY, MALAYSIA, YEARLY])
        self.assertEqual([key for key in items if key.startswith("retreat")], ["retreat-2027-03-09", "retreat-2027-04-29", "retreat-2027-06-03", "retreat-2027-10-01"])
        first = items["retreat-2027-03-09"]
        self.assertEqual((first["end_date"], first["place_en"], first["title_en"]), ("2027-03-14", "Malaysia · Online", "5th Malaysia Satipatthana Retreat (in Chinese)"))
        self.assertEqual((first["register_open"], first["register_close"]), ("2026-12-15T00:00:00+08:00", "2026-12-21T23:59:00+08:00"))
        self.assertEqual((first["posters"], items["retreat-2027-04-29"]["posters"]), (["海报"], ["全年海报"]))
        self.assertIsNone(items["retreat-2027-06-03"]["notice_at"])
        self.assertEqual(items["retreat-2027-10-01"]["note"], "（同期举办第十八届远程四念处中文课程） 名额：500 人")
        self.assertFalse(any("_link" in item for item in items.values()))

    def test_detail_page_down(self):
        def broken(url):
            raise OSError("打不开")
        item = build([MALAYSIA], page=broken)["retreat-2027-03-09"]
        self.assertEqual((item["register_url"], item["register_close"]), ("https://www.shineling.org/retreat/", None))

    def test_other_organisers_and_results(self):
        taiwan = post(9, "2026-12-20T02:00:00", "第三屆・台灣四念處禪修之旅 · 2027 报名", "", ["台湾海报"])
        result = post(10, "2026-12-21T02:00:00", "第三届台湾四念处课程录取结果查询 报名", "")
        items = build([result, taiwan])
        self.assertIn("notice-9", items)
        self.assertNotIn("notice-10", items)
        self.assertIsNone(items["notice-9"]["register_close"])

    def test_recent_notices(self):
        now = dt.datetime(2026, 12, 30, tzinfo=dt.timezone.utc)
        cancelled = post(11, "2026-12-29T02:00:00", "佛法开示活动取消通知")
        old = post(12, "2026-12-15T23:59:00", "两周前的")
        self.assertEqual(courses.recent_notices([cancelled, JANUARY, old], [], now), [
            {"id": 11, "title": "佛法开示活动取消通知", "at": "2026-12-29T02:00:00+00:00", "url": "https://www.ganluyu.net/11/"},
            {"id": 1, "title": JANUARY["title"], "at": "2026-12-22T04:49:28+00:00", "url": "https://www.ganluyu.net/1/"}])
        january = {"source_url": JANUARY["link"], "start_date": "2027-01-04"}
        titles = lambda items: [n["id"] for n in courses.recent_notices([cancelled, JANUARY], items, now)]
        self.assertEqual(titles([january]), [11])  # 课程里已经有了，不说第二遍；取消通知还在
        self.assertEqual(titles([january | {"start_date": None}]), [11, 1])  # 日期没读出来，照样放

    def test_save_only_when_changed_or_daily(self):
        now = dt.datetime(2026, 12, 30, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "index.json"
            save = lambda notices, hours: courses.save([], notices, now + dt.timedelta(hours=hours), target)
            self.assertEqual([save([], 0), save([], 3), save([{"id": 1}], 6), save([{"id": 1}], 25), save([{"id": 1}], 26)],
                             ["已更新", "没有变化", "已更新", "没有变化", "已更新"])

    def test_unread_poster_keeps_last_reading(self):
        good = {"id": "a", "posters": ["一", "二"], "register_url": "网页", "sessions": [1]}
        blank = {"id": "a", "posters": ["二", "一"], "register_url": "网页", "sessions": None}
        self.assertEqual(courses.keep_read([blank], [good], {"一"}), [good])
        self.assertEqual(courses.keep_read([blank], [good], {"网页"}), [good])
        self.assertEqual(courses.keep_read([blank], [good], set()), [blank])
        changed = blank | {"posters": ["三"]}
        self.assertEqual(courses.keep_read([changed], [good], {"三"}), [changed])

    def test_ocr_result_skips_system_messages(self):
        self.assertEqual(courses.ocr_result('E5RT encountered an STL exception. gpu.\n{"lines": [], "codes": ["a"]}\n'), {"lines": [], "codes": ["a"]})

    def test_line_breaks_inside_tags(self):
        self.assertEqual(courses.parse_retreats(HOME.replace(" class=", "\nclass=").replace("<a href", "<a\nhref")), courses.parse_retreats(HOME))

    def test_home_unreadable_keeps_retreats_and_updates_the_rest(self):
        before = list(build([JANUARY, MALAYSIA, YEARLY]).values())
        kept, complete = courses.home_retreats(lambda: "<html>维护中</html>", before)
        self.assertFalse(complete)
        february = post(20, "2027-01-02T02:00:00", "2027年2月线上禅修指导", "", [])
        after = {item["id"]: item for item in courses.build([february, JANUARY, MALAYSIA, YEARLY], kept, POSTERS.get, lambda url: DETAIL, TODAY)}
        self.assertEqual([after[item["id"]] for item in before], before)
        self.assertIn("guidance-2027-02", after)
        with self.assertRaises(ValueError):
            courses.home_retreats(lambda: "", [])

    def test_unreadable_home_does_not_move_the_time(self):
        now = dt.datetime(2026, 12, 30, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "index.json"
            courses.save([], [], now, target)
            courses.save([{"id": "新"}], [], now + dt.timedelta(hours=30), target, complete=False)
            data = json.loads(target.read_text())
            self.assertEqual((data["checked_at"], data["items"]), (now.isoformat(), [{"id": "新"}]))

    def test_page_changed(self):
        with self.assertRaises(ValueError):
            courses.parse_retreats("<html>维护中</html>")
        with self.assertRaises(ValueError):
            courses.parse_retreats(HOME.replace("3月9日 - 3月14日", "待定"))


if __name__ == "__main__":
    unittest.main()
