import unittest
from datetime import datetime, date, timedelta
from unittest.mock import patch
import tempfile
import gzip
import hashlib
import io
import os
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import app

from app import extract_detail, parse_eyefree, parse_kbuwel


class ParserTests(unittest.TestCase):
    def test_recent_window_and_order(self):
        for today in (date(2026,10,15), date(2026,1,2), date(2024,3,1)):
            items = [app.Notice("테스트", str(i), "작성자", datetime.combine(today-timedelta(days=i), datetime.min.time()), "https://example.org") for i in range(-1,30)]
            result = app.recent_notices(items, today)
            self.assertEqual(len(result),14)
            self.assertEqual(result[0].date.date(), today)
            self.assertEqual(result[-1].date.date(), today-timedelta(days=13))

    def test_generic_sites(self):
        rows = [
            ('SH공사','https://www.i-sh.co.kr/list.do', '<td>1</td><td><a href="#" onclick="getDetailView(\'42\');">SH 제목</a></td><td>담당부서</td><td>2026-10-15</td>', 'https://www.i-sh.co.kr/view.do?seq=42'),
            ('동시복','https://www.dongsibok.or.kr/weel_bbs/board.php?bo_table=bbs_notice','<td><a href="board.php?bo_table=bbs_notice&amp;wr_id=42">행사 2026-01-01</a></td><td class="td_name">홍길동</td><td>16</td><td>2026-10-15</td>', 'https://www.dongsibok.or.kr/weel_bbs/board.php?bo_table=bbs_notice&wr_id=42'),
            ('하상복지관','https://www.hasang.org/news','<td><a href="/news/42">하상 제목</a></td><td>2026-10-15</td>', 'https://www.hasang.org/news/42'),
        ]
        for name,url,row,expected in rows:
            result = app.parse_generic('<table><tr>'+row+'</tr></table>',app.SiteConfig(name,url))
            self.assertEqual(len(result),1)
            self.assertEqual(result[0].url,expected)
            self.assertEqual(result[0].date.date(),date(2026,10,15))

    def test_welbook(self):
        payload=[{'contentId':42,'contentTitle':'웰북 제목','contentRegistrant':'admin','creationDate':datetime(2026,10,15,tzinfo=app.KST).timestamp()*1000}]
        with patch('app.fetch',return_value=json.dumps(payload)):
            item=app.load_site(app.DEFAULT_SITES[-1])[0][0]
            self.assertEqual(item.date.date(),date(2026,10,15))
            self.assertIn('contentId=42',item.url)

    def test_migration_and_removed_site_stays_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            path=os.path.join(folder,'sites.json')
            with open(path,'w',encoding='utf-8') as f:
                json.dump([{'name':'내 사이트','url':'https://example.org'}],f)
            with patch('app.settings_path',return_value=path):
                loaded=app.load_sites()
                sites=loaded.sites
                self.assertEqual(loaded.message,'')
                self.assertEqual(len(sites),5)
                self.assertEqual(sites[0].name,'내 사이트')
                app.save_sites(sites[:1])
                self.assertEqual(app.load_sites(),app.Settings(sites[:1]))

    def test_kbuwel_list(self):
        doc = '''<a href="/home/notice/123"><span class="fw-bold">제목 하나</span><span>작성자:홍길동 | 작성일:2026-08-19 | 조회수:1</span></a>'''
        item = parse_kbuwel(doc)[0]
        self.assertEqual((item.source, item.title, item.author, item.date.isoformat()), ("넓은마을", "제목 하나", "홍길동", "2026-08-19T00:00:00"))

    def test_eyefree_list(self):
        doc = '''<table><tr><td>3</td><td>관리자</td><td class="subject"><a href="notice_view.php?idx=3">공지 제목</a></td><td>2026-08-18</td></tr></table>'''
        item = parse_eyefree(doc)[0]
        self.assertEqual(item.display, "아이프리, 공지 제목, 작성자 관리자, 게시일 2026-08-18")

    def test_details(self):
        self.assertEqual(extract_detail('<div id="post-content"><p>본문 A</p></div>', "넓은마을"), "본문 A")
        self.assertEqual(extract_detail('<div class="tbl_view"><p>본문 B</p></div>', "아이프리"), "본문 B")


class Server(BaseHTTPRequestHandler):
    pages = {}

    def do_GET(self):
        reply = self.pages[self.path]
        if callable(reply):
            return reply(self)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(reply.encode("utf-8"))

    def log_message(self, *args):
        pass


def rows(*items):
    return "<table>" + "".join(f'<tr><td><a href="{href}">{title}</a></td><td>{day}</td></tr>' for href, title, day in items) + "</table>"


