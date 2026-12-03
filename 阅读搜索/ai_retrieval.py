"""Bounded FTS retrieval and explicit reading ranges for local AI."""
import re
import sqlite3
import time
import unicodedata
from categories import category_values
from library import normalize

AUTHORS = {'毛泽东':'毛泽东全集', '列宁':'列宁全集', '马克思':'马恩全集', '恩格斯':'马恩全集'}
DATE = re.compile(r'(?:[12]\d{3}|[一二〇零九八七六五四三]{4})年(?:[\d一二三四五六七八九十〇零]{1,3}月)?(?:[\d一二三四五六七八九十〇零]{1,3}日)?')
EVENT = re.compile(r'首次|发表|出版|写于|写作|写成|作于|写了|撰写|演说|讲演|讲话')
CONCEPT_BOOKS = {
    '剩余价值': ('资本论 第一卷','马克思恩格斯全集(23)'),
    '异化劳动': ('1844年经济学哲学手稿',),
    '新经济政策': ('论粮食税',), '帝国主义': ('帝国主义是资本主义的最高阶段',),
    '新民主主义': ('新民主主义论','毛泽东选集 第02卷'),
    '人民内部矛盾': ('毛泽东选集 第05卷',),
    '持久战': ('毛泽东选集 第02卷',),
    '认识': ('毛泽东选集 第01卷',), '矛盾': ('毛泽东选集 第01卷',),
}


def parse_question(question):
    text = unicodedata.normalize('NFKC', question).strip()
    titles = re.findall(r'《([^》]{2,80})》|“([^”]{2,80})”', text)
    titles = [a or b for a,b in titles]
    author = next((a for a in AUTHORS if a in text), '')
    dates = re.findall(r'[12]\d{3}(?:年(?:\d{1,2}月(?:\d{1,2}日)?)?)?', text)
    if titles:
        terms = titles
    else:
        rest=text
        for a in AUTHORS: rest=rest.replace(a,' ')
        for phrase in sorted(['如何理解','如何看待','怎样理解','谈一谈','分析一下','为什么','是什么','有什么','怎么','怎样','如何','比较','区别','联系','背景','意义','目的','什么时候','什么时间','哪一年','哪一天','在哪年','在何时','是什么时候','有哪些','什么文章','哪些文章','这篇文章','发表了','出版了','写作了','写了','写于','写作','撰写','发表','出版','文章','著作','请问','请帮我','帮我','告诉我','总结一下','总结','概括','主要内容','主要观点','关于','介绍一下','查询','时间','的','了','吗','在'],key=len,reverse=True):
            rest=rest.replace(phrase,' ')
        terms=re.findall(r'[\u4e00-\u9fffA-Za-z0-9]{2,80}',rest)
        concepts=['剩余价值','异化劳动','阶级斗争','生产关系','生产力','主要矛盾','人民内部矛盾','实践','认识','国家','革命','帝国主义','资本主义','社会主义','新民主主义','持久战','统一战线','群众路线','实事求是','调查研究','新经济政策','粮食税','民主集中制','工农联盟','辩证法','唯物主义']
        terms=list(dict.fromkeys([t for t in terms if len(t)<=12]+[t for t in concepts if t in text])) or terms
    terms=list(dict.fromkeys(normalize(t) for t in terms if len(normalize(t))>=2))[:8]
    return {'terms':terms,'titles':titles,'author':author,'dates':dates,
            'temporal':bool(dates or re.search('何时|什么时候|什么时间|哪年|哪一年|哪天|哪一天|时间|发表|出版|写于',text))}


def readable(text):
    text=unicodedata.normalize('NFKC',text)
    return re.sub(r'本PDF文件由S22PDF生成[^\n]*','',text).strip()


def excerpt(text, terms, temporal, budget=850):
    text=readable(text)
    # Chinese book extraction often inserts arbitrary line breaks into titles.
    compact=normalize(text)
    if temporal:
        # Prefer the sentence that explicitly associates the queried title with
        # writing/publication, preserving following sentences about first release.
        for t in terms:
            for hit in re.finditer(re.escape(t),compact):
                tail=compact[hit.end():hit.end()+100]
                if re.search(r'(?:一书|一文)?写于',tail) and DATE.search(tail):
                    start=max(compact.rfind('。',0,hit.start())+1,compact.rfind('《',0,hit.start()+1))
                    if start<0:start=hit.start()
                    return compact[start:start+min(budget,450)]
    positions=[compact.find(t) for t in terms if compact.find(t)>=0]
    position=min(positions,default=0)
    if not temporal:
        definitions=[m.start() for t in terms for m in re.finditer(re.escape(t)+r'(?:就是|是|指|意味着|这个概念)',compact)]
        if definitions:position=definitions[0]
    if any(re.match(re.escape(t)+r'[\*＊]*(?:\(|（)',compact) for t in terms):
        return compact[:420]+' … '+compact[-320:] if len(compact)>budget else compact
    if temporal:
        scored=[]
        for event in EVENT.finditer(compact):
            distance=min((abs(event.start()-p) for p in positions),default=0)
            window=compact[max(0,event.start()-200):event.end()+200]
            scored.append((int(bool(DATE.search(window)))*400-distance,event.start()))
        if scored: position=max(scored)[1]
    start=max(0,position-220)
    segment=compact[start:start+budget]
    # Keep header context too, since a chronology can state its year at page top.
    if start>180:segment=compact[:100]+' … '+segment
    return ('… ' if start else '')+segment+(' …' if start+budget<len(compact) else '')


