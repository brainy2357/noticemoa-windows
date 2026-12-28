"""Exercise the real windows with real window messages. Sites, settings and the browser are not touched."""
import ctypes
import json
import os
import tempfile
import threading
import time
from ctypes import wintypes
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import app

wx = app.wx
user32 = ctypes.WinDLL('user32')
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
BODY = ('<p>첫 줄</p><p>😀 안내 https://a.example/x 참고</p><p><a href="/apply">바로가기</a></p>'
        '<table><tr><th>날짜</th><th colspan="2">장소</th></tr><tr><td>1일</td><td>강당</td><td>낱말</td></tr></table>'
        '<p>https://b.example/1 과 https://b.example/2 중 선택</p><p>낱말 끝</p><script>document.title="evil"</script>')


def pump(seconds=0.4, until=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not (until and until()):
        wx.GetApp().Yield(True)
        time.sleep(0.01)
    return bool(until and until())


def key(hwnd, code, extended=False):
    scan = user32.MapVirtualKeyW(code, 0) << 16 | (extended << 24)
    user32.PostMessageW(hwnd, 0x100, code, 1 | scan)
    user32.PostMessageW(hwnd, 0x101, code, 0xC0000001 | scan)
    pump()


def mouse(hwnd, x, y, x2=None, count=1):
    place = lambda left: (int(y) << 16) | int(left)
    user32.PostMessageW(hwnd, 0x200, 0, place(x))
    for index in range(count):
        user32.PostMessageW(hwnd, 0x203 if index else 0x201, 1, place(x))
        if x2 is not None:
            for step in range(1, 5):
                user32.PostMessageW(hwnd, 0x200, 1, place(x + (x2 - x) * step / 4))
        user32.PostMessageW(hwnd, 0x202, 0, place(x if x2 is None else x2))
    pump()


def child(hwnd, name):
    found = []

    def visit(handle, _):
        buffer = ctypes.create_unicode_buffer(100)
        user32.GetClassNameW(handle, buffer, 100)
        if buffer.value == name:
            found.append(handle)
        return True
    user32.EnumChildWindows(hwnd, ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(visit), 0)
    return found[0] if found else None


class Prompt:
    """Answers the text prompt that opens for Ctrl+F."""
    answer = ''

    def __init__(self, *args): pass
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def ShowModal(self): return wx.ID_OK
    def GetValue(self): return self.answer


def in_dialog(show, inspect):
    """Runs inspect(dialog) while show() keeps a modal dialog open."""
    problems = [AssertionError('dialog was not inspected')]

    def run():
        dialog = next(w for w in reversed(wx.GetTopLevelWindows()) if isinstance(w, wx.Dialog) and w.IsModal())
        try:
            problems.clear()
            inspect(dialog)
        except BaseException as exc:
            problems.append(exc)
        finally:
            if dialog and dialog.IsShown():
                dialog.EndModal(wx.ID_CANCEL)
    wx.CallLater(150, run)
    show()
    if problems:
        raise problems[0]


def opened(browser):
    result = [call.args[0] for call in browser.call_args_list]
    browser.reset_mock()
    return result


def check_text_view(frame, notice, article):
    def inspect(dialog):
        text = next(w for w in dialog.GetChildren() if isinstance(w, wx.TextCtrl))
        value, hwnd = text.GetValue(), text.GetHandle()
        assert '날짜 | 장소\n1일 | 강당 | 낱말' in value, value
        at = lambda part, offset=0: app.to_position(value, value.index(part) + offset)
        for part, offset, expected in (('https://a.example/x', 0, 'https://a.example/x'), ('안내', 0, 'https://a.example/x'),
                                       ('바로가기', 0, 'https://example.org/apply'), ('https://b.example/2', 3, 'https://b.example/2'), (notice.url, 5, notice.url)):
            for extended in (False, True):  # Enter, numpad Enter
                text.SetInsertionPoint(at(part, offset))
                key(hwnd, 13, extended)
                assert opened(browser) == [expected], (part, extended)
        text.SetInsertionPoint(at('첫 줄'))
        key(hwnd, 13)
        assert opened(browser) == []
        for part in ('https://a.example/x', 'https://b.example/1', 'https://b.example/2', notice.url):
            place = text.PositionToCoords(at(part, 4))
            mouse(hwnd, place.x + 2, place.y + 6)
            assert opened(browser) == [part], ('click', part)
        place, end = text.PositionToCoords(at('https://a.example/x', 1)), text.PositionToCoords(at('https://a.example/x', 9))
        mouse(hwnd, place.x + 2, place.y + 6, count=2)
        assert opened(browser) == ['https://a.example/x'], 'double click opens once'
        mouse(hwnd, place.x + 2, place.y + 6, x2=end.x)
        assert opened(browser) == [] and text.GetStringSelection(), 'drag selects'
        blank = text.PositionToCoords(at('첫 줄'))
        mouse(hwnd, blank.x + 4, blank.y + 6)
        last = text.PositionToCoords(at(notice.url, len(notice.url) - 1))
        mouse(hwnd, last.x + 150, last.y + 6)
        assert opened(browser) == [], 'plain text and blank space do not open'
        Prompt.answer = '낱말'
        text.SetInsertionPoint(0)
        key(hwnd, 0x72)
        first = text.GetSelection()
        key(hwnd, 0x72)
        assert text.GetStringSelection() == '낱말' and text.GetSelection() > first
        key(hwnd, 27)
        assert not dialog.IsShown(), 'Escape closes'
    with patch('app.webbrowser.open', return_value=True) as browser, patch('app.wx.TextEntryDialog', Prompt), patch.object(app.NoticeFrame, 'add_web_view', return_value=None):
        in_dialog(lambda: frame.show_detail(notice, article), inspect)
    print('PASS: text view - click, drag, double click, Enter, numpad Enter, F3, Escape, table rows')


def check_web_view(frame, notice, article):
    if not wx.html2.WebView.IsBackendAvailable(wx.html2.WebViewBackendEdge):
        print('SKIP: WebView2 runtime is not installed')
        return

    def inspect(dialog):
        web = next(w for w in dialog.GetChildren() if isinstance(w, wx.html2.WebView))
        run = lambda script: web.RunScript(script)[1]
        assert pump(8, lambda: not web.IsBusy() and web.GetCurrentTitle() == notice.title), web.GetCurrentTitle()
        pump(0.5)
        assert run("document.activeElement.tagName") == 'MAIN', 'focus starts in the article'
        assert run("[...document.querySelectorAll('table')].map(t => t.rows.length + ':' + t.rows[0].cells[1].colSpan).join()") == '2:2'
        assert run("document.scripts.length") == '0'
        hwnd = child(dialog.GetHandle(), 'Chrome_WidgetWin_1') or child(dialog.GetHandle(), 'Chrome_WidgetWin_0')
        links = ['https://a.example/x', 'https://example.org/apply', 'https://b.example/1', 'https://b.example/2', notice.url]
        for expected in links:
            key(hwnd, 9)
            key(hwnd, 13)
            assert opened(browser) == [expected], ('Enter', expected)
        scale = float(run('devicePixelRatio'))
        run('scrollTo(0,0)')
        for index, expected in enumerate(links):
            box = json.loads(run(f"(() => {{ const a = document.links[{index}]; a.scrollIntoView({{block:'center'}}); const r = a.getBoundingClientRect(); return JSON.stringify([r.x, r.y, r.width, r.height]); }})()"))
            pump(0.2)
            mouse(hwnd, (box[0] + box[2] / 2) * scale, (box[1] + box[3] / 2) * scale)
            assert opened(browser) == [expected], ('click', expected)
        assert web.GetCurrentTitle() == notice.title, 'never leaves the article'
        Prompt.answer = '낱말'
        key(hwnd, 0x72)
        first = run("getSelection() + '|' + document.activeElement.tagName")
        key(hwnd, 0x72)
        second = run("getSelection() + '|' + document.activeElement.tagName")
        assert {first, second} == {'낱말|TD', '낱말|P'}, (first, second)
        key(hwnd, 27)
        assert pump(2, lambda: not dialog.IsShown()), 'Escape closes'
    with patch('app.webbrowser.open', return_value=True) as browser, patch('app.wx.TextEntryDialog', Prompt):
        in_dialog(lambda: frame.show_detail(notice, article), inspect)
    print('PASS: web view - focus, table, no scripts, Tab+Enter, click opens once, F3, Escape')


def check_attachments(frame, notice):
    pages = {'/list': b'', '/view': ('<h1>테스트 공지</h1><div id="bo_v_con">글</div><section id="bo_v_file">첨부파일<a href="/down/0"><strong>가.pdf</strong></a> (1K)'
                                     '<a href="/down/1"><strong>나.exe</strong></a></section>').encode(), '/down/0': b'%PDF-1.4 test', '/down/1': b'MZ' * 5000}
    slow = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8' if self.path == '/view' else 'application/octet-stream')
            self.send_header('Content-Length', str(len(pages[self.path])))
            self.end_headers()
            self.wfile.write(pages[self.path][:5000])
            if self.path == '/down/1':
                self.wfile.flush()
                slow.wait(6)
            self.wfile.write(pages[self.path][5000:])

        def log_message(self, *args): pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    notice = app.replace(notice, url=f'http://127.0.0.1:{server.server_port}/view')
    article = app.load_notice_detail(notice)
    with tempfile.TemporaryDirectory() as folder:
        target = os.path.join(folder, '저장.pdf')

        class Chooser(Prompt):
            GetPath = lambda self: folder if self.many else target

            def __init__(self, *args): self.many = len(args) < 5

        def inspect(dialog):
            file_list = next(w for w in dialog.GetChildren() if isinstance(w, wx.ListBox))
            assert file_list.GetStrings() == ['가.pdf (1KB)', '나.exe'] and file_list.GetName() == '첨부파일 2개'
            order = [w for w in dialog.GetChildren() if isinstance(w, (wx.ListBox, wx.Button))]
            assert [w.GetLabel() for w in order[1:]] == ['다운로드...', '모두 다운로드...', '브라우저에서 원문 열기', '닫기 (Esc)'], 'Tab order'
            press = lambda name: (user32.PostMessageW(next(w for w in order if w.GetLabel() == name).GetHandle(), 0xF5, 0, 0), pump(1.5))
            press('다운로드...')
            with open(target, 'rb') as file:
                assert file.read() == pages['/down/0']
            assert '1개를 저장했습니다' in shown[-1][0] and folder in shown[-1][0]
            enter = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
            enter.SetKeyCode(wx.WXK_RETURN)
            Result.answer = wx.ID_YES
            for event in (enter, wx.CommandEvent(wx.wxEVT_LISTBOX_DCLICK, file_list.GetId())):
                os.remove(target)
                file_list.SetFocus()
                with patch('app.os.startfile') as opened:
                    file_list.GetEventHandler().ProcessEvent(event)
                    pump(.5)
                assert os.path.exists(target) and opened.call_args.args == (folder,), 'Enter, double click, open folder'
            Result.answer = wx.ID_NO
            box.return_value = wx.NO
            press('모두 다운로드...')
            assert '나.exe' in box.call_args.args[0] and os.listdir(folder) == ['저장.pdf'], 'program files need a yes'
            box.return_value = wx.YES

            def stop():
                progress = next(w for w in wx.GetTopLevelWindows() if isinstance(w, app.DownloadDialog))
                assert '나.exe' in progress.label.GetLabel(), progress.label.GetLabel()
                user32.PostMessageW(progress.FindWindow(wx.ID_CANCEL).GetHandle(), 0xF5, 0, 0)
                wx.CallLater(100, slow.set)
            wx.CallLater(1400, stop)
            press('모두 다운로드...')
            pump(2)
            assert '취소했습니다' in box.call_args.args[0] and '1개는 남아' in box.call_args.args[0], box.call_args
            assert sorted(os.listdir(folder)) == ['가.pdf', '저장.pdf'], os.listdir(folder)
        shown = []

        class Result(Prompt):
            answer = wx.ID_NO

            def __init__(self, parent, *text): shown.append(text)
            def SetYesNoLabels(self, *labels): assert labels[0] == '폴더 열기'
            def ShowModal(self): return self.answer
        with patch('app.wx.FileDialog', Chooser), patch('app.wx.DirDialog', Chooser), patch('app.wx.MessageDialog', Result), \
             patch('app.wx.MessageBox') as box, patch.object(app.NoticeFrame, 'add_web_view', return_value=None):
            in_dialog(lambda: frame.show_detail(notice, article), inspect)
            in_dialog(lambda: frame.show_detail(notice, app.replace(article, files=())),
                      lambda dialog: [None for w in dialog.GetChildren() if isinstance(w, wx.ListBox) and 1 / 0])
    server.shutdown()
    print('PASS: attachments - list, order, Enter, double click, save, open folder, program warning, cancel, hidden when none')


def check_search(frame):
    title = frame.GetTitle()
    Prompt.answer = '다른 ADMIN'
    with patch('app.wx.TextEntryDialog', Prompt), patch('app.wx.MessageBox') as box:
        frame.ProcessCommand(wx.ID_FIND)
        assert frame.listbox.GetCount() == 1 and '1건' in frame.GetTitle() and '검색 적용 중' in frame.status.GetLabel()
        frame._show_notices(frame.all_notices, [], [])
        assert frame.listbox.GetCount() == 1 and '검색 적용 중' in frame.status.GetLabel(), 'search survives a refresh'
        Prompt.answer = '없는말'
        frame.ProcessCommand(wx.ID_FIND)
        assert '검색 결과가 없습니다' in box.call_args.args[0] and frame.listbox.GetCount() == 1
        frame.ProcessCommand(wx.ID_CLEAR)
    assert frame.listbox.GetCount() == 2 and frame.GetTitle() == title
    print('PASS: search, zero results, refresh, clear')


def check_site_edit(frame):
    site = app.SiteConfig('내 사이트', 'https://example.org/list')

    def fill(name, url, *checks):
        def inspect(dialog):
            assert (dialog.name.GetValue(), dialog.url.GetValue()) == (site.name, site.url)
            dialog.name.SetValue(name)
            for bad in checks:
                dialog.url.SetValue(bad)
                with patch('app.wx.MessageBox') as box:
                    user32.PostMessageW(dialog.FindWindow(wx.ID_OK).GetHandle(), 0xF5, 0, 0)
                    pump()
                assert box.called and dialog.IsShown() and dialog.url.GetValue() == bad, 'input is kept'
            dialog.url.SetValue(url)
            user32.PostMessageW(dialog.FindWindow(wx.ID_OK).GetHandle(), 0xF5, 0, 0)
            pump()
            assert not dialog.IsShown()
        return inspect

    manager = app.SiteManagerDialog(frame, [app.DEFAULT_SITES[0], site, app.DEFAULT_SITES[1]])
    manager.site_list.SetSelection(1)
    in_dialog(manager.edit_site, fill('바꾼 이름', site.url, 'https://bad host/', 'ftp://a.kr', '', app.DEFAULT_SITES[0].url))
    assert manager.get_sites() == [app.DEFAULT_SITES[0], app.SiteConfig('바꾼 이름', site.url), app.DEFAULT_SITES[1]]
    assert manager.site_list.GetSelection() == 1
    in_dialog(manager.edit_site, lambda dialog: dialog.name.SetValue('취소할 이름'))
    assert manager.get_sites()[1].name == '바꾼 이름'
    manager.Destroy()
    print('PASS: site edit - order, validation keeps input, duplicate, cancel')


def run():
    application = wx.App(False)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, patch.dict(os.environ, LOCALAPPDATA=folder), \
         patch('app.load_sites', return_value=app.Settings(app.DEFAULT_SITES.copy())), patch.object(app.NoticeFrame, 'refresh'):
        frame = app.NoticeFrame()
        pump()
        now = datetime.now(app.KST).replace(tzinfo=None)
        items = [app.Notice('넓은마을', '테스트 공지', '관리자', now, 'https://example.org/notice/1'),
                 app.Notice('웰북', '다른 공지', 'admin', now, 'https://example.org/notice/2')]
        frame._show_notices(items, [], [])
        assert frame.GetTitle() == f'공지모아 {app.APP_VERSION}'
        assert frame.listbox.GetCount() == 2
        frame.site_filter.SetStringSelection('웰북')
        frame.apply_filter()
        assert [n.source for n in frame.notices] == ['웰북']
        frame.site_filter.SetSelection(0)
        frame.apply_filter()
        print('PASS: list and site filter')
        article = app.make_article(app.dom(BODY), items[0].url, items[0].url)
        check_text_view(frame, items[0], article)
        check_web_view(frame, items[0], article)
        check_attachments(frame, items[0])
        check_search(frame)
        check_site_edit(frame)
        frame.Destroy()
        pump()


if __name__ == '__main__':
    run()
