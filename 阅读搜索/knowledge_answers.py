"""Deterministic catalogue answers, with distinct event types and source links."""
import re
from timeline import year_of,title_key

def catalogue_answer(timeline, question, category='', doc_id=''):
    matches=timeline.matching(question,category,doc_id)
    temporal=bool(re.search('何时|什么时候|哪一年|哪年|时间|写于|发表|出版|1[789]\d{2}年?',question))
    fields=[(k,label) for k,label,pattern in [
        ('background','背景','背景|为什么写|为何写'),('purpose','目的','目的|为什么写|为何写'),
        ('content','主要内容','内容|观点|讲了什么|讲什么|主张|介绍|概括|总结'),
        ('significance','意义','意义|影响|价值')]
        if re.search(pattern,question)]
    compare=bool(re.search('比较|对比|区别|异同',question))
    if compare:
        matches=[x for x in matches if x['status']!='draft']
        if len(matches)<2:return None
        fields=[('purpose','研究问题'),('content','主要内容'),('significance','意义')]
    if not matches and temporal:
        years=re.findall(r'1[789]\d{2}|20\d{2}',question)
        authors=[a for a in ('马克思','恩格斯','列宁','毛泽东') if a in question]
        if years and re.search('哪些|什么著作|什么文章|有哪些',question):
            event='published' if re.search('发表|出版',question) else 'written'
            for x in timeline.all():
                if x['status']=='draft':continue
                if authors and not any(a in x['authors'] for a in authors):continue
                if doc_id and not any(s['doc_id']==doc_id for s in x['sources']):continue
                if category and '列宁' in category and '列宁' not in x['authors']:continue
                if category and '毛泽东' in category and '毛泽东' not in x['authors']:continue
                if category and '马恩' in category and not any(a in x['authors'] for a in ('马克思','恩格斯')):continue
                if year_of(x.get(event)) in {int(y) for y in years}:matches.append(x)
    if not matches or (not temporal and not fields):return None
    sources=[];lines=[]
    for x in matches[:12]:
        lines.append('《'+x['title']+'》 · '+x['authors'])
        if temporal:
            lines.extend(['写作／讲演：'+(x['written'] or '尚未核实'), '发表／出版：'+(x['published'] or '尚未核实')])
            if x['heading_date']:lines.append('原文题注：'+x['heading_date']+'（事件性质需结合正文）')
        for key,label in fields:
            lines.append(label+'：'+(x[key] or '该项尚未整理，请查阅关联原文。'))
        for src in x['sources'][:2]:
            if not src.get('available'):continue
            with timeline.lib.db() as c:
                p=c.execute('SELECT text,method FROM pages WHERE doc_id=? AND number=?',(src['doc_id'],src['page'])).fetchone()
            if p:sources.append(dict(id=src['doc_id'],title=src['title'],page=src['page'],excerpt=p['text'][:1500],method=p['method']))
        lines.append('')
    return dict(answer='\n'.join(lines).strip(),sources=sources,generated=False,response_kind='catalogue',
                retrieval={'scope':'著作时间轴与关联原文','works':len(matches)},time_evidence=[],
                note='以上为时间轴的整理信息，非模型自由生成。导读与原文引语不同；日期与版本请核对来源。按年份列举仅覆盖已整理条目，不代表完整著作年表。')
