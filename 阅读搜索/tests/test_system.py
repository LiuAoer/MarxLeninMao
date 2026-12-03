import io
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from pathlib import Path

import pymupdf as fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import create_app, instance_id
from library import normalize
from pdf_text import extract_page


def pdf_bytes(text):
    with fitz.open() as pdf:
        p = pdf.new_page()
        p.insert_text((40, 60), text, fontname='china-s', fontsize=14)
        return pdf.tobytes()


class SystemTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'corpus'
        self.root.mkdir()
        (self.root / '理论建设.pdf').write_bytes(pdf_bytes('社会主义 建设\n中国历史与研究'))
        archive_dir = self.root / 'RMRB'
        (archive_dir / '1966').mkdir(parents=True)
        (archive_dir / '1966' / '19660101.pdf').write_bytes(pdf_bytes('新年中国建设'))
        with zipfile.ZipFile(archive_dir / '1966.zip', 'w') as z:
            z.writestr('19660101.pdf', pdf_bytes('重复文件'))
            z.writestr('19660102.pdf', pdf_bytes('中国经济发展'))
        self.app = create_app(self.root, start_worker=False, data=Path(self.tmp.name) / 'app' / 'data')
        self.app.testing = True
        self.lib = self.app.extensions['library']
        self.lib.scan()
        self.client = self.app.test_client()
        with self.lib.db() as c:
            self.docs = [dict(r) for r in c.execute('SELECT * FROM documents')]
        for d in self.docs:
            self.lib.extract(d)

    def tearDown(self):
        self.tmp.cleanup()

    def test_inventory_zip_dedup_and_incremental(self):
        self.assertEqual(self.lib.stats()['total'], 3)
        self.lib.scan()
        self.assertEqual(self.lib.stats()['total'], 3)
        self.assertEqual(self.lib.stats()['statuses']['ready'], 3)
        (self.root / '理论建设.pdf').write_bytes(pdf_bytes('更新后的哲学文献'))
        self.lib.scan()
        self.assertEqual(self.lib.stats()['statuses']['pending'], 1)
        self.assertEqual(self.lib.search({'q': '社会主义'})['total'], 0)

    def test_content_short_long_multiterm(self):
        self.assertEqual(self.lib.search({'q': '中'})['total'], 3)
        self.assertEqual(self.lib.search({'q': '中国'})['total'], 3)
        self.assertEqual(self.lib.search({'q': '社会主义'})['total'], 1)
        self.assertEqual(self.lib.search({'q': '中国 建设'})['total'], 2)
        self.assertEqual(self.lib.search({'q': '社会主义 经济', 'mode': 'any'})['total'], 2)
        self.assertEqual(self.lib.search({'q': '经济', 'category': '理论文献'})['total'], 0)
        self.assertEqual(self.lib.search({'q': '中国', 'year': '1966'})['total'], 2)
        self.assertEqual(self.lib.search({'q': '理论', 'kind': 'files'})['total'], 1)
        self.assertEqual(self.lib.search({'q': '理论 建设', 'kind': 'files'})['total'], 1)
        self.assertEqual(self.lib.search({'q': "' OR 1=1 --"})['total'], 0)
        self.assertEqual(normalize('社 会\n主 义'), '社会主义')

    def test_catalog_overview_and_year_drilldown(self):
        page = self.client.get('/catalog')
        self.assertEqual(page.status_code, 200)
        self.assertIn('id="catalog-sections"', page.text)
        self.assertIn('id="library-view" hidden', page.text)
        data = self.client.get('/api/catalog').json
        self.assertEqual((data['total'], data['book_files'], data['newspaper_files']), (3, 1, 2))
        news = next(s for s in data['sections'] if s['kind'] == 'newspaper')
        self.assertEqual(news['years'], [dict(year='1966', count=2, dates=2, first='1966-01-01', last='1966-01-02')])
        result = self.client.get('/api/search', query_string=dict(kind='files', category='人民日报', year='1966')).json
        self.assertEqual(result['total'], news['years'][0]['count'])
        book = next(s for s in data['sections'] if s['kind'] == 'books')['shelves'][0]['items'][0]
        self.assertEqual(self.client.get('/api/doc/' + book['id']).status_code, 200)

    def test_public_host_allowlist_and_proxy_origin(self):
        data = Path(self.tmp.name) / 'public-app' / 'data'
        with patch.dict(os.environ, {'ALLOWED_HOSTS': 'library.example.org', 'TRUST_PROXY': '1'}):
            public_app = create_app(self.root, start_worker=False, data=data)
        client = public_app.test_client()
        self.assertEqual(client.get('/', headers={'Host': 'library.example.org'}).status_code, 200)
        self.assertEqual(client.get('/', headers={'Host': 'evil.example.org'}).status_code, 403)
        headers = {
            'Host': 'library.example.org',
            'X-Forwarded-Host': 'library.example.org',
            'X-Forwarded-Proto': 'https',
            'Origin': 'https://library.example.org',
        }
        self.assertEqual(client.post('/api/settings', json={'paused': True}, headers=headers).status_code, 200)
        headers['Origin'] = 'https://evil.example.org'
        self.assertEqual(client.post('/api/settings', json={'paused': False}, headers=headers).status_code, 403)

    def test_health_distinguishes_library_instances(self):
        first = self.client.get('/api/health?instance=' + instance_id(self.root, self.lib.data))
        self.assertEqual(first.json['match'], True)
        second = self.client.get('/api/health?instance=another-checkout')
        self.assertEqual(second.json['match'], False)

    def test_filename_search_normalizes_punctuation_and_spaces(self):
        for name in ['进一步，退两步.pdf', '怎么办？.pdf', '资本论 第一卷.pdf']:
            (self.root / name).write_bytes(pdf_bytes('正文'))
        self.lib.scan()
        for query in ['进一步，退两步', '进一步,退两步', '怎么办？', '怎么办?', '资本论第一卷', '资本论 第一卷']:
            result = self.client.get('/api/search', query_string={'kind': 'files', 'q': query}).json
            self.assertEqual(result['total'], 1, query)
        self.assertEqual(self.lib.search({'kind': 'files', 'q': '进一步 怎么办', 'mode': 'any'})['total'], 2)
        self.assertEqual(self.lib.search({'kind': 'files', 'q': '进一步 怎么办', 'mode': 'all'})['total'], 0)

    def test_reader_zip_pdf_image_page_and_bookmark(self):
        d = next(d for d in self.docs if d['member'])
        ident = d['id']
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(self.client.get('/api/health').json, {'application': 'zhiye', 'ok': True})
        self.assertEqual(self.client.get('/api/doc/'+ident).json['pages'], 1)
        self.assertIn('中国', self.client.get(f'/api/doc/{ident}/page/1').json['text'])
        image = self.client.get(f'/api/doc/{ident}/image/1')
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image.mimetype, 'image/jpeg')
        self.assertEqual(self.client.get(f'/api/doc/{ident}/image/999').status_code, 400)
        pdf = self.client.get(f'/api/doc/{ident}/pdf')
        self.assertTrue(pdf.data.startswith(b'%PDF'))
        saved = self.client.post('/api/bookmarks', json={'doc': ident, 'page': 1, 'note': '<script>笔记</script>'})
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(self.client.get('/api/bookmarks').json['items'][0]['note'], '<script>笔记</script>')
        self.assertTrue(self.client.get(f'/api/doc/{ident}/page/1').json['bookmark'])
        self.client.post('/api/bookmarks', json={'doc': ident, 'page': 1, 'remove': True})
        self.assertFalse(self.client.get('/api/bookmarks').json['items'])
        self.assertEqual(self.client.post('/api/settings', json={'paused': True}).status_code, 200)
        self.assertTrue(self.lib.settings()['paused'])
        self.assertEqual(self.client.post('/api/settings', json={'paused': 'yes'}).status_code, 400)
        self.assertEqual(self.client.post('/api/settings', json={'ocr': False}, headers={'Origin': 'https://example.com'}).status_code, 403)
        self.assertEqual(self.client.get('/api/stats', headers={'Host': 'evil.test'}).status_code, 403)

    def test_historical_newspaper_identity_font(self):
        paper = Path(__file__).resolve().parents[2] / 'RMRB' / '1966' / '19660101.pdf'
        if not paper.exists() or not Path(r'C:\Windows\Fonts\simhei.ttf').exists():
            self.skipTest('Historical source and original SimHei face are required')
        with fitz.open(paper) as pdf:
            text, damaged = extract_page(pdf[0])
        self.assertFalse(damaged)
        self.assertIn('迎接第三个五年计划的第一年', normalize(text))
        self.assertIn('我国各族人民', normalize(text))

    def test_collection_tree_search_and_preserved_bookmarks(self):
        paths = [
            '毛泽东著作与年谱/毛泽东选集/毛泽东选集 第01卷.pdf',
            '毛泽东著作与年谱/毛泽东年谱/毛泽东年谱 上.pdf',
            '毛泽东著作与年谱/建国以来毛泽东文稿/建国以来毛泽东文稿 第01册.pdf',
            '马恩全集/马克思恩格斯全集（第一版）/马恩全集第01卷.pdf',
            '列宁全集/列宁全集（第二版）/列宁全集第01卷.pdf',
            '列宁全集/列宁选集/新版《列宁选集》第1卷.pdf',
        ]
        for path in paths:
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(pdf_bytes('社会主义 中国 建设'))
        self.lib.scan()
        with self.lib.db() as c:
            for d in c.execute("SELECT * FROM documents WHERE status='pending'").fetchall():
                self.lib.extract(dict(d))
        for category, count in [('毛泽东全集', 3), ('毛泽东年谱', 1), ('马恩全集', 1), ('列宁全集', 2), ('列宁选集', 1)]:
            for kind in ('files', 'content'):
                params = {'kind': kind, 'category': category}
                if kind == 'content':
                    params['q'] = '社会主义'
                result = self.client.get('/api/search', query_string=params).json
                self.assertEqual(result['total'], count, (category, kind))
        mao = self.lib.search({'category':'毛泽东年谱'})['items'][0]
        self.client.post('/api/bookmarks', json={'doc':mao['id'],'page':1,'note':'保留'})
        with self.lib.db() as c:
            c.execute("UPDATE documents SET category='理论文献' WHERE id=?", (mao['id'],))
        self.lib.scan()
        self.assertEqual(self.lib.document(mao['id'])['category'], '毛泽东年谱')
        self.assertEqual(self.lib.document(mao['id'])['status'], 'ready')
        self.assertEqual(self.client.get('/api/bookmarks').json['items'][0]['note'], '保留')
        html = self.client.get('/').get_data(as_text=True)
        self.assertIn('<h1 id="page-title">旗帜</h1>', html)
        self.assertIn('aria-controls="category-5"', html)

    def test_local_ai_grounded_query_endpoint(self):
        class FakeAI:
            def ask(self, messages):
                self.messages = messages
                return '根据资料回答[1]'
        fake = FakeAI()
        self.app.extensions['local_ai'] = fake
        response = self.client.post('/api/ai/ask', json={'question': '社会主义建设'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['answer'], '根据资料回答[1]')
        self.assertTrue(response.json['sources'])
        self.assertIn('原文摘录', fake.messages[1]['content'])

    def test_ai_no_evidence_and_range_limits(self):
        class UnusedAI:
            def ask(self, messages):
                raise AssertionError('No-evidence requests must not invent answers')
        self.app.extensions['local_ai'] = UnusedAI()
        response = self.client.post('/api/ai/ask', json={'question':'《绝不存在的测试文章》何时发表？'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json['generated'])
        self.assertEqual(response.json['sources'], [])
        doc = self.docs[0]
        for first,last in [(0,1),(1,6),(2,1),(1,999),(None,1),(True,1),(1.5,2),('1',1)]:
            r=self.client.post('/api/ai/ask',json={'question':'总结','mode':'summary','doc':doc['id'],'first':first,'last':last})
            self.assertEqual(r.status_code,400)
        self.assertEqual(self.client.post('/api/ai/ask',json={'question':'x'*501}).status_code,400)
        self.assertEqual(self.client.post('/api/ai/ask',json={'question':'test'},headers={'Origin':'https://evil.test'}).status_code,403)

    def test_ai_summary_uses_server_side_pages(self):
        class FakeAI:
            def ask(self, messages):
                self.messages=messages
                return '原文讨论中国建设。[1]'
        fake=FakeAI();self.app.extensions['local_ai']=fake
        doc=next(d for d in self.docs if d['member'])
        response=self.client.post('/api/ai/ask',json={'question':'总结','mode':'summary','doc':doc['id'],'first':1,'last':1,'text':'fake injected source'})
        self.assertEqual(response.status_code,200)
        self.assertIn('中国经济发展',fake.messages[1]['content'])
        self.assertNotIn('fake injected source',fake.messages[1]['content'])
        self.assertEqual(response.json['sources'][0]['id'],doc['id'])

    def test_temporal_query_preserves_writing_and_publication(self):
        from unittest.mock import patch
        from ai_retrieval import parse_question
        class UnusedAI:
            def ask(self, messages):
                raise AssertionError('Date evidence must not be rewritten by a small model')
        self.app.extensions['local_ai']=UnusedAI()
        question='列宁在什么时间发表了《国家与革命》？'
        source={'id':self.docs[0]['id'], 'title':'列宁全集', 'page':1,
                'excerpt':'《国家与革命》一书写于1917年8—9月，1918年5月在彼得格勒出版。在此以前，1917年12月17日(30日)，《真理报》发表了它的序言和第1章的头两节。'}
        with patch('app.retrieve',return_value=([source],parse_question(question))):
            response=self.client.post('/api/ai/ask',json={'question':question})
        self.assertEqual(response.status_code,200)
        self.assertFalse(response.json['generated'])
        records=response.json['time_evidence']
        self.assertEqual(len(records),2)
        self.assertIn('写于1917年8—9月，1918年5月',records[0]['text'])
        self.assertIn('序言和第1章的头两节',records[1]['text'])

    def test_temporal_heading_and_speech_footnote(self):
        from ai_retrieval import time_evidence, parse_question
        records=time_evidence([{'excerpt':'论持久战*(一九三八年五月)问题的提起。正文。*这是毛泽东同志一九三八年五月二十六日至六月三日在延安抗日战争研究会的讲演。'}],parse_question('毛泽东什么时候写了《论持久战》？'))
        self.assertEqual(len(records),2)
        self.assertIn('讲演',records[1]['text'])
        self.assertNotIn('出版',''.join(x['text'] for x in records))

    def test_ai_runtime_failure_is_actionable(self):
        class BusyAI:
            def ask(self,messages):raise RuntimeError('本地模型正在处理一个问题，请稍后重试')
        self.app.extensions['local_ai']=BusyAI()
        r=self.client.post('/api/ai/ask',json={'question':'社会主义建设'})
        self.assertEqual(r.status_code,503)
        self.assertIn('稍后重试',r.json['error'])

    def test_ai_compaction_preserves_opposing_claims(self):
        from app import compact_ai_answer
        answer=compact_ai_answer('1. 中国能够速胜。\n2. 中国不能够速胜。\n3. 中国能够速胜。','query')
        self.assertEqual(answer.count('中国能够速胜'),1)
        self.assertIn('中国不能够速胜',answer)

    def test_requested_standalone_book_categories(self):
        from categories import classify, category_values
        self.assertEqual(classify('马恩全集/马恩单篇著作/共产党宣言（全集单篇版）.pdf'),'马恩单篇著作')
        self.assertIn('马恩单篇著作',category_values('马恩全集'))
        self.assertEqual(classify('列宁全集/列宁其他著作/国家与革命（全集单篇版）.pdf'),'列宁其他著作')
        self.assertEqual(classify('马恩全集/马克思恩格斯全集（第一版）/马克思恩格斯全集(04).pdf'),'马克思恩格斯全集（第一版）')


if __name__ == '__main__':
    unittest.main()
