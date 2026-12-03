import sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import create_app
from test_system import pdf_bytes
from timeline import year_of
from ai_retrieval import parse_question,retrieve

class TimelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)/'library';self.root.mkdir()
        path=self.root/'列宁全集/列宁其他著作/国家与革命（全集单篇版）.pdf';path.parent.mkdir(parents=True);path.write_bytes(pdf_bytes('国家与革命\n写于1917年。1918年出版。国家是阶级矛盾不可调和的产物。'))
        self.app=create_app(self.root,start_worker=False,data=Path(self.tmp.name)/'app'/'data');self.app.testing=True
        self.lib=self.app.extensions['library'];self.lib.scan()
        self.doc=self.lib.search({'kind':'files','q':'国家与革命'})['items'][0];self.lib.extract(self.doc)
        self.client=self.app.test_client();self.timeline=self.app.extensions['timeline']
        self.body=dict(title='国家与革命',authors='列宁',written='1917年8—9月',published='1918年',heading_date='',background='俄国革命期间',purpose='研究国家问题',content='国家、革命与过渡时期',significance='国家理论著作',evidence='原文写于1917年',notes='',status='guide',sources=[dict(doc_id=self.doc['id'],page=1)])
    def tearDown(self):self.tmp.cleanup()
    def test_event_years_not_confused(self):
        self.assertEqual(year_of('一九三八年五月'),1938)
        self.assertEqual(year_of('1847年底—1848年初'),1847)
        self.assertIsNone(year_of('未知'))
        self.client.post('/api/timeline/works',json=self.body)
        self.assertEqual(self.client.get('/api/timeline?basis=written&from=1918').json['matched'],0)
        self.assertEqual(self.client.get('/api/timeline?basis=published&from=1918').json['matched'],1)
    def test_edit_persists_and_discovery_preserves_edit(self):
        ident=self.client.post('/api/timeline/works',json=self.body).json['id']
        self.assertFalse(self.timeline.save(self.body,automatic=True))
        x=self.client.get('/api/timeline').json['items'][0];x['purpose']='经核对的修改'
        self.assertEqual(self.client.post('/api/timeline/works/'+ident,json=x).status_code,200)
        self.assertEqual(self.client.post('/api/timeline/works/'+ident,json=x).status_code,400)
        from timeline import Timeline
        self.assertEqual(Timeline(self.lib).all()[0]['purpose'],'经核对的修改')
        with self.timeline.db() as c:self.assertEqual(c.execute('SELECT count(*) FROM history').fetchone()[0],1)
    def test_validation_and_origin(self):
        for change in [{'sources':[]},{'sources':[dict(doc_id=self.doc['id'],page=999)]},{'written':'今年'},{'authors':'未知人'},{'status':'published'}]:
            self.assertEqual(self.client.post('/api/timeline/works',json=self.body|change).status_code,400)
        self.assertEqual(self.client.post('/api/timeline/works',json=self.body,headers={'Origin':'https://example.com'}).status_code,403)
    def test_missing_source_marked_unavailable(self):
        self.timeline.save(self.body)
        with self.lib.db() as c:c.execute('UPDATE documents SET present=0 WHERE id=?',(self.doc['id'],))
        self.assertFalse(self.timeline.all()[0]['sources'][0]['available'])
    def test_home_has_no_ai_form_but_assistant_does(self):
        self.assertNotIn('id="ai-form"',self.client.get('/').get_data(as_text=True))
        self.assertIn('id="ai-form"',self.client.get('/assistant').get_data(as_text=True))
        with patch.object(self.timeline,'discover'):
            self.assertIn('id="timeline-list"',self.client.get('/timeline').get_data(as_text=True))
    def test_direct_catalogue_dates_and_background_without_model(self):
        self.timeline.save(self.body)
        with patch.object(self.app.extensions['local_ai'],'ask',side_effect=AssertionError('Do not invent dates')):
            r=self.client.post('/api/ai/ask',json={'question':'国家与革命什么时候写的，何时出版？'})
            self.assertIn('1917年8—9月',r.json['answer']);self.assertIn('1918年',r.json['answer']);self.assertTrue(r.json['sources'])
            r=self.client.post('/api/ai/ask',json={'question':'列宁1917年写了哪些著作？'})
            self.assertIn('国家与革命',r.json['answer'])
            r=self.client.post('/api/ai/ask',json={'question':'国家与革命的背景是什么？'})
            self.assertIn('俄国革命期间',r.json['answer'])
    def test_unquoted_title_and_concept_retrieval(self):
        sources,parsed=retrieve(self.lib,'国家与革命讲了什么？')
        self.assertTrue(sources);self.assertIn('国家与革命',parsed['titles'])
        self.assertIn('剩余价值',parse_question('如何理解马克思的剩余价值理论？')['terms'])
        self.assertIn('和平', ''.join(parse_question('社会主义与和平有什么关系？')['terms']))
    def test_export_valid(self):
        self.timeline.save(self.body)
        result=self.client.get('/api/timeline/export')
        self.assertEqual(result.json['schema'],1);self.assertEqual(len(result.json['works']),1)

    def test_major_works_discovery_excludes_fragments_and_unselected_articles(self):
        for title in ['对报告的批语','和记者的谈话','读书批注','给某人的信','普鲁士银行问题']:
            self.assertFalse(self.timeline.save(self.body|{'title':title,'origin':'discovery'},automatic=True))
        self.assertTrue(self.timeline.save(self.body|{'origin':'guide'},automatic=True))
        self.assertEqual(len(self.timeline.all()),1)
        for title in ['对报告的批语','和记者的谈话','读书批注']:
            self.assertEqual(self.client.post('/api/timeline/works',json=self.body|{'title':title}).status_code,400)

    def test_scope_migration_archives_old_drafts_and_preserves_manual_major_work(self):
        import json
        from timeline import Timeline
        self.timeline.save(self.body)
        self.timeline.save(self.body|{'title':'新增的重要论著'})
        with self.timeline.db() as c:
            for ident,title in [('old1','对报告的批语'),('old2','普鲁士银行问题')]:
                item=self.body|{'id':ident,'title':title,'origin':'discovery'}
                c.execute('INSERT INTO works VALUES(?,?,1)',(ident,json.dumps(item,ensure_ascii=False)))
        updated=Timeline(self.lib)
        self.assertEqual({x['title'] for x in updated.all()},{'国家与革命','新增的重要论著'})
        with updated.db() as c:self.assertEqual(c.execute('SELECT count(*) FROM excluded_works').fetchone()[0],2)
        again=Timeline(self.lib)
        self.assertEqual(len(again.all()),2)

    def test_suggest_never_changes_dates_or_saves_without_review(self):
        answer='{"background":"背景","purpose":"目的","content":"内容","significance":"当前摘录未说明","written":"9999年"}'
        with patch.object(self.app.extensions['local_ai'],'ask',return_value=answer):
            r=self.client.post('/api/timeline/suggest',json=self.body)
        self.assertEqual(r.status_code,200);self.assertNotIn('written',r.json['fields']);self.assertEqual(self.timeline.all(),[])

    def test_definition_quotes_source_without_model_invention(self):
        from definition_answers import definition_answer
        sources=[dict(title='资本论',id=self.doc['id'],page=1,excerpt='这个剩余价值就是产品价值超过消耗掉的产品形成要素即生产资料和劳动力的价值而形成的余额。')]
        answer=definition_answer('如何理解剩余价值？',sources)
        self.assertIn('生产资料和劳动力',answer['answer']);self.assertFalse(answer['generated'])
        self.assertIsNone(definition_answer('剩余价值和利润有什么区别？',sources))

if __name__=='__main__':unittest.main()
