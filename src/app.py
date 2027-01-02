"""여섯 사이트의 최근 14일 공지를 모아 읽는 접근성 GUI."""

from __future__ import annotations

import ctypes
import hashlib
import html
import io
import json
import os
import queue
import re
import shutil
import ssl
import sys
import tempfile
import threading
import time
import unicodedata
import uuid
import zlib
from base64 import b64decode
from contextlib import contextmanager
from ctypes import wintypes
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone, date
from difflib import SequenceMatcher
import webbrowser
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urlencode, urljoin, urlparse, urlsplit, urlunsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, HTTPSHandler, Request, build_opener

import wx
import wx.html2


APP_NAME = "공지모아"
APP_VERSION = "1.4.0"  # 빌드 파일명과 EXE 속성도 이 값을 읽는다.
USER_AGENT = f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36 NoticeMoa/{APP_VERSION}"
TIMEOUT = 20
FETCH_LIMIT = 60
REFRESH_LIMIT = 90
MAX_WORKERS = 6
MAX_PAGES = 10
KST = timezone(timedelta(hours=9))
MAX_RESPONSE = 3 * 1024 * 1024
MAX_DOWNLOAD = 2 * 1024 ** 3
MAX_IMAGE = 15 * 1024 * 1024
MAX_PIXELS = 50_000_000
IMAGE_LIMIT = 60  # 본문을 연 뒤에 읽으므로 본문이 늦어지지는 않는다.
OCR_SIDE = 9900  # 윈도우는 한 변 10000점까지 받는다.
RELEASE_API = "https://api.github.com/repos/brainy2357/noticemoa-windows/releases/latest"
RELEASE_FILES = "https://github.com/brainy2357/noticemoa-windows/releases/download/"
RELEASE_PAGE = "https://github.com/brainy2357/noticemoa-windows/releases/latest"
SPARE_SPACE = 50 * 1024 ** 2
RISKY_FILES = {"exe", "bat", "cmd", "com", "scr", "pif", "msi", "msp", "msix", "appx", "appinstaller", "application", "js", "jse", "vbs", "vbe", "wsf", "wsh",
               "hta", "lnk", "url", "ps1", "psm1", "reg", "cpl", "dll", "jar", "chm", "scf", "inf", "iso", "img", "vhd", "vhdx",
               "py", "pyw", "pyz", "rdp", "msc", "gadget", "one", "website", "diagcab", "settingcontent-ms", "library-ms", "search-ms",
               "docm", "dotm", "xlsm", "xltm", "xlsb", "xlam", "xll", "pptm", "potm", "ppsm", "ppam", "sldm"}
PAGE_KEYS = {"page", "p", "pg", "pageno", "page_no", "pagenum", "pageindex", "curpage", "currentpage", "nowpage", "cpage"}
KEPT_TAGS = {"p", "div", "span", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "dl", "dt", "dd", "table", "caption",
             "colgroup", "col", "thead", "tbody", "tfoot", "tr", "th", "td", "b", "strong", "i", "em", "u", "s", "del", "ins", "sub", "sup",
             "small", "mark", "blockquote", "pre", "code", "figure", "figcaption"}
DROPPED_TAGS = {"script", "style", "noscript", "template", "object", "applet", "input", "select", "textarea", "button", "svg", "math", "canvas",
                "head", "title", "link", "meta", "base", "source", "track", "param"}
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
EMBED_TAGS = {"iframe", "embed", "video", "audio"}
KEPT_ATTRS = {"colspan": r"\d{1,3}", "rowspan": r"\d{1,3}", "span": r"\d{1,3}", "start": r"-?\d{1,6}", "value": r"-?\d{1,6}", "reversed": r".*",
              "scope": r"row|col|rowgroup|colgroup", "abbr": r".*", "lang": r"[\w-]+", "dir": r"ltr|rtl", "type": r"[1aAiI]"}
KEPT_STYLES = {"text-align", "vertical-align", "font-weight", "font-style", "text-decoration", "white-space"}
NO_BODY = "본문을 찾을 수 없습니다. 원문 링크를 이용해 주세요."
NO_FILES = "첨부파일 목록을 불러오지 못했습니다. 첨부파일이 있는지 원문에서 확인해 주세요."
UNSURE_FILES = "첨부파일로 보이는 링크가 {}개 있지만, 글에서 목록과 같은 제목을 확인하지 못해 여기에 표시하지 않았습니다. 원문에서 확인해 주세요."
NO_OCR = "이 PC에 Windows 한국어 문자 인식이 없어 이미지 속 글자를 읽지 못했습니다. Windows 설정의 시간 및 언어, 언어 및 지역에서 한국어를 추가하면 읽을 수 있습니다."
LIST_MARK = re.compile(r"[\W_]|\d{1,2}\s?[.)]|[가-하]\s?[.)]|[Oo0]\s")  # 새 항목의 시작. 동그라미는 영문자나 숫자로 읽히곤 한다.
# 꺾인 줄을 이을 때 쓴다. 앞줄이 조사나 이어 주는 말로 끝나고, 다음 줄이 항목 이름으로 시작하지 않아야 한 문장으로 본다.
UNFINISHED = re.compile(r"(?:[,·]|[가-힣](?:은|는|을|를|의|에|에서|에게|으로|로|와|과|및|며|고|여|해|한|할|된|될|하는|되는|있는|없는)|(?:^|\s)(?:및|또는|등))$")
LABEL = re.compile(r"(?:접수|신청|모집|참가|참여|문의|연락|장소|위치|일시|일정|날짜|시간|기간|대상|인원|비용|금액|회비|준비물|제출|방법|내용|주소|전화|이메일|홈페이지|주최|주관|후원|발표|교육|행사|기타|유의|주의)(?!\w*(?:하|되|해))|\S{1,8}\s?[:：]")
INLINE_TAGS = {"a", "span", "p", "b", "strong", "i", "em", "u", "font", "s", "strike", "del", "ins", "sub", "sup", "small", "big", "mark", "code", "pre", "label", "cite", "q", "abbr", "h1", "h2", "h3", "h4", "h5", "h6"}
READ_TAG = "image-text"  # 이미지에서 읽은 글자. 주소를 잘못 읽었을 수 있어 링크로 만들지 않는다.
READ_BLOCK = re.compile(r"\[이미지(?: \d+)?에서 읽은 글자\].*?\[이미지(?: \d+)? 글자 끝[^\]\n]*\]", re.S)  # 표의 칸에서는 한 줄로 이어진다.
READING = "이미지에서 글자를 읽는 중입니다. 다 읽으면 이미지 아래에 넣습니다."
NO_TITLE = "제목 없음"
CHECKING = "GitHub에서 새 버전을 확인하는 중입니다."
ALL_SITES = "전체"
UNREAD = "읽지 못했습니다"  # 안내에 이 말이 있으면 이전에 불러온 공지를 남긴다.
NO_ADDRESS = "이 게시판은 글의 원문 주소를 확실히 알 수 없어 본문을 불러오거나 원문을 열 수 없습니다. 브라우저에서 게시판에 직접 들어가 확인해 주세요."
PAGE_STYLE = """
html{color-scheme:light}body{margin:0;padding:16px 20px;background:#fff;color:#1a1a1a;font:17px/1.7 "Malgun Gothic",sans-serif;overflow-wrap:break-word}
main:focus,[tabindex="-1"]:focus{outline:none}h1{font-size:1.35em;line-height:1.4;margin:0 0 4px}.about{margin:0 0 12px;padding-bottom:12px;border-bottom:1px solid #767676}
a{color:#0b57d0;text-decoration:underline;cursor:pointer}a:focus{outline:3px solid #0b57d0;outline-offset:2px}
table{border-collapse:collapse;margin:8px 0}td,th{border:1px solid #767676;padding:4px 8px}th{background:#f0f0f0}table[role=presentation]>tbody>tr>td{border:1px solid #ccc}
img{max-width:100%;height:auto}.note{border-left:4px solid #0b57d0;padding:4px 12px;background:#f3f6fc}.read{border-left:4px solid #767676;padding:4px 12px;margin:8px 0;white-space:normal;text-align:left;font-weight:normal;font-style:normal}.read p{margin:4px 0}.source{margin-top:24px;padding-top:12px;border-top:1px solid #767676;overflow-wrap:anywhere}
"""
# 본문 안에 포커스가 있으면 키가 wx로 오지 않으므로 프로그램이 쓰는 키만 전달받는다.
KEY_SCRIPT = """addEventListener('keydown', e => {
  const k = e.key, c = e.ctrlKey && !e.altKey && !e.shiftKey;
  const m = k === 'Escape' ? 'escape' : k === 'F3' ? (e.shiftKey ? 'previous' : 'next') : c && e.code === 'KeyF' ? 'find' : '';
  if (m || k === 'F5' || k === 'F7' || (c && ['KeyR', 'KeyG'].includes(e.code))) e.preventDefault();
  if (m && !e.repeat) window.wx.postMessage(m);
}, true);
document.addEventListener('click', e => {
  const link = e.target.closest && e.target.closest('a[href]');
  if (link) { e.preventDefault(); window.wx.postMessage('open ' + link.href); }  // 이 창이 그 주소에 직접 요청하지 않게 한다
}, true);
"""
EMPTY_BODY = "본문에 글자가 없습니다. 첨부파일이 있는지 보거나 원문에서 확인해 주세요."
BARE_DOMAIN = r"(?<![\w@./:%=&?-])(?=(?:[a-z0-9-]+\.)+(?:kr|com|net|org|me|io|ly|be|gl|gle|tv|info|site|shop|app|link|page)(?![a-z0-9_@-]|\.[a-z0-9]))"
URL_TEXT = re.compile(r"(?:https?://|(?<![\w@./-])www\.|" + BARE_DOMAIN + r")(?:(?!(?<=[,;|·)])https?://)[^\s<>\"“”‘’「」『』])+", re.I)
PARTICLE = re.compile(r"(?<=[\x21-\x7e])(?:에서는|에서도|에서|에게|에는|에도|에|으로는|으로|로는|로|입니다|이며|이고|이나|이|가|을|를|은|는|와|과|의|도|만|나|까지|부터|및|또는|란)$")
DISCLAIMER = "공지모아는 공지 사이트들의 공식 앱이 아니며, 이용 편의를 위해 공개된 공지 정보를 통합하여 제공하는 비공식 앱입니다. 게시글의 권리와 책임은 각 원문 제공처에 있습니다."


@dataclass(frozen=True)
class Notice:
    source: str
    title: str
    author: str
    date: datetime
    url: str

    @property
    def display(self) -> str:
        return f"{self.source}, {self.title}, 작성자 {self.author}, 게시일 {self.date:%Y-%m-%d}"


@dataclass(frozen=True)
class SiteConfig:
    name: str
    url: str


DEFAULT_SITES = [
    SiteConfig("넓은마을", "https://web.kbuwel.or.kr/home/notice"),
    SiteConfig("아이프리", "https://www.eyefree.org/board/notice.php"),
    SiteConfig("SH공사", "https://www.i-sh.co.kr/main/lay2/program/S1T294C295/www/brd/m_241/list.do"),
    SiteConfig("동시복", "https://www.dongsibok.or.kr/weel_bbs/board.php?bo_table=bbs_notice"),
    SiteConfig("하상복지관", "https://www.hasang.org/news"),
    SiteConfig("웰북", "https://nvda.or.kr/voicewith/board/list?menuId=1"),
]


def settings_path() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, APP_NAME, "sites.json")


def clean_url(url: str) -> str:
    """http(s) 주소를 검사하고 한글 도메인·경로를 인코딩한다. 잘못된 주소는 ValueError."""
    if re.search(r"[\s\x00-\x1f\x7f]", url):
        raise ValueError("주소에 공백이나 사용할 수 없는 문자가 있습니다")
    try:
        parts = urlsplit(url)
        host, port = parts.hostname or "", parts.port
        if ":" not in host:
            host = host.encode("idna").decode("ascii")
    except ValueError as exc:
        raise ValueError("주소 형식이 올바르지 않습니다") from exc
    if parts.scheme not in {"http", "https"}:
        raise ValueError("주소는 http:// 또는 https://로 시작해야 합니다")
    if not re.search(r"\w", host) or "@" in parts.netloc or re.search(r"[^\w.:-]", host):
        raise ValueError("주소의 사이트 이름(도메인)이 올바르지 않습니다")
    netloc = (f"[{host}]" if ":" in host else host) + (f":{port}" if port is not None else "")
    return urlunsplit((parts.scheme, netloc, quote(parts.path, safe="/%:@!$&'()*+,;=~"),
                       quote(parts.query, safe="/%:@!$&'()*+,;=~?"), quote(parts.fragment, safe="/%:@!$&'()*+,;=~?")))


def link_url(base: str, href: str) -> str:
    """페이지 안의 링크를 절대 주소로 바꾼다. http(s)가 아니거나 잘못된 링크는 빈 문자열."""
    href = re.sub(r"[\t\r\n]", "", href).strip()
    if not href or href.startswith("#"):
        return ""
    try:
        return clean_url(urljoin(base, href).replace(" ", "%20"))
    except ValueError:
        return ""


@dataclass(frozen=True)
class Settings:
    sites: list[SiteConfig]
    message: str = ""
    readable: bool = True  # False이면 기존 파일을 덮어쓰지 않아야 한다.


def parse_settings(text: str) -> tuple[list[SiteConfig], bool, bool]:
    """(사이트, 1.0 형식 여부, 손상 여부). 손상된 JSON에서는 온전한 항목만 살린다."""
    damaged = False
    try:
        data = json.loads(text)
        legacy = isinstance(data, list)
        items = data if legacy else data["sites"]
        if not isinstance(items, list):
            raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError):
        damaged = True
        legacy = text.lstrip().startswith("[")
        items = []
        for match in re.finditer(r"\{[^{}]*\}", text):
            try:
                items.append(json.loads(match.group()))
            except ValueError:
                pass
    sites = []
    for item in items:
        name, url = (item.get("name"), item.get("url")) if isinstance(item, dict) else (None, None)
        if isinstance(name, str) and isinstance(url, str) and name.strip() and url.strip():
            sites.append(SiteConfig(name.strip(), url.strip()))
        else:
            damaged = True
    return sites, legacy, damaged


def load_sites() -> Settings:
    path = settings_path()
    try:
        with open(path, "rb") as file:
            raw = file.read()
    except FileNotFoundError:
        return Settings(DEFAULT_SITES.copy())
    except OSError as exc:
        return Settings(DEFAULT_SITES.copy(), "사이트 설정 파일을 읽을 수 없어 이번에는 기본 사이트를 표시합니다. "
                        f"기존 설정 파일은 바꾸지 않았습니다.\n\n설정 파일: {path}\n원인: {exc.strerror or exc}", False)
    text = raw.decode("utf-8-sig", errors="replace")
    sites, legacy, damaged = parse_settings(text)
    damaged = damaged or "\ufffd" in text
    message = ""
    if damaged:
        backup = f"{os.path.splitext(path)[0]}-damaged-{datetime.now():%Y%m%d-%H%M%S-%f}.json"
        saved = len(sites)
        if not sites:
            sites, legacy = DEFAULT_SITES.copy(), False
        what = f"읽을 수 있는 사이트 {saved}개를 되살렸습니다." if saved else "되살릴 수 있는 사이트가 없어 기본 사이트로 시작합니다."
        try:
            shutil.copy2(path, backup)
        except OSError as exc:
            return Settings(sites, f"사이트 설정 파일이 손상되었습니다. {what}\n원본을 따로 보관하지 못해 설정 파일은 바꾸지 않았습니다.\n\n"
                            f"설정 파일: {path}\n원인: {exc.strerror or exc}", False)
        message = f"사이트 설정 파일이 손상되었습니다. {what}\n설정 메뉴에서 사이트 목록을 확인해 주세요.\n\n손상된 원본을 보관한 파일: {backup}"
    if legacy:
        sites.extend(site for site in DEFAULT_SITES[2:] if not any(old.url == site.url for old in sites))
    if legacy or damaged:
        try:
            save_sites(sites)
        except OSError as exc:
            message = (message + f"\n\n사이트 설정을 저장하지 못했습니다: {exc.strerror or exc}").strip()
    return Settings(sites, message)


def save_sites(sites: list[SiteConfig]) -> None:
    path = settings_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = f"{path}.{os.getpid()}.tmp"
    try:
        with open(temporary, "w", encoding="utf-8") as file:
            json.dump({"version": APP_VERSION, "sites": [site.__dict__ for site in sites]}, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.remove(temporary)
        raise


class Node:
    def __init__(self, tag: str = "", attrs: dict[str, str] | None = None):
        self.tag = tag
        self.attrs = attrs or {}
        self.children: list[Node | str] = []

    def text(self, link_base: str | None = None) -> str:
        """글자만 뽑는다. link_base가 있으면 글자에 걸린 링크의 주소를 글자 뒤에 붙인다."""
        parts: list[str] = []
        single = {id(cells[0]) for row in self.walk() if link_base and row.tag == "tr"
                  and len(cells := [n for n in row.children if isinstance(n, Node) and n.tag in {"td", "th"}]) == 1}
        stack: list[tuple[Node | str, int]] = [(self, -1)]  # 두 번째 값은 닫을 때 그 노드의 시작 위치
        while stack:
            node, start = stack.pop()
            if isinstance(node, str):
                parts.append(node)
            elif start < 0:
                if node.tag in {"script", "style", "noscript"} or is_hidden(node):
                    continue
                stack.append((node, len(parts)))
                stack.extend((child, -1) for child in reversed(node.children))
            elif node.tag == "a" and link_base:
                label = "".join(parts[start:]).strip()
                url = link_url(link_base, node.attrs.get("href", ""))
                if label and url and not same_address(label, url):
                    parts.append(f" ({url}) ")
            elif link_base and node.tag in {"td", "th"} and id(node) not in single:  # 표는 행마다 한 줄, 칸은 " | "로 구분한다.
                parts[start:] = [re.sub(r"\s+", " ", "".join(parts[start:])).strip(), " | "]
            elif link_base and node.tag == "tr":
                parts[start:] = ["\n", "".join(parts[start:]).removesuffix(" | "), "\n"]
            elif node.tag in {"p", "div", "li", "tr", "td", "th", "h1", "h2", "h3", "br"}:
                parts.append("\n")
        value = "".join(parts).replace("\xa0", " ")
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in value.splitlines()]
        return "\n".join(line for line in lines if line)

    def walk(self):
        stack = [self]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(child for child in reversed(node.children) if isinstance(child, Node))


