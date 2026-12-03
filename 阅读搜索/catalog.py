"""A catalogue of books and newspaper holdings, independent of full-text search."""
import re
from collections import defaultdict
from categories import CATEGORIES

DESCRIPTIONS = {
    '马恩全集': '马克思、恩格斯的全集卷册与独立著作。',
    '列宁全集': '列宁全集、选集与独立著作。',
    '毛泽东全集': '选集、年谱、建国以来文稿及其他著作。',
    '人民日报': '按收录年份浏览报刊，再进入具体日期阅读。',
    '理论文献': '党史参考资料及其他尚未归入作者系列的文献。',
}

def natural_key(value):
    # Keep upper/middle/lower parts and Chinese-numbered volumes in reading order.
    value = re.sub(r'[（(]([上中下])[）)]', lambda m: '(' + str({'上': 1, '中': 2, '下': 3}[m[1]]) + ')', value)
    def chinese_number(match):
        total = digit = 0
        for char in match[1]:
            if char in '十百':
                total += (digit or 1) * {'十': 10, '百': 100}[char]
                digit = 0
            else:
                digit = {'零': 0, '〇': 0, '一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}[char]
        return '第' + str(total + digit)
    value = re.sub(r'第([零〇一二两三四五六七八九十百]+)(?=[卷册])', chinese_number, value)
    return tuple((0,int(p)) if p.isdigit() else (1,p.casefold()) for p in re.split(r'(\d+)',value))

def inventory(lib):
    with lib.db() as c:
        rows=[dict(r) for r in c.execute('''SELECT id,title,path,category,year,date,pages,status
                    FROM documents WHERE present=1 ORDER BY path''')]
    groups=defaultdict(list)
    for row in rows:groups[row['category']].append(row)
    sections=[];known=set()
    for name in ('马恩全集','列宁全集','毛泽东全集','人民日报','理论文献'):
        spec=next(x for x in CATEGORIES if x['name']==name)
        categories=[name,*spec['children']];known.update(categories)
        docs=[d for cat in categories for d in groups.get(cat,[])]
        if not docs:continue
        section=dict(name=name,description=DESCRIPTIONS[name],count=len(docs),kind='newspaper' if name=='人民日报' else 'books')
        if section['kind']=='newspaper':
            years=defaultdict(list)
            for d in docs:years[d['year']].append(d)
            section['years']=[]
            for year,items in sorted(years.items(),key=lambda x:(not x[0],x[0])):
                dates=sorted({x['date'] for x in items if x['date']})
                section['years'].append(dict(year=year,count=len(items),dates=len(dates),first=dates[0] if dates else '',last=dates[-1] if dates else ''))
            section['first']=min((x['date'] for x in docs if x['date']),default='')
            section['last']=max((x['date'] for x in docs if x['date']),default='')
        else:
            shelves=[]
            for cat in categories:
                items=groups.get(cat,[])
                if not items:continue
                if cat=='理论文献':
                    folders=defaultdict(list)
                    for d in items:
                        folders['中共党史教学参考资料' if '中共党史教学参考资料' in d['title'] else '其他资料'].append(d)
                    for label,members in folders.items():shelves.append(dict(name=label,category=cat,count=len(members),items=sorted(members,key=lambda x:natural_key(x['title']))))
                else:shelves.append(dict(name=cat,category=cat,count=len(items),items=sorted(items,key=lambda x:natural_key(x['title']))))
            section['shelves']=shelves
        sections.append(section)
    # Unknown future categories remain discoverable rather than disappearing.
    for cat in sorted(set(groups)-known):
        docs=groups[cat]
        sections.append(dict(name=cat,description='其他馆藏资料。',count=len(docs),kind='books',shelves=[dict(name=cat,category=cat,count=len(docs),items=sorted(docs,key=lambda x:natural_key(x['title'])))]))
    news=sum(s['count'] for s in sections if s['kind']=='newspaper')
    return dict(total=len(rows),book_files=len(rows)-news,newspaper_files=news,sections=sections)
