"""Persistent, editable work chronology; sources always refer to real library pages."""
import hashlib
import csv
import json
import re
import sqlite3
import threading
import unicodedata
from datetime import datetime
from pathlib import Path

from library import normalize

AUTHORS = ('马克思', '恩格斯', '列宁', '毛泽东')
FIELDS = ('title','authors','written','published','heading_date','background','purpose','content','significance','evidence','notes','status')
DATE = re.compile(r'(?:1[789]\d{2}|20\d{2}|[一二〇零九八七六五四三]{4})年[^()（）\n]{0,35}')

def clean(value):
    text = unicodedata.normalize('NFKC', value or '')
    text = re.sub(r'本PDF文件由S22PDF生成[^\n]*|www\.mzdbl\.cn', '', text)
    return re.sub(r'\s+', '', text)

def year_of(value):
    value = unicodedata.normalize('NFKC', value or '')
    m = re.search(r'(?<!\d)(1[789]\d{2}|20\d{2})(?!\d)', value)
    if m: return int(m[1])
    m = re.search(r'[一二〇零九八七六五四三]{4}(?=年)', value)
    if m:
        return int(m[0].translate(str.maketrans('〇零一二三四五六七八九','00123456789')))
    return None

def title_key(value):
    return re.sub(r'[^\w\u4e00-\u9fff]', '', normalize(value))

def is_fragment(title):
    return bool(re.search(r'批语|批注|批示|谈话|电报|复电|便条|题词|书信|致.+信|给.+信', title))

def major_work_titles():
    with (Path(__file__).parent/'timeline_guides.tsv').open(encoding='utf-8') as source:
        return {title_key(row['title']) for row in csv.DictReader(source,delimiter='\t') if not is_fragment(row['title'])}

def excerpts(text):
    """Extract text, never invent historical background or significance."""
    text=clean(text)
    sentences=[s for s in re.split(r'(?<=[。！？])',text) if len(s)>15]
    pick=lambda pattern: next((s[:330] for s in sentences if re.search(pattern,s)), '')
    return dict(background=pick(r'这是.*(?:写|讲话|报告)|当时|形势|背景'),
                purpose=pick(r'为了|目的|任务是|旨在'),
                content=''.join(sentences[:2])[:500],
                significance=pick(r'意义在于|重要意义|标志着'),
                evidence=text[:1500])