def is_hidden(node: Node) -> bool:
    return "hidden" in node.attrs or bool(re.search(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)", node.attrs.get("style", ""), re.I))


def same_address(label: str, url: str) -> bool:
    """링크 글자에 이미 같은 주소가 보이는지 확인한다."""
    def plain(value: str) -> str:
        return re.sub(r"^https?://", "", unquote(value), flags=re.I).rstrip("/").lower()

    return plain(label) == plain(url) or any(plain(found) == plain(url) for _, _, found in find_urls(label))


class DomParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("document")
        self.stack = [self.root]

    CLOSED_BY = {"li": ({"li"}, {"ul", "ol"}), "tr": ({"tr", "td", "th"}, {"table"}), "td": ({"td", "th"}, {"tr", "table"}),
                 "th": ({"td", "th"}, {"tr", "table"}), "dt": ({"dt", "dd"}, {"dl"}), "dd": ({"dt", "dd"}, {"dl"}), "p": ({"p"}, {"td", "th", "li", "div", "table"})}

    def handle_starttag(self, tag, attrs):
        closes, limits = self.CLOSED_BY.get(tag, (set(), set()))  # 닫는 태그를 생략한 표와 목록
        for index in range(len(self.stack) - 1, 0, -1) if closes else ():
            if self.stack[index].tag in limits:
                break
            if self.stack[index].tag in closes:
                del self.stack[index:]
                if tag != "tr":
                    break
        node = Node(tag, {key: value or "" for key, value in attrs})
        self.stack[-1].children.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if self.stack[-1].tag == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break
            if self.stack[index].tag in {"td", "th"} and tag not in {"tr", "tbody", "thead", "tfoot", "table"}:
                break  # 짝이 없는 닫는 태그가 표 밖의 요소를 닫지 않게 한다.

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def secure_context() -> ssl.SSLContext:
    """윈도우에서는 브라우저처럼 운영체제가 인증서를 확인하게 한다. 새로 설치한 윈도우에 아직 없는 루트 인증서도 그때 받아 온다."""
    if sys.platform == "win32":
        try:
            import truststore
            return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        except ImportError:
            pass
    return ssl.create_default_context()


def new_opener():
    """쿠키를 메모리에만 두고 함께 버리는 접속 도구"""
    return build_opener(HTTPSHandler(context=secure_context()), HTTPCookieProcessor(CookieJar()), HttpRedirect).open


def unpack(raw: bytes, encoding: str, limit: int = MAX_RESPONSE) -> bytes:
    """압축하지 말라는 요청을 무시하고 보낸 압축 응답을 푼다."""
    encoding = encoding.strip().lower()
    if encoding in {"", "identity"}:
        return raw
    if encoding not in {"gzip", "x-gzip", "deflate"}:
        raise ValueError("지원하지 않는 방식으로 압축된 응답입니다")
    for bits in (47, -15):  # gzip과 zlib, 머리글 없는 deflate
        try:
            tool = zlib.decompressobj(bits)
            result = tool.decompress(raw, limit + 1)
        except zlib.error:
            continue
        if len(result) > limit:
            raise ValueError(f"응답 크기 제한({limit // 1024 ** 2}MB)을 초과했습니다")
        return result
    raise ValueError("압축된 응답을 풀지 못했습니다")


def fetch(url: str, form: dict | None = None) -> str:
    return fetch_page(url, form)[0]


def fetch_page(url: str, form: dict | None = None, open_url=None) -> tuple[str, str]:
    """(내용, 리디렉션 뒤의 최종 주소)"""
    raw, charset, final_url = fetch_raw(url, form, open_url)
    return decode_page(raw, charset), final_url


def fetch_raw(url: str, form: dict | None = None, open_url=None, limit: int = MAX_RESPONSE, seconds: float = FETCH_LIMIT,
              referer: str = "") -> tuple[bytes, str | None, str]:
    """(받은 자료, 문자 집합, 리디렉션 뒤의 최종 주소)"""
    data = urlencode(form).encode("utf-8") if form is not None else None
    request = Request(clean_url(url), data=data, headers={"User-Agent": USER_AGENT, "Accept-Language": "ko-KR,ko;q=0.9"})
    if referer:
        request.add_header("Referer", referer)
    request.deadline = deadline = time.monotonic() + seconds  # 다른 주소로 넘어가도 함께 센다.
    with (open_url or new_opener())(request, timeout=min(TIMEOUT, seconds)) as response:
        raw = bytearray()
        while chunk := response.read1(65536):
            raw += chunk
            if len(raw) > limit:
                raise ValueError(f"응답 크기 제한({limit // 1024 ** 2}MB)을 초과했습니다")
            if time.monotonic() > deadline:
                raise TimeoutError
        charset = response.headers.get_content_charset()
        encoding = response.headers.get("Content-Encoding") or ""
        final_url = response.geturl()
    return unpack(bytes(raw), encoding, limit), charset, final_url


def decode_page(raw: bytes, charset: str | None) -> str:
    """응답 머리글, 문서의 meta 순서로 문자 집합을 정한다. 둘 다 없으면 UTF-8, 안 맞으면 CP949로 읽는다."""
    if not charset and (declared := re.search(rb"<meta[^>]*?charset\s*=\s*[\"']?\s*([\w-]+)", raw[:4096], re.I)):
        charset = declared.group(1).decode("ascii", errors="ignore")
    if not charset:
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            # 깨진 글자가 조금 섞인 UTF-8 문서까지 CP949로 읽지 않는다.
            charset = "cp949" if len(raw.decode("cp949", errors="ignore").encode("cp949")) == len(raw) else "utf-8"
    if re.fullmatch(r"euc[-_]?kr|ks_?c_?5601.*|ksc5601.*", charset, re.I):
        charset = "cp949"  # 브라우저처럼 확장 완성형 글자까지 읽는다.
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def page_base(root: Node, url: str) -> str:
    """상대 주소의 기준. 문서에 <base href>가 있으면 그것을 따른다."""
    base = next((n for n in root.walk() if n.tag == "base" and n.attrs.get("href")), None)
    return (link_url(url, base.attrs["href"]) if base else "") or url


def describe_error(exc: Exception) -> str:
    if isinstance(exc, HTTPError):
        return f"사이트가 오류 {exc.code}을(를) 보냈습니다"
    if isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
        return "응답 시간이 초과되었습니다"
    if isinstance(exc, URLError):
        return f"사이트에 연결하지 못했습니다 ({exc.reason})"
    if type(exc) is ValueError:
        return str(exc)
    return f"사이트 응답을 처리하지 못했습니다 ({type(exc).__name__}: {exc})"


def dom(document: str) -> Node:
    parser = DomParser()
    parser.feed(document)
    parser.close()  # 닫지 않으면 '&'가 든 주소로 끝나는 글의 마지막 글자들이 나오지 않는다.
    return parser.root


def class_names(node: Node) -> set[str]:
    return set(node.attrs.get("class", "").split())


def parse_kbuwel(document: str) -> list[Notice]:
    result: list[Notice] = []
    for node in dom(document).walk():
        href = node.attrs.get("href", "")
        if node.tag != "a" or not re.fullmatch(r"/home/notice/\d+/?", href):
            continue
        text = node.text()
        match = re.search(r"(?<!\d)(20\d{2}-\d{2}-\d{2})(?!\d)", text)
        title_node = next((n for n in node.walk() if "fw-bold" in class_names(n)), None)
        if match and title_node:
            author_match = re.search(r"작성자:\s*(.+?)\s*\|\s*작성일:\s*20\d{2}", text, re.S)
            author = re.sub(r"\s+", " ", author_match.group(1)).strip() if author_match else "작성자 미상"
            result.append(Notice("넓은마을", title_node.text(), author, datetime.strptime(match.group(1), "%Y-%m-%d"), urljoin("https://web.kbuwel.or.kr", href)))
    return result


def parse_eyefree(document: str) -> list[Notice]:
    result: list[Notice] = []
    root = dom(document)
    for row in (n for n in root.walk() if n.tag == "tr"):
        link = next((n for n in row.walk() if n.tag == "a" and "notice_view.php" in n.attrs.get("href", "")), None)
        match = re.search(r"(?<!\d)(20\d{2}-\d{2}-\d{2})(?!\d)", row.text())
        if link and match:
            cells = [child for child in row.children if isinstance(child, Node) and child.tag == "td"]
            author = cells[1].text() if len(cells) >= 4 else "아이프리"
            result.append(Notice("아이프리", link.text(), author or "아이프리", datetime.strptime(match.group(1), "%Y-%m-%d"), urljoin("https://www.eyefree.org/board/", link.attrs["href"])))
    return result


def link_title(link: Node) -> str:
    """제목 한 줄. 'NEW' 같은 새 글 표시는 뺀다."""
    marks = [n for n in link.walk() if n is not link and n.text().strip().upper() in {"NEW", "N", "새글", "새 글", "HOT"}]
    for mark in marks:
        mark.children = []
    counts = [(n, n.children) for n in link.walk() if class_names(n) & {"cnt_cmt", "sound_only"} and n is not link]
    for node, _ in counts:  # 그누보드가 제목 링크 안에 넣는 '댓글 3개'
        node.children = []
    title = " ".join(link.text().split())
    for node, children in counts:
        node.children = children
    return title or " ".join(link.text().split())


DATE_LABEL = r"(?:(?:작성|등록|게시)일자?|(?:작성|등록)일시|날짜|일자|date)\s*[:：]?\s*"
CLOCK = r"(?:오전|오후|[AP]M)?\s*\d{1,2}:\d{2}(?::\d{2})?"
EXACT_DATE = re.compile(rf"(?:{DATE_LABEL})?(?:(20\d{{2}}|\d{{2}})\s*[-./]\s*)?(\d{{1,2}})\s*[-./]\s*(\d{{1,2}})\.?(?:\s*\([월화수목금토일]\))?(?:\s+{CLOCK})?[\s|·,]*", re.I)
EXACT_CLOCK = re.compile(rf"(?:{DATE_LABEL})?{CLOCK}[\s|·,]*", re.I)
LOOSE_DATE = re.compile(r"(?<!\d)(20\d{2})[-./](\d{1,2})[-./](\d{1,2})(?!\d)")


POSTED_NAME = re.compile(r"작성|등록|게시일|공고일|올린|^(?:날짜|일자)$|\b(?:reg|wdate|datetime|date|time)|(?:reg|write|post|td)_?-?(?:date|time|dt)", re.I)
OTHER_NAME = re.compile(r"행사|마감|접수|기간|시작|종료|시행|발표|개최|신청|수정|교육|(?<![a-z])(?:end|dead|close|due|start|expire|event|update|modif)", re.I)


def column_kind(name: str) -> bool | None:
    """칸 이름이나 class가 게시일이면 True, 다른 날짜면 False, 모르면 None"""
    if re.search(r"작성일|등록일|게시일|공고일", name):
        return True
    return False if OTHER_NAME.search(name) else True if POSTED_NAME.search(name) else None


def table_cells(row: Node) -> list[Node]:
    return [n for n in row.children if isinstance(n, Node) and n.tag in {"td", "th"}]


def table_names(rows: list[Node], parents: dict[int, Node]) -> dict[int, list[str]]:
    """표마다 첫 제목 행의 칸 이름. 칸을 합친 표는 칸이 어긋나므로 뺀다."""
    result: dict[int, list[str]] = {}
    for row in rows:
        cells = table_cells(row)
        if row.tag == "tr" and len(cells) > 1 and all(cell.tag == "th" for cell in cells) and not any("colspan" in cell.attrs for cell in cells):
            result.setdefault(id(parent_table(row, parents)), ["".join(cell.text().split()) for cell in cells])
    return result


def parent_table(node: Node, parents: dict[int, Node]) -> Node | None:
    while node and node.tag != "table":
        node = parents.get(id(node))
    return node


def text_pieces(row: Node, link: Node | None, names: list[str] = ()) -> tuple[list[tuple[str, bool | None]], list[tuple[str, bool | None]]]:
    """행에 보이는 글자 조각과 그것이 게시일 칸인지를 (제목 링크 밖, 제목 링크 안)으로 나눈다."""
    outside, inside = [], []
    cells = table_cells(row)
    kinds = {id(cell): column_kind(name) for cell, name in zip(cells, names)} if len(cells) == len(names) else {}
    stack: list[tuple[Node | str, list, bool | None]] = [(row, outside, None)]
    while stack:
        node, pieces, kind = stack.pop()
        if isinstance(node, str):
            if node.strip():
                pieces.append((node.strip(), kind))
        elif node.tag not in {"script", "style", "noscript"} and not is_hidden(node):
            pieces = inside if node is link else pieces
            if kind is None and node is not row:
                kind = kinds.get(id(node))
                if kind is None:
                    kind = column_kind(node.attrs.get("class", ""))
            stack.extend((child, pieces, kind) for child in reversed(node.children))
    return outside, inside


def exact_date(piece: str, today: date) -> date | None:
    """날짜만 적힌 글자. 연도가 없으면(그누보드의 '12-31') 오늘과 같거나 앞선 가장 가까운 날로 본다."""
    match = EXACT_DATE.fullmatch(piece)
    if not match or (not match.group(1) and not re.search(r"\d{2}[-./]\d{2}", match.group())):
        return None  # '3/5' 같은 숫자
    year, month, day = (int(part) if part else 0 for part in match.groups())
    try:
        if year:
            return date(year if year > 99 else 2000 + year, month, day)
        posted = date(today.year, month, day)
        return posted if posted <= today else date(today.year - 1, month, day)
    except ValueError:
        return None


def has_year(piece: str) -> bool:
    return bool(EXACT_DATE.fullmatch(piece).group(1))


def posted_date(row: Node, link: Node, today: date, clock_is_today: bool, names: list[str] = ()) -> date | None:
    """행의 게시일. 칸 이름, 날짜만 적힌 칸, 글 속 날짜, 제목 속 날짜 순서로 믿는다."""
    def loose(pieces):
        for match in LOOSE_DATE.finditer("\n".join(piece for piece, kind in pieces if kind is not False)):
            try:
                yield date(*map(int, match.groups()))
            except ValueError:
                pass

    def exact(pieces, *kinds):
        """연도 없는 '10-12'는 인원 같은 숫자일 수 있어 게시일 칸에서만 날짜로 본다."""
        return [found for piece, kind in pieces if kind in kinds or (True in kinds and re.match(DATE_LABEL, piece, re.I))
                if (found := exact_date(piece, today)) and (kind or has_year(piece))]

    outside, inside = text_pieces(row, link, names)
    both = outside + inside
    clocks = [kind for piece, kind in both if kind is not False and EXACT_CLOCK.fullmatch(piece)]
    groups = [exact(both, True), [today] if True in clocks else [], exact(outside, None), list(loose(outside)), exact(inside, None),
              [today] if clock_is_today and clocks else [], list(loose(inside)), exact(both, False)]
    for group in groups:
        if past := [found for found in group if found <= today]:
            return past[-1 if row.tag == "tr" else 0]  # 이름 없는 표는 보통 작성일이 뒤쪽 칸이다.
    return next((group[0] for group in groups if group), None)


def pick_link(node: Node, site: SiteConfig, base: str) -> tuple[Node | None, str]:
    """(제목 링크, 글 주소). 스크립트로만 열리는 글은 주소를 빈 문자열로 둔다."""
    links = [n for n in node.walk() if n.tag == "a" and link_title(n)]
    if "i-sh.co.kr" in site.url:
        for link in links:
            if number := re.search(r"getDetailView\(['\"](\d+)", link.attrs.get("onclick", "")):
                return link, link_url(site.url, "view.do?seq=" + number.group(1))
        return None, ""
    board = split_page(site.url)[0]
    found = []
    for link in links:
        url = link_url(base, link.attrs.get("href", ""))
        path = urlsplit(url).path.lower()
        if url and "#" not in url and split_page(url)[0] != board and not re.search(r"down(?:load)?\b|\.(?:pdf|hwpx?|docx?|xlsx?|pptx?|zip|jpe?g|png|gif)$", path):
            found.append((bool(re.search(r"wr_id=|/news/\d+|view|read|detail|content", url, re.I)), len(link_title(link)), link, url))
    known = any(host in site.url for host in ("dongsibok.or.kr", "hasang.org"))
    if known:
        found = [item for item in found if item[0]]
    scripted = [n for n in links if n.attrs.get("href", "").lower().startswith("javascript:") or (n.attrs.get("onclick") and n.attrs.get("href", "#").startswith("#"))]
    best = max(found, key=lambda item: item[:2], default=None)
    longest = max(scripted, key=lambda n: len(link_title(n)), default=None)
    if longest and not known and (best is None or (not best[0] and len(link_title(longest)) > best[1])):
        return longest, ""
    return (best[2], best[3]) if best else (None, "")


def parse_generic(document: str, site: SiteConfig, base: str = "") -> list[Notice]:
    """날짜와 링크가 함께 있는 일반적인 공지 목록을 제한적으로 읽는다."""
    result: list[Notice] = []
    seen: set[str] = set()
    root = dom(document)
    base = page_base(root, base or site.url)
    today = datetime.now(KST).date()
    rows, parents = [], {}
    for node in root.walk():
        parents.update((id(child), node) for child in node.children if isinstance(child, Node))
        if node.tag in {"li", "tr", "article"}:
            rows.append(node)
    names = table_names(rows, parents)
    titles = lambda row: names.get(id(parent_table(row, parents)), ()) if row.tag == "tr" else ()
    # 오늘 글만 '14:30'처럼 시각으로 적는 게시판인지 다른 글의 날짜로 확인한다.
    clock_is_today = any(kind is not False and exact_date(piece, today) and (kind or has_year(piece)) for row in rows for piece, kind in text_pieces(row, None, titles(row))[0])
    found, outer = [], set()
    for node in reversed(rows):  # 안쪽 행부터 본다. 공지를 담은 행을 감싸는 배치용 행은 공지가 아니다.
        if id(node) in outer:
            continue
        link, url = pick_link(node, site, base)
        posted = posted_date(node, link, today, clock_is_today, titles(node)) if link else None
        if not posted:
            continue
        found.append((node, link, url, posted))
        parent = parents.get(id(node))
        while parent and id(parent) not in outer:
            outer.add(id(parent))
            parent = parents.get(id(parent))
    for node, link, url, posted in reversed(found):
        title = link_title(link)
        key = url or f"{title}\n{posted}"
        if key in seen:
            continue
        seen.add(key)
        author_node = next((n for n in node.walk() if class_names(n) & {"td_name", "sv_member", "sv_guest", "writer", "author"}), None)
        author = author_node.text() if author_node else site.name
        cells = [n for n in node.children if isinstance(n, Node) and n.tag == "td"]
        if "i-sh.co.kr" in site.url and len(cells) >= 4:
            author = cells[2].text()
        result.append(Notice(site.name, title, " ".join(author.split()), datetime(posted.year, posted.month, posted.day), url))
        if len(result) >= 300:
            break
    return result


@dataclass(frozen=True)
class Attachment:
    name: str
    url: str
    size: str = ""
    rank: int = field(default=0, compare=False)  # 이름이 같은 첨부 가운데 몇 번째인지

    @property
    def display(self) -> str:
        return f"{self.name} ({self.size})" if self.size else self.name


@dataclass(frozen=True)
class Article:
    html: str  # 정제한 본문 조각
    text: str  # WebView2가 없을 때 보여 줄 글자
    verified: bool = True  # 원문 주소의 글에서 같은 제목을 확인했는지
    files: tuple[Attachment, ...] = ()
    images: PageImages | None = None  # 본문을 연 뒤에 글자를 읽을 이미지


@dataclass(frozen=True)
class PageImages:
    target: Node
    base: str
    url: str  # 공지 주소
    items: tuple[tuple[Node, Node], ...]  # (이미지, 읽은 글자를 넣을 자리)
    original: str  # 이미지에서 읽은 글자를 넣기 전의 본문 글자
    text: str  # 읽는 중이라는 안내까지 있는 본문 글자
    open_url: object = None


@dataclass(frozen=True)
class ImageText:
    note: str
    blocks: dict[str, str]  # 자리의 id와 그 안의 HTML
    old: str  # 바꿀 본문 글자
    text: str


def find_body(root: Node, source_or_url: str) -> Node | None:
    target = None
    if source_or_url == "넓은마을" or "web.kbuwel.or.kr" in source_or_url:
        target = next((n for n in root.walk() if n.attrs.get("id") == "post-content"), None)
    elif source_or_url == "아이프리" or "eyefree.org" in source_or_url:
        target = next((n for n in root.walk() if "tbl_view" in class_names(n)), None)
        if target:  # 제목·조회수 줄과 이전글/다음글/목록 링크는 본문이 아니다.
            target.children = [n for n in target.children if isinstance(n, str) or not class_names(n) & {"tit", "arrow", "botm"}
                               and not any("/file-down/" in a.attrs.get("href", "") for a in n.walk())]  # 첨부파일은 목록으로 따로 보여 준다.
    elif "i-sh.co.kr" in source_or_url:
        target = next((n for n in root.walk() if n.tag == "td" and "cont" in class_names(n)), None)
    else:
        target = next((n for n in root.walk() if n.attrs.get("id") == "bo_v_con"), None)
        images = next((n for n in root.walk() if n.attrs.get("id") == "bo_v_img"), None)
        if target and images:  # 그누보드는 첨부 이미지를 본문 바로 위에 따로 보여 준다.
            both = Node("div")
            both.children = [images, target]
            target = both
        if target is None:
            target = next((n for n in root.walk() if n.tag in {"main", "article"}), None)
    if target is None:
        target = next((n for n in root.walk() if n.tag == "main"), None)
    if target and target.tag in {"td", "th"}:  # 게시판 틀의 칸이므로 표의 칸으로 옮기지 않는다.
        target.tag = "div"
    return target


def body_images(target: Node) -> list[Node]:
    return [n for n in target.walk() if n.tag == "img" and (n.attrs.get("src") or n.attrs.get("data-src"))]


def image_label(image: Node) -> str:
    """대체 텍스트. 비었거나 의미 없는 파일명이면 빈 문자열."""
    alt = " ".join(unquote(image.attrs.get("alt", "")).split())
    return "" if re.fullmatch(r"[0-9a-f_-]{16,}(\.\w+)?", alt, re.I) else alt


def image_source(image: Node, base: str) -> str:
    source = image.attrs.get("data-src") or image.attrs.get("src", "")
    if re.match(r"data:image/(?:png|jpe?g|gif|webp);base64,[A-Za-z0-9+/=\s]+$", source, re.I):
        return source
    return link_url(base, source)


class WinObject:
    """ctypes로 부르는 윈도우 런타임 개체"""
    def __init__(self, pointer: int):
        self.pointer = pointer

    def call(self, slot: int, *args, result=ctypes.c_void_p):
        """slot번째 메서드의 결과. 개체면 WinObject로 돌려준다. 실패하면 OSError."""
        value = result()
        table = ctypes.cast(self.pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *map(type, args), ctypes.POINTER(result))(table[slot])(self.pointer, *args, ctypes.byref(value))
        if result is not ctypes.c_void_p:
            return value
        if not value.value:
            raise OSError("윈도우가 빈 결과를 돌려주었습니다")
        return WinObject(value.value)

    def cast(self, interface: str) -> WinObject:
        return self.call(0, ctypes.c_char_p(uuid.UUID(interface).bytes_le))

    def items(self) -> list[WinObject]:
        return [self.call(6, ctypes.c_uint32(index)) for index in range(self.call(7, result=ctypes.c_uint32).value)]

    def __del__(self):
        table = ctypes.cast(self.pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(self.pointer)


def win_factory(name: str, interface: str) -> WinObject:
    pointer = ctypes.c_void_p()
    with win_string(name) as text:
        ctypes.oledll.combase.RoGetActivationFactory(text, ctypes.c_char_p(uuid.UUID(interface).bytes_le), ctypes.byref(pointer))
    return WinObject(pointer.value)


@contextmanager
def win_string(value: str):
    handle = ctypes.c_void_p()
    ctypes.oledll.combase.WindowsCreateString(ctypes.c_wchar_p(value), len(value), ctypes.byref(handle))
    try:
        yield handle
    finally:
        ctypes.oledll.combase.WindowsDeleteString(handle)


def ocr_engine() -> WinObject | None:
    """윈도우의 한국어 문자 인식. 이 PC에 없으면 None. 개체는 만든 스레드에서 쓴다."""
    try:
        ctypes.windll.combase.RoInitialize(1)  # 스레드가 끝나면 함께 정리되므로 따로 닫지 않는다.
        with win_string("ko") as tag:
            korean = win_factory("Windows.Globalization.Language", "9b0252ac-0c27-44f8-b792-9793fb66c63e").call(6, tag)
        return win_factory("Windows.Media.Ocr.OcrEngine", "5bffa85a-3384-3540-9940-699120d428a8").call(9, ctypes.c_void_p(korean.pointer))
    except (OSError, AttributeError):
        return None


def read_words(engine: WinObject, grey: bytes, width: int, height: int, seconds: float) -> list[list[tuple[str, float, float, float, float]]]:
    """줄마다 (낱말, 왼쪽, 위, 너비, 높이). grey는 한 점이 1바이트인 흑백 이미지."""
    pixels = win_factory("Windows.Security.Cryptography.CryptographicBuffer", "320b7e22-3cb0-4cdf-8663-1d28910065eb").call(9, ctypes.c_uint32(len(grey)), ctypes.c_char_p(grey))
    bitmap = win_factory("Windows.Graphics.Imaging.SoftwareBitmap", "df0385db-672f-4a9d-806e-c2442f343e86").call(
        9, ctypes.c_void_p(pixels.pointer), ctypes.c_int32(62), ctypes.c_int32(width), ctypes.c_int32(height))  # 62는 Gray8
    work = engine.call(6, ctypes.c_void_p(bitmap.pointer))
    state = work.cast("00000036-0000-0000-c000-000000000046")
    deadline = time.monotonic() + seconds
    while not (status := state.call(7, result=ctypes.c_int32).value):
        if time.monotonic() > deadline:
            raise TimeoutError
        time.sleep(0.02)
    if status != 1:
        raise OSError("문자 인식에 실패했습니다")
    lines = []
    for line in work.call(8).call(6).items():
        words = []
        for word in line.call(6).items():
            handle, length = word.call(7, result=HString), ctypes.c_uint32()
            buffer = ctypes.windll.combase.WindowsGetStringRawBuffer
            buffer.restype = ctypes.c_void_p
            value = ctypes.wstring_at(buffer(handle, ctypes.byref(length)), length.value)
            ctypes.oledll.combase.WindowsDeleteString(handle)
            words.append((value, *word.call(6, result=ctypes.c_float * 4)))
        lines.append(words)
    return lines


class HString(ctypes.c_void_p):
    pass


def image_size(raw: bytes) -> tuple[int, int] | None:
    """이미지를 풀지 않고 머리글에서 읽은 (너비, 높이). 웹에서 쓰는 형식이 아니면 None."""
    number = lambda start, size, order: int.from_bytes(raw[start:start + size], order)
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return number(16, 4, "big"), number(20, 4, "big")
    if raw[:4] == b"GIF8":
        return number(6, 2, "little"), number(8, 2, "little")
    if raw[:2] == b"BM":
        return number(18, 4, "little"), abs(int.from_bytes(raw[22:26], "little", signed=True))
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        if raw[12:16] == b"VP8X":
            return number(24, 3, "little") + 1, number(27, 3, "little") + 1
        if raw[12:16] == b"VP8L":
            bits = number(21, 4, "little")
            return (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
        return number(26, 2, "little") & 0x3FFF, number(28, 2, "little") & 0x3FFF
    place = 2
    while raw[:2] == b"\xff\xd8" and place + 9 < len(raw) and raw[place] == 0xFF:
        mark = raw[place + 1]
        if 0xC0 <= mark <= 0xCF and mark not in (0xC4, 0xC8, 0xCC):  # JPEG의 크기 정보
            return number(place + 7, 2, "big"), number(place + 5, 2, "big")
        place += 1 if mark == 0xFF else 2 if 0xD0 <= mark <= 0xD9 or mark == 1 else 2 + max(2, number(place + 2, 2, "big"))
    return None


def open_image(raw: bytes) -> wx.Image | None:
    """불투명한 이미지. 아이콘처럼 작으면 None, 읽을 수 없으면 ValueError."""
    size = image_size(raw)
    if not size:
        raise ValueError("이미지가 아니거나 지원하지 않는 형식입니다")
    frames = max(1, raw.count(b"\x21\xf9\x04")) if raw[:4] == b"GIF8" else 1  # 움직이는 GIF는 모든 장면을 푼다.
    if size[0] * size[1] * frames > MAX_PIXELS:
        raise ValueError("이미지가 너무 큽니다")
    wx.Log.EnableLogging(False)  # 이 스레드에서만 꺼진다. 깨진 이미지의 오류 창을 막는다.
    image = wx.Image(io.BytesIO(raw))
    if not image.IsOk() or image.GetWidth() * image.GetHeight() > MAX_PIXELS:
        raise ValueError("이미지를 풀지 못했습니다")
    if min(image.GetSize()) < 24:
        return None
    if image.HasMask() and not image.HasAlpha():
        image.InitAlpha()  # 투명색을 투명도로 바꾼다.
    if image.HasAlpha():
        grey, alpha = bytes(image.ConvertToGreyscale().GetData()[::3]), bytes(image.GetAlpha())
        step = max(1, len(alpha) // 50000) | 1
        seen = [value for value, solid in zip(grey[::step], alpha[::step]) if solid >= 128]
        back = 0 if seen and sum(seen) > 160 * len(seen) else 255  # 투명한 바탕에 밝은 글자면 검은 바탕에 놓아야 보인다.
        image.ConvertAlphaToMask(back, back, back, 128)
    return image


def image_parts(image: wx.Image):
    """문자 인식에 넣을 흑백 조각들 (자료, 너비, 높이, 원래 이미지에서의 위치, 배율). 긴 이미지는 줄이지 않고 줄 사이에서 나눈다."""
    width, height = image.GetSize()
    scale = min(2.5 if width < 1500 else 1, OCR_SIDE / width)  # 작은 글자는 키워야 잘 읽는다.
    most = int(OCR_SIDE / scale)
    top = 0
    while top < height:
        bottom = min(height, top + most)
        if bottom < height:
            start = bottom - most // 4
            grey = bytes(image.GetSubImage(wx.Rect(0, start, width, bottom - start)).ConvertToGreyscale().GetData()[::3])
            uneven = [max(row) - min(row) for row in (grey[i:i + width] for i in range(0, len(grey), width))]
            plain, best, run = min(uneven) + 8, (0, 0), 0
            for index, value in enumerate(uneven):  # 글자가 없는 줄이 가장 길게 이어진 곳의 가운데
                run = run + 1 if value <= plain else 0
                best = max(best, (run, index - run // 2))
            bottom = start + best[1] + 1
        part = image.GetSubImage(wx.Rect(0, top, width, bottom - top))
        wide, tall = max(1, int(width * scale)), max(1, int((bottom - top) * scale))
        if scale != 1:
            part = part.Scale(wide, tall, wx.IMAGE_QUALITY_BILINEAR if scale > 1 else wx.IMAGE_QUALITY_BOX_AVERAGE)
        if min(wide, tall) >= 24:
            yield bytes(part.ConvertToGreyscale().GetData()[::3]), wide, tall, top, scale
        top = bottom


def read_image(engine: WinObject, raw: bytes, deadline: float, stopped: threading.Event) -> tuple[list[str], bool]:
    """(정리한 글자, 끝까지 읽었는지)"""
    image = open_image(raw)
    lines, whole = [], True
    for grey, width, height, top, scale in image_parts(image) if image else ():
        if stopped.is_set():
            raise Cancelled
        try:
            found = read_words(engine, grey, width, height, deadline - time.monotonic())
        except (TimeoutError, OSError):
            if not lines:
                raise
            whole = False  # 앞부분이라도 보여 준다.
            break
        lines += [[(word, x / scale, y / scale + top, w / scale, h / scale) for word, x, y, w, h in line] for line in found]
    return tidy_lines(lines), whole


def tidy_lines(lines: list[list[tuple[str, float, float, float, float]]]) -> list[str]:
    """인식한 줄을 읽는 순서의 문단으로 정리한다. 나란한 단은 왼쪽부터, 표는 행마다 한 줄로 만들고, 줄 끝에서 꺾인 문장은 잇는다."""
    boxes = [(" ".join(word[0] for word in line), min(w[1] for w in line), min(w[2] for w in line),
              max(w[1] + w[3] for w in line), max(w[2] + w[4] for w in line)) for line in lines if line]  # (글자, 왼쪽, 위, 오른쪽, 아래)
    edge = 0.0
    for box in sorted(boxes, key=lambda item: item[1]):
        groups = [b for b in boxes if b[3] <= edge], [b for b in boxes if b[1] >= edge]
        if box[1] > edge and len(groups[0]) + len(groups[1]) == len(boxes) and min(map(len, groups)) >= 5 and all(
                sum(b[3] - b[1] > (max(x[3] for x in group) - min(x[1] for x in group)) * 0.6 for b in group) >= 3 for group in groups):
            return [row for group in groups for row in tidy_boxes(group)]  # 양쪽에 긴 줄이 여럿 있으면 표의 칸이 아니라 단이다.
        edge = max(edge, box[3])
    return tidy_boxes(boxes)


def tidy_boxes(boxes: list[tuple[str, float, float, float, float]]) -> list[str]:
    rows: list[list[tuple[str, float, float, float, float]]] = []
    for box in sorted(boxes, key=lambda item: item[2] + item[4]):
        middle, last = (box[2] + box[4]) / 2, rows[-1][0] if rows else None
        if last and last[2] < middle < last[4] and all(box[1] >= other[3] or box[3] <= other[1] for other in rows[-1]):
            rows[-1].append(box)
        else:
            rows.append([box])
    right = max((box[3] for box in boxes), default=0)
    result: list[str] = []
    before = None  # 바로 앞 행이 오른쪽 끝까지 찬 한 줄이면 그 줄
    for row in rows:
        row.sort(key=lambda item: item[1])
        text, tall = row[0][0], row[0][4] - row[0][2]
        for left, box in zip(row, row[1:]):
            text += (" | " if box[1] - left[3] > tall else " ") + box[0]
        if sum(map(str.isalnum, text)) < 2:  # 무늬나 기호를 잘못 읽은 것
            continue
        if before and len(row) == 1 and row[0][2] - before[4] < tall * 1.2 and before[4] - before[2] < tall * 1.3 \
                and UNFINISHED.search(result[-1]) and not LIST_MARK.match(text) and not LABEL.match(text):
            result[-1] += " " + text
        else:
            result.append(text)
        full = len(row) == 1 and row[0][3] > right - tall * 2 and not re.search(r"[.!?:]$", text)
        before = row[0] if full else None
    return result


def place_block(image: Node, number: int, target: Node, parents: dict[int, Node]) -> Node:
    """이미지 뒤에 읽은 글자를 넣을 자리를 만든다. 링크, 문단, 표의 제목 칸에 섞이지 않게 그럴 때는 그 밖에 둔다."""
    place = node = image
    header = False
    while (node := parents[id(node)]) is not target:
        header = header or node.tag in {"th", "caption"}
        if node.tag == "a" or (header and node.tag == "table") or (node.tag in INLINE_TAGS and parents[id(place)] is node):
            place, header = node, False
    block = Node(READ_TAG, {"id": f"read-{number}"})
    siblings = parents[id(place)].children
    index = next(i for i, item in enumerate(siblings) if item is place) + 1
    while index < len(siblings) and isinstance(siblings[index], Node) and siblings[index].tag == READ_TAG:
        index += 1  # 한 문단에 이미지가 여럿이면 차례대로 둔다.
    siblings.insert(index, block)
    return block


def find_images(target: Node, base: str) -> tuple[tuple[Node, Node], ...]:
    """글자를 읽을 이미지와, 그 뒤에 만든 빈자리"""
    parents = {id(child): node for node in target.walk() for child in node.children if isinstance(child, Node)}

    def shown(node):
        while node and node.tag not in DROPPED_TAGS and not is_hidden(node):
            node = parents.get(id(node))
        return node is None

    images = [image for image in body_images(target) if shown(image) and image_source(image, base)]
    return tuple((image, place_block(image, number, target, parents)) for number, image in enumerate(images, 1))


def image_referer(url: str, source: str) -> str:
    """브라우저처럼 같은 사이트에는 공지 주소를, 다른 사이트에는 사이트 주소만 알린다."""
    page, image = urlsplit(clean_url(url)), urlsplit(source)
    if page.scheme == "https" and image.scheme != "https":
        return ""
    return urlunsplit(page._replace(fragment="")) if page[:2] == image[:2] else f"{page.scheme}://{page.netloc}/"


def number_ranges(numbers: list[int]) -> str:
    """[1, 3, 4, 5]는 '1, 3~5'"""
    parts: list[list[int]] = []
    for number in numbers:
        if parts and parts[-1][1] == number - 1:
            parts[-1][1] = number
        else:
            parts.append([number, number])
    return ", ".join(f"{first}~{last}" if first != last else str(first) for first, last in parts)


def read_images(images: PageImages, stopped: threading.Event) -> ImageText:
    """이미지에서 글자를 읽어 본문에 넣을 내용을 만든다. 본문을 닫으면 Cancelled."""
    engine, blocks = ocr_engine(), {}
    deadline, found, failed = time.monotonic() + IMAGE_LIMIT, 0, []
    for number, (image, block) in enumerate(images.items, 1) if engine else ():
        if stopped.is_set():
            raise Cancelled
        name = f"이미지 {number}" if len(images.items) > 1 else "이미지"
        try:
            left, source = deadline - time.monotonic(), image_source(image, images.base)
            if left <= 0:
                raise TimeoutError
            raw = b64decode(source.partition(",")[2]) if source.startswith("data:") else fetch_raw(
                source, None, images.open_url, MAX_IMAGE, left, image_referer(images.url, source))[0]
            rows, whole = read_image(engine, raw, deadline, stopped)
        except Cancelled:
            raise
        except Exception:  # 이미지 하나 때문에 나머지를 못 읽으면 안 된다.
            failed.append(number)
            continue
        if rows:
            found += 1
            lines = [f"[{name}에서 읽은 글자]", *rows, f"[{name} 글자 끝{'' if whole else '. 뒷부분은 읽지 못했습니다'}]"]
            block.children = [Node("p") for _ in lines]
            for node, line in zip(block.children, lines):
                node.children = [line]
            blocks[block.attrs["id"]] = "".join(f"<p>{html.escape(line)}</p>" for line in lines)
    notes = [f"이미지 {found}개에서 글자를 자동으로 읽어 이미지 아래에 넣었습니다. 날짜와 숫자가 틀리거나 표의 칸이 어긋날 수 있으니 중요한 내용은 원문에서 확인해 주세요."] if found else []
    if failed:  # 이미지마다 적으면 화면 낭독기로 듣기 번거로우므로 여기에만 적는다.
        which = f"({number_ranges(failed)}번째)" if len(images.items) > 1 else ""
        notes.append(f"이미지 {len(failed)}개{which}는 글자를 읽지 못했습니다. 원문에서 확인해 주세요.")
    note = NO_OCR if engine is None else " ".join(notes) or "이미지에서 읽을 수 있는 글자를 찾지 못했습니다."
    return ImageText(f"{image_note(images.target, images.original)} {note}", blocks, images.text, body_text(images.target, images.base, images.original, note))


def extract_detail(document: str, source_or_url: str) -> str:
    target = find_body(dom(document), source_or_url)
    return body_text(target, source_or_url) if target else NO_BODY


def image_note(target: Node, original: str) -> str:
    count = len(body_images(target))
    return f"이미지 {count}개가 포함된 공지입니다." if original else f"이 공지는 이미지로만 되어 있습니다. 이미지 {count}개가 있습니다."


def body_text(target: Node, url: str, original: str = "", read: str = "") -> str:
    """본문 글자와 이미지 안내. 이미지에서 글자를 읽으면 original은 그 전의 본문 글자, read는 진행이나 결과 안내."""
    text = target.text(url)
    images = body_images(target)
    if not images:
        return text or EMPTY_BODY
    alts = [label for label in map(image_label, images) if label]
    described = "\n이미지 설명: " + ", ".join(alts) if alts else ""
    if read:
        return f"[{image_note(target, original)} {read}]{described}\n\n{text}".rstrip()
    if text:
        return f"[이미지 {len(images)}개가 포함된 공지입니다. 이미지 속 내용은 원문에서 확인해 주세요.]{described}\n\n{text}"
    return (f"이 공지는 이미지로만 되어 있습니다. 이미지 {len(images)}개가 있습니다.{described}\n"
            "아래 '브라우저에서 원문 열기' 버튼으로 내용을 확인해 주세요.")


def link_text(text: str) -> str:
    """글자를 HTML로 바꾸면서 글자로만 적힌 주소를 링크로 만든다."""
    parts, last = [], 0
    for start, end, url in find_urls(text):
        parts += [html.escape(text[last:start]), f'<a href="{html.escape(url)}">{html.escape(text[start:end])}</a>']
        last = end
    return "".join(parts) + html.escape(text[last:])


def kept_attributes(node: Node) -> str:
    result = []
    for name, value in node.attrs.items():
        if name in KEPT_ATTRS and re.fullmatch(KEPT_ATTRS[name], value, re.S):
            result.append((name, value))
        elif name == "id" and node.tag in {"td", "th"}:
            result.append((name, "cell-" + value))
        elif name == "headers":
            result.append((name, " ".join("cell-" + item for item in value.split())))
    styles = [(key.strip().lower(), value.strip()) for key, _, value in (item.partition(":") for item in node.attrs.get("style", "").split(";"))]
    if node.attrs.get("align", "").lower() in {"left", "right", "center"}:
        styles.insert(0, ("text-align", node.attrs["align"].lower()))
    styles = [f"{key}:{value}" for key, value in styles if key in KEPT_STYLES and re.fullmatch(r"[a-z0-9 .%-]+", value, re.I)]
    if styles:
        result.append(("style", ";".join(styles)))
    if node.tag == "table":
        cells, stack = 0, [n for n in node.children if isinstance(n, Node)]
        while stack:
            child = stack.pop()
            cells += child.tag in {"td", "th"}
            stack.extend(n for n in child.children if isinstance(n, Node) and child.tag not in {"td", "th"} and n.tag != "table")
        # 칸이 하나인 표는 테두리용이다. 나머지는 브라우저가 배치용으로 추측하지 않게 표라고 밝힌다.
        result.append(("role", "presentation" if cells <= 1 else "table"))
    return "".join(f' {name}="{html.escape(value)}"' for name, value in result)


def body_html(target: Node, base: str) -> str:
    """허용한 요소와 속성만 남긴 본문 HTML. 구조, 표, 이미지, 링크는 원문대로 둔다."""
    out: list[str] = []
    stack: list[tuple[Node | str, bool, bool]] = [(node, False, False) for node in reversed(target.children)]  # (노드, 링크 안, 닫는 태그)
    while stack:
        node, linked, closing = stack.pop()
        if closing:
            out.append(node)
            continue
        if isinstance(node, str):
            out.append(html.escape(node) if linked else link_text(node))
            continue
        if node.tag in DROPPED_TAGS or is_hidden(node):
            continue
        if node.tag in EMBED_TAGS:
            url = link_url(base, node.attrs.get("src", "") or next((n.attrs.get("src", "") for n in node.walk() if n.tag == "source"), ""))
            if url:
                out.append(f'<p><a href="{html.escape(url)}">원문에 삽입된 {"동영상·소리" if node.tag in {"video", "audio"} else "페이지"} 열기</a></p>')
            continue
        if node.tag == "img":
            source = image_source(node, base)
            if source:
                size = "".join(f' {name}="{node.attrs[name]}"' for name in ("width", "height") if re.fullmatch(r"\d{1,4}", node.attrs.get(name, "")))
                out.append(f'<img src="{html.escape(source)}" alt="{html.escape(image_label(node) or "설명 없는 이미지")}"{size}>')
            continue
        close = ""
        if node.tag == READ_TAG:
            out.append(f'<div class="read" id="{node.attrs["id"]}"{"" if node.children else " hidden"}>')
            close, linked = "</div>", True
        elif node.tag == "a":
            url = "" if linked else link_url(base, node.attrs.get("href", ""))
            if url:
                out.append(f'<a href="{html.escape(url)}">')
                close, linked = "</a>", True
        elif node.tag in KEPT_TAGS:
            tag = "h2" if node.tag == "h1" else node.tag  # h1은 공지 제목에 쓴다.
            out.append(f"<{tag}{kept_attributes(node)}>")
            close = "" if tag in VOID_TAGS else f"</{tag}>"
        if close:
            stack.append((close, False, True))
        stack.extend((child, linked, False) for child in reversed(node.children))
    return "".join(out)


def make_article(target: Node | None, url: str, base: str, verified: bool = True, open_url=None) -> Article:
    """open_url을 주면 본문을 연 뒤에 이미지의 글자를 읽을 수 있게 자리를 만들어 둔다."""
    if target is None:
        return Article(f'<p class="note">{NO_BODY}</p>', NO_BODY, verified)
    plain = not any(isinstance(n, Node) for n in target.children)  # 태그 없이 줄바꿈만 있는 글
    original, count = target.text(base), len(body_images(target))
    items = find_images(target, base) if open_url else ()
    read = READING if items else ""
    text = body_text(target, base, original, read)
    note = EMPTY_BODY if text == EMPTY_BODY else f"{image_note(target, original)} {read}".strip() if count else ""
    body = f'<div{" style=\"white-space:pre-wrap\"" if plain else ""}>{body_html(target, base)}</div>'
    return Article((f'<p class="note"{" id=\"read-note\" role=\"status\"" if items else ""}>{note}</p>' if note else "") + body, text, verified,
                   images=PageImages(target, base, url, items, original, text, open_url) if items else None)


def page_html(notice: Notice, article: Article) -> str:
    title = html.escape(notice.title)
    source = f'<p class="source">게시글 원문 주소: <a href="{html.escape(notice.url)}">{html.escape(notice.url)}</a></p>' if notice.url else ""
    body = article.html
    if len(body) > 900_000:  # WebView2가 받을 수 있는 크기를 넘지 않게 본문에 들어 있는 이미지 자료를 뺀다.
        body = re.sub(r'<img src="data:[^"]*"', '<img src=""', body)
    return (f'<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            f'img-src http: https: data:; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'"><title>{title}</title>'
            f'<style>{PAGE_STYLE}</style></head><body><main tabindex="-1"><h1>{title}</h1>'
            f'<p class="about">{html.escape(notice.source)}, 작성자 {html.escape(notice.author)}, 게시일 {notice.date:%Y-%m-%d}{f", 첨부파일 {len(article.files)}개" if article.files else ""}</p>'
            f'{body}{source}</main></body></html>')


def recent_notices(items: list[Notice], today: date | None = None) -> list[Notice]:
    today = today or datetime.now(KST).date()
    cutoff = today - timedelta(days=13)
    return sorted((item for item in items if cutoff <= item.date.date() <= today),
                  key=lambda item: (-item.date.toordinal(), item.source, item.title))


def notice_key(url: str, page: int) -> str:
    """목록 쪽 번호만 다른 같은 게시글을 하나로 본다."""
    parts = urlsplit(url)
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
             if key != "sch_notice" and not (key.lower() in PAGE_KEYS and value == str(page))]
    return urlunsplit(("", parts.netloc.lower(), parts.path, urlencode(sorted(query)), ""))


def split_page(url: str) -> tuple[tuple, int | None]:
    """(쪽 번호를 뺀 주소, 쪽 번호)"""
    parts = urlsplit(url)
    rest, page = [], None
    for key, value in parse_qsl(parts.query):
        if key.lower() in PAGE_KEYS and re.fullmatch(r"\d{1,6}", value):
            page = int(value)
        else:
            rest.append((key, value))
    return (parts.netloc.lower(), parts.path.rstrip("/"), sorted(rest)), page


def next_page_url(root: Node, site_url: str, current_url: str, page: int) -> str:
    """같은 게시판의 바로 다음 쪽이 확실한 링크만 돌려준다."""
    board = split_page(site_url)[0]
    if "i-sh.co.kr" in site_url:  # 쪽 이동이 자바스크립트지만 page 매개변수를 그대로 받는다.
        links = [n for n in root.walk() if n.tag == "a" and f"getPaging({page + 1}," in n.attrs.get("onclick", "")]
        return link_url(site_url, f"?page={page + 1}") if links else ""
    for node in root.walk():
        if node.tag not in {"a", "link"}:
            continue
        url = link_url(current_url, node.attrs.get("href", ""))
        if not url:
            continue
        if split_page(url) == (board, page + 1):
            return url
        if "next" in node.attrs.get("rel", "").lower().split() and urlsplit(url).netloc == urlsplit(current_url).netloc and url != current_url:
            return url
    return ""


def parse_list(document: str, site: SiteConfig, base: str) -> list[Notice]:
    if "web.kbuwel.or.kr" in site.url:
        return [replace(item, source=site.name) for item in parse_kbuwel(document)]
    if "eyefree.org" in site.url:
        return [replace(item, source=site.name) for item in parse_eyefree(document)]
    return parse_generic(document, site, base)


def load_welbook(site: SiteConfig) -> tuple[list[Notice], str]:
    limit = 200  # 이 게시판은 다음 쪽 요청에 빈 목록을 주므로 한 번에 읽는다.
    menu = (parse_qs(urlsplit(site.url).query).get("menuId") or ["1"])[0]
    menu = menu if menu.isdecimal() else "1"
    rows = json.loads(fetch("https://nvda.or.kr/voicewith/board/search", {
        "menuId": menu, "method": "list", "offset": "0", "limit": str(limit),
        "contentsFileNumSeries": "1", "title": "", "contents": "", "registrant": ""}))
    items = []
    for row in rows:
        try:
            items.append(Notice(site.name, " ".join(str(row.get("contentTitle") or "").split()) or NO_TITLE, str(row.get("contentRegistrant") or site.name),
                                datetime.fromtimestamp(row["creationDate"] / 1000, KST).replace(tzinfo=None),
                                f'https://nvda.or.kr/voicewith/board/content?contentId={int(row["contentId"])}&menuId={int(row.get("menuId") or menu)}'))
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError, OSError):
            continue  # 날짜나 번호가 없는 글 하나 때문에 나머지를 못 읽으면 안 된다.
    full = len(rows) >= limit and bool(recent_notices(items[-1:]))
    return items, f"최근 {limit}건까지만 읽었습니다" if full else ""


def load_site(site: SiteConfig, result: list[Notice] | None = None) -> tuple[list[Notice], str]:
    """14일 이내의 새 공지가 없는 쪽까지 읽는다. (공지, 일부만 읽었을 때의 안내)
    result를 주면 쪽마다 더해, 시간이 다 되어도 그때까지 읽은 공지를 쓸 수 있다."""
    first_url = clean_url(site.url)
    if "nvda.or.kr/voicewith/" in site.url:
        items, note = load_welbook(site)
        if not items:
            raise ValueError("공지 목록을 찾지 못했습니다")
        return items, note
    site = replace(site, url=first_url)
    url, page = first_url, split_page(first_url)[1] or 1
    result = [] if result is None else result
    open_url = new_opener()
    seen: set[str] = set()
    for count in range(1, MAX_PAGES + 1):
        try:
            document, final_url = fetch_page(url, None, open_url)
            items = parse_list(document, site, final_url)
            if not items:
                raise ValueError("공지 목록을 찾지 못했습니다")
            fresh = []
            for item in items:
                key = notice_key(item.url, page) if item.url else f"{item.title}\n{item.date}"
                if key not in seen:
                    seen.add(key)
                    fresh.append(item)
            root = dom(document)
            following = next_page_url(root, first_url, page_base(root, final_url), page)
        except Exception as exc:
            if count == 1:
                raise
            return result, f"{count}번째 쪽부터 {UNREAD} ({describe_error(exc)})"
        result.extend(fresh)
        if not recent_notices(fresh) and not (count == 1 and following):  # 첫 쪽은 오래된 고정 공지로만 차 있을 수 있다.
            return result, ""
        if not following:
            if "web.kbuwel.or.kr" in site.url and len(recent_notices(items)) == len(items):
                return result, f"로그인 없이 공개되는 최근 {len(items)}건까지만 읽었습니다"
            if len(items) >= 10 and len(recent_notices(items)) == len(items):
                return result, "다음 쪽을 찾지 못해 일부 공지가 빠졌을 수 있습니다"
            return result, ""
        url, page = following, page + 1
    return result, f"{MAX_PAGES}쪽까지만 읽어 일부 공지가 빠졌을 수 있습니다"


def load_all(sites: list[SiteConfig], limit: float = REFRESH_LIMIT) -> tuple[list[Notice], list[str], list[str]]:
    """사이트를 동시에 읽는다. (최근 공지, 오류, 안내)를 사이트 등록 순서로 모은다."""
    jobs: queue.SimpleQueue = queue.SimpleQueue()
    done: queue.SimpleQueue = queue.SimpleQueue()
    stop = threading.Event()
    partial: list[list[Notice]] = [[] for _ in sites]
    for job in enumerate(sites):
        jobs.put(job)

    def work():
        while not stop.is_set():
            try:
                index, site = jobs.get_nowait()
            except queue.Empty:
                return
            try:
                items, note = load_site(site, partial[index])
                done.put((index, items, "", note))
            except Exception as exc:  # 한 사이트의 문제가 다른 사이트나 화면을 멈추면 안 된다.
                done.put((index, [], describe_error(exc), ""))

    # 데몬 스레드라서 읽는 중에 창을 닫아도 프로세스가 기다리지 않는다.
    for _ in range(min(MAX_WORKERS, len(sites))):
        threading.Thread(target=work, daemon=True).start()
    results = {}
    deadline = time.monotonic() + limit
    while len(results) < len(sites):
        try:
            index, *result = done.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            break
        results[index] = result
    stop.set()
    notices, errors, notes = [], [], []
    for index, site in enumerate(sites):
        if index in results:
            items, error, note = results[index]
        elif items := list(partial[index]):  # 시간 안에 읽은 쪽까지는 보여 준다.
            error, note = "", f"응답 시간이 초과되어 일부 쪽을 {UNREAD}"
        else:
            error, note = "응답 시간이 초과되었습니다", ""
        notices.extend(items)
        if error:
            errors.append(f"{site.name}: {error}")
        if note:
            notes.append(f"{site.name}: {note}")
    return recent_notices(notices), errors, notes


def same_notice(one: Notice, other: Notice | None) -> bool:
    """제목이 고쳐졌어도 주소가 같으면 같은 공지로 본다."""
    if other is None or one.source != other.source:
        return False
    return notice_key(one.url, 1) == notice_key(other.url, 1) if one.url and other.url else (one.title, one.date) == (other.title, other.date)


def keep_failed(old: list[Notice], new: list[Notice], sites: list[SiteConfig], errors: list[str],
                notes: list[str] = ()) -> tuple[list[Notice], int]:
    """읽지 못했거나 일부 쪽만 읽은 사이트는 이전에 불러온 공지를 남긴다. (합친 공지, 남긴 수)"""
    failed = {site.name for site in sites if any(error.startswith(site.name + ": ") for error in errors)}
    failed |= {site.name for site in sites if any(note.startswith(site.name + ": ") and UNREAD in note for note in notes)}
    if errors and not failed and not new:  # 새로고침 전체가 실패했다.
        failed = {site.name for site in sites}
    kept = [item for item in recent_notices(old) if item.source in failed and not any(same_notice(item, other) for other in new if other.source == item.source)]
    return recent_notices(new + kept), len(kept)


def same_title(title: str, text: str) -> bool:
    """목록의 제목(끝이 줄었을 수 있음)이 글에 있는지 확인한다."""
    title = re.sub(r"\s*\[\d+\]\s*$", "", title)  # 제목 뒤의 댓글 수
    plain = re.sub(r"[\W_]+", "", re.sub(r"(?:\.{2,}|…)\s*$", "", title)).casefold()
    if not plain:  # 기호로만 된 제목
        return " ".join(title.split()) in " ".join(text.split())
    return plain in re.sub(r"[\W_]+", "", text).casefold()


def load_notice_detail(notice: Notice) -> Article:
    if not notice.url:
        return Article(f'<p class="note">{NO_ADDRESS}</p>', NO_ADDRESS)
    open_url = new_opener()  # 이미지도 공지를 연 방문자로서 받는다.
    if "nvda.or.kr/voicewith/" in notice.url:
        identifier = parse_qs(urlparse(notice.url).query)["contentId"][0]
        row = json.loads(fetch_page("https://nvda.or.kr/voicewith/board/get-content", {"contentId": identifier}, open_url)[0])
        body = row.get("contentBody")
        article = make_article(None if body is None else dom(body), notice.url, notice.url, same_title(notice.title, str(row.get("contentTitle") or NO_TITLE)), open_url)
        read_files = lambda: welbook_files(notice.url)
    else:
        document, final_url = fetch_page(notice.url, None, open_url)
        root = dom(document)
        verified = same_title(notice.title, root.text())
        read_files = lambda: find_files(root, final_url)
        article = None
    try:  # 본문을 고르면서 첨부 부분을 빼므로 먼저 읽는다.
        files, note = read_files(), ""
    except Exception:  # 첨부파일 문제로 본문까지 못 읽으면 안 된다.
        files, note = [], NO_FILES
    if article is None:
        article = make_article(find_body(root, notice.url), notice.url, page_base(root, final_url), verified, open_url)
    if files and not article.verified:  # 다른 글의 첨부일 수 있으면 보여 주지 않는다.
        files, note = [], UNSURE_FILES.format(len(files))
    if note:
        article = replace(article, html=f'<p class="note">{note}</p>{article.html}', text=f"{note}\n\n{article.text}")
    return replace(article, files=tuple(replace(item, rank=sum(old.name == item.name for old in files[:index])) for index, item in enumerate(files)))


def listed_size(value) -> str:
    """사이트가 알려 준 바이트 수. 없거나 숫자가 아니면 빈 문자열."""
    return size_text(int(value)) if re.fullmatch(r"0*[1-9]\d*", str(value)) else ""


def size_text(size: int) -> str:
    return f"{size / 1024 ** 2:.1f}MB" if size >= 1024 ** 2 else f"{max(1, round(size / 1024))}KB"


def welbook_files(url: str) -> list[Attachment]:
    identifier = parse_qs(urlparse(url).query)["contentId"][0]
    rows = json.loads(fetch(f"https://nvda.or.kr/voicewith/board/get-article-files?contentId={int(identifier)}"))
    return [Attachment(row["boardFilePath"].rsplit("/", 1)[-1], f'https://nvda.or.kr/voicewith/board/download-file?fileId={int(row["boardFileId"])}',
                       listed_size(row.get("boardFileSize"))) for row in rows]


def find_files(root: Node, url: str) -> list[Attachment]:
    """첨부파일이 확실한 링크만 모은다."""
    if "i-sh.co.kr" in url:  # 첨부 링크가 스크립트로만 되어 있어, 사이트가 쓰는 파일 목록을 읽는다.
        script = "".join(child for n in root.walk() if n.tag == "script" for child in n.children if isinstance(child, str))
        listed = re.search(r"initParam\.downList\s*=\s*(?=\[)", script)
        rows = json.JSONDecoder().raw_decode(script, listed.end())[0] if listed else []
        return [Attachment(row["oriFileNm"], link_url(url, "/main/com/file/innoFD.do?" + urlencode(
            {key: row[key] for key in ("brdId", "seq", "fileTp", "fileSeq")})), listed_size(row.get("fileSize"))) for row in rows]
    base, found, texts = page_base(root, url), {}, {}

    def text_of(item: Node) -> str:  # 링크가 많은 글에서 같은 칸의 글자를 되풀이해 모으지 않는다.
        if id(item) not in texts:
            texts[id(item)] = item.text()
        return texts[id(item)]

    stack: list[tuple[Node, tuple[Node, ...]]] = [(root, ())]
    while stack:
        node, parents = stack.pop()
        if node.tag in {"nav", "header", "footer", "aside", "script", "style"} or is_hidden(node):
            continue
        stack.extend((child, (*parents[-3:], node)) for child in reversed(node.children) if isinstance(child, Node))
        link = link_url(base, node.attrs.get("href", "")) if node.tag == "a" else ""
        if not link or re.search(r"web\.kbuwel\.or\.kr/home/notice/\d+/download$", link):  # 넓은마을의 '본문다운로드'
            continue
        strong = next((n for n in node.walk() if n.tag == "strong"), node)
        label = " ".join(strong.text().split())
        sized = re.search(r"\s*\(\s*(\d[\d.,]*\s*[KMG]?B?)\s*\)$", label, re.I)
        name = label[:sized.start()] if sized else label
        if re.search(r"\.\w{2,5}$", node.attrs.get("download", "")):
            name = node.attrs["download"].strip()
        extension = re.search(r"\.(?=\d?[A-Za-z])[A-Za-z0-9]{2,5}$", name)  # 7z, 3gp처럼 숫자로 시작하는 것도 있다.
        is_file = "download" in node.attrs or re.search(r"down|file|attach", link, re.I) or (extension and urlsplit(link).path.lower().endswith(extension.group().lower()))
        if link in found or not is_file or not (extension or "/file-down/" in link):
            continue
        marked = "eyefree.org/board/file-down/" in link or any(
            re.search(r"attach|(?<!pro)file", f'{n.attrs.get("id", "")} {n.attrs.get("class", "")}', re.I) or ("첨부" in (text := text_of(n)) and len(text) < 1500)
            for n in parents if n.tag not in {"", "html", "body"})
        if marked:
            size = sized or re.search(re.escape(label) + r"\s*\(\s*(\d[\d.,]*\s*[KMG]?B?)\s*\)", " ".join(text_of(parents[-1]).split()), re.I)
            text = size.group(1).replace(" ", "").upper() if size else ""
            found[link] = Attachment(name, link, text + "B" if text and not text.endswith("B") else text)
    return list(found.values())


def safe_name(name: str, limit: int = 150) -> str:
    """사이트가 준 파일명을 고른 폴더 안에만 저장되는 Windows 파일명으로 바꾼다."""
    if re.search(r"%[0-9A-Fa-f]{2}", name):
        for encoding in ("utf-8", "cp949"):
            try:
                name = unquote(name, encoding, "strict")
                break
            except UnicodeDecodeError:
                pass
    name = unicodedata.normalize("NFC", name)
    name = "".join(c for c in name if unicodedata.category(c) not in {"Cc", "Cf", "Cs"})  # 확장자를 속이는 방향 문자 포함
    name = re.sub(r'[<>:"/\\|?*]', "_", name).strip(" .")
    stem, extension = os.path.splitext(name)
    if len(extension) > 20:
        stem, extension = name, ""
    name = stem[:max(1, limit - len(extension))].rstrip(" .") + extension
    if re.match(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³])\s*(?:\.|$)", name, re.I):
        name = "_" + name
    return name or "첨부파일"


def is_risky(name: str) -> bool:
    return os.path.splitext(safe_name(name))[1].lower().lstrip(".") in RISKY_FILES


class Cancelled(Exception):
    pass


class HttpRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        request = super().redirect_request(req, fp, code, msg, headers, clean_url(newurl))
        if deadline := getattr(req, "deadline", None):
            request.deadline = deadline
            if (left := deadline - time.monotonic()) <= 0:
                raise TimeoutError
            req.timeout = min(req.timeout, left)  # urllib은 이 값을 다음 요청에 쓴다.
        return request


def download_files(notice: Notice, files: list[Attachment], target: str, cancelled: threading.Event, report=lambda *_: None,
                   saved: list[str] | None = None) -> tuple[list[str], list[str]]:
    """target이 폴더면 겹치지 않는 이름으로, 파일 경로면 그 이름으로 저장한다. (저장한 경로, 오류). 취소하면 Cancelled.
    saved를 주면 저장할 때마다 경로를 더해, 취소한 뒤에도 무엇이 남았는지 알 수 있다."""
    saved, errors = [] if saved is None else saved, []
    open_url = new_opener()
    try:  # 공지를 먼저 연 방문자에게만 파일을 주는 사이트가 있어, 브라우저처럼 공지를 열고 그 안의 링크로 받는다.
        if "nvda.or.kr/voicewith/" in notice.url:
            current = welbook_files(notice.url)
        else:
            document, final_url = fetch_page(notice.url, None, open_url)
            current = find_files(dom(document), final_url)
    except Exception as exc:
        return saved, [describe_error(exc)]
    for index, item in enumerate(files):
        if cancelled.is_set():
            raise Cancelled
        try:
            same = [new for new in current if new.name == item.name]
            if not same:
                raise ValueError("공지에서 이 파일을 다시 찾지 못했습니다")
            link = same[min(len(same) - 1, item.rank)].url
            saved.append(download(open_url, link, notice.url, item.name, target, cancelled, lambda done, total: report(index, done, total)))
        except Cancelled:
            raise
        except Exception as exc:
            errors.append(f"{item.name}: {describe_error(exc)}")
        if index + 1 < len(files):
            cancelled.wait(0.3)
    return saved, errors


@dataclass(frozen=True)
class Release:
    version: str
    newer: bool
    file: Attachment | None = None
    sha256: str = ""


def version_key(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split(".")))


def latest_release() -> Release:
    """GitHub에 공개된 최신 버전. 새 버전이면 내려받을 실행 파일과 SHA256도 확인한다. 확인하지 못하면 file이 None."""
    try:
        data = json.loads(fetch(RELEASE_API))
    except HTTPError as exc:
        if exc.code in (403, 429):
            raise ValueError("GitHub가 이 인터넷 주소에서 온 확인 요청을 잠시 막았습니다. 여러 사람이 인터넷을 함께 쓰면 생길 수 있으니 한 시간쯤 뒤에 다시 시도해 주세요") from exc
        raise
    tag = re.fullmatch(r"v?(\d+\.\d+\.\d+)", str(data.get("tag_name")), re.A)
    if not tag:
        raise ValueError("GitHub에서 버전 번호를 읽지 못했습니다")
    version = tag.group(1)
    if version_key(version) <= version_key(APP_VERSION):
        return Release(version, False)
    name = f"NoticeMoa-Windows-{version}.exe"
    for item in data.get("assets") or []:
        sha256 = re.fullmatch(r"sha256:([0-9a-f]{64})", str(item.get("digest")), re.I)
        link = str(item.get("browser_download_url"))
        if item.get("name") == name and sha256 and link.startswith(RELEASE_FILES):
            return Release(version, True, Attachment(name, link, listed_size(item.get("size"))), sha256.group(1).lower())
    return Release(version, True)


def skip_path() -> str:
    return os.path.join(os.path.dirname(settings_path()), "update.json")


def skipped_version() -> str:
    """켤 때 다시 묻지 않기로 한 버전"""
    try:
        with open(skip_path(), encoding="utf-8") as file:
            return str(json.load(file)["skip"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def skip_version(version: str) -> None:
    os.makedirs(os.path.dirname(skip_path()), exist_ok=True)
    with open(skip_path(), "w", encoding="utf-8") as file:
        json.dump({"skip": version}, file)


def download(open_url, url: str, page: str, name: str, target: str, cancelled: threading.Event, report, sha256: str = "") -> str:
    folder = target if os.path.isdir(target) else os.path.dirname(target)
    request = Request(clean_url(url), headers={"User-Agent": USER_AGENT, "Referer": clean_url(page).split("#")[0]})
    part = ""
    try:
        with open_url(request, timeout=TIMEOUT) as response:
            total = int(response.headers.get("Content-Length") or 0)
            first = response.read1(65536)
            web_page = re.match(rb"(?:\xef\xbb\xbf)?\s*<(?:!doctype html|html|script|head|meta)\b", first, re.I)
            if (web_page or response.headers.get_content_type() == "text/html") and not re.search(r"\.(?:html?|mht|xml|svg)$", name, re.I):
                raise ValueError("사이트가 파일 대신 웹 페이지(로그인 또는 오류 안내)를 보냈습니다. 원문에서 받아 주세요")
            if (response.headers.get("Content-Encoding") or "identity").lower() != "identity":
                raise ValueError("지원하지 않는 방식으로 압축된 응답입니다. 원문에서 받아 주세요")
            if total > MAX_DOWNLOAD:
                raise ValueError("파일이 너무 큽니다(2GB 초과). 원문에서 받아 주세요")
            with stored():
                if shutil.disk_usage(folder).free < total + SPARE_SPACE:
                    raise ValueError("저장할 드라이브에 남은 공간이 부족합니다")
                handle, part = tempfile.mkstemp(".part", "공지모아-", folder)
            done, chunk, checksum = 0, first, hashlib.sha256()
            with os.fdopen(handle, "wb") as file:
                while chunk:
                    if cancelled.is_set():
                        raise Cancelled
                    done += len(chunk)
                    if done > MAX_DOWNLOAD:
                        raise ValueError("파일이 너무 큽니다(2GB 초과). 원문에서 받아 주세요")
                    with stored():
                        file.write(chunk)
                    checksum.update(chunk)
                    report(done, total)
                    chunk = response.read1(65536)
                with stored():
                    file.flush()
            if total and done != total:
                raise ValueError("파일을 받는 중에 연결이 끊겼습니다. 다시 시도해 주세요")
            if not done:
                raise ValueError("사이트가 빈 파일을 보냈습니다")
            if sha256 and checksum.hexdigest() != sha256:
                raise ValueError("받은 파일이 GitHub에 공개된 파일과 달라 저장하지 않았습니다. 다시 시도해 주세요")
        if cancelled.is_set():
            raise Cancelled
        try:  # 인터넷에서 받은 파일로 표시해 Windows 보안 확인이 동작하게 한다.
            with open(part + ":Zone.Identifier", "w", encoding="ascii") as zone:
                zone.write("[ZoneTransfer]\r\nZoneId=3\r\n")
        except OSError:
            pass  # NTFS가 아닌 드라이브
        with stored():
            if target != folder:
                os.replace(part, target)
                part = ""
                return target
            stem, extension = os.path.splitext(safe_name(name, max(30, min(150, 240 - len(folder)))))
            for number in range(1, 10000):
                path = os.path.join(folder, f"{stem} ({number}){extension}" if number > 1 else stem + extension)
                try:
                    os.rename(part, path)  # Windows에서는 같은 이름이 있으면 실패하므로 덮어쓰지 않는다.
                except FileExistsError:
                    continue
                part = ""
                return path
            raise ValueError("같은 이름의 파일이 너무 많습니다")
    finally:
        if part:
            try:
                os.remove(part)
            except OSError:
                pass


@contextmanager
def stored():
    """저장 쪽 오류를 통신 오류와 구분해 알린다."""
    try:
        yield
    except OSError as exc:
        raise ValueError(f"파일을 저장하지 못했습니다 ({exc.strerror or exc})") from exc


def find_urls(text: str) -> list[tuple[int, int, str]]:
    """글 속의 (시작, 끝, 열 주소). 끝의 문장부호·짝 없는 괄호·붙은 조사는 뺀다."""
    found = []
    read = [match.span() for match in READ_BLOCK.finditer(text)]
    for match in URL_TEXT.finditer(text):
        if any(start < match.start() < end for start, end in read):
            continue
        value = match.group()
        head = re.match(r"(?:https?://)?[^/?#]*", value, re.I).group()
        joined = re.match(r"(.*[A-Za-z0-9])[가-힣]+[^\w]*$", head)  # 도메인에 바로 붙은 한글
        if joined:
            value = joined.group(1)
        while True:
            short = PARTICLE.sub("", value.rstrip(".,;:!?'*~…·。、"))
            for opening, closing in ("()", "[]", "{}", "（）", "【】", "〈〉", "《》"):
                if short.endswith(closing) and short.count(closing) > short.count(opening):
                    short = short[:-1]
            if short == value:
                break
            value = short
        try:
            url = clean_url(value if re.match(r"https?://", value, re.I) else "https://" + value)
        except ValueError:
            continue
        if value.lower().startswith("www") and "." not in value:
            continue
        found.append((match.start(), match.start() + len(value), url))
    return found


def to_index(text: str, position: int) -> int:
    """입력란의 커서 위치(UTF-16 단위)를 문자열 위치로 바꾼다."""
    return len(text.encode("utf-16-le")[:position * 2].decode("utf-16-le", errors="ignore"))


def to_position(text: str, index: int) -> int:
    return len(text[:index].encode("utf-16-le")) // 2


def matches_search(notice: Notice, search: str) -> bool:
    """띄어쓰기로 나눈 낱말이 사이트명·제목·작성자에 모두 있는지 확인한다."""
    text = f"{notice.source}\n{notice.title}\n{notice.author}".casefold()
    return all(word in text for word in search.casefold().split())


def find_text(text: str, word: str, index: int, backward: bool = False) -> tuple[int, int] | None:
    """index 다음(또는 이전)의 일치 위치. 끝까지 없으면 반대쪽 끝에서 이어서 찾는다."""
    found = [match.span() for match in re.finditer(re.escape(word), text, re.I)] if word else []
    if backward:
        return next((span for span in reversed(found) if span[0] < index), found[-1] if found else None)
    return next((span for span in found if span[0] >= index), found[0] if found else None)


def urls_at(text: str, position: int) -> list[str]:
    """커서(UTF-16 단위)의 주소 하나. 주소 위가 아니면 그 줄의 주소 모두."""
    index = to_index(text, position)
    start = text.rfind("\n", 0, index) + 1
    end = text.find("\n", index)
    end = end if end >= 0 else len(text)
    urls = [item for item in find_urls(text) if start <= item[0] < end]  # 이미지에서 읽은 글자인지는 글 전체를 봐야 안다.
    for first, last, url in urls:
        if first <= index < last:
            return [url]
    for first, last, url in urls:
        if index == last:
            return [url]
    return list(dict.fromkeys(url for _, _, url in urls))


def same_place(old: str, new: str, index: int) -> int:
    """글이 old에서 new로 바뀌었을 때 읽던 줄의 위치"""
    before, after = old.split("\n"), new.split("\n")
    row = old.count("\n", 0, index)
    column = index - (old.rfind("\n", 0, index) + 1)
    for block in SequenceMatcher(None, before, after, False).get_matching_blocks():
        if row < block.a + block.size:
            row, column = (row - block.a + block.b, column) if row >= block.a else (block.b, 0)
            break
    row = min(row, len(after) - 1)
    return min(sum(len(line) + 1 for line in after[:row]) + column, len(new))


def confirm(parent, message: str, title: str, yes: str, no: str, icon: int = wx.ICON_INFORMATION) -> bool:
    """두 단추로 묻는다. 처음 포커스는 no에 있고 Esc로 닫으면 no와 같다. 윈도우의 예/아니요 창은 Esc로 닫히지 않는다."""
    with wx.MessageDialog(parent, message, title, wx.OK | wx.CANCEL | wx.CANCEL_DEFAULT | icon) as ask:
        ask.SetOKCancelLabels(yes, no)
        return ask.ShowModal() == wx.ID_OK


class NoticeFrame(wx.Frame):
    def __init__(self):
        super().__init__(None, title=f"{APP_NAME} {APP_VERSION}", size=(900, 620))
        self.notices: list[Notice] = []
        self.all_notices: list[Notice] = []
        self.detail_notice: Notice | None = None  # 본문을 불러오는 중인 공지
        self.settings = load_sites()
        self.sites = self.settings.sites
        self.loading = False
        self.loaded = False
        self.refresh_again = False
        self.search = ""
        self.checking = False
        self.quiet = False  # 켤 때 하는 확인은 새 버전이 있을 때만 알린다.
        self.status_before = ""
        icon_path = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(__file__)), "notice-moa.ico")
        if os.path.exists(icon_path):
            self.SetIcon(wx.Icon(icon_path, wx.BITMAP_TYPE_ICO))
        self.create_menu_bar()

        panel = wx.Panel(self)
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(wx.StaticText(panel, label="공지 사이트 필터:"), 0, wx.BOTTOM, 4)
        self.site_filter = wx.Choice(panel, choices=[ALL_SITES] + list(dict.fromkeys(site.name for site in self.sites)))
        self.site_filter.SetName("공지 사이트 필터")
        self.site_filter.SetSelection(0)
        self.site_filter.Bind(wx.EVT_CHOICE, self.apply_filter)
        layout.Add(self.site_filter, 0, wx.EXPAND | wx.BOTTOM, 8)
        layout.Add(wx.StaticText(panel, label="공지사항 목록 (사이트, 제목, 작성자, 게시일)"), 0, wx.BOTTOM, 5)
        self.listbox = wx.ListBox(panel, style=wx.LB_SINGLE | wx.LB_NEEDED_SB)
        self.listbox.SetName("공지사항 목록, 사이트 제목 작성자 게시일")
        self.listbox.SetToolTip("위아래 방향키로 공지를 선택하고 Enter 키로 내용을 엽니다.")
        self.listbox.Bind(wx.EVT_LISTBOX_DCLICK, self.open_selected)
        layout.Add(self.listbox, 1, wx.EXPAND | wx.BOTTOM, 8)

        self.refresh_button = wx.Button(panel, label="새로고침 (F5)")
        self.refresh_button.SetName("공지사항 새로고침")
        self.refresh_button.Bind(wx.EVT_BUTTON, self.refresh)
        layout.Add(self.refresh_button, 0, wx.BOTTOM, 8)
        layout.Add(wx.StaticText(panel, label="상태:"), 0, wx.BOTTOM, 4)
        # 화면낭독기 사용자가 Tab으로 와서 오류와 안내를 읽을 수 있게 읽기 전용 입력란을 쓴다.
        self.status = wx.TextCtrl(panel, value="프로그램을 시작합니다.", style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.status.SetName("상태")
        self.status.SetMinSize((-1, self.status.GetCharHeight() * 3 + 10))
        layout.Add(self.status, 0, wx.EXPAND)
        panel.SetSizer(layout)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(panel, 1, wx.EXPAND | wx.ALL, 12)
        self.SetSizer(outer)
        self.Bind(wx.EVT_CHAR_HOOK, self.on_char_hook)
        self.Centre()
        self.Show()
        wx.CallAfter(self.start)

    def start(self):
        if self.settings.message:
            wx.MessageBox(self.settings.message, "사이트 설정 안내", wx.OK | wx.ICON_WARNING, self)
        self.refresh()
        self.check_update(quiet=True)

    def create_menu_bar(self):
        menu_bar = wx.MenuBar()
        file_menu = wx.Menu()
        refresh_item = file_menu.Append(wx.ID_REFRESH, "새로고침\tF5")
        self.search_item = file_menu.Append(wx.ID_FIND, "검색...\tCtrl+F")
        self.clear_item = file_menu.Append(wx.ID_CLEAR, "검색 해제 (Esc)")
        self.clear_item.Enable(False)
        file_menu.AppendSeparator()
        exit_item = file_menu.Append(wx.ID_EXIT, "종료\tAlt+F4")
        settings_menu = wx.Menu()
        self.site_menu_id = wx.NewIdRef()
        site_item = settings_menu.Append(self.site_menu_id, "공지 사이트 목록 관리...")
        help_menu = wx.Menu()
        help_item = help_menu.Append(wx.ID_HELP, "도움말\tF1")
        update_item = help_menu.Append(wx.ID_ANY, "새 버전 확인...")
        menu_bar.Append(file_menu, "파일")
        menu_bar.Append(settings_menu, "설정")
        menu_bar.Append(help_menu, "도움말")
        self.SetMenuBar(menu_bar)
        self.Bind(wx.EVT_MENU, self.refresh, refresh_item)
        self.Bind(wx.EVT_MENU, self.ask_search, self.search_item)
        self.Bind(wx.EVT_MENU, lambda _event: self.set_search(""), self.clear_item)
        self.Bind(wx.EVT_MENU, lambda _event: self.Close(), exit_item)
        self.Bind(wx.EVT_MENU, self.manage_sites, site_item)
        self.Bind(wx.EVT_MENU, self.show_help, help_item)
        self.Bind(wx.EVT_MENU, self.check_update, update_item)
        self.open_notice_id = wx.NewIdRef()
        self.f5_id = wx.NewIdRef()
        self.f1_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, self.open_selected, id=self.open_notice_id)
        self.Bind(wx.EVT_MENU, self.refresh, id=self.f5_id)
        self.Bind(wx.EVT_MENU, self.show_help, id=self.f1_id)
        self.SetAcceleratorTable(wx.AcceleratorTable([
            wx.AcceleratorEntry(wx.ACCEL_NORMAL, wx.WXK_F5, self.f5_id),
            wx.AcceleratorEntry(wx.ACCEL_NORMAL, wx.WXK_F1, self.f1_id),
        ]))

    def on_char_hook(self, event: wx.KeyEvent):
        key = event.GetKeyCode()
        focus = wx.Window.FindFocus()
        if key == wx.WXK_F1:
            self.show_help()
            return
        if key == wx.WXK_F5:
            self.refresh()
            return
        if key == wx.WXK_ESCAPE and self.search:
            self.set_search("")
            return
        if focus is self.listbox and key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self.open_selected()
            return
        event.Skip()

    def set_status(self, message: str):
        if message != self.status.GetValue():
            self.status.ChangeValue(message)
            self.status.SetInsertionPoint(0)

    def is_free(self) -> bool:
        """이 창 위에 다른 창이나 알림이 열려 있지 않은지 확인한다."""
        if any(isinstance(window, wx.Dialog) and window.IsModal() for window in wx.GetTopLevelWindows()):
            return False
        return self.IsEnabled() and (sys.platform != "win32" or bool(ctypes.windll.user32.IsWindowEnabled(wintypes.HWND(self.GetHandle()))))

    def refresh(self, _event=None):
        if self.loading:
            return
        self.loading = True
        if self.refresh_button.HasFocus():  # 꺼진 단추에 포커스를 두면 키보드로 아무것도 할 수 없다.
            self.listbox.SetFocus()
        self.refresh_button.Disable()
        self.set_status("최신 공지를 불러오는 중입니다.")
        threading.Thread(target=self._load_notices, daemon=True).start()

    def _load_notices(self):
        notices, errors, notes = [], ["새로고침 중 알 수 없는 오류가 발생했습니다"], []
        try:
            notices, errors, notes = load_all(list(self.sites))
        except Exception as exc:
            errors = [describe_error(exc)]
        finally:
            self._post(self._show_notices, notices, errors, notes)

    @staticmethod
    def _post(function, *args):
        try:
            wx.CallAfter(function, *args)
        except (AssertionError, RuntimeError):
            pass  # 읽는 중에 프로그램이 종료되었다.

    def _show_notices(self, notices: list[Notice], errors: list[str], notes: list[str]):
        if not self:
            return
        self.loading = False
        self.refresh_button.Enable()
        if self.refresh_again:  # 읽는 동안 사이트 목록이 바뀌었다.
            self.refresh_again = False
            self.refresh()
            return
        index = self.listbox.GetSelection()
        current = self.notices[index] if 0 <= index < len(self.notices) else None
        self.all_notices, kept = keep_failed(self.all_notices, notices, self.sites, errors, notes)
        self.notices = self.visible_notices()
        if index > 0:  # 읽던 공지를 그대로 고른다. 맨 위였으면 새 공지가 보이게 맨 위에 둔다.
            index = next((i for i, item in enumerate(self.notices) if same_notice(item, current)), min(index, len(self.notices) - 1))
        self.show_list(max(0, index))
        if self.notices and not self.loaded:
            self.loaded = True
            if self.is_free():  # 검색이나 사이트 수정 창이 열려 있으면 포커스를 빼앗지 않는다.
                self.listbox.SetFocus()
        message = f"최근 14일 공지 {len(self.all_notices)}건을 날짜 내림차순으로 " + ("불러왔습니다." if notices or not kept else "표시합니다.") + self.search_status()
        if errors:
            message += " 일부 오류: " + "; ".join(errors)
        if kept:
            message += f" 읽지 못한 부분은 이전에 불러온 공지 {kept}건을 그대로 표시합니다."
        if notes:
            message += " 참고: " + "; ".join(notes)
        self.set_status(message)
        if not notices and errors and self.is_free():  # 본문 등 다른 창을 읽는 중이면 상태 문구로만 알린다.
            wx.MessageBox("\n".join(errors) + (f"\n\n이전에 불러온 공지 {kept}건은 그대로 표시합니다." if kept else ""), "불러오기 실패", wx.OK | wx.ICON_ERROR, self)

    def selected_site(self) -> str:
        """필터에서 고른 사이트 이름. '전체'면 빈 문자열."""
        return self.site_filter.GetStringSelection() if self.site_filter.GetSelection() > 0 else ""

    def visible_notices(self, search: str | None = None) -> list[Notice]:
        selected = self.selected_site()
        return [item for item in recent_notices(self.all_notices)
                if (not selected or item.source == selected) and matches_search(item, self.search if search is None else search)]

    def apply_filter(self, _event=None):
        self.notices = self.visible_notices()
        self.show_list(0)
        self.set_status(f"최근 14일, {self.selected_site() or ALL_SITES} 필터: 공지 {len(self.notices)}건" + self.search_status())

    def show_list(self, index: int):
        """목록을 바꾸고 한 번만 고른다. 두 번 고르면 화면 낭독기가 다른 공지를 먼저 읽을 수 있다."""
        labels = [notice.display for notice in self.notices]
        if labels != self.listbox.GetStrings():
            self.listbox.Set(labels)
        if labels:
            self.listbox.SetSelection(index)
        self.clear_item.Enable(bool(self.search))
        # 검색 창을 닫고 돌아올 때 화면 낭독기가 창 제목과 함께 결과를 읽는다.
        self.SetTitle(f"{APP_NAME} {APP_VERSION}" + (f" - 검색: {self.search}, {len(self.notices)}건" if self.search else ""))

    def search_status(self) -> str:
        return f" '{self.search}' 검색 적용 중: {len(self.notices)}건 표시. Esc 키로 해제합니다." if self.search else ""

    def ask_search(self, _event=None):
        with wx.TextEntryDialog(self, "사이트명, 제목, 작성자에서 찾을 말을 입력해 주세요.\n여러 낱말은 띄어 쓰면 모두 들어 있는 공지만 찾습니다. 비우면 검색을 해제합니다.",
                                "공지 검색", self.search) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            search = " ".join(dialog.GetValue().split())
        if search:
            if not self.visible_notices(search):
                where = f"{self.selected_site()}에서 " if self.selected_site() else ""
                wx.MessageBox(f"{where}'{search}' 검색 결과가 없습니다. 목록은 그대로 둡니다.", "검색 결과 0건", wx.OK | wx.ICON_INFORMATION, self)
                self.listbox.SetFocus()
                return
        self.set_search(search)

    def set_search(self, search: str):
        self.search = search
        self.apply_filter()
        self.listbox.SetFocus()

    def open_selected(self, _event=None):
        selection = self.listbox.GetSelection()
        if selection == wx.NOT_FOUND:
            return
        notice = self.notices[selection]  # 새로고침 중에도 지금 목록의 공지는 열 수 있다.
        if notice == self.detail_notice:
            wx.Bell()
            self.set_status(f"이 공지를 이미 불러오는 중입니다: {notice.title}")
            return
        self.detail_notice = notice  # 다른 공지를 불러오는 중이었으면 나중에 고른 것만 연다.
        self.set_status(f"{notice.source} 게시글을 불러오는 중입니다.")
        threading.Thread(target=self._load_detail, args=(notice,), daemon=True).start()

    def _load_detail(self, notice: Notice):
        content, error = None, "알 수 없는 오류가 발생했습니다"
        try:
            content, error = load_notice_detail(notice), None
        except Exception as exc:
            error = describe_error(exc)
        finally:
            self._post(self._show_detail_result, notice, content, error)

    def _show_detail_result(self, notice: Notice, content: Article | None, error: str | None):
        if not self or notice != self.detail_notice:
            return
        if not self.is_free():  # 검색어를 입력하는 중이면 그 창을 닫은 뒤에 연다.
            wx.CallLater(200, self._show_detail_result, notice, content, error)
            return
        self.detail_notice = None
        if error:
            self.set_status("게시글을 불러오지 못했습니다.")
            wx.MessageBox(error, "본문 불러오기 실패", wx.OK | wx.ICON_ERROR, self)
        else:
            self.set_status("게시글을 열었습니다. 주소를 클릭하거나 Enter 키로 접속하고 Esc 키로 닫을 수 있습니다.")
            self.show_detail(notice, content)

    def show_detail(self, notice: Notice, article: Article):
        dialog = wx.Dialog(self, title=f"{notice.source} - {notice.title}", size=(900, 700), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        layout = wx.BoxSizer(wx.VERTICAL)
        area = wx.BoxSizer(wx.VERTICAL)
        layout.Add(area, 1, wx.EXPAND)
        file_list = self.add_file_list(dialog, layout, notice, article) if article.files else None
        original = wx.Button(dialog, label="브라우저에서 원문 열기")
        original.Enable(bool(notice.url))
        original.Bind(wx.EVT_BUTTON, lambda _event: self.open_original(notice, article, dialog))
        layout.Add(original, 0, wx.ALL, 8)
        layout.Add(wx.Button(dialog, wx.ID_CANCEL, "닫기 (Esc)"), 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        dialog.SetSizer(layout)
        dialog.SetEscapeId(wx.ID_CANCEL)
        dialog.SetMinSize((600, 400))
        find_next = None
        word = ""
        stopped = threading.Event()  # 본문을 닫으면 이미지 글자 읽기도 멈춘다.
        read: ImageText | None = None
        show_read = lambda: None  # 읽은 글자를 지금 쓰는 본문 창에 넣는다.

        def read_work():
            try:
                self._post(on_read, read_images(article.images, stopped))
            except Cancelled:
                pass

        def on_read(result: ImageText):
            nonlocal read
            if dialog and not stopped.is_set():
                read = result
                show_read()

        def find(backward=False, ask=False):
            nonlocal word
            if ask or not word:
                with wx.TextEntryDialog(dialog, "본문에서 찾을 말을 입력해 주세요.", "본문에서 찾기", word) as asked:
                    if asked.ShowModal() != wx.ID_OK or not asked.GetValue().strip():
                        return
                    word = asked.GetValue().strip()
            if not find_next(word, backward):
                wx.MessageBox(f"본문에서 '{word}'을(를) 찾지 못했습니다.", "본문에서 찾기", wx.OK | wx.ICON_INFORMATION, dialog)

        def on_key(event):
            key = event.GetKeyCode()
            if key == wx.WXK_ESCAPE:
                dialog.EndModal(wx.ID_CANCEL)
            elif file_list and key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and wx.Window.FindFocus() is file_list:
                self.download_attachments(dialog, notice, [article.files[file_list.GetSelection()]])
            elif key == ord("F") and event.GetModifiers() == wx.MOD_CONTROL:
                find(ask=True)
            elif key == wx.WXK_F3:
                find(backward=event.ShiftDown())
            else:
                event.Skip()

        def use_text(web=None):
            nonlocal find_next, show_read
            if web:
                area.Clear(delete_windows=True)
            find_next, show_read = self.add_text_view(dialog, area, notice, article, on_key, lambda: read)
            show_read()
            dialog.Layout()

        dialog.Bind(wx.EVT_CHAR_HOOK, on_key)
        view = self.add_web_view(dialog, area, notice, article, find, use_text, lambda: read)
        if view:
            find_next, show_read = view
        else:
            use_text()
        if article.images:
            threading.Thread(target=read_work, daemon=True).start()
        dialog.ShowModal()
        stopped.set()
        dialog.Destroy()

    def add_file_list(self, dialog, layout, notice, article) -> wx.ListBox:
        files = list(article.files)
        layout.Add(wx.StaticText(dialog, label=f"첨부파일 {len(files)}개"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        file_list = wx.ListBox(dialog, choices=[item.display for item in files], style=wx.LB_SINGLE | wx.LB_NEEDED_SB)
        file_list.SetName(f"첨부파일 {len(files)}개")
        file_list.SetToolTip("Enter 키나 두 번 클릭으로 선택한 파일을 받습니다.")
        file_list.SetSelection(0)
        file_list.SetMinSize((-1, file_list.GetCharHeight() * min(len(files), 4) + 12))
        layout.Add(file_list, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        one = wx.Button(dialog, label="다운로드...")
        choose = lambda _event: self.download_attachments(dialog, notice, [files[file_list.GetSelection()]])
        one.Bind(wx.EVT_BUTTON, choose)
        file_list.Bind(wx.EVT_LISTBOX_DCLICK, choose)
        buttons.Add(one)
        if len(files) > 1:
            every = wx.Button(dialog, label="모두 다운로드...")
            every.Bind(wx.EVT_BUTTON, lambda _event: self.download_attachments(dialog, notice, files))
            buttons.Add(every, 0, wx.LEFT, 8)
        layout.Add(buttons, 0, wx.LEFT | wx.TOP, 8)
        return file_list

    def download_attachments(self, parent, notice: Notice, files: list[Attachment]):
        risky = [item.name for item in files if is_risky(item.name)]
        if risky and not confirm(parent, "실행되거나 매크로가 들어 있을 수 있는 파일입니다. 컴퓨터에 해를 줄 수 있으니 믿을 수 있는 파일일 때만 받으세요.\n\n" + "\n".join(risky) + "\n\n받을까요?",
                                 "실행 파일 주의", "받기", "받지 않기", wx.ICON_WARNING):
            return
        folder = wx.StandardPaths.Get().GetUserDir(wx.StandardPaths.Dir_Downloads)
        if len(files) == 1:
            chooser = wx.FileDialog(parent, "첨부파일 저장", folder, safe_name(files[0].name), "모든 파일 (*.*)|*.*", wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT)
        else:
            chooser = wx.DirDialog(parent, f"첨부파일 {len(files)}개를 저장할 폴더", folder, wx.DD_DEFAULT_STYLE)
        with chooser:
            if chooser.ShowModal() != wx.ID_OK:
                return
            target = chooser.GetPath()
        with DownloadDialog(parent, notice, files, target) as progress:
            if progress.ShowModal() != wx.ID_OK:
                kept = progress.result[0]
                wx.MessageBox("다운로드를 취소했습니다." + (f"\n취소하기 전에 받은 파일 {len(kept)}개는 남아 있습니다.\n저장 위치: {os.path.dirname(kept[0])}" if kept else ""), "첨부파일 다운로드", wx.OK | wx.ICON_INFORMATION, parent)
                return
            saved, errors = progress.result
        failed = "받지 못한 파일:\n" + "\n".join(errors) if errors else ""
        if not saved:
            wx.MessageBox(failed, "다운로드 실패", wx.OK | wx.ICON_ERROR, parent)
            return
        names = "\n".join(os.path.basename(path) for path in saved)
        message = f"첨부파일 {len(saved)}개를 저장했습니다.\n{names}\n\n저장 위치: {os.path.dirname(saved[0])}" + (f"\n\n{failed}" if failed else "")
        self.offer_folder(parent, message, "다운로드 완료" if not errors else "일부만 다운로드함", saved[0], wx.ICON_WARNING if errors else wx.ICON_INFORMATION)

    def offer_folder(self, parent, message: str, title: str, path: str, icon: int = wx.ICON_INFORMATION):
        if confirm(parent, message, title, "폴더 열기", "닫기", icon):
            try:
                os.startfile(os.path.dirname(path))
            except OSError as exc:
                wx.MessageBox(f"폴더를 열지 못했습니다 ({exc.strerror}).", "폴더 열기 실패", wx.OK | wx.ICON_ERROR, parent)

    def add_web_view(self, dialog, area, notice, article, find, use_text, get_read):
        """원문 모양 그대로 보여 주는 WebView2 창. (찾기, 읽은 글자 넣기). 쓸 수 없으면 None."""
        os.environ["WEBVIEW2_USER_DATA_FOLDER"] = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), APP_NAME, "WebView2")
        try:
            if not wx.html2.WebView.IsBackendAvailable(wx.html2.WebViewBackendEdge):
                return None
            web = wx.html2.WebView.New(dialog, url="about:blank", backend=wx.html2.WebViewBackendEdge)
        except (NotImplementedError, RuntimeError, wx.wxAssertionError):
            return None
        web.SetName(f"{notice.title} 본문")
        web.AddScriptMessageHandler("wx")
        web.AddUserScript(KEY_SCRIPT)
        web.EnableAccessToDevTools(False)
        area.Add(web, 1, wx.EXPAND)
        state = "blank"

        def on_navigating(event):
            url = event.GetURL()
            if state != "shown" and url.startswith(("about:blank", "data:text/html")):
                return
            event.Veto()  # 이 창에서는 다른 페이지로 이동하지 않는다.
            open_link(url)

        def open_link(url):
            if url.startswith(("http://", "https://")):
                wx.CallAfter(self.open_original, notice, article, dialog) if url == notice.url else wx.CallAfter(self.open_url, url, dialog)

        def on_loaded(_event):
            nonlocal state
            if state == "blank":
                state = "loading"
                web.SetPage(page_html(notice, article), "")
            elif state == "loading":
                state = "shown"
                web.SetFocus()
                web.RunScriptAsync("document.querySelector('main').focus()")
                show_read()

        def show_read():
            """이미지에서 읽은 글자를 그 자리에만 넣어 읽던 위치를 지킨다. 안내는 role=status라서 화면 낭독기가 알린다."""
            if (read := get_read()) and state == "shown":
                web.RunScriptAsync(f"(() => {{ for (const [id, text] of Object.entries({json.dumps(read.blocks)})) {{ const place = document.getElementById(id);"
                                   f"if (place) {{ place.innerHTML = text; place.hidden = false; }} }} document.getElementById('read-note').textContent = {json.dumps(read.note)}; }})()")

        def on_message(event):
            command = event.GetString()
            if command == "escape":
                dialog.EndModal(wx.ID_CANCEL)
            elif command.startswith("open "):
                open_link(command[5:])
            else:
                wx.CallAfter(find, command == "previous", command == "find")

        def find_next(word, backward):
            web.SetFocus()
            script = (f"(() => {{ const found = window.find({json.dumps(word)}, false, {json.dumps(backward)}, true); if (found) {{"
                      "let e = getSelection().anchorNode; e = e.nodeType === 1 ? e : e.parentElement; e = e.closest('a,p,li,td,th,h1,h2,h3,h4,dd,dt,div') || e;"
                      "if (e.tagName !== 'A') e.tabIndex = -1; e.focus({preventScroll: true}); } return 'find:' + found; })()")
            for code in (script, "''", "''"):  # wx는 아직 끝나지 않은 RunScriptAsync의 결과를 대신 줄 수 있다. 그때는 이어서 받는다.
                if (result := web.RunScript(code)[1] or "").startswith("find:"):
                    return result == "find:true"
            return False

        def check_started():
            nonlocal state
            if web and state != "shown":
                state = "failed"
                use_text(web)

        web.Bind(wx.html2.EVT_WEBVIEW_NAVIGATING, on_navigating)
        web.Bind(wx.html2.EVT_WEBVIEW_NEWWINDOW, lambda event: open_link(event.GetURL()))
        web.Bind(wx.html2.EVT_WEBVIEW_LOADED, on_loaded)
        web.Bind(wx.html2.EVT_WEBVIEW_SCRIPT_MESSAGE_RECEIVED, on_message)
        wx.CallLater(8000, check_started)
        return find_next, show_read

    def add_text_view(self, dialog, area, notice, article, on_key, get_read):
        """WebView2가 없는 PC에서 쓰는 글자 창. 주소는 클릭과 Enter로 연다. (찾기, 읽은 글자 넣기)"""
        about = wx.StaticText(dialog)
        about.SetLabelText(f"{notice.source}, 작성자 {notice.author}, 게시일 {notice.date:%Y-%m-%d}" + (f", 첨부파일 {len(article.files)}개" if article.files else ""))
        area.Add(about, 0, wx.ALL, 8)
        source = "\n\n게시글 원문 URL\n" + notice.url if notice.url else ""
        text = wx.TextCtrl(dialog, value=f"{notice.title}\n\n{article.text}{source}",
                           style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2 | wx.TE_NOHIDESEL | wx.TE_PROCESS_ENTER)
        text.SetName(f"{notice.title} 본문")
        text.SetToolTip("주소를 클릭하거나 주소가 있는 줄에서 Enter 키를 누르면 브라우저로 엽니다. Ctrl+F로 본문에서 찾습니다. Esc 키로 닫습니다.")
        area.Add(text, 1, wx.EXPAND)
        open_link = lambda url: self.open_original(notice, article, dialog) if url == notice.url else self.open_url(url, dialog)
        mark_links = self.make_links(text, open_link)

        def on_text_key(event):
            if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and wx.Window.FindFocus() is text:
                self.open_url_at_cursor(text, dialog, open_link)
            else:
                on_key(event)

        def find_next(word, backward):
            value = text.GetValue()
            start, end = text.GetSelection()
            span = find_text(value, word, to_index(value, start if backward or start == end else start + 1), backward)
            text.SetFocus()
            if span:
                text.SetSelection(to_position(value, span[0]), to_position(value, span[1]))
                text.ShowPosition(to_position(value, span[0]))
            return bool(span)

        def show_read():
            read, old = get_read(), text.GetValue()
            if not read or read.old not in old:
                return
            new = old.replace(read.old, read.text, 1)
            places = [to_position(new, same_place(old, new, to_index(old, place))) for place in text.GetSelection()]
            text.Freeze()
            text.ChangeValue(new)
            mark_links()
            text.SetSelection(*places)
            text.Thaw()
            text.ShowPosition(places[0])

        dialog.Bind(wx.EVT_CHAR_HOOK, on_text_key)
        # 키보드 훅을 거치지 않고 창 메시지로 들어온 키도 처리한다. 훅에서 처리한 키는 여기까지 오지 않는다.
        text.Bind(wx.EVT_KEY_DOWN, on_text_key)
        text.SetInsertionPoint(0)
        text.SetFocus()
        return find_next, show_read

    def make_links(self, text: wx.TextCtrl, open_link):
        """주소를 링크로 보이게 하고 한 번 클릭하면 연다. 글자를 바꾼 뒤에 다시 부를 함수를 돌려준다."""
        links = []
        pressed = None

        def mark():
            value = text.GetValue()
            links[:] = [(to_position(value, start), to_position(value, end), url) for start, end, url in find_urls(value)]
            style = wx.TextAttr(wx.SystemSettings.GetColour(wx.SYS_COLOUR_HOTLIGHT))
            style.SetFontUnderlined(True)
            for start, end, _ in links:
                text.SetStyle(start, end, style)

        def link_at(point: wx.Point) -> str:
            result, position = text.HitTestPos(point)
            url = next((url for start, end, url in links if start <= position < end), "") if result != wx.TE_HT_UNKNOWN else ""
            if url:  # 줄 끝이나 마지막 줄 아래의 빈 곳도 가장 가까운 글자로 계산되므로 뺀다.
                here, after = text.PositionToCoords(position), text.PositionToCoords(position + 1)
                if point.y > here.y + text.GetCharHeight() * 3 // 2 or (after.y == here.y and point.x > after.x + 2):
                    return ""
            return url

        def on_down(event):
            nonlocal pressed
            pressed = event.GetPosition()
            event.Skip()

        def on_up(event):
            nonlocal pressed
            start, pressed = pressed, None  # 두 번 클릭의 두 번째는 눌림이 없으므로 다시 열리지 않는다.
            event.Skip()
            point = event.GetPosition()
            if start and abs(point.x - start.x) <= 4 and abs(point.y - start.y) <= 4:
                wx.CallAfter(open_clicked, point)

        def open_clicked(point):
            if text and text.GetSelection()[0] == text.GetSelection()[1] and (url := link_at(point)):
                open_link(url)

        def on_cursor(event):
            if link_at(wx.Point(event.GetX(), event.GetY())):
                event.SetCursor(wx.Cursor(wx.CURSOR_HAND))
            else:
                event.Skip()

        text.Bind(wx.EVT_LEFT_DOWN, on_down)
        text.Bind(wx.EVT_LEFT_UP, on_up)
        text.Bind(wx.EVT_SET_CURSOR, on_cursor)
        mark()
        return mark

    def open_url_at_cursor(self, text: wx.TextCtrl, parent: wx.Window, open_link):
        urls = urls_at(text.GetValue(), text.GetInsertionPoint())
        if len(urls) > 1:
            with wx.SingleChoiceDialog(parent, "이 줄에 주소가 여러 개 있습니다. 접속할 주소를 선택해 주세요.", "주소 선택", urls) as chooser:
                urls = [chooser.GetStringSelection()] if chooser.ShowModal() == wx.ID_OK else []
        if urls:
            open_link(urls[0])

    def open_original(self, notice: Notice, article: Article, parent: wx.Window):
        if not article.verified and not confirm(
                parent, "이 주소의 글에서 목록과 같은 제목을 확인하지 못했습니다. 다른 글이나 로그인 화면이 열릴 수 있습니다.\n그래도 열까요?",
                "원문 주소 확인", "열기", "열지 않기", wx.ICON_WARNING):
            return
        self.open_url(notice.url, parent)

    def open_url(self, url: str, parent: wx.Window):
        try:
            url = clean_url(url)
            try:
                opened = webbrowser.open(url)
            except (OSError, webbrowser.Error):
                opened = False
            if not opened:
                os.startfile(url)
        except (ValueError, OSError):
            wx.MessageBox(f"브라우저에서 주소를 열지 못했습니다.\n{url}", "주소 열기 실패", wx.OK | wx.ICON_ERROR, parent)

    def show_help(self, _event=None):
        message = (
            f"공지모아 {APP_VERSION} 도움말\n\n한국 시간 기준 오늘을 포함한 최근 14일 공지만 최신순으로 표시합니다.\n"
            "전체 또는 사이트별 필터를 선택할 수 있습니다.\n\n위/아래 방향키: 공지 목록 이동\n"
            "Enter: 선택한 공지 내용 열기\n본문 방향키: 본문 이동. Tab: 본문의 링크로 이동\n"
            "본문의 인터넷 주소를 클릭하거나 주소에서 Enter: 브라우저로 접속. 한 줄에 주소가 여러 개면 고를 수 있습니다.\n"
            "Ctrl+F: 목록에서는 사이트명, 제목, 작성자로 공지 검색. 본문에서는 본문에서 찾기\n"
            "F3, Shift+F3: 본문에서 다음, 이전 찾기\n목록에서 Esc: 검색 해제\n"
            "Esc: 공지 내용 창 닫기\nF5: 새로고침\nF1: 도움말 열기\n"
            "새로고침 결과와 오류 안내는 목록에서 Tab을 눌러 갈 수 있는 상태 입력란에서 읽을 수 있습니다.\n\n"
            "설정 메뉴에서 공지 사이트의 사이트명과 URL을 추가, 수정, 제거할 수 있습니다. 목록에서 Enter나 두 번 클릭으로도 수정합니다.\n"
            "기본 사이트: 넓은마을, 아이프리, SH공사, 동시복, 하상복지관, 웰북.\n"
            "추가 사이트는 게시판 구조에 따라 자동 읽기가 지원되지 않을 수 있습니다.\n"
            "본문은 표, 목록, 이미지를 원문 모양대로 표시합니다. Microsoft Edge WebView2가 없는 PC에서는 글자로 표시하고 표의 칸은 | 로 구분합니다.\n"
            "본문 이미지 속 글자는 Windows의 한국어 문자 인식으로 PC 안에서 읽어 본문을 연 뒤에 이미지 아래에 넣습니다. 날짜와 숫자, 표는 틀릴 수 있으니 중요한 내용은 원문에서 확인하세요.\n"
            "본문 최하단에 원문 URL이 표시되며 Enter 키로 열 수 있습니다. \n"
            "공지에 첨부파일이 있으면 본문 아래 첨부파일 목록에서 Enter, 두 번 클릭 또는 다운로드 버튼으로 받습니다. 여러 개면 모두 다운로드할 수 있습니다.\n"
            "로그인이 필요하거나 목록에 나오지 않는 첨부파일은 원문에서 확인하세요.\n"
            "프로그램을 켤 때와 도움말 메뉴의 새 버전 확인을 고를 때 GitHub에 새 버전이 있는지 확인합니다. 있으면 내려받을 수 있으며, 받은 파일은 직접 실행해야 합니다. 켤 때 묻는 창에서 그 버전을 다시 묻지 않게 할 수 있습니다.\n\n"
            + DISCLAIMER + "\n\n버그 신고 및 개선 의견: brainy2357@gmail.com\n"
            "소스 코드와 오픈소스 고지(THIRD-PARTY-NOTICES.txt): https://github.com/brainy2357/noticemoa-windows\n"
            "Copyright (c) 2026 brainy2357. 이 프로그램의 코드는 MIT 라이선스로 공개합니다."
        )
        self.show_document("공지모아 도움말", message)

    def show_document(self, title: str, content: str):
        dialog = wx.Dialog(self, title=title, size=(760, 600), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        layout = wx.BoxSizer(wx.VERTICAL)
        text = wx.TextCtrl(dialog, value=content, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2)
        text.SetName(title)
        layout.Add(text, 1, wx.EXPAND | wx.ALL, 10)
        layout.Add(wx.Button(dialog, wx.ID_CANCEL, "닫기 (Esc)"), 0, wx.ALIGN_RIGHT | wx.ALL, 10)
        dialog.SetSizer(layout)
        dialog.SetEscapeId(wx.ID_CANCEL)
        text.SetInsertionPoint(0)
        text.SetFocus()
        dialog.ShowModal()
        dialog.Destroy()

    def check_update(self, _event=None, quiet: bool = False):
        if self.checking and not self.quiet:
            wx.Bell()
            return
        running, self.checking, self.quiet = self.checking, True, quiet
        if not quiet:
            self.status_before = self.status.GetValue()
            self.set_status(CHECKING)
        if not running:  # 켤 때 시작한 확인이 진행 중이면 그 결과를 알린다.
            threading.Thread(target=self._load_release, daemon=True).start()

    def _load_release(self):
        release, error = None, "알 수 없는 오류가 발생했습니다"
        try:
            release, error = latest_release(), None
        except Exception as exc:
            error = describe_error(exc)
        finally:
            self._post(self._show_release, release, error)

    def _show_release(self, release: Release | None, error: str | None):
        if not self:
            return
        if not self.is_free() or (self.quiet and self.loading):  # 다른 창을 닫고 첫 목록이 나온 뒤에 알린다.
            wx.CallLater(200, self._show_release, release, error)
            return
        self.checking = False
        if self.status.GetValue() == CHECKING:  # 그 사이 새로고침 결과가 나왔으면 그대로 둔다.
            self.set_status(self.status_before)
        if self.quiet and (error or not release.newer or release.version == skipped_version()):
            return
        if error:
            wx.MessageBox(f"새 버전을 확인하지 못했습니다.\n{error}", "새 버전 확인 실패", wx.OK | wx.ICON_ERROR, self)
        elif not release.newer:
            wx.MessageBox(f"새 버전이 없습니다.\n현재 버전: {APP_VERSION}\nGitHub에 공개된 최신 버전: {release.version}", "새 버전 확인", wx.OK | wx.ICON_INFORMATION, self)
        elif self.ask_update(release):
            self.download_update(release) if release.file else self.open_url(RELEASE_PAGE, self)

    def ask_update(self, release: Release) -> bool:
        """새 버전을 받을지 묻는다. 켤 때는 그 버전을 다시 묻지 않게 할 수 있다."""
        if release.file:
            size = f"\n파일 크기: {release.file.size}" if release.file.size else ""
            yes, more = "내려받기", f"{size}\n\n내려받을까요?"
        else:
            yes, more = "GitHub 열기", "\n\n내려받을 실행 파일을 확인하지 못했습니다. 브라우저에서 GitHub의 내려받기 페이지를 열까요?"
        message = f"새 버전 {release.version}이(가) 있습니다.\n현재 버전: {APP_VERSION}{more}"
        if not self.quiet:
            return confirm(self, message, "새 버전 확인", yes, "나중에")
        with wx.MessageDialog(self, message, "새 버전 확인", wx.YES_NO | wx.CANCEL | wx.CANCEL_DEFAULT | wx.ICON_INFORMATION) as ask:
            ask.SetYesNoCancelLabels(yes, "이 버전은 다시 묻지 않기", "나중에")
            answer = ask.ShowModal()
        if answer == wx.ID_NO:
            try:
                skip_version(release.version)
            except OSError as exc:
                wx.MessageBox(f"선택을 저장하지 못해 다음에 켤 때 다시 묻습니다.\n원인: {exc.strerror or exc}", "새 버전 확인", wx.OK | wx.ICON_WARNING, self)
        return answer == wx.ID_YES

    def download_update(self, release: Release):
        folder = wx.StandardPaths.Get().GetUserDir(wx.StandardPaths.Dir_Downloads)
        with wx.FileDialog(self, "새 버전 저장", folder, release.file.name, "실행 파일 (*.exe)|*.exe", wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as chooser:
            if chooser.ShowModal() != wx.ID_OK:
                return
            target = chooser.GetPath()
        with UpdateDialog(self, release, target) as progress:
            if progress.ShowModal() != wx.ID_OK:
                wx.MessageBox("새 버전 내려받기를 취소했습니다.", "새 버전 내려받기", wx.OK | wx.ICON_INFORMATION, self)
                return
            saved, errors = progress.result
        if errors:
            wx.MessageBox("새 버전을 내려받지 못했습니다.\n" + "\n".join(errors), "내려받기 실패", wx.OK | wx.ICON_ERROR, self)
            return
        self.offer_folder(self, f"새 버전 {release.version}을(를) 내려받았습니다.\n{os.path.basename(saved[0])}\n\n저장 위치: {os.path.dirname(saved[0])}\n\n"
                          "이 프로그램을 종료한 뒤 받은 파일을 실행하세요. 사이트 설정은 그대로 이어집니다.", "내려받기 완료", saved[0])

    def manage_sites(self, _event=None):
        reloaded = not self.settings.readable
        if reloaded:  # 읽지 못한 설정을 기본 목록으로 덮어쓰지 않는다.
            self.settings = load_sites()
            if self.settings.message:
                wx.MessageBox(self.settings.message, "사이트 설정 안내", wx.OK | wx.ICON_WARNING, self)
            if not self.settings.readable:
                return
            self.set_sites(self.settings.sites)
        dialog = SiteManagerDialog(self, self.sites)
        if dialog.ShowModal() == wx.ID_OK:
            try:
                save_sites(dialog.get_sites())
            except OSError as exc:
                wx.MessageBox(f"사이트 설정을 저장하지 못해 바꾸기 전 목록을 그대로 씁니다.\n원인: {exc.strerror or exc}", "설정 저장 실패", wx.OK | wx.ICON_ERROR, self)
                if reloaded:
                    self.refresh()
            else:
                self.set_sites(dialog.get_sites())
                self.refresh_again = self.loading
                self.refresh()
        elif reloaded:
            self.refresh()
        dialog.Destroy()

    def set_sites(self, sites: list[SiteConfig]):
        unchanged = {site.name for site in sites if site in self.sites}
        self.all_notices = [item for item in self.all_notices if item.source in unchanged]
        self.sites = sites
        self.site_filter.Set([ALL_SITES] + list(dict.fromkeys(site.name for site in sites)))
        self.site_filter.SetSelection(0)


class DownloadDialog(wx.Dialog):
    """뒤에서 파일을 받는 동안 진행 상황을 보여 준다. 닫으면 취소한다."""
    title = "첨부파일 다운로드"

    def __init__(self, parent, notice: Notice | Release, files: list[Attachment], target: str):
        super().__init__(parent, title=self.title)
        self.files, self.result = files, ([], [])
        self.cancelled = threading.Event()
        self.finished = False  # 취소하기 전에 모두 끝났는지
        self.progress = (0, 0, 0)
        layout = wx.BoxSizer(wx.VERTICAL)
        self.label = wx.StaticText(self, label="다운로드를 준비하고 있습니다.", size=(460, -1), style=wx.ST_ELLIPSIZE_MIDDLE)
        self.gauge = wx.Gauge(self, range=100)
        self.gauge.SetName("다운로드 진행률")
        layout.Add(self.label, 0, wx.EXPAND | wx.ALL, 12)
        layout.Add(self.gauge, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)
        layout.Add(wx.Button(self, wx.ID_CANCEL, "취소 (Esc)"), 0, wx.ALIGN_RIGHT | wx.ALL, 12)
        self.SetSizerAndFit(layout)
        self.CentreOnParent()
        self.worker = threading.Thread(target=self.work, args=(notice, target), daemon=True)
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.update, self.timer)
        self.Bind(wx.EVT_BUTTON, self.cancel, id=wx.ID_CANCEL)
        self.Bind(wx.EVT_CLOSE, self.cancel)
        self.worker.start()
        self.timer.Start(200)

    def work(self, notice: Notice, target: str):
        try:
            self.result = download_files(notice, self.files, target, self.cancelled, lambda *progress: setattr(self, "progress", progress), self.result[0])
            self.finished = True
        except Cancelled:
            pass
        except Exception as exc:
            self.result = [], [describe_error(exc)]

    def update(self, _event):
        if not self.worker.is_alive():
            self.timer.Stop()
            self.EndModal(wx.ID_OK)
            return
        index, done, total = self.progress
        if done:
            count = f"{len(self.files)}개 중 {index + 1}번째, " if len(self.files) > 1 else ""
            percent = done * 100 // total if total else 0
            amount = f"{percent}%, {size_text(done)} / {size_text(total)}" if total else size_text(done)
            self.label.SetLabelText(f"{count}{amount}: {self.files[index].name}")  # 파일명의 &를 그대로 보여 준다.
            self.SetTitle(f"{self.title} {percent}%" if total else self.title)
            self.gauge.SetValue(percent) if total else self.gauge.Pulse()

    def cancel(self, _event):
        self.cancelled.set()
        self.timer.Stop()
        self.worker.join(1)  # 임시 파일을 지울 시간. 응답이 없으면 뒤에서 마저 정리한다.
        self.EndModal(wx.ID_OK if self.finished else wx.ID_CANCEL)


class UpdateDialog(DownloadDialog):
    title = "새 버전 내려받기"

    def __init__(self, parent, release: Release, target: str):
        super().__init__(parent, release, [release.file], target)

    def work(self, release: Release, target: str):
        try:
            self.result = [download(new_opener(), release.file.url, release.file.url, release.file.name, target, self.cancelled,
                                    lambda done, total: setattr(self, "progress", (0, done, total)), release.sha256)], []
            self.finished = True
        except Cancelled:
            pass
        except Exception as exc:
            self.result = [], [describe_error(exc)]


class SiteManagerDialog(wx.Dialog):
    def __init__(self, parent, sites: list[SiteConfig]):
        super().__init__(parent, title="공지 사이트 목록 관리", size=(700, 430), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.sites = list(sites)
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(wx.StaticText(self, label="등록된 공지 사이트 (사이트명, URL)"), 0, wx.BOTTOM, 5)
        self.site_list = wx.ListBox(self, style=wx.LB_SINGLE)
        self.site_list.SetName("등록된 공지 사이트 목록")
        self.site_list.SetToolTip("Enter 키나 두 번 클릭으로 선택한 사이트를 수정합니다.")
        self.site_list.Bind(wx.EVT_LISTBOX_DCLICK, self.edit_site)
        self.Bind(wx.EVT_CHAR_HOOK, self.on_char_hook)
        layout.Add(self.site_list, 1, wx.EXPAND | wx.BOTTOM, 8)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        add_button = wx.Button(self, label="추가...")
        edit_button = wx.Button(self, label="수정...")
        remove_button = wx.Button(self, label="제거")
        add_button.Bind(wx.EVT_BUTTON, self.add_site)
        edit_button.Bind(wx.EVT_BUTTON, self.edit_site)
        remove_button.Bind(wx.EVT_BUTTON, self.remove_site)
        buttons.Add(add_button, 0, wx.RIGHT, 6)
        buttons.Add(edit_button, 0, wx.RIGHT, 6)
        buttons.Add(remove_button, 0)
        layout.Add(buttons, 0, wx.BOTTOM, 10)
        layout.Add(self.CreateSeparatedButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND)
        self.SetSizer(layout)
        self.refresh_list()

    def refresh_list(self, selection: int = 0):
        self.site_list.Set([f"{site.name}, {site.url}" for site in self.sites])
        if self.sites:
            self.site_list.SetSelection(selection)

    def on_char_hook(self, event: wx.KeyEvent):
        if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and wx.Window.FindFocus() is self.site_list:
            self.edit_site()
        else:
            event.Skip()

    def add_site(self, _event):
        with SiteDialog(self, "공지 사이트 추가", SiteConfig("", "https://"), self.sites) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                self.sites.append(dialog.get_site())
                self.refresh_list(len(self.sites) - 1)

    def edit_site(self, _event=None):
        index = self.site_list.GetSelection()
        if index == wx.NOT_FOUND:
            return
        others = self.sites[:index] + self.sites[index + 1:]
        with SiteDialog(self, "공지 사이트 수정", self.sites[index], others) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                self.sites[index] = dialog.get_site()
                self.refresh_list(index)
        self.site_list.SetFocus()

    def remove_site(self, _event):
        index = self.site_list.GetSelection()
        if index != wx.NOT_FOUND:
            del self.sites[index]
            self.refresh_list(min(index, len(self.sites) - 1))  # 지운 자리의 다음 사이트를 고른다.

    def get_sites(self) -> list[SiteConfig]:
        return list(self.sites)


class SiteDialog(wx.Dialog):
    def __init__(self, parent, title: str, site: SiteConfig, others: list[SiteConfig]):
        super().__init__(parent, title=title)
        self.others = others
        fields = wx.FlexGridSizer(cols=2, vgap=8, hgap=8)
        fields.AddGrowableCol(1, 1)
        fields.Add(wx.StaticText(self, label="사이트명:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.name = wx.TextCtrl(self, value=site.name)
        self.name.SetName("사이트명")
        fields.Add(self.name, 1, wx.EXPAND)
        fields.Add(wx.StaticText(self, label="URL:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.url = wx.TextCtrl(self, value=site.url)
        self.url.SetName("URL")
        fields.Add(self.url, 1, wx.EXPAND)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(fields, 1, wx.EXPAND | wx.ALL, 12)
        outer.Add(self.CreateSeparatedButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        self.SetSizerAndFit(outer)
        self.SetMinSize((560, self.GetSize().height))
        self.name.SetFocus()
        self.Bind(wx.EVT_BUTTON, self.on_ok, id=wx.ID_OK)

    def on_ok(self, event):
        """입력이 잘못되면 창과 입력 내용을 그대로 두고 고칠 칸으로 옮긴다."""
        site = self.get_site()
        field, problem = self.url, ""
        if not site.name:
            field, problem = self.name, "사이트명을 입력해 주세요."
        elif not site.url:
            problem = "URL을 입력해 주세요."
        elif site.name == ALL_SITES:
            field, problem = self.name, f"'{ALL_SITES}'는 필터에서 모든 사이트를 뜻하므로 사이트명으로 쓸 수 없습니다."
        elif any(other.url == site.url for other in self.others):
            problem = "이미 등록된 URL입니다."
        else:
            try:
                clean_url(site.url)
            except ValueError as exc:
                problem = f"{exc}."
        if problem:
            wx.MessageBox(problem, "입력 확인", wx.OK | wx.ICON_WARNING, self)
            field.SetFocus()
        else:
            event.Skip()

    def get_site(self) -> SiteConfig:
        return SiteConfig(self.name.GetValue().strip(), self.url.GetValue().strip())


def main():
    application = wx.App(False)
    NoticeFrame()
    application.MainLoop()


if __name__ == "__main__":
    main()
