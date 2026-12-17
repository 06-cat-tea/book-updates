"""Refresh introductions or update dates and word counts. Dry-run by default."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html import unescape
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from archive_catalog import check, validate, work_key, matches_title, valid_words

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / 'examples/book-archive/catalog.json'


def source_url(book, updates=False):
    url = book.get('url')
    if not url:
        return None
    if work_key(url)[0] == 'sfacg':
        if updates:
            return 'https://book.sfacg.com/Novel/' + work_key(url)[1] + '/'
        # The desktop introduction is often just the first 135 characters.
        return 'https://m.sfacg.com/b/' + work_key(url)[1] + '/'
    if urlsplit(url).hostname == 'fanqienovel.com':
        return url
    return None


def field(page, pattern):
    found = re.findall(pattern, page, re.I | re.S)
    check(len(found) == 1, '缺少或存在多个作品字段')
    return found[0]


def extract(book, page, day, updates=False):
    url = source_url(book, updates)
    check(url, '没有支持的作品页')
    sf = work_key(url)[0] == 'sfacg'
    if sf:
        parts = unescape(field(page, r'<title[^>]*>(.*?)</title>')).strip().split(' - ')
        check(len(parts) >= 5 and parts[-1] == 'SF轻小说', '书页标题结构异常')
        title, author = parts[0], parts[-2]
    else:
        title = unescape(field(page, r'<h1>(.*?)</h1>')).strip()
        author = unescape(field(page, r'<span class="author-name-text">(.*?)</span>')).strip()
    check(matches_title(book, title) and author == book['author'], '作品名或笔名不符，请人工复核')
    if updates:
        if sf:
            stamp = field(page, r'<span class="text">\s*更新：\s*([^<]+)</span>')
            updated = datetime.strptime(stamp.strip(), '%Y/%m/%d %H:%M:%S')
        else:
            stamp = field(page, r'<span class="info-last-time">([^<]+)</span>')
            updated = datetime.strptime(stamp.strip(), '%Y-%m-%d %H:%M')
        stamp = updated.isoformat(timespec='minutes')
        check(book.get('last_update', '') <= stamp <= day, '更新时间在未来或早于上次记录，请复核')
        check(day >= book.get('update_checked', ''), '核对时间早于上次记录')
        result = dict(last_update=stamp, update_checked=day)
        # Fanqie's displayed 万字 value is rounded. Use the exact count only.
        pattern = (r'<span class="text">\s*字数：\s*([1-9][0-9]{0,15})\s*字(?:\[[^<]*\])?\s*</span>'
                   if sf else r'"wordNumber"\s*:\s*([1-9][0-9]{0,15})\s*[,}]')
        counts = re.findall(pattern, page)
        if len(counts) == 1 and valid_words(int(counts[0])):
            result.update(words=int(counts[0]), words_checked=day)
        return result
    if sf:
        raw = field(page, r'<li>\s*作品简介\s*</li>\s*<li class="book_bk_qs1">(.*?)</li>')
    else:
        body = field(page, r'<div class="page-abstract-content">(.*?)</div>')
        raw = '\n'.join(re.findall(r'<p>(.*?)</p>', body, re.I | re.S))
        check(not re.sub(r'<p>.*?</p>', '', body, flags=re.I | re.S).strip(), '作品简介的分段结构发生变化')
    raw = re.sub(r'<br\s*/?>', '\n', raw, flags=re.I)
    check(not re.search(r'</?[a-zA-Z][^>]*>', raw), '正文含未识别的网页标签')
    text = unescape(raw).replace('\r\n', '\n').replace('\r', '\n').strip('\n')
    check(text.strip() and len(text) <= 10000 and '\ufffd' not in text, '简介为空、过长或有乱码')
    return dict(note=text, synopsis=dict(url=url, date=day, title=title, author=author))


def fetch(book, day, updates=False):
    url = source_url(book, updates)
    try:
        req = Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36'})
        with urlopen(req, timeout=15) as response:
            check(response.geturl().rstrip('/') == url.rstrip('/'), '作品页重定向，需人工核实')
            page = response.read(4000001)
            check(len(page) <= 4000000, '页面过大')
        if updates:
            day = datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%dT%H:%M')
        return extract(book, page.decode('utf-8'), day, updates), ''
    except (ValueError, OSError) as err:
        return None, str(err)[:100]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='将核对通过的数据写回本地目录')
    parser.add_argument('--updates-only', action='store_true', help='核对作品最后更新时间和字数，保留简介')
    parser.add_argument('--id', action='append', help='只刷新指定书号，可重复传入')
    args = parser.parse_args()
    original = CATALOG.read_bytes()
    data = json.loads(original)
    validate(data)
    now = datetime.now(timezone(timedelta(hours=8)))
    day = now.date().isoformat()
    books = [b for b in data['books'] if not args.id or b['id'] in args.id]
    check(not args.id or len(books) == len(set(args.id)), '请检查书号')
    supported = [b for b in books if source_url(b)]
    changed = failed = 0
    with ThreadPoolExecutor(max_workers=3) as pool:
        for b, (result, err) in zip(supported, pool.map(lambda item: fetch(item, day, args.updates_only), supported)):
            if not result:
                failed += 1
                print(b['id'], '保留原记录', err)
                continue
            if args.updates_only:
                if all(b.get(k) == v for k,v in result.items()):
                    continue
            elif b.get('synopsis') and b['note'] == result['note'] and all(
                    b['synopsis'][k] == result['synopsis'][k] for k in ('url','title','author')):
                continue
            b.update(result)
            changed += 1
            print(b['id'], '更新' if args.apply else '可更新',
                  (b['last_update']+' '+(str(result['words'])+' 字' if 'words' in result else '保留原字数'))
                  if args.updates_only else str(len(b['note']))+' 字符')
    print('通过', len(supported)-failed, '变动', changed, '失败', failed, '无支持链接', len(books)-len(supported))
    if args.apply and changed:
        data['version'] = now.strftime('%Y.%m.%d.%H%M%S%f')
        validate(data)
        prefix = 'before-updates-' if args.updates_only else 'before-synopses-'
        backup = ROOT / '.cache/book-archive' / (prefix + data['version'] + '.json')
        backup.parent.mkdir(parents=True, exist_ok=True)
        check(CATALOG.read_bytes() == original, '书目已被修改，请重新运行')
        backup.write_bytes(original)
        pending = backup.with_suffix('.tmp')
        pending.write_bytes((json.dumps(data, ensure_ascii=False, indent=2)+'\n').encode('utf-8'))
        pending.replace(CATALOG)
    if failed:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