class Timeline:
    def __init__(self, lib):
        self.lib=lib; self.path=lib.data/'timeline.sqlite3'
        self.lock=threading.Lock();self.job={'running':False,'processed':0,'total':0,'added':0,'error':''}
        with self.db() as c:
            c.executescript('''CREATE TABLE IF NOT EXISTS works(id TEXT PRIMARY KEY,payload TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 1);
            CREATE TABLE IF NOT EXISTS scanned(doc_id TEXT PRIMARY KEY,signature TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS history(work_id TEXT,revision INTEGER,payload TEXT,changed TEXT);''')
            c.execute('CREATE TABLE IF NOT EXISTS excluded_works(id TEXT PRIMARY KEY,payload TEXT NOT NULL,revision INTEGER NOT NULL,reason TEXT NOT NULL)')
            allowed=major_work_titles()
            for row in c.execute('SELECT * FROM works').fetchall():
                item=json.loads(row['payload'])
                if is_fragment(item['title']) or (item.get('origin') in ('guide','discovery') and title_key(item['title']) not in allowed):
                    c.execute('INSERT OR IGNORE INTO excluded_works VALUES(?,?,?,?)',(row['id'],row['payload'],row['revision'],'时间轴仅收录主要著作'))
                    c.execute('DELETE FROM works WHERE id=?',(row['id'],))

    def db(self):
        c=sqlite3.connect(self.path,timeout=30);c.row_factory=sqlite3.Row;return c

    def all(self):
        with self.db() as c:
            rows=c.execute('SELECT payload,revision FROM works').fetchall()
        result=[]
        with self.lib.db() as c:
            docs={r['id']:dict(r) for r in c.execute('SELECT id,present,pages,title,signature FROM documents WHERE member=\'\'')}
        for row in rows:
            x=json.loads(row['payload']);x['revision']=row['revision']
            for src in x.get('sources',[]):
                d=docs.get(src['doc_id']);src['available']=bool(d and d['present'] and src['page']<=d['pages'])
                src['changed']=bool(d and src.get('signature') and d['signature']!=src['signature'])
            x['year']=year_of(x.get('written')) or year_of(x.get('heading_date')) or year_of(x.get('published'))
            result.append(x)
        return result

    def save(self, body, ident=None, automatic=False):
        if not isinstance(body,dict):raise ValueError('条目格式无效')
        item={k:str(body.get(k,'')).strip() for k in FIELDS}
        if not 1<=len(item['title'])<=160:raise ValueError('请填写著作名称（最多160字）')
        if is_fragment(item['title']):
            if automatic:return False
            raise ValueError('时间轴仅收录主要著作，不加入批语、谈话、批注、书信和电报等零散材料')
        if automatic and title_key(item['title']) not in major_work_titles():return False
        if any(len(v)>4000 for v in item.values()):raise ValueError('单个说明最多4000字')
        if not item['authors'] or any(a.strip() not in AUTHORS for a in item['authors'].split('、')):raise ValueError('作者须为马克思、恩格斯、列宁或毛泽东，可用顿号连接')
        if item['status'] not in ('draft','guide','reviewed'):raise ValueError('条目状态无效')
        for k in ('written','published','heading_date'):
            if item[k] and not year_of(item[k]):raise ValueError('时间请填写年份或含年份的说明；未知请留空')
        sources=body.get('sources',[])
        if not isinstance(sources,list) or not sources or len(sources)>15:raise ValueError('请关联至少一个原文页，最多15处')
        item['sources']=[]
        for src in sources:
            if not isinstance(src,dict):raise ValueError('原文关联格式无效')
            doc=self.lib.document(str(src.get('doc_id','')));page=src.get('page',1)
            if type(page) is not int or not 1<=page<=doc['pages']:raise ValueError('原文页码超出范围')
            item['sources'].append(dict(doc_id=doc['id'],page=page,title=doc['title'],signature=doc['signature']))
        item['id']=ident or hashlib.sha256((item['authors']+'::'+title_key(item['title'])).encode()).hexdigest()[:24]
        item['origin']=str(body.get('origin','manual')) if automatic else 'manual'
        item['updated']=datetime.now().isoformat(timespec='seconds')
        with self.db() as c:
            old=c.execute('SELECT * FROM works WHERE id=?',(item['id'],)).fetchone()
            if old and automatic:return False
            if ident and not old:raise ValueError('条目不存在，请刷新时间轴')
            if old and body.get('revision')!=old['revision']:raise ValueError('条目已更新，请重新打开后编辑')
            if old:c.execute('INSERT INTO history VALUES(?,?,?,?)',(item['id'],old['revision'],old['payload'],item['updated']))
            revision=old['revision']+1 if old else 1
            c.execute('INSERT INTO works VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,revision=excluded.revision',(item['id'],json.dumps(item,ensure_ascii=False),revision))
        return item['id']

    def discover(self, force=False):
        if not self.lock.acquire(blocking=False):return False
        self.job=dict(running=True,processed=0,total=0,added=0,error='')
        threading.Thread(target=self._discover,args=(force,),daemon=True,name='timeline-discovery').start();return True

    def _discover(self, force):
        try:
            from seed_timeline import seed
            result=seed(self)
            self.job.update(guides=result,added=result['added'],processed=1,total=1)
        except Exception as e:self.job['error']=str(e)
        finally:self.job['running']=False;self.lock.release()

    def matching(self, question, category='', doc_id=''):
        q=title_key(question)
        found=[]
        for x in self.all():
            if not any(s.get('available') and not s.get('changed') for s in x['sources']):continue
            if doc_id and not any(s['doc_id']==doc_id for s in x['sources']):continue
            if category and '马恩' in category and not any(a in x['authors'] for a in ('马克思','恩格斯')):continue
            if category and '列宁' in category and '列宁' not in x['authors']:continue
            if category and '毛泽东' in category and '毛泽东' not in x['authors']:continue
            key=title_key(x['title'])
            if key and key in q:found.append(x)
        return sorted(found,key=lambda x:len(title_key(x['title'])),reverse=True)[:4]