class LocalSiteTests(unittest.TestCase):
    """실제 HTTP 응답으로 읽기 전체를 확인한다."""

    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.pages = Server.pages = {}
        today = datetime.now(app.KST).date()
        self.new, self.old = str(today), str(today - timedelta(days=40))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def site(self, path, name="시험"):
        return app.SiteConfig(name, self.base + path)

    # 1. 새로고침 멈춤
    def test_one_broken_site_does_not_affect_others(self):
        def reply(charset="utf-8", length=None, body=b""):
            def send(handler):
                handler.send_response(200)
                handler.send_header("Content-Type", f"text/html; charset={charset}")
                if length:
                    handler.send_header("Transfer-Encoding", "chunked")
                handler.end_headers()
                handler.wfile.write(body)
            return send
        good = rows(("/view?id=1", "정상", self.new))
        self.pages.update({"/good": good, "/charset": reply("no-such-charset", body=good.encode()),
                           "/cut": reply(length=True, body=b"ff\r\nshort"),
                           "/deep": "<div>" * 50000 + good, "/none": "<a href class>x</a><li class><a href>빈 링크</a></li>" + good})
        sites = [app.SiteConfig("공백", "https://bad host/a b"), app.SiteConfig("스킴", "ftp://a.example"),
                 self.site("/cut", "끊김"), self.site("/charset", "문자집합"), self.site("/deep", "중첩"),
                 self.site("/none", "빈속성"), self.site("/good", "정상")]
        notices, errors, _ = app.load_all(sites)
        self.assertEqual({n.source for n in notices}, {"문자집합", "중첩", "빈속성", "정상"})
        self.assertEqual([e.split(":")[0] for e in errors], ["공백", "스킴", "끊김"])
        self.assertIn("공백", errors[0])

    def test_loading_flags_always_released(self):
        class Fake:
            sites = []
            _post = staticmethod(lambda function, *args: function(*args))
            def _show_notices(self, *args): self.shown = args
            def _show_detail_result(self, *args): self.detail = args
        fake = Fake()
        with patch("app.load_all", side_effect=RuntimeError("x")):
            app.NoticeFrame._load_notices(fake)
        self.assertEqual((fake.shown[0], len(fake.shown[1])), ([], 1))
        for error in (AttributeError("x"), RecursionError("x"), app.HTTPError("u", 404, "", {}, None)):
            with patch("app.load_notice_detail", side_effect=error):
                app.NoticeFrame._load_detail(fake, None)
            self.assertTrue(fake.detail[2])

    def test_clean_url(self):
        for bad in ("https://", "https://a b.kr", "https://a.kr/x y", "ftp://a.kr", "a.kr", "javascript:alert(1)", "https://a.kr:99999",
                    "https://[::1", "https://a..kr", "https://.", "https://u@a.kr", "https://a<b.kr", ""):
            with self.assertRaises(ValueError, msg=bad):
                app.clean_url(bad)
        self.assertEqual(app.clean_url("https://한글.kr/공지?q=가&b=%EA%B0%80"), "https://xn--bj0bj06e.kr/%EA%B3%B5%EC%A7%80?q=%EA%B0%80&b=%EA%B0%80")
        for site in app.DEFAULT_SITES:
            self.assertEqual(app.clean_url(site.url), site.url)

    # 2. 다음 쪽 읽기
    def test_pages_until_no_new_recent_notice(self):
        pin = ("/view?id=pin&page={}", "고정", self.new)
        def page(number, *items):
            link = f'<a href="?b=1&page={number + 1}">다음</a><a href="http://other.example/list?b=1&page={number + 1}">광고</a>'
            return rows((pin[0].format(number), pin[1], pin[2]), *items) + link
        self.pages.update({"/list?b=1": page(1, ("/view?id=0", "예전 고정", self.old), ("/view?id=1", "하나", self.new)),
                           "/list?b=1&page=2": page(2, ("/view?id=2&page=2", "둘", self.new)),
                           "/list?b=1&page=3": page(3, ("/view?id=3", "셋", self.old))})
        items, note = app.load_site(self.site("/list?b=1"))
        self.assertEqual([n.title for n in app.recent_notices(items)], ["고정", "둘", "하나"])
        self.assertEqual(note, "")

    def test_later_page_failure_keeps_earlier_pages(self):
        self.pages["/list"] = rows(("/view?id=1", "하나", self.new)) + '<a href="/list?page=2">2</a>'
        self.pages["/list?page=2"] = lambda handler: handler.send_error(500)
        items, note = app.load_site(self.site("/list"))
        self.assertEqual(len(items), 1)
        self.assertIn("2번째 쪽", note)

    def test_page_limit_is_reported(self):
        for number in range(1, 15):
            self.pages["/list" + (f"?page={number}" if number > 1 else "")] = rows((f"/view?id={number}", "글", self.new)) + f'<a href="?page={number + 1}">다음</a>'
        items, note = app.load_site(self.site("/list"))
        self.assertEqual(len(items), app.MAX_PAGES)
        self.assertIn(f"{app.MAX_PAGES}쪽까지만", note)

    def test_sh_pages_use_page_parameter(self):
        root = app.dom('<a href="#none" onclick="getPaging(2,null);return false">2</a>')
        url = app.DEFAULT_SITES[2].url
        self.assertEqual(app.next_page_url(root, url, url, 1), url + "?page=2")
        self.assertEqual(app.next_page_url(root, url, url, 2), "")

    def test_first_page_full_of_old_pins(self):
        pins = [(f"/view?id=p{i}", f"고정{i}", self.old) for i in range(10)]
        self.pages["/list"] = rows(*pins) + '<a href="/list?page=2">2</a>'
        self.pages["/list?page=2"] = rows(*pins, ("/view?id=1", "새 글", self.new)) + '<a href="/list?page=3">3</a>'
        self.pages["/list?page=3"] = rows(*pins, ("/view?id=2", "옛 글", self.old)) + '<a href="/list?page=4">4</a>'
        items, note = app.load_site(self.site("/list"))
        self.assertEqual(([n.title for n in app.recent_notices(items)], note), (["새 글"], ""))

    def test_time_limit_keeps_pages_already_read(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.pages["/list"] = rows(("/view?id=1", "하나", self.new)) + '<a href="/list?page=2">2</a>'
        self.pages["/list?page=2"] = lambda handler: release.wait(10)
        notices, errors, notes = app.load_all([self.site("/list")], limit=1)
        self.assertEqual(([n.title for n in notices], errors), (["하나"], []))
        self.assertIn(app.UNREAD, notes[0])

    def test_cookie_and_compressed_sites(self):
        import gzip
        import zlib
        good = rows(("/view?id=1", "정상", self.new)).encode()

        def cookie(handler):
            ready = "v=1" in (handler.headers.get("Cookie") or "")
            handler.send_response(200 if ready else 302)
            handler.send_header("Content-Type", "text/html")
            if not ready:
                handler.send_header("Set-Cookie", "v=1")
                handler.send_header("Location", "/cookie")
            handler.end_headers()
            handler.wfile.write(good if ready else b"")

        def packed(encoding, body):
            def send(handler):
                handler.send_response(200)
                handler.send_header("Content-Type", "text/html")
                handler.send_header("Content-Encoding", encoding)
                handler.end_headers()
                handler.wfile.write(body)
            return send
        raw = zlib.compressobj(wbits=-15)
        self.pages.update({"/cookie": cookie, "/gzip": packed("gzip", gzip.compress(good)), "/zlib": packed("deflate", zlib.compress(good)),
                           "/raw": packed("deflate", raw.compress(good) + raw.flush()), "/br": packed("br", good), "/bad": packed("gzip", good),
                           "/bomb": packed("gzip", gzip.compress(bytes(app.MAX_RESPONSE + 10)))})
        for path in ("/cookie", "/gzip", "/zlib", "/raw"):
            self.assertEqual([n.title for n in app.load_site(self.site(path))[0]], ["정상"], path)
        for path, message in (("/br", "지원하지 않는"), ("/bad", "풀지 못했습니다"), ("/bomb", "크기 제한")):
            with self.assertRaisesRegex(ValueError, message):
                app.load_site(self.site(path))

    # 3. http 사이트
    def test_http_and_https_links_only(self):
        result = app.parse_generic(rows(("http://a.example/view/1", "h", "2026-10-15"), ("https://a.example/view/2", "s", "2026-10-15"),
                                        ("javascript:view(3)", "j", "2026-10-15"), ("/view/4", "r", "2026-10-15")), app.SiteConfig("시험", "http://a.example/list"))
        self.assertEqual([n.url for n in result], ["http://a.example/view/1", "https://a.example/view/2", "", "http://a.example/view/4"])  # 스크립트로만 열리는 글은 주소를 만들지 않는다

    # 원문 주소
    def test_original_address_is_the_article(self):
        site = app.SiteConfig("시험", "https://a.kr/board?b=1")
        row = lambda cells: f"<table><tr>{cells}<td>2026-12-01</td></tr></table>"
        for cells, title, url in (
            ('<td><a href="/board?b=1&page=2">분류</a></td><td><a href="/view?id=3&amp;x=%EA%B0%80">제목 글</a></td><td><a href="/download?f=1">첨부 파일 이름이 긴 것.hwp</a></td>', "제목 글", "https://a.kr/view?id=3&x=%EA%B0%80"),
            ('<td><a href="/user/7">작성자</a></td><td><a href="/p/12">조금 더 긴 제목</a></td>', "조금 더 긴 제목", "https://a.kr/p/12"),
            ('<td><a href="/user/7">작성자</a></td><td><a href="#" onclick="go(3)">스크립트로 여는 제목</a></td>', "스크립트로 여는 제목", "")):
            self.assertEqual([(n.title, n.url) for n in app.parse_generic(row(cells), site)], [(title, url)])
        based = app.parse_generic('<base href="/sub/">' + row('<td><a href="view?id=1">글</a></td>'), site)
        self.assertEqual(based[0].url, "https://a.kr/sub/view?id=1")

    def test_new_mark_is_not_part_of_title(self):
        result = app.parse_generic('<table><tr><td><a href="#" onclick="getDetailView(\'7\');"><span class="icoNew">NEW</span>\n 공고 </a></td><td>2026-12-01</td></tr></table>', app.DEFAULT_SITES[2])
        self.assertEqual((result[0].title, result[0].url[-12:]), ("공고", "view.do?seq=7"[-12:]))

    def test_redirect_base_and_title_check(self):
        def moved(handler):
            handler.send_response(302)
            handler.send_header("Location", "/moved/view?id=1")
            handler.end_headers()
        self.pages.update({"/old?id=1": moved, "/moved/view?id=1": '<main><h1>맞는 제목입니다</h1><a href="next">다음</a></main>'})
        notice = lambda title: app.Notice("시험", title, "나", datetime(2026, 12, 28), self.base + "/old?id=1")
        article = app.load_notice_detail(notice("맞는 제목…"))
        self.assertIn(f'href="{self.base}/moved/next"', article.html)
        self.assertTrue(article.verified)
        self.assertFalse(app.load_notice_detail(notice("다른 글")).verified)
        self.assertEqual(app.load_notice_detail(app.replace(notice("글"), url="")).text, app.NO_ADDRESS)

    # 첨부파일
    def test_find_files_by_site(self):
        sh = ('<script>initParam.downList = [{"brdId":"GS0401","seq":"7","fileSeq":"2","fileSize":"58670","oriFileNm":"공고 [1].pdf","fileTp":"A"}]; go();</script>'
              '<a href="#" onclick="existFile(0)">공고 [1].pdf</a>')
        self.assertEqual(app.find_files(app.dom(sh), "https://www.i-sh.co.kr/main/view.do?seq=7"),
                         [app.Attachment("공고 [1].pdf", "https://www.i-sh.co.kr/main/com/file/innoFD.do?brdId=GS0401&seq=7&fileTp=A&fileSeq=2", "57KB")])
        village = ('<div><a href="/home/notice/3/download" download="제목.txt">본문다운로드</a></div><div><h4>첨부파일</h4><ul><li>'
                   '<a href="/media/files/a_x1.hwp" download="모집 안내.hwp">모집 안내.hwp<span> 다운로드</span></a></li></ul></div>')
        self.assertEqual(app.find_files(app.dom(village), "https://web.kbuwel.or.kr/home/notice/3"), [app.Attachment("모집 안내.hwp", "https://web.kbuwel.or.kr/media/files/a_x1.hwp")])
        eyefree = '<div class="tbl_view"><div>본문</div><div class="link"><a href="/board/file-down/9/1">[설치] Setup.zip (89.36 MB)</a></div></div>'
        root = app.dom(eyefree)
        self.assertEqual(app.find_files(root, "https://www.eyefree.org/board/notice_view.php?idx=9"), [app.Attachment("[설치] Setup.zip", "https://www.eyefree.org/board/file-down/9/1", "89.36MB")])
        self.assertNotIn("Setup", app.find_body(root, "https://www.eyefree.org/board/notice_view.php?idx=9").text())
        gnuboard = ('<nav class="file"><a href="/file/menu.pdf" download>안내.pdf</a></nav><div id="bo_v_con"><a href="https://b.kr/x">b.kr</a></div><section id="bo_v_file"><h2>첨부파일</h2><ul>'
                    '<li><a href="/bbs/download.php?wr_id=1&amp;no=0"><strong>내역.pdf</strong></a> (32.1K) <span>3회</span></li></ul></section>'
                    '<ul class="profile"><li><a href="/view?id=2">다른 글.hwp</a></li></ul>')
        self.assertEqual(app.find_files(app.dom(gnuboard), "https://a.kr/bbs/board.php?wr_id=1"), [app.Attachment("내역.pdf", "https://a.kr/bbs/download.php?wr_id=1&no=0", "32.1KB")])

    def test_welbook_files(self):
        with patch("app.fetch", return_value='[{"boardFilePath":"/data/2026/안내.hwp","boardFileId":5,"boardFileSize":2097152}]') as fetch:
            self.assertEqual(app.welbook_files("https://nvda.or.kr/voicewith/board/content?contentId=1&menuId=1"),
                             [app.Attachment("안내.hwp", "https://nvda.or.kr/voicewith/board/download-file?fileId=5", "2.0MB")])
        fetch.assert_called_once_with("https://nvda.or.kr/voicewith/board/get-article-files?contentId=1")  # POST에는 오류를 보낸다

    def test_safe_names(self):
        import unicodedata
        for name, expected in (("../../가.hwp", "_.._가.hwp"), ("C:\\x\\y.pdf", "C__x_y.pdf"), ("a:Zone.Identifier", "a_Zone.Identifier"), ("CON.txt", "_CON.txt"), ("nul", "_nul"), ("보고. . ", "보고"),
                               ("%ED%95%9C%EA%B8%80.pdf", "한글.pdf"), ("%C7%D1%B1%DB.pdf", "한글.pdf"), ("100%.pdf", "100%.pdf"), (unicodedata.normalize("NFD", "한글.hwp"), "한글.hwp"),
                               ("문서\u202efdp.exe", "문서fdp.exe"), ("..", "첨부파일"), ("", "첨부파일"), ("가\r\n나.txt", "가나.txt")):
            self.assertEqual(app.safe_name(name), expected, name)
        long = app.safe_name("가" * 400 + ".hwpx")
        self.assertEqual((len(long), long[-5:]), (150, ".hwpx"))
        self.assertTrue(all(map(app.is_risky, ("a.EXE", "공고.pdf.lnk", "a.js. "))))
        self.assertFalse(any(map(app.is_risky, ("a.pdf", "exe", "a.zip"))))

    def attached(self, *names, page=None):
        """공지를 먼저 연 방문자에게만 파일을 주는 게시판"""
        rows = "".join(f'<li><a href="/download.php?no={i}&amp;n={{n}}"><strong>{name}</strong></a> (1K)</li>' for i, name in enumerate(names))
        count = [0]

        def show(handler):
            count[0] += 1
            body = (f'<h1>첨부 공지</h1><div id="bo_v_con">글</div><section id="bo_v_file">첨부파일{rows.replace("{n}", str(count[0]))}</section>').encode()
            handler.send_response(200)
            handler.send_header("Content-Type", "text/html; charset=utf-8")
            handler.send_header("Set-Cookie", f"visit={count[0]}")
            handler.end_headers()
            handler.wfile.write(body)
        self.pages["/view"] = show
        notice = app.Notice("시험", "첨부 공지", "나", datetime(2026, 12, 28), self.base + "/view")
        return notice, list(app.load_notice_detail(notice).files)

    def serve_file(self, number, visit, data, length=None, kind="application/octet-stream", wait=None):
        def send(handler):
            allowed = handler.headers.get("Cookie") == f"visit={visit}" and handler.headers.get("Referer") == self.base + "/view"
            body = data if allowed else "<script>alert('잘못된 접근입니다.')</script>".encode()
            handler.send_response(200)
            handler.send_header("Content-Type", kind if allowed else "text/html")
            handler.send_header("Content-Length", str(length or len(body)))
            handler.end_headers()
            handler.wfile.write(body[:70000])
            if wait:
                handler.wfile.flush()
                wait.wait(5)
            handler.wfile.write(body[70000:])
        self.pages[f"/download.php?no={number}&n={visit}"] = send

    def test_download_opens_notice_first_and_keeps_existing_files(self):
        notice, files = self.attached("한글 안내.pdf", "한글 안내.pdf")
        self.assertEqual([f.display for f in files], ["한글 안내.pdf (1KB)"] * 2)
        self.serve_file(0, 2, b"%PDF-1" + bytes(200000))
        self.serve_file(1, 2, b"%PDF-2")
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "한글 안내.pdf").write_bytes(b"mine")
            seen = []
            saved, errors = app.download_files(notice, files, folder, threading.Event(), lambda *progress: seen.append(progress))
            self.assertEqual(([os.path.basename(p) for p in saved], errors), (["한글 안내 (2).pdf", "한글 안내 (3).pdf"], []))
            self.assertEqual([Path(folder, "한글 안내.pdf").read_bytes(), Path(saved[0]).stat().st_size, Path(saved[1]).read_bytes()], [b"mine", 200006, b"%PDF-2"])
            self.assertIn((0, 200006, 200006), seen)
            if os.name == "nt":
                self.assertIn("ZoneId=3", Path(saved[0] + ":Zone.Identifier").read_text())
            self.serve_file(1, 3, b"%PDF-3")
            chosen = os.path.join(folder, "고른 이름.pdf")
            self.assertEqual(app.download_files(notice, files[1:], chosen, threading.Event()), ([chosen], []))
            self.assertEqual(len(os.listdir(folder)), 4)

    def test_download_failures_leave_nothing(self):
        notice, files = self.attached("오류.pdf", "끊김.hwp", "빈 파일.txt", "정상.txt")
        self.pages["/download.php?no=0&n=2"] = "<!doctype html><title>로그인</title>"
        self.serve_file(1, 2, b"HWP" * 10, length=5000)
        self.serve_file(2, 2, b"")
        self.serve_file(3, 2, b"ok")
        with tempfile.TemporaryDirectory() as folder:
            saved, errors = app.download_files(notice, files, folder, threading.Event())
            self.assertEqual(os.listdir(folder), ["정상.txt"])
            self.assertEqual(len(saved), 1)
            for error, part in zip(errors, ("웹 페이지", "끊겼습니다", "빈 파일"), strict=True):
                self.assertIn(part, error)
            with patch("app.shutil.disk_usage", return_value=type("Usage", (), {"free": 10})):
                self.serve_file(3, 3, b"ok")
                self.assertIn("공간이 부족", app.download_files(notice, files[3:], folder, threading.Event())[1][0])
            with patch.object(app, "MAX_DOWNLOAD", 1):
                self.serve_file(3, 4, b"ok")
                self.assertIn("너무 큽니다", app.download_files(notice, files[3:], folder, threading.Event())[1][0])
            missing = os.path.join(folder, "없는 폴더", "a.txt")
            self.serve_file(3, 5, b"ok")
            self.assertIn("저장하지 못했습니다", app.download_files(notice, files[3:], missing, threading.Event())[1][0])
            self.assertEqual(os.listdir(folder), ["정상.txt"])

    def test_download_cancel(self):
        notice, files = self.attached("큰 파일.zip")
        gate, cancelled = threading.Event(), threading.Event()
        self.serve_file(0, 2, bytes(200000), wait=gate)

        def report(*_):
            cancelled.set()
            gate.set()
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(app.Cancelled):
                app.download_files(notice, files, folder, cancelled, report)
            self.assertEqual(os.listdir(folder), [])

    def release(self, version, data=b"MZ" + bytes(200000), **changes):
        name = f"NoticeMoa-Windows-{version}.exe"
        item = {"name": name, "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(), "browser_download_url": f"{self.base}/files/{name}"}

        def send(handler):
            handler.send_response(200)
            handler.send_header("Content-Type", "application/octet-stream")
            handler.send_header("Content-Length", str(len(data)))
            handler.end_headers()
            handler.wfile.write(data)
        self.pages[f"/files/{name}"] = send
        self.pages["/latest"] = json.dumps({"tag_name": "v" + version, "assets": [{"name": "SHA256SUMS.txt"}, {**item, **changes}]})

    def test_latest_release(self):
        with patch.object(app, "RELEASE_API", self.base + "/latest"), patch.object(app, "RELEASE_FILES", self.base + "/files/"), patch.object(app, "APP_VERSION", "1.9.0"):
            for version in ("1.3.0", "1.9.0"):
                self.release(version)
                self.assertEqual(app.latest_release(), app.Release(version, False))
            self.release("1.10.0")  # 글자가 아니라 숫자로 비교한다.
            found = app.latest_release()
            self.assertEqual((found.newer, found.file.name, found.file.size), (True, "NoticeMoa-Windows-1.10.0.exe", "195KB"))
            for change in ({"name": "other.exe"}, {"digest": None}, {"digest": "sha256:12"}, {"browser_download_url": "https://evil.example/a.exe"}):
                self.release("2.0.0", **change)
                self.assertEqual(app.latest_release(), app.Release("2.0.0", True))  # 파일을 확인하지 못해도 새 버전은 알린다.
            self.pages["/latest"] = '{"tag_name": "v2.0.0"}'
            self.assertEqual(app.latest_release(), app.Release("2.0.0", True))
            self.pages["/latest"] = '{"tag_name": "next", "assets": []}'
            with self.assertRaisesRegex(ValueError, "버전 번호"):
                app.latest_release()

            def limited(handler):
                handler.send_response(403)
                handler.end_headers()
            self.pages["/latest"] = limited
            with self.assertRaisesRegex(ValueError, "잠시 막았습니다"):
                app.latest_release()

    def test_skipped_version(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, APPDATA=folder):
            self.assertEqual(app.skipped_version(), "")
            app.skip_version("2.0.0")
            self.assertEqual(app.skipped_version(), "2.0.0")
            Path(app.skip_path()).write_text("[1]", encoding="utf-8")
            self.assertEqual(app.skipped_version(), "")

    def test_time_limit_covers_redirects(self):
        def moved(handler):
            time.sleep(.4)
            handler.send_response(302)
            handler.send_header("Location", "/again")
            handler.end_headers()
        self.pages["/again"] = moved
        start = time.monotonic()
        with self.assertRaises(Exception) as caught:
            app.fetch_raw(self.base + "/again", seconds=1)
        self.assertIn("시간", app.describe_error(caught.exception))
        self.assertLess(time.monotonic() - start, 1.5)

    def test_compressed_image_over_page_limit(self):
        data = os.urandom(app.MAX_RESPONSE + 10)

        def send(handler):
            self.seen = handler.headers["Referer"]
            handler.send_response(200)
            handler.send_header("Content-Encoding", "gzip")
            handler.end_headers()
            handler.wfile.write(gzip.compress(data, 1))
        self.pages["/image"] = send
        self.assertEqual(app.fetch_raw(self.base + "/image", limit=app.MAX_IMAGE, referer="https://a.kr/")[0], data)
        self.assertEqual(self.seen, "https://a.kr/")
        with self.assertRaisesRegex(ValueError, "3MB"):
            app.fetch_raw(self.base + "/image")

    def test_update_file_must_match_checksum(self):
        self.release("2.0.0")
        url = self.base + "/files/NoticeMoa-Windows-2.0.0.exe"
        right = hashlib.sha256(b"MZ" + bytes(200000)).hexdigest()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder, "새 버전.exe")
            target.write_bytes(b"mine")
            get = lambda sha256: app.download(app.new_opener(), url, url, target.name, str(target), threading.Event(), lambda *_: None, sha256)
            with self.assertRaisesRegex(ValueError, "공개된 파일과 달라"):
                get("0" * 64)
            self.assertEqual((os.listdir(folder), target.read_bytes()), ([target.name], b"mine"))
            self.assertEqual((get(right), target.stat().st_size), (str(target), 200002))

    def test_redirect_only_to_http(self):
        def moved(handler):
            handler.send_response(302)
            handler.send_header("Location", "file:///C:/Windows/win.ini")
            handler.end_headers()
        notice, files = self.attached("가.ini")
        self.pages["/download.php?no=0&n=2"] = moved
        with tempfile.TemporaryDirectory() as folder:
            saved, errors = app.download_files(notice, files, folder, threading.Event())
            self.assertEqual((saved, len(errors), os.listdir(folder)), ([], 1, []))

    # 6. 동시에 읽기
    def test_parallel_and_ordered(self):
        def slow(handler):
            time.sleep(0.5)
            handler.send_response(200)
            handler.end_headers()
            handler.wfile.write(rows(("/view?id=1", "같은 제목", self.new)).encode())
        sites = [self.site(f"/slow{i}", "같은 이름") for i in range(6)]
        self.pages.update({f"/slow{i}": slow for i in range(6)})
        started = time.monotonic()
        notices, errors, _ = app.load_all(sites)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual((len(notices), errors), (6, []))

    def test_unresponsive_site_does_not_block_refresh(self):
        release = threading.Event()
        self.pages.update({"/hang": lambda handler: release.wait(10), "/good": rows(("/view?id=1", "정상", self.new))})
        notices, errors, _ = app.load_all([self.site("/hang", "멈춤"), self.site("/good", "정상")], limit=1)
        release.set()
        self.assertEqual(([n.source for n in notices], errors), (["정상"], ["멈춤: 응답 시간이 초과되었습니다"]))


