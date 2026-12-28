"""Live check of every recent notice: list, original address, title and body. Does not save settings."""
import time
from concurrent.futures import ThreadPoolExecutor
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import app


def check(site):
    lines, failed = [], False
    try:
        items, note = app.load_site(site)
        assert items, 'Empty source list'
        recent = app.recent_notices(items)
        good = tables = images = files = 0
        for notice in recent or items[:1]:
            time.sleep(0.3)  # 사이트에 부담을 주지 않는다. 요청마다 쿠키 없이 새로 연결한다.
            try:
                article = app.load_notice_detail(notice)
                assert notice.url and article.verified, 'Original address does not show this title'
                assert article.text not in (app.NO_BODY, app.EMPTY_BODY), 'Missing article body'
                assert app.NO_FILES not in article.text, 'Attachment list failed'
                good += 1
                tables += 'role="table"' in article.html
                files += len(article.files)
                images += article.text.startswith('이 공지는 이미지로만')
            except Exception as exc:
                failed = True
                lines.append(f'  FAIL: {notice.title} | {notice.url} | {exc}')
        lines.insert(0, f'{site.name}: parsed={len(items)}, recent14days={len(recent)}, originals ok={good}/{len(recent or items[:1])}, '
                        f'tables={tables}, image-only={images}, attachments={files}' + (f' ({note})' if note else ''))
    except Exception as exc:
        failed = True
        lines.append(f'{site.name}: FAIL: {exc}')
    return failed, lines


if __name__ == '__main__':
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(check, app.DEFAULT_SITES))
    for _, lines in results:
        print('\n'.join(lines), flush=True)
    raise SystemExit(1 if any(failed for failed, _ in results) else 0)
