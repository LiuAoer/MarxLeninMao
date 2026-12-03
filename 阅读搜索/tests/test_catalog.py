import sqlite3
import unittest
from catalog import inventory, natural_key


class CatalogTest(unittest.TestCase):
    def test_chinese_volume_order(self):
        titles = ['年谱（下）', '年谱（上）', '年谱（中）']
        self.assertEqual(sorted(titles, key=natural_key), ['年谱（上）', '年谱（中）', '年谱（下）'])
        volumes = ['资本论第三卷', '资本论第一卷', '资本论第二卷']
        self.assertEqual(sorted(volumes, key=natural_key), ['资本论第一卷', '资本论第二卷', '资本论第三卷'])
        self.assertLess(natural_key('全集第九卷'), natural_key('全集第十一卷'))

    def test_grouping_volume_order_and_missing_metadata(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.execute('CREATE TABLE documents(id,title,path,category,year,date,pages,status,present)')
        records = [
            ('全集第10卷', '马克思恩格斯全集（第一版）', '', '', 1, 'pending'),
            ('全集第2卷', '马克思恩格斯全集（第一版）', '', '', 1, 'error'),
            ('已移走', '毛泽东选集', '', '', 0, 'ready'),
            ('报纸甲', '人民日报', '1966', '19660101', 1, 'ready'),
            ('报纸另一版', '人民日报', '1966', '19660101', 1, 'ready'),
            ('日期待考', '人民日报', '', '', 1, 'pending'),
            ('新资料', '新增分类', '', '', 1, 'pending'),
        ]
        for i, (title, category, year, date, present, status) in enumerate(records):
            db.execute('INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?)', (str(i), title, title+'.pdf', category, year, date, 0, status, present))
        class Store:
            def db(self):
                return db
        data = inventory(Store())
        self.assertEqual((data['total'], data['book_files'], data['newspaper_files']), (6, 3, 3))
        self.assertEqual(sum(s['count'] for s in data['sections']), data['total'])
        books = data['sections'][0]['shelves'][0]['items']
        self.assertEqual([b['title'] for b in books], ['全集第2卷', '全集第10卷'])
        news = next(s for s in data['sections'] if s['kind'] == 'newspaper')
        self.assertEqual(news['years'][0]['count'], 2)
        self.assertEqual(news['years'][0]['dates'], 1)
        self.assertEqual(news['years'][1]['year'], '')
        self.assertEqual(data['sections'][-1]['name'], '新增分类')