def retrieve(lib, question, category='', doc_id=''):
    parsed=parse_question(question)
    # Recognize actual catalogue titles even without book-title punctuation.
    with lib.db() as c:
        names=c.execute("SELECT title FROM documents WHERE present=1 AND member='' AND category<>'人民日报'").fetchall()
    q=normalize(question)
    known=[]
    for row in names:
        name=re.sub(r'（(?:全集.*|列宁全集.*|按原目录.*)）$','',row['title'])
        if len(name)>=3 and normalize(name) in q:known.append(name)
    if known and not parsed['titles']:
        parsed['titles']=sorted(set(known),key=len,reverse=True)[:3]
        parsed['terms']=[normalize(t) for t in parsed['titles']]
    terms=parsed['terms']
    if not terms:return [],parsed
    if doc_id:lib.document(doc_id)
    # An author in a question selects their collection unless the user chose a scope.
    scope=category or AUTHORS.get(parsed['author'],'')
    where=['d.present=1',"p.method IN ('text','ocr')"]
    values=[]
    if not category and not doc_id and not re.search('人民日报|报纸|新闻|报刊',question):
        where.append("d.category<>'人民日报'")
    if scope:
        cats=category_values(scope);where.append('d.category IN ('+','.join('?' for _ in cats)+')');values.extend(cats)
    if doc_id:where.append('d.id=?');values.append(doc_id)
    year_only=bool(parsed['dates']) and all(re.fullmatch(r'\d{4}年?',t) for t in terms)
    if year_only:
        where.append("(instr(p.normalized,'发表')>0 OR instr(p.normalized,'撰写')>0 OR instr(p.normalized,'写了')>0 OR instr(p.normalized,'写于')>0)")
    long=[t for t in terms if len(t)>=3]
    variants=[]
    for t in long:
        variants.append(t)
        if re.fullmatch(r'\d{4}年?',t):variants.append(t.translate(str.maketrans('0123456789','〇一二三四五六七八九')))
    with lib.db() as c:
        deadline=time.monotonic()+12
        c.set_progress_handler(lambda:int(time.monotonic()>deadline),10000)
        try:
            if variants:
                query=' OR '.join('"'+t.replace('"','""')+'"' for t in variants)
                # Use the FTS row-id list directly, never count the whole matching corpus.
                source='pages p JOIN documents d ON d.id=p.doc_id'
                select='SELECT d.id,d.title,d.path,d.category,d.date,p.number,p.text,p.method FROM '+source+' WHERE p.id IN (SELECT rowid FROM page_fts WHERE page_fts MATCH ?) AND '+' AND '.join(where)
                preferred=list(dict.fromkeys(name for concept,names in CONCEPT_BOOKS.items() if concept in question for name in names))
                rows=[]
                if preferred and not doc_id:
                    rows=c.execute(select+' AND ('+' OR '.join('instr(d.title,?)>0' for _ in preferred)+') LIMIT 1200',[query]+values+preferred).fetchall()
                if not rows:rows=c.execute(select+' LIMIT 2500',[query]+values).fetchall()
            elif scope or doc_id:
                rows=c.execute('SELECT d.id,d.title,d.path,d.category,d.date,p.number,p.text,p.method FROM pages p JOIN documents d ON d.id=p.doc_id WHERE '+' AND '.join(where)+' AND ('+' OR '.join('instr(p.normalized,?)>0' for _ in terms)+') LIMIT 180',values+terms).fetchall()
            else:return [],parsed
        except sqlite3.OperationalError as e:
            if 'interrupted' in str(e):return [],dict(parsed,timed_out=True)
            raise
        candidates=[]
        for row in rows:
            x=dict(row);n=normalize(x['text']);score=0
            found=[t for t in terms if t in n]
            if not found and not any(t in n for t in variants):continue
            score+=sum(14+min(len(t),12) for t in found)
            # Prefer an article heading over repeated mentions in footnotes and indexes.
            if any(t in n[:250] for t in terms):score+=18
            if year_only:
                if x['category']=='毛泽东年谱':score+=30
                if re.search(r'(?:发表|写了|撰写|写)[^。]{0,50}《',n):score+=80
            for t in terms:
                if re.match(re.escape(t)+r'[\*＊]*(?:\(|（)',n):score+=200
                if re.search(re.escape(t)+r'[^。！？]{0,50}(?:一书|一文)?写于',n):score+=140
                if re.search(r'(?:撰写|写了|写成|写作|作)[^。！？]{0,30}《'+re.escape(t),n):score+=45
            if n.count('⋯')>20 or n.count('...')>8:score-=70
            if not parsed['temporal']:
                for t in found:
                    if re.search(re.escape(t)+r'(?:就是|是指|指的是)',n):score+=200
                    elif re.search(r'(?:^|[。；])(?:这个|所谓的)?'+re.escape(t)+r'(?:是|指)(?!\d)',n):score+=70
                if '剩余价值' in question:
                    score+=sum(12 for t in ('必要劳动','剩余劳动','劳动力','价值增殖','无偿') if t in n)
                if '目录' in n[:80] or re.search('索引|注释',n[:40]):score-=90
            if parsed['temporal']:
                for t in found or variants:
                    start=0
                    for _ in range(6):
                        p=n.find(t,start)
                        if p<0:break
                        local=n[max(0,p-160):p+300]
                        score+=min(12,3*len(EVENT.findall(local)))+min(12,6*len(DATE.findall(local)))
                        start=p+len(t)
                if re.search(r'写于|第一次发表于|首次发表于|初版|第一版.*出版',n):score+=15
            if any(t in n for t in ['人名索引','文献索引']) and '目录' not in question:score-=15
            x['score']=score;candidates.append(x)
        candidates.sort(key=lambda x:(-x['score'],x['path'],x['number']))
        selected=[];counts={}
        for x in candidates:
            if counts.get(x['id'],0)>=3:continue
            x['excerpt']=excerpt(x['text'],terms,parsed['temporal'],budget=650 if parsed['temporal'] else 500)
            if any(normalize(x['excerpt'])==normalize(s['excerpt']) for s in selected):continue
            x.pop('text');x.pop('score');x['page']=x.pop('number')
            selected.append(x);counts[x['id']]=counts.get(x['id'],0)+1
            if len(selected)>=(6 if parsed['temporal'] else 4):break
    return selected,dict(parsed,scope=scope,candidates=len(candidates))


