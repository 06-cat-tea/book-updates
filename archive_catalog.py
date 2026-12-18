"""Shared validations for the single-file builder and the curator's CSV tool."""
import json
import base64
import hashlib
from pathlib import Path
import re
import unicodedata
from datetime import date, datetime
from urllib.parse import urlsplit

FORUM = '甜食少女嫁人图书馆'
SOURCE_SECTIONS = ('小说推荐','幼苗推书区','原创小说','吧主推书帖')
GROUPS = {
    '作品类型': ['魔幻','科幻','都市日常','校园','都市高武','西方奇幻','玄幻','都市','动漫衍生',
             '都市脑洞','男频衍生','玄幻脑洞','青春甜宠','古风','其他'],
    '题材': ['变嫁','异世界','同人','重生','穿越','系统','女性主角','嫁人','变身','原生女主',
           '都市异能','古代','西幻','种田','领主经营','魔法少女','魔王勇者','时间回溯','侦探','权谋',
           '游戏制作','火影','约战','战锤','神话','SCP','大小姐','冒险','赛博朋克','Re0','龙族','二次元','轻小说','衍生','星际','架空',
           '现代言情','青梅竹马','反派','校花','末日求生','求生','高武世界','异世大陆','奇幻仙侠','奇幻','仙侠','都市题材','校园题材','玄幻题材','自嫁','科幻题材'],
    '风格': ['纯爱','日常','甜文','恋爱','轻松','治愈','1v1','剧情向','甜宠','致郁','虐心',
           '热血','惊悚','现实','脑洞','战斗','养成','无敌','扮猪吃虎','单女主','多女主','倒追','救赎','搞笑'],
    '状态': ['连载中','已完结','暂停更新','未知'],
    '平台': ['起点','刺猬猫','菠萝包','番茄','长佩','其他','未知'],
    '篇幅': ['30 万字以内','30–100 万字','100 万字以上','未知']
}
ART = ['lake','bloom','moon','birds','green','violet','sea','town','sun','ink','red','sail']
HOSTS = {
    'www.qidian.com': r'/book/\d+/?', 'm.qidian.com': r'/book/\d+/?',
    'www.ciweimao.com': r'/book/\d+/?', 'm.ciweimao.com': r'/book/\d+/?',
    'book.sfacg.com': r'/Novel/\d+/?', 'm.sfacg.com': r'/b/\d+/?',
    'fanqienovel.com': r'/page/\d+/?', 'www.gongzicp.com': r'/novel-\d+\.html',
    'www.jjwxc.net': r'/onebook\.php\?novelid=\d+',
}
def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def digits(x):
    return isinstance(x, str) and bool(re.fullmatch('[1-9][0-9]*',x))


def valid_words(x):
    return type(x) is int and 0 < x <= 9007199254740991


def ident(s):
    return ''.join(unicodedata.normalize('NFKC',s).casefold().split()).strip('《》')


def matches_title(book, title):
    return title == book['title'] or title == book.get('publisher_title')


def work_key(link):
    """Known publisher desktop and mobile routes for the same work."""
    u=urlsplit(link)
    # Match only known URL shapes. Bundle validation separately checks the whole URL.
    if u.hostname in ('book.sfacg.com','m.sfacg.com'):
        return ('sfacg',u.path.rstrip('/').split('/')[-1])
    return ((u.hostname or '').removeprefix('www.').removeprefix('m.'),u.path.rstrip('/'),u.query)


def iso(s):
    try:
        return date.fromisoformat(s).isoformat()==s
    except (TypeError, ValueError):
        return False


def valid_stamp(s):
    try:
        return (isinstance(s,str) and len(s)==16 and
                datetime.fromisoformat(s).isoformat(timespec='minutes')==s)
    except (TypeError, ValueError):
        return False


def verify_text(obj, fields, key):
    for f in fields.split():
        check(isinstance(obj.get(f),str) and obj[f].strip(),key+' 缺少 '+f)


