"""Install authored reading guides, preserving all user edits on subsequent runs."""
import csv
import hashlib
import re
from pathlib import Path
import pymupdf as fitz
from timeline import clean,title_key

def seed(timeline):
    lib=timeline.lib
    with lib.db() as c:
        docs=[dict(r) for r in c.execute("SELECT * FROM documents WHERE present=1 AND pages>0 AND category IN ('马恩单篇著作','列宁其他著作','毛泽东选集')")]
    index={}
    for d in docs:
        if d['category']=='毛泽东选集':
            with fitz.open(lib.root/d['source']) as p:
                entries=[x for x in p.get_toc() if x[0]==1]
                for i,(_,title,page) in enumerate(entries):
                    end=entries[i+1][2]-1 if i+1<len(entries) else len(p)
                    index[title_key(title)]=(d,page,max(page,end))
        else:
            title=re.sub(r'（(?:全集.*|列宁全集.*|按原目录.*)）$','',d['title'])
            index[title_key(title)]=(d,1,d['pages'])
            if '三篇文章' in title:
                for name,first,last in [('社会主义与战争',1,45),('无产阶级革命的军事纲领',46,57),('资产阶级的和平主义与社会党人的和平主义',58,77)]:
                    index[title_key(name)]=(d,first,last)
    added=0;missing=[]
    with (Path(__file__).parent/'timeline_guides.tsv').open(encoding='utf-8') as f:
        for row in csv.DictReader(f,delimiter='\t'):
            match=index.get(title_key(row['title']))
            if not match:missing.append(row['title']);continue
            d,first,last=match
            with lib.db() as c:
                pages=c.execute('SELECT number,text FROM pages WHERE doc_id=? AND (number BETWEEN ? AND ? OR number BETWEEN ? AND ?) ORDER BY number',(d['id'],first,min(first+3,last),max(first,last-2),last)).fetchall()
            evidence='\n'.join(f"PDF第{p['number']}页：{clean(p['text'])[:700]}" for p in pages)[:3800]
            row.update(status='guide',heading_date='',origin='guide',evidence=evidence,
                       notes='概要导读；写作、讲演、连载、单行本及身后汇编分别标注。未确认的首次发表时间留空。导读不是原文引语，具体日期和版本请对照原页及编者说明。',
                       sources=[dict(doc_id=d['id'],page=first),dict(doc_id=d['id'],page=last)])
            if timeline.save(row,automatic=True):added+=1
    return dict(added=added,unmatched=missing)