def time_evidence(sources, parsed):
    if not parsed.get('temporal'):return []
    evidence=[]
    for i,source in enumerate(sources,1):
        text=source['excerpt']
        heading = any(re.match(re.escape(t)+r'[\*＊]*\(', text) for t in parsed.get('terms', []))
        if heading:
            # The date under a heading and its dated editorial footnote are
            # independent records. Do not turn either into a publication date.
            title_date = re.match(r'^.{2,90}?\([^)]*年[^)]*\)', text)
            if title_date:
                evidence.append({'source':i, 'text':title_date[0]})
            for footnote in re.finditer(r'[＊*](?:这是|本文|本篇)[^。]*。', text):
                if DATE.search(footnote[0]):evidence.append({'source':i, 'text':footnote[0]})
        sentences=re.split(r'(?<=[。！？])',text)
        matched_previous=False
        for n,sentence in enumerate(sentences):
            matched=any(t in sentence for t in parsed.get('terms',[]))
            related=matched or (matched_previous and bool(re.match(r'在此以前|该书|此书|本文|这篇|后来|次年',sentence)))
            if DATE.search(sentence) and EVENT.search(sentence) and (related or parsed.get('dates')):
                if not heading:evidence.append({'source':i,'text':sentence[:550]})
            matched_previous=matched
        if len(evidence)>=4:break
    return evidence[:4]


def reading_range(lib, doc_id, first, last):
    doc=lib.document(doc_id)
    if first<1 or last<first or last>doc['pages'] or last-first>=5:
        raise ValueError('总结范围须为文献内连续的 1–5 页（PDF 页码）')
    with lib.db() as c:
        rows=c.execute('SELECT number,text,method FROM pages WHERE doc_id=? AND number BETWEEN ? AND ? ORDER BY number',(doc_id,first,last)).fetchall()
    if len(rows)!=last-first+1 or any(r['method'] not in ('text','ocr') for r in rows):
        raise ValueError('所选页面尚未完成文字索引，请先完成识别再总结')
    sources=[]
    budget=min(1500, 4500//len(rows)) if rows else 1500
    for r in rows:
        text=readable(r['text'])
        if not text.strip():continue
        sources.append({'id':doc_id,'title':doc['title'],'path':doc['path'],'category':doc['category'],
                        'page':r['number'],'method':r['method'],'excerpt':text[:budget],
                        'truncated':len(text)>budget})
    return sources