def validate(data):
    verify_text(data,'version','目录')
    check(data.get('forum')==FORUM, '仅收录本吧作品')
    if 'contact' in data:
        c=data['contact']
        check(isinstance(c,dict) and set(c)=={'uid','user_id','user_name','verified'} and
              digits(c.get('uid')) and c.get('verified') is True,'需要核实馆员私信资料')
        verify_text(c,'user_id user_name','馆员私信')
    fid=data.get('forum_id')
    check(fid is None or digits(fid),'吧 ID 无效')
    ids, names, discussions = set(), set(), set()
    works={}
    check(isinstance(data.get('books'),list),'缺少书目列表')
    for b in data['books']:
        verify_text(b,'id title author note art added status platform','书目')
        key=b['id']
        check(re.fullmatch(r'bk_[0-9]{6}',key) and int(key[3:])>12 and key not in ids,key+' ID 无效、重复或属于旧演示书目')
        ids.add(key)
        name=(ident(b['title']),ident(b['author']))
        check(all(name) and name not in names,key+' 书名与作者重复或为空')
        names.add(name)
        check(b['art'] in ART and iso(b['added']),key+' 收录日期或插画无效')
        check(isinstance(b.get('aliases',''),str), key+' 别名格式错误')
        check(b['status'] in GROUPS['状态'] and b['platform'] in GROUPS['平台'], key+' 状态或平台无效')
        if 'snapshot' in b:
            check(iso(b['snapshot']),key+' 资料日期无效')
        words=b.get('words')
        check(words is None or valid_words(words),key+' 字数无效')
        if 'words_checked' in b:
            check(valid_words(words) and valid_stamp(b['words_checked']) and
                  valid_stamp(b.get('update_checked')) and b['words_checked'] <= b['update_checked'],
                  key+' 字数核对时间无效')
        tags=b.get('tags')
        check(isinstance(tags,list) and all(t in sum(list(GROUPS.values())[:3],[]) for t in tags)
              and len(tags)==len(set(tags)),key+' 标签无效')
        if 'platform_tags' in b:
            raw=b['platform_tags']
            check(isinstance(raw,list) and raw and raw[0] in GROUPS['作品类型'] and
                  all(t in sum(list(GROUPS.values())[:3],[]) for t in raw) and
                  len(raw)==len(set(raw)),key+' 平台类型或标签无效')
            check(b.get('synopsis') and b['platform']!='未知' and iso(b.get('tags_date')),
                  key+' 平台标签需要作品页或截图出处与日期')
        link=b.get('url')
        if link:
            u=urlsplit(link)
            check(u.scheme=='https' and u.netloc in HOSTS and not u.fragment
                  and re.fullmatch(HOSTS[u.netloc],u.path+('?' + u.query if u.query else ''))
                  and link==u.geturl(), key+' 仅允许已核验的正版作品详情页')
            work=work_key(link)
            check(work not in works,key+' 与 '+works.get(work,'')+' 指向相同正版作品，请检查改名或重复录入')
            works[work]=key
        if 'publisher_title' in b:
            verify_text(b,'publisher_title',key)
        if 'last_update' in b or 'update_checked' in b:
            check(link and valid_stamp(b.get('last_update')) and valid_stamp(b.get('update_checked'))
                  and b['last_update'] <= b['update_checked'],key+' 最后更新须有正版链接、有效日期和核对日期')
        if 'synopsis' in b:
            info=b['synopsis']
            check(isinstance(info,dict),key+' 简介来源格式异常')
            verify_text(info,'title author url date',key)
            check(iso(info['date']) and matches_title(b,info['title']) and info['author']==b['author'],
                  key+' 简介日期、书名或作者不匹配')
            if 'excerpt' in info:
                check(info['excerpt'] is True and type(info.get('floor')) is int and
                      any(s.get('thread_url')==info['url'] and s.get('floor')==info['floor'] and
                          s.get('date')==info['date'] for s in b.get('sources',[])),
                      key+' 简介节选与原帖楼层或日期不符')
            else:
                check(link,key+' 简介缺少正版作品页')
                expected='https://m.sfacg.com/b/'+work_key(link)[1]+'/' if work_key(link)[0]=='sfacg' else link
                check(info['url']==expected,key+' 简介来源与正版作品地址不符')
        if 'snapshot_source' in b:
            check(b['snapshot_source']=='publisher' and link and b.get('snapshot'),key+' 作品页快照缺少日期或链接')
        if 'cover' in b:
            check(link and b['cover']==key+'.webp',key+' 书封需要对应书号与作品页')
        if 'cover_url' in b:
            check(b.get('cover') and link.startswith('https://book.sfacg.com/') and
                  re.fullmatch(r'https://rs\.sfacg\.com/web/novel/images/NovelCover/Big/\d{4}/\d{2}/[0-9a-f-]+\.jpg',b['cover_url']),
                  key+' 分享图地址无效')
        if 'card_url' in b:
            verify_text(b,'card_url',key)
            check(re.fullmatch(r'https://[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}/(?:[\w-]+/)*'+key+r'\.png',b['card_url']),
                  key+' 书卡需要按书号命名的 HTTPS PNG 地址')
        check('thumbnail' not in b,key+' 缩略图由构建工具填入')
        check(isinstance(b.get('sources'),list) and b['sources'],key+' 需要推书原帖')
        tids=set()
        for r in b['sources']:
            verify_text(r,'thread_id thread_url nickname reason date forum',key)
            if 'section' in r:
                check(r['section'] in SOURCE_SECTIONS,key+' 推书分区无效')
            if 'floor' in r:
                check(type(r['floor']) is int and 1<=r['floor']<=9007199254740991,key+' 推荐楼层无效')
            if 'date_estimated' in r:
                check(type(r['date_estimated']) is bool,key+' 日期标记无效')
            if 'kind' in r:
                check(r['kind'] in ('读后推荐','追读分享','阅读提醒','上架书讯','新书消息','作者自荐','代发','书单推荐'),key+' 推书类型无效')
            check(not ('opinion' in r and 'summary' in r),key+' 读感原文和整理只能选一项')
            for field in ['quote','opinion','summary']:
                if field in r:
                    verify_text(r,field,key)
                    check(r.get('floor'),key+' 摘录需要原帖楼层')
            if 'scores' in r:
                scores=r['scores']
                check(isinstance(scores,dict) and set(scores)=={'文笔','剧情','女主'} and
                      all(type(v) is int and 1<=v<=5 for v in scores.values()) and r.get('floor'),
                      key+' 推荐人单项评分无效')
            tid=r['thread_id']
            origin=(tid,r.get("floor"),ident(r["nickname"]))
            check(digits(tid) and origin not in tids and not 9100000000 <= int(tid) <= 9100000011
                  and tid!='9000000042' and r['thread_url']=='https://tieba.baidu.com/p/'+tid,
                  key+' 推书原帖重复、模拟或不匹配')
            tids.add(origin)
            check(r['forum']==FORUM and r.get('verified') is True and iso(r['date']),key+' 来源未核对或日期无效')
        reviews=b.get('reviews',[])
        check(isinstance(reviews,list),key+' 评价格式无效')
        seen=set()
        for r in reviews:
            check(isinstance(r,dict),key+' 评价格式无效')
            verify_text(r,'thread_id nickname date text topic',key)
            ref=next((s for s in b['sources'] if s['thread_id']==r['thread_id'] and (not r.get('reply') or s.get('floor')==r.get('floor'))),None)
            check(ref and r.get('verified') is True and iso(r['date']) and r['date']>=ref['date'],
                  key+' 评价未核实、日期无效或不属于本书推书帖')
            check(((r.get('unlabelled') is True and r.get('floor') is None and not r.get('reply')) or
                   (type(r.get('floor')) is int and 1<=r['floor']<=9007199254740991)) and
                  type(r.get('reply')) is bool and (not r['reply'] or r['floor']==ref.get('floor')),
                  key+' 评价楼层无效或楼中楼不对应本书')
            identity=(r['thread_id'],r.get('floor'),r['nickname'],r['text'])
            check(identity not in seen,key+' 重复评价')
            seen.add(identity)
        d=b.get('discussion')
        if d is not None:
            check(isinstance(d,dict) and all(digits(d.get(k)) for k in ('thread_id','author_uid','forum_id')),
                  key+' 需要核实的帖号、作者及吧 ID')
            tid=d['thread_id']
            check(tid not in discussions and d.get('thread_url')=='https://tieba.baidu.com/p/'+tid
                  and (not fid or fid==d['forum_id']) and d.get('verified') is True
                  and not 9100000000 <= int(tid) <= 9100000011 and tid!='9000000042',
                  key+' 讨论帖重复、未核实或链接不匹配')
            discussions.add(tid)
    selected=data.get('featured')
    check(isinstance(selected,list) and len(selected)<=5 and len(set(selected))==len(selected)
          and ids.issuperset(selected),'荐读应为 0 至 5 本不同的在架书目')
    check(type(data.get('next_id')) is int and max([12]+[int(i[3:]) for i in ids])<data['next_id']<=1000000,
          'next_id 必须超过已使用的最大编号')


