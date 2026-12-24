"""Create a small read-only feed. No publishing or account access."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED

from archive_catalog import check, validate, valid_stamp, valid_words
from sync_synopses import ROOT, CATALOG, fetch, source_url

HERE = Path(__file__).resolve().parent


def public_books():
    data = json.loads(CATALOG.read_bytes())
    validate(data)
    keys = ('id', 'title', 'publisher_title', 'author', 'url', 'last_update', 'update_checked')
    books = []
    for b in data['books']:
        if source_url(b, True):
            row = {k: b[k] for k in keys if k in b}
            if 'words_checked' in b:
                row.update(words=b['words'], words_checked=b['words_checked'])
            books.append(row)
    return books


def prepare(books, previous):
    now = datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%dT%H:%M')
    rows = {}
    for b in books:
        key = b['id']
        check(re.fullmatch(r'bk_\d{6}', key) and key not in rows and
              re.fullmatch(r'https://(book\.sfacg\.com/Novel|m\.sfacg\.com/b|fanqienovel\.com/page)/\d+/?', b['url']),
              '书号或平台地址无效')
        row = rows[key] = {'url': b['url']}
        for src in (b, previous.get(key, {})):
            if not isinstance(src, dict) or src.get('url') != row['url']:
                continue
            updated, checked = src.get('last_update'), src.get('update_checked')
            if (valid_stamp(updated) and valid_stamp(checked) and row.get('last_update', '') <= updated <= checked <= now
                    and checked >= row.get('update_checked', '')):
                row.update(last_update=updated, update_checked=checked)
                words_at = src.get('words_checked', checked)
                if (valid_words(src.get('words')) and valid_stamp(words_at) and
                        row.get('words_checked', '') <= words_at <= checked):
                    row.update(words=src['words'], words_checked=words_at)
    return rows


def generate(books, output, snapshot=False):
    previous = json.loads(output.read_bytes()) if output.exists() else {}
    rows = prepare(books, previous.get('books', {}))
    if not snapshot:
        def refresh(b):
            return fetch({**b, **rows[b['id']]}, None, True)
        passed = words_verified = 0
        with ThreadPoolExecutor(max_workers=3) as pool:
            for b, (result, error) in zip(books, pool.map(refresh, books)):
                if result:
                    rows[b['id']].update(result)
                    passed += 1
                    if 'words' in result:
                        words_verified += 1
                    else:
                        print(b['id'], '未读到有效字数，保留原字数')
                else:
                    print(b['id'], '保留原记录', error)
        check(passed, '全部核对失败，保留旧文件')
        print('通过', passed, '失败', len(books)-passed)
        print('本轮核实字数', words_verified, '/', len(books))
    feed = {'version': 1, 'books': {k: v for k,v in rows.items() if 'last_update' in v}}
    check(feed['books'], '没有可用的更新时间')
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix('.tmp')
    temp.write_text(json.dumps(feed, separators=(',', ':')), encoding='utf-8')
    temp.replace(output)
    print(output, len(feed['books']), '本', output.stat().st_size, 'bytes')


def interval_workflow():
    """A bounded series of checks. Each delay is a GitHub environment protection rule."""
    header = (HERE/'updates-interval.yml.in').read_text(encoding='utf-8')
    jobs = []
    for slot in range(1, 49):
        needs = f'    needs: check_{slot-1:02}\n' if slot > 1 else ''
        jobs.append(f"""  check_{slot:02}:
{needs}    if: >-
      !cancelled() && github.event.repository.private == false &&
      github.repository_id == '1498764100' && github.ref == 'refs/heads/main'
    uses: ./.github/workflows/updates.yml
    with:
      slot: '{slot:02}'
""")
    return header.rstrip() + '\n' + ''.join(jobs)


def export(books, target):
    # Pages publishes public/ in place. Only package the approved image, never a cached feed.
    badge = ROOT/'dist/book-archive-share/emblem.png'
    check(badge.is_file(), '请先运行 node tools/share_badge.cjs 生成馆徽')
    png = badge.read_bytes()
    check(png.startswith(b'\x89PNG\r\n\x1a\n') and png.endswith(b'IEND\xaeB\x60\x82'), '馆徽 PNG 损坏')
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, 'w', ZIP_DEFLATED) as archive:
        archive.writestr('books.json', json.dumps(books, ensure_ascii=False, indent=2))
        for name in ('archive_catalog.py','sync_synopses.py','update_feed.py'):
            archive.write(HERE/name, name)
        archive.write(HERE/'updates-pages.yml', '.github/workflows/updates.yml')
        archive.writestr('.github/workflows/interval.yml', interval_workflow())
        archive.writestr('public/emblem.png', png)
    print(target)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', action='store_true', help='只用已核对的数据生成更新表')
    parser.add_argument('--export', action='store_true', help='另存独立部署包，不发布')
    args = parser.parse_args()
    manifest = HERE/'books.json'
    if manifest.exists():
        generate(json.loads(manifest.read_bytes()), HERE/'public/updates.json', args.snapshot)
    else:
        books = public_books()
        generate(books, ROOT/'.cache/book-archive/updates.json', args.snapshot)
        if args.export:
            export(books, ROOT/'dist/book-updates-github.zip')
