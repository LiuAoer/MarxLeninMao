"""Shared catalogue taxonomy for navigation, scanning, and search."""

CATEGORIES = [
    {'name': '人民日报', 'hint': '报刊', 'children': []},
    {'name': '理论文献', 'hint': '书籍', 'children': []},
    {'name': '马恩全集', 'children': ['马克思恩格斯全集（第一版）', '马恩单篇著作']},
    {'name': '列宁全集', 'children': ['列宁全集（第二版）', '列宁选集', '列宁其他著作']},
    {'name': '毛泽东全集', 'children': ['毛泽东选集', '毛泽东年谱', '建国以来毛泽东文稿', '毛泽东其他著作']},
]


def category_values(name):
    for item in CATEGORIES:
        if name == item['name']:
            return [name, *item['children']]
    return [name]


def classify(source, member=''):
    """Use collection folders and explicit known titles; avoid author mentions."""
    path = source.replace('\\', '/')
    parts = path.split('/')
    title = (member or path).replace('\\', '/').rsplit('/', 1)[-1]
    if parts[0] == 'RMRB':
        return '人民日报'
    if parts[0] == '马恩全集' or title.startswith(('马恩全集', '马克思恩格斯全集')):
        if '马恩单篇著作' in parts:
            return '马恩单篇著作'
        return '马克思恩格斯全集（第一版）'
    if parts[0] == '列宁全集' or title.startswith(('列宁全集', '列宁选集', '新版《列宁选集》')):
        if '选集' in title or '列宁选集' in parts:
            return '列宁选集'
        if title.startswith('列宁全集') or '列宁全集（第二版）' in parts:
            return '列宁全集（第二版）'
        return '列宁其他著作'
    if title == '2  无产阶级革命与叛徒考茨基.pdf':
        return '列宁其他著作'
    if parts[0] in ('毛泽东全集', '毛泽东著作与年谱') or title == '给江青的信.pdf':
        for name in ('毛泽东选集', '毛泽东年谱', '建国以来毛泽东文稿'):
            if name in parts or title.startswith(name):
                return name
        return '毛泽东其他著作'
    return '理论文献'