def bundle(read, base, source, mock, updates_url=None, management_path=None):
    data=json.loads(read(base+'catalog.json'))
    validate(data)
    if mock:
        data=json.loads(read(base+'demo.json'))
    if not mock and any(b.get('cover') for b in data['books']):
        folder=Path(__file__).resolve().parents[1]/base/'covers'
        manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
        for b in data['books']:
            if not b.get('cover'):
                continue
            raw=(folder/'thumbs'/b['cover']).read_bytes()
            m=manifest.get(b['id'],{})
            check(m.get('url')==b['url'] and m.get('title')==b['title'] and
                  hashlib.sha256(raw).hexdigest()==m.get('thumbnail') and
                  raw[:4]==b'RIFF' and raw[8:12]==b'WEBP' and len(raw)<=65536,
                  b['id']+' 书封与清单不符，请核对并重新生成')
            b['thumbnail']='data:image/webp;base64,'+base64.b64encode(raw).decode('ascii')
    data.update(groups=GROUPS, hosts=HOSTS)
    data.pop('updates_url',None)
    data.pop('management_path',None)
    if management_path:
        data['management_path']=management_path
    if updates_url:
        data['updates_url']=updates_url
    raw=json.dumps(data, ensure_ascii=False, separators=(',',':')).replace('<',r'\u003c')
    return '\n'.join(['const catalog='+raw+';',read(base+'preview.js') if mock else '',
                      read(base+'art.js'),read(base+'opinions.js'),read(base+'requests.js'),source,
                      read(base+'shelf.js'),read(base+'reading.js'),
                      read(base+'extras.js'),read(base+'personal.js'),
                      read(base+'moderation.js'),read(base+'community.js'),
                      read(base+'updates.js') if updates_url else ''])