class BodyTests(unittest.TestCase):
    # 4. 이미지 공지
    def test_image_notice(self):
        base = "https://www.dongsibok.or.kr/weel_bbs/board.php"
        only = extract_detail('<div id="bo_v_con"><a href="v.php?a=1"><img src="a.png" alt="%EA%B3%B5%EA%B3%A0"></a><img src="b.png"></div>', base)
        self.assertIn("이미지로만", only)
        self.assertIn("이미지 2개", only)
        self.assertIn("이미지 설명: 공고", only)
        mixed = extract_detail('<div id="bo_v_con"><p>글</p><img src="a.png"></div>', base)
        self.assertIn("이미지 1개가 포함된", mixed)
        self.assertTrue(mixed.endswith("글"))
        self.assertEqual(extract_detail('<div><img src="a.png"></div>', base), app.NO_BODY)
        self.assertEqual(extract_detail('<div id="bo_v_con"></div>', base), app.EMPTY_BODY)
        eyefree = '<div class="tbl_view"><div class="tit">제목</div><div class="cont"><img src="a.png"></div><div class="arrow"><a href="?idx=1">이전글</a></div></div>'
        self.assertIn("이미지로만", extract_detail(eyefree, "https://www.eyefree.org/board/notice_view.php"))

    def read(self, document, lines, fetch=None, engine=True, before=None):
        opener = object()
        with patch("app.ocr_engine", return_value=engine or None), patch("app.fetch_raw", side_effect=fetch or (lambda *_args, **_kw: (b"", None, ""))) as fetched, \
                patch("app.open_image", return_value=True), patch("app.image_parts", return_value=[(b"", 1, 1, 0, 1)]), patch("app.read_words", return_value=lines):
            article = app.make_article(app.dom(document), "https://a.kr/b/1", "https://a.kr/b/", open_url=opener)
            if before:
                before(article)
            return article, app.read_images(article.images, threading.Event()) if article.images else None, fetched

    def test_image_text_is_placed_after_image(self):
        lines = [[("www.fake.kr", 0, 0, 90, 20), ("1월 2일", 100, 0, 90, 20)]]
        article, read, fetched = self.read('<p>앞</p><p><a href="/x"><img src="a.png"></a></p><p>뒤 www.real.kr</p><div style="display:none"><img src="no.png"></div><img src="data:image/svg+xml,a">', lines)
        self.assertEqual([call.args[0] for call in fetched.call_args_list], ["https://a.kr/b/a.png"])
        self.assertIn('</a></p><div class="read" id="read-1" hidden></div><p>뒤', article.html)
        self.assertIn(f'role="status">이미지 3개가 포함된 공지입니다. {app.READING}</p>', article.html)
        self.assertTrue(article.text.endswith("앞\n뒤 www.real.kr"))
        self.assertEqual(read.old, article.text)
        self.assertEqual(read.text.split("\n")[2:], ["앞", "[이미지에서 읽은 글자]", "www.fake.kr 1월 2일", "[이미지 글자 끝]", "뒤 www.real.kr"])
        self.assertEqual(read.blocks, {"read-1": "<p>[이미지에서 읽은 글자]</p><p>www.fake.kr 1월 2일</p><p>[이미지 글자 끝]</p>"})
        self.assertIn("어긋날 수 있으니", read.note)
        self.assertEqual([url for _, _, url in app.find_urls(read.text)], ["https://www.real.kr"])
        self.assertIn("이미지로만", self.read('<img src="a.png">', lines)[1].note)
        self.assertEqual(app.same_place(article.text, read.text, article.text.index("뒤") + 1), read.text.index("뒤") + 1)

    def test_image_text_never_opens_addresses(self):
        lines = [[("www.fake.kr", 0, 0, 90, 20)]]
        for document in ('<p>글</p><img src="a.png">', '<table><tr><td><img src="a.png"></td><td>칸</td></tr></table>'):
            read = self.read(document, lines)[1]
            self.assertEqual((app.find_urls(read.text), app.urls_at(read.text, read.text.index("fake"))), ([], []))

    def test_image_text_stays_out_of_links_and_headers(self):
        for document, before in (('<a href="/x"><div><img src="a.png"></div></a>', "</a>"), ('<p><small><img src="a.png"></small>뒤</p>', "</p>"),
                                 ('<table><tr><th><img src="a.png"></th></tr></table>', "</table>"), ('<table><tr><td><img src="a.png"></td></tr></table>', ">")):
            self.assertIn(before + '<div class="read" id="read-1" hidden></div>', self.read(document, [])[0].html)
        article, read, _ = self.read('<p><img src="a.png"><img src="b.png"><img src="c.png"></p>', [[("글자", 0, 0, 90, 20)]])
        self.assertEqual(sorted(range(1, 4), key=lambda n: article.html.index(f'id="read-{n}"')), [1, 2, 3])
        self.assertEqual(sorted(range(1, 4), key=lambda n: read.text.index(f"[이미지 {n}에서")), [1, 2, 3])

    def test_image_text_failures_keep_body(self):
        def broken(url, *_args):
            if "ok" not in url:
                raise TimeoutError
            return b"", None, ""
        article, read, _ = self.read('<p>글</p><img src="ok.png">' + '<img src="a.png">' * 30, [[("글자", 0, 0, 90, 20)]], broken)
        self.assertIn("이미지 30개(2~31번째)는 글자를 읽지 못했습니다", read.note)
        self.assertEqual(read.text.count("읽지 못했습니다"), 1)
        self.assertEqual(app.number_ranges([1, 3, 4, 5, 9]), "1, 3~5, 9")
        self.assertIn(app.NO_OCR, self.read('<p>글</p><img src="a.png">', [], engine=False)[1].note)
        self.assertIn("찾지 못했습니다", self.read('<img src="a.png">', [])[1].note)
        self.assertEqual(self.read("<p>글</p>", [])[:2], (app.Article("<div><p>글</p></div>", "글"), None))
        with patch("app.ocr_engine", return_value=True), patch("app.fetch_raw", return_value=(b"<html>login</html>", None, "")):
            self.assertIn("이미지 31개(1~31번째)는", app.read_images(article.images, threading.Event()).note)
            closed = threading.Event()
            closed.set()
            with self.assertRaises(app.Cancelled):
                app.read_images(article.images, closed)

    def test_image_partly_read(self):
        answers = iter([[[("앞", 0, 0, 90, 20), ("글자", 100, 0, 90, 20)]], TimeoutError()])
        def words(*_args):
            if isinstance(answer := next(answers), Exception):
                raise answer
            return answer
        with patch("app.open_image", return_value=True), patch("app.image_parts", return_value=[(b"", 1, 1, 0, 2), (b"", 1, 1, 500, 2)]), patch("app.read_words", side_effect=words):
            self.assertEqual(app.read_image(None, b"", 0, threading.Event()), (["앞 글자"], False))

    def test_image_referer(self):
        url = "https://a.kr/view?id=1#top"
        self.assertEqual([app.image_referer(url, source) for source in ("https://a.kr/1.png", "https://b.kr/1.png", "http://a.kr/1.png")],
                         ["https://a.kr/view?id=1", "https://a.kr/", ""])

    def test_tidy_lines(self):
        def line(text, left, top, width=100, height=20):
            return [(text, left, top, width, height)]
        table = [line("금액", 0, 32), line("구분", 0, 0), line("2027년", 300, 2), line("1,000원", 300, 30)]
        self.assertEqual(app.tidy_lines(table), ["구분 | 2027년", "금액 | 1,000원"])
        text = [line("가. 신청은 이메일로", 0, 0, 600), line("받습니다", 20, 30), line("나. 문의", 0, 60), line("·", 0, 90)]
        self.assertEqual(app.tidy_lines(text), ["가. 신청은 이메일로 받습니다", "나. 문의"])
        items = ["접수 기간은 1월 2일부터 20일까지", "문의 전화 02-123-4567", "강남구 개포동 복지관에서", "신청 대상 시각장애인"]
        self.assertEqual(app.tidy_lines([line(item, 0, n * 30, 600) for n, item in enumerate(items)]), items)
        columns = [line(f"{side}{n}.", left, n * 30 + shift, 400) for side, left, shift in (("왼", 0, 0), ("오", 500, 5)) for n in range(6)]
        self.assertEqual(app.tidy_lines(columns), [f"{side}{n}." for side in "왼오" for n in range(6)])
        self.assertEqual(app.tidy_lines([]), [])

    def test_image_size(self):
        jpeg = b"\xff\xd8\xff\xe0\x00\x10" + bytes(14) + b"\xff\xc2\x00\x11\x08" + (300).to_bytes(2, "big") + (400).to_bytes(2, "big") + bytes(9)
        webp = b"RIFF\0\0\0\0WEBPVP8X" + bytes(8) + (399).to_bytes(3, "little") + (299).to_bytes(3, "little")
        for raw in (jpeg, webp, b"GIF89a\x90\x01\x2c\x01", b"BM" + bytes(16) + (400).to_bytes(4, "little") + (-300).to_bytes(4, "little", signed=True)):
            self.assertEqual(app.image_size(raw), (400, 300))
        huge = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + (60000).to_bytes(4, "big") * 2
        for raw in (b"", b"<html>", b"\xff\xd8\xff", huge, jpeg.replace((300).to_bytes(2, "big"), b"\xff\xff").replace((400).to_bytes(2, "big"), b"\xff\xff")):
            with self.assertRaises(ValueError), patch("app.wx.Image", side_effect=AssertionError("풀지 않는다")):
                app.open_image(raw)

    def test_image_parts(self):
        wx = app.wx
        image = wx.Image(1600, 21000)
        image.SetRGB(wx.Rect(0, 0, 1600, 21000), 255, 255, 255)
        for top in range(0, 21000, 60):  # 40점짜리 글자 줄과 20점 빈 곳
            image.SetRGB(wx.Rect(100, top, 900, 40), 0, 0, 0)
        parts = list(app.image_parts(image))
        self.assertEqual((sum(part[2] for part in parts), {part[1] for part in parts}, {part[4] for part in parts}), (21000, {1600}, {1}))
        self.assertTrue(len(parts) >= 3 and all(part[2] <= app.OCR_SIDE and (part[3] == 0 or part[3] % 60 > 40) for part in parts), [part[2:] for part in parts])
        clear = wx.Image(100, 100)
        clear.SetRGB(wx.Rect(0, 0, 100, 100), 255, 255, 255)
        clear.SetAlpha(bytes(255 if 40 <= n // 100 < 60 else 0 for n in range(10000)))
        data = io.BytesIO()
        clear.SaveFile(data, wx.BITMAP_TYPE_PNG)
        opened = app.open_image(data.getvalue())
        self.assertEqual((opened.GetRed(50, 50), opened.GetRed(50, 10)), (255, 0))

    # 7. 본문 주소
    def test_links_show_address(self):
        body = extract_detail('<div id="bo_v_con"><p><a href="../apply?a=1">바로가기</a> 끝</p><p><a href="http://b.kr/x/">b.kr/x</a></p>'
                              '<p><a href="https://c.kr/긴주소">https://c.kr/긴주소</a></p><p><a href="mailto:a@b.kr">메일</a> <a href="javascript:x()">실행</a></p></div>',
                              "https://a.kr/bbs/view")
        self.assertEqual(body, "바로가기 (https://a.kr/apply?a=1) 끝\nb.kr/x\nhttps://c.kr/긴주소\n메일 실행")

    # 원문 그대로 표시
    def test_body_html_keeps_structure_and_drops_active_content(self):
        base = "https://a.kr/bbs/view?id=1"
        source = ('<div id="bo_v_con"><h1 style="color:#fff;text-align:center" onclick="x()">큰 제목</h1><script>evil()</script><iframe src="//v.kr/1"></iframe>'
                  '<form action="/x"><input value="y"><p>https://t.kr/a에서 <a href="../b" target="_blank" onmouseover="x()">신청</a> <a href="tel:0212345678">02-1234-5678</a>'
                  ' <a href="javascript:x()">실행</a></p></form><p style="display:none">숨김</p><img src="i.png" alt="지도" onerror="x()"><img src="javascript:x">'
                  '<table border=1><caption>일정</caption><tr><th scope="col" id="d">날짜<th colspan="2">내용<tr><td rowspan="2" headers="d">1일<td>가<td>나</div><tr><td>다<td>라</table><p>표 뒤</p></div>')
        body = app.body_html(app.find_body(app.dom(source), base), base)
        for expected in ('<h2 style="text-align:center">큰 제목</h2>', '<a href="https://t.kr/a">https://t.kr/a</a>에서', '<a href="https://a.kr/b">신청</a>', ' 02-1234-5678 ',
                         'src="https://a.kr/bbs/i.png" alt="지도"', '<table role="table"><caption>일정</caption>', '<th scope="col" id="cell-d">날짜</th><th colspan="2">내용</th></tr>',
                         '<td rowspan="2" headers="cell-d">1일</td><td>가</td><td>나</td></tr><tr><td>다</td><td>라</td></tr></table>', '표 뒤', '<a href="https://v.kr/1">'):
            self.assertIn(expected, body)
        self.assertNotRegex(body, r"(?i)script|evil|\son\w+=|tel:|<form|<input|<iframe|숨김|color")

    def test_text_view_shows_table_rows(self):
        body = extract_detail('<div id="bo_v_con"><table><tr><th>날짜</th><th>장소</th></tr><tr><td><p>1일</p><p>오전</p></td><td></td></tr></table>'
                              '<table><tr><td><p>상자 하나</p><p>상자 둘</p></td></tr></table></div>', "https://a.kr/1")
        self.assertEqual(body, "날짜 | 장소\n1일 오전 |\n상자 하나\n상자 둘")

    def test_plain_text_body_keeps_line_breaks(self):
        article = app.make_article(app.dom("첫 줄\r\n\r\n  둘째 <3> &lt;b&gt;"), "https://a.kr", "https://a.kr")
        self.assertIn("white-space:pre-wrap", article.html)
        self.assertIn("첫 줄\r\n\r\n  둘째 &lt;3&gt; &lt;b&gt;", article.html)

    def test_page_blocks_scripts_and_escapes_title(self):
        notice = app.Notice("가", "<b>제목", "나", datetime(2026, 12, 28), "https://a.kr/?a=1&b=2")
        page = app.page_html(notice, app.Article("<p>본문</p>", "본문"))
        self.assertIn("default-src 'none'", page)
        self.assertIn("<h1>&lt;b&gt;제목</h1>", page)
        self.assertIn('<a href="https://a.kr/?a=1&amp;b=2">', page)

    # 검색
    def test_search_words(self):
        notice = app.Notice("SH공사", "행복주택 Notice 안내", "주택공급부", datetime(2026, 12, 28), "https://a.kr")
        for search, expected in (("행복", True), ("notice sh", True), ("공급부 안내", True), ("행복 없음", False), ("", True)):
            self.assertEqual(app.matches_search(notice, search), expected, search)

    def test_find_text(self):
        text = "가 AB 나 ab"
        self.assertEqual([app.find_text(text, "ab", i) for i in (0, 3, 8)], [(2, 4), (7, 9), (2, 4)])
        self.assertEqual([app.find_text(text, "ab", i, True) for i in (7, 2)], [(2, 4), (7, 9)])
        self.assertIsNone(app.find_text(text, "없음", 0))

    def test_find_urls(self):
        for text, expected in {
            "naver.me/abc 로 접속, songamlib.or.kr에서": ["https://naver.me/abc", "https://songamlib.or.kr"],
            "메일 ab@example.com 파일 공고.hwp v1.2.kr2 a@b-c.com": [],
            "신청은 https://a.kr/x에서 하세요": ["https://a.kr/x"],
            "(https://a.kr/x)를 참고": ["https://a.kr/x"],
            "https://a.kr/x_(y).": ["https://a.kr/x_(y)"],
            "www.a.kr로 접속": ["https://www.a.kr"],
            "http://a.kr입니다.": ["http://a.kr"],
            "https://ko.wikipedia.org/wiki/한국": ["https://ko.wikipedia.org/wiki/%ED%95%9C%EA%B5%AD"],
            "https://a.kr,https://b.kr/?u=https://c.kr/": ["https://a.kr", "https://b.kr/?u=https://c.kr/"],
            "바로가기 (https://a.kr/?a=1&b=2)": ["https://a.kr/?a=1&b=2"],
            "ftp://a.kr javascript:x a@www.a.kr https:// www. ": [],
        }.items():
            self.assertEqual([url for _, _, url in app.find_urls(text)], expected, text)

    def test_urls_at_counts_utf16(self):
        text = "😀😀 https://a.kr https://b.kr\n없음\n하나 https://c.kr"
        at = lambda index: app.urls_at(text, len(text[:index].encode("utf-16-le")) // 2)
        self.assertEqual(at(0), ["https://a.kr", "https://b.kr"])
        self.assertEqual(at(text.index("https://a")), ["https://a.kr"])
        self.assertEqual(at(text.index("https://b")), ["https://b.kr"])
        self.assertEqual(at(text.index("없음")), [])
        self.assertEqual(at(text.index("하나")), ["https://c.kr"])
        self.assertEqual(at(len(text)), ["https://c.kr"])


class FixTests(unittest.TestCase):
    """1.3.2에서 고친 문제"""
    today = date(2027, 1, 1)
    site = app.SiteConfig("시험", "https://a.kr/list?b=1")

    def read(self, *rows, tag="tr", wrap="table"):
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None): return cls(2027, 1, 1, 15, tzinfo=tz)
        body = f"<{wrap}>" + "".join(f"<{tag}>{row}</{tag}>" for row in rows) + f"</{wrap}>"
        with patch("app.datetime", Clock):
            return [(n.title, f"{n.date:%Y-%m-%d}") for n in app.parse_generic(body, self.site)]

    @staticmethod
    def link(number, title):
        return f'<a href="/view?id={number}">{title}</a>'

    def test_posted_date_is_not_title_or_deadline(self):
        link = self.link
        for row, tag, wrap in (
                (link(1, "2027-03-02 개강") + "<span>2026-12-30</span>", "li", "ul"),
                (link(1, "2026-11-02 개강") + "<span>작성일: 2026-12-30 10:20</span>", "li", "ul"),
                (link(1, "2026-11-02 <b>개강</b>") + "<p>홍길동 / 2026-12-30</p>", "li", "ul"),
                ('<a href="/view?id=1"><strong>2026-11-02 개강</strong><em>2026. 12. 30.</em></a>', "li", "ul"),
                (f"<td>{link(1, '2026-11-02 개강')}</td><td>10/12</td><td>2026-12-30</td><td>2027-01-20</td>", "tr", "table"),
                (f"<td>{link(1, '2026-11-02 개강')}</td><td class='td_date'>2026-12-30</td><td>2026-12-31</td>", "tr", "table")):
            self.assertEqual([day for _, day in self.read(row, tag=tag, wrap=wrap)], ["2026-12-30"], row)

    def test_today_shown_as_clock_and_short_dates(self):
        row = lambda number, day: f"<td>{self.link(number, f'글{number}')}</td><td>7</td><td class='td_datetime'>{day}</td>"
        plain = lambda number, day: row(number, day).replace(" class='td_datetime'", "")
        self.assertEqual(self.read(row(1, "14:30"), row(2, "2026-12-30")), [("글1", "2027-01-01"), ("글2", "2026-12-30")])
        self.assertEqual(self.read(row(1, "09:05"), row(2, "12-31"), row(3, "26.12.30")), [("글1", "2027-01-01"), ("글2", "2026-12-31"), ("글3", "2026-12-30")])
        self.assertEqual(self.read(f'<td>{self.link(1, "글1")}</td><td class="td_datetime">14:30</td>'), [("글1", "2027-01-01")])
        self.assertEqual(self.read(plain(1, "14:30"), plain(2, "2026-12-30")), [("글1", "2027-01-01"), ("글2", "2026-12-30")])
        self.assertEqual(self.read(plain(1, "14:30")), [])  # 시각이 게시일이라는 근거가 없다
        self.assertEqual(self.read(plain(1, "3/5"), plain(2, "10-12"), row(3, "99-99")), [])

    def test_column_names_tell_the_posted_date(self):
        head = lambda *names: "".join(f"<th>{name}</th>" for name in names)
        row = lambda *cells: f"<td>{self.link(1, '행사')}</td>" + "".join(f"<td>{cell}</td>" for cell in cells)
        for names, cells in ((("행사일", "작성일"), ("2026-12-10", "2026-12-30")), (("작성일", "행사일"), ("2026-12-30", "2026-12-31")),
                             (("등록일", "마감일"), ("2026-12-30", "2026-12-31")), (("인원", "날짜"), ("10-12", "12-30")), (("작성일", "접수 기간"), ("2026-12-30", "2026-12-01 ~ 2026-12-31")),
                             (("작성일", "시간"), ("2026-12-30", "14:30"))):
            self.assertEqual(self.read(head("제목", *names), row(*cells)), [("행사", "2026-12-30")], names)
        self.assertEqual(self.read(head("제목", "작성일"), row("09:10")), [("행사", "2027-01-01")])
        self.assertEqual(self.read(row("2026-12-10", "2026-12-30")), [("행사", "2026-12-30")])

    def test_layout_row_is_not_a_notice(self):
        inner = f"<table><tr><td>{self.link(1, '짧은')}</td><td>2026-12-31</td></tr><tr><td>{self.link(2, '훨씬 긴 예전 제목')}</td><td>2026-01-01</td></tr></table>"
        self.assertEqual(self.read(f"<td>{inner}</td>"), [("짧은", "2026-12-31"), ("훨씬 긴 예전 제목", "2026-01-01")])
        self.assertEqual(self.read(self.link(1, "카드") + "<ul><li>작성일 2026-12-30</li><li>조회 3</li></ul>", tag="article", wrap="div"), [("카드", "2026-12-30")])

    def test_korean_charsets(self):
        text = "똠방각하 공지"
        for body, charset in ((text.encode("cp949"), "euc-kr"), (b'<meta charset="euc-kr">' + text.encode("cp949"), None), (text.encode("cp949"), None),
                              (b'<meta http-equiv="Content-Type" content="text/html; charset=ks_c_5601-1987">' + text.encode("cp949"), None),
                              (text.encode(), None), (text.encode(), "no-such-charset"), (text.encode(), "utf-8")):
            self.assertTrue(app.decode_page(body, charset).endswith(text), (body, charset))
        self.assertIn("공지", app.decode_page("공지 ".encode() + b"\xff", None))

    def test_end_of_body_is_kept(self):
        for body, text in (("신청: https://a.kr/?a=1&b=2", "신청: https://a.kr/?a=1&b=2"), ("<p>앞</p>문의 R&D", "앞\n문의 R&D")):
            self.assertEqual(app.make_article(app.dom(body), "https://a.kr", "https://a.kr").text, text)

    def detail(self, title, document, url="https://a.kr/v?id=1"):
        with patch("app.fetch_page", return_value=(document, url)):
            return app.load_notice_detail(app.Notice("시험", title, "나", datetime(2026, 12, 30), url))

    def test_welbook_other_menu_and_broken_rows(self):
        good = {"contentId": 1, "contentTitle": None, "creationDate": datetime.now().timestamp() * 1000, "menuId": 3}
        site = app.SiteConfig("자료실", "https://nvda.or.kr/voicewith/board/list?menuId=3")
        with patch("app.fetch", return_value=json.dumps([good, dict(good, creationDate=None), dict(good, contentId=None), None])) as fetch:
            notices, errors, _ = app.load_all([site])
        self.assertEqual(([(n.title, n.url[-8:]) for n in notices], errors), ([(app.NO_TITLE, "menuId=3")], []))
        self.assertEqual(fetch.call_args.args[1]["menuId"], "3")

    def test_many_links_open_quickly(self):
        body = '<div id="bo_v_con"><div>' + "".join(f'<p><a href="/v?id={i}">도서 {i}</a> 설명</p>' for i in range(3000)) + '</div></div>'
        files = '<section id="bo_v_file">' + "".join(f'<a href="/download.php?no={i}"><strong>{i}.hwp</strong></a>' for i in range(300)) + "</section>"
        started = time.monotonic()
        self.assertEqual(len(app.find_files(app.dom(body + files), "https://a.kr/v")), 300)
        self.assertLess(time.monotonic() - started, 5)

    def test_macro_files_and_symbol_titles(self):
        self.assertTrue(all(map(app.is_risky, ("a.docm", "a.XLSM", "a.pptm", "a.py", "a.rdp"))))
        self.assertFalse(any(map(app.is_risky, ("a.docx", "a.xlsx", "a.hwp"))))
        self.assertEqual((app.same_title("★☆", "다른 글"), app.same_title("★☆", "글 ★☆")), (False, True))

    def test_digit_first_extensions(self):
        box = "".join(f'<li><a href="/download.php?no={i}"><strong>{name}</strong></a></li>' for i, name in enumerate(("가.7z", "나.3gp", "다.hwp", "라 1.25")))
        self.assertEqual([f.name for f in app.find_files(app.dom(f'<section id="bo_v_file">{box}</section>'), "https://a.kr/v")], ["가.7z", "나.3gp", "다.hwp"])

    def test_attachment_problem_does_not_hide_body(self):
        page = ('<h1>제목</h1><script>initParam.downList = %s;</script><table><tr><td class="cont">본문</td></tr></table>')
        row = '[{"brdId":"G","seq":"7","fileSeq":"2","fileSize":%s,"oriFileNm":"a.pdf","fileTp":"A"}]'
        url = "https://www.i-sh.co.kr/v/view.do?seq=7"
        for size, shown in (('"2048"', "a.pdf (2KB)"), ('""', "a.pdf"), ("null", "a.pdf")):
            self.assertEqual([f.display for f in self.detail("제목", page % (row % size), url).files], [shown])
        broken = self.detail("제목", page % "[{'a':1}]", url)
        self.assertEqual((broken.files, broken.text), ((), app.NO_FILES + "\n\n본문"))

    def test_comment_count_and_hidden_files(self):
        title = '행사 안내 <span class="sound_only">댓글</span><span class="cnt_cmt">3</span><span class="sound_only">개</span>'
        self.assertEqual(self.read(f"<td>{self.link(1, title)}</td><td>2026-12-30</td>"), [("행사 안내", "2026-12-30")])
        self.assertEqual(app.link_title(app.dom('<a><span class="sound_only">공지 보기</span></a>').children[0]), "공지 보기")
        page = '<h1>행사 안내</h1><div id="bo_v_con">글</div><section id="bo_v_file">첨부<a href="/download.php?no=1"><strong>a.hwp</strong></a></section>'
        self.assertEqual(len(self.detail("행사 안내 [3]", page).files), 1)
        other = self.detail("다른 글", page)
        self.assertEqual((other.verified, other.files), (False, ()))
        self.assertIn(app.UNSURE_FILES.format(1), other.text)
        self.assertIn(app.UNSURE_FILES.format(1), other.html)

    def test_failed_sites_keep_old_notices(self):
        today = datetime.now(app.KST).replace(tzinfo=None)
        make = lambda source, number, title="글": app.Notice(source, f"{title}{number}", "나", today, f"https://{source}.kr/{number}")
        sites = [app.SiteConfig(name, f"https://{name}.kr") for name in "ab"]
        old = [make("a", 1), make("b", 1), make("b", 2)]
        names = lambda result: ([f"{n.source}{n.title}" for n in result[0]], result[1])
        self.assertEqual(names(app.keep_failed(old, [make("a", 3)], sites, ["b: 오류"])), (["a글3", "b글1", "b글2"], 2))
        self.assertEqual(names(app.keep_failed(old, [], sites, ["알 수 없는 오류"])), (["a글1", "b글1", "b글2"], 3))
        self.assertEqual(names(app.keep_failed(old, [], sites[:1], ["a: 오류"])), (["a글1"], 1))
        self.assertEqual(names(app.keep_failed(old, [make("b", 1)], sites, [], [f"b: 2번째 쪽부터 {app.UNREAD} (오류)", "a: 최근 30건까지만 읽었습니다"])), (["b글1", "b글2"], 1))
        self.assertEqual(names(app.keep_failed(old, [make("a", 1, "새")], sites, [])), (["a새1"], 0))


class SettingsTests(unittest.TestCase):
    # 5. 설정 손상
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "sites.json"
        patcher = patch("app.settings_path", return_value=str(self.path))
        patcher.start()
        self.addCleanup(patcher.stop)

    def backups(self):
        return list(self.folder.glob("sites-damaged-*.json"))

    def test_missing_file_is_silent(self):
        self.assertEqual(app.load_sites(), app.Settings(app.DEFAULT_SITES))
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_damaged_file_is_kept_and_salvaged(self):
        broken = '{"version": "1.2.1", "sites": [{"name": "가", "url": "https://a.kr"}, {"name": "나", "url": "https://b.kr"}, {"name": "다", "u'
        self.path.write_text(broken, encoding="utf-8")
        loaded = app.load_sites()
        self.assertEqual([s.name for s in loaded.sites], ["가", "나"])
        self.assertEqual([p.read_text(encoding="utf-8") for p in self.backups()], [broken])
        self.assertIn(str(self.backups()[0]), loaded.message)
        self.assertEqual(app.load_sites(), app.Settings(loaded.sites))

    def test_hopeless_file_uses_defaults(self):
        for content in (b"", b"\x00" * 50, b"{}", b"\xff\xfe\x01"):
            self.path.write_bytes(content)
            loaded = app.load_sites()
            self.assertEqual(loaded.sites, app.DEFAULT_SITES)
            self.assertIn("손상", loaded.message)
        self.assertEqual(len(self.backups()), 4)

    def test_valid_files_stay_quiet(self):
        for text, count in (('{"version":"1.2.1","sites":[]}', 0), ('\ufeff{"sites":[{"name":"가","url":"https://bad host"}]}', 1)):
            self.path.write_text(text, encoding="utf-8")
            loaded = app.load_sites()
            self.assertEqual((len(loaded.sites), loaded.message, self.backups()), (count, "", []))

    def test_unreadable_file_is_not_overwritten(self):
        self.path.write_text("원본", encoding="utf-8")
        with patch("builtins.open", side_effect=PermissionError(13, "거부")):
            self.assertFalse(app.load_sites().readable)
        with patch("app.shutil.copy2", side_effect=PermissionError(13, "거부")):
            self.assertFalse(app.load_sites().readable)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "원본")

    def test_failed_save_keeps_old_file(self):
        app.save_sites(app.DEFAULT_SITES[:1])
        before = self.path.read_bytes()
        with patch("app.os.replace", side_effect=PermissionError(13, "거부")), self.assertRaises(OSError):
            app.save_sites([])
        self.assertEqual(([p.name for p in self.folder.iterdir()], self.path.read_bytes()), (["sites.json"], before))


class VersionTests(unittest.TestCase):
    def test_documents_match_version(self):
        root = Path(app.__file__).parent
        self.assertIn(f"NoticeMoa-Windows-{app.APP_VERSION}.exe", (root.parent / "README.md").read_text(encoding="utf-8"))
        self.assertNotRegex((root / "version_info.txt").read_text(encoding="utf-8"), r"\d+\.\d+\.\d+")
        self.assertIn(app.APP_VERSION, app.USER_AGENT)


if __name__ == "__main__":
    unittest.main()
