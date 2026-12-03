"""Local PDF catalogue, incremental page index and offline OCR."""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import io
import json
import logging
import re
import sqlite3
import threading
import time
import unicodedata
import zipfile
from pathlib import Path

import pymupdf as fitz
from pdf_text import extract_page
from categories import category_values, classify

LOG = logging.getLogger(__name__)


def normalize(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value).casefold())


class Library:
    def __init__(self, root, data):
        self.root, self.data = Path(root).resolve(), Path(data).resolve()
        self.data.mkdir(parents=True, exist_ok=True)
        self.database = self.data / "library.sqlite3"
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.scan_requested = True
        self.state = {"phase": "starting", "current": "", "error": "", "scanned": 0}
        self.ocr_engine = None
        self.thread = None
        with self.db() as c:
            c.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS documents(
                    id TEXT PRIMARY KEY, source TEXT NOT NULL, member TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL, path TEXT NOT NULL, category TEXT NOT NULL, year TEXT NOT NULL,
                    date TEXT NOT NULL, signature TEXT NOT NULL, stamp TEXT NOT NULL,
                    present INTEGER NOT NULL DEFAULT 1, status TEXT NOT NULL DEFAULT 'pending',
                    pages INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '',
                    priority INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS doc_status ON documents(present,status,priority);
                CREATE TABLE IF NOT EXISTS pages(
                    id INTEGER PRIMARY KEY, doc_id TEXT NOT NULL, number INTEGER NOT NULL,
                    text TEXT NOT NULL DEFAULT '', normalized TEXT NOT NULL DEFAULT '',
                    method TEXT NOT NULL, error TEXT NOT NULL DEFAULT '', UNIQUE(doc_id,number)
                );
                CREATE INDEX IF NOT EXISTS pages_doc ON pages(doc_id,number);
                CREATE INDEX IF NOT EXISTS pages_method ON pages(method,doc_id);
                CREATE VIRTUAL TABLE IF NOT EXISTS page_fts USING fts5(
                    normalized, content='pages', content_rowid='id', tokenize='trigram'
                );
                CREATE TRIGGER IF NOT EXISTS pages_ai AFTER INSERT ON pages BEGIN
                    INSERT INTO page_fts(rowid,normalized) VALUES(new.id,new.normalized);
                END;
                CREATE TRIGGER IF NOT EXISTS pages_ad AFTER DELETE ON pages BEGIN
                    INSERT INTO page_fts(page_fts,rowid,normalized) VALUES('delete',old.id,old.normalized);
                END;
                CREATE TRIGGER IF NOT EXISTS pages_au AFTER UPDATE OF normalized ON pages BEGIN
                    INSERT INTO page_fts(page_fts,rowid,normalized) VALUES('delete',old.id,old.normalized);
                    INSERT INTO page_fts(rowid,normalized) VALUES(new.id,new.normalized);
                END;
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                INSERT OR IGNORE INTO settings VALUES('paused','false');
                INSERT OR IGNORE INTO settings VALUES('ocr','true');
                CREATE TABLE IF NOT EXISTS bookmarks(
                    doc_id TEXT NOT NULL, page INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '',
                    created TEXT NOT NULL, PRIMARY KEY(doc_id,page)
                );
            ''')
            c.execute("UPDATE documents SET status='pending' WHERE status='indexing'")
            c.execute("UPDATE documents SET status='ocr_pending' WHERE status='ocr_running'")

    @contextlib.contextmanager
    def db(self):
        c = sqlite3.connect(self.database, timeout=30)
        c.row_factory = sqlite3.Row
        c.create_function('normalize', 1, normalize, deterministic=True)
        try:
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def settings(self):
        with self.db() as c:
            return {r['key']: json.loads(r['value']) for r in c.execute('SELECT * FROM settings')}

    def setting(self, key, value):
        if key not in ('paused', 'ocr') or not isinstance(value, bool):
            raise ValueError('无效的设置')
        with self.db() as c:
            c.execute('UPDATE settings SET value=? WHERE key=?', (json.dumps(value), key))
        self.wake.set()

    def start(self):
        if not self.thread:
            self.thread = threading.Thread(target=self.worker, daemon=True, name='library-index')
            self.thread.start()

    def scan(self):
        self.state.update(phase='cataloguing', current='正在扫描文件和压缩包', scanned=0, error='')
        stamp = str(time.time_ns())
        errors = []
        loose_keys = set()
        records = []
        with self.db() as c:
            previous = {r['id']: r['signature'] for r in c.execute('SELECT id,signature FROM documents')}

        def flush():
            if not records:
                return
            with self.db() as c:
                for record in records:
                    ident, signature = record[0], record[8]
                    if ident in previous and previous[ident] != signature:
                        c.execute('DELETE FROM pages WHERE doc_id=?', (ident,))
                        c.execute("UPDATE documents SET status='pending',pages=0,error='' WHERE id=?", (ident,))
                c.executemany('''INSERT INTO documents(id,source,member,title,path,category,year,date,signature,stamp,priority)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                    source=excluded.source,member=excluded.member,title=excluded.title,path=excluded.path,
                    category=excluded.category,year=excluded.year,date=excluded.date,
                    signature=excluded.signature,stamp=excluded.stamp,present=1''', records)
            records.clear()

        def add(source, member, virtual, signature):
            relative = source.relative_to(self.root).as_posix()
            ident = hashlib.sha256((relative + '::' + member).encode('utf-8')).hexdigest()[:24]
            name = Path(virtual).name
            date = ''
            match = re.match(r'(\d{4})(\d{2})(\d{2})', name)
            if match:
                try:
                    date = dt.date(*map(int, match.groups())).isoformat()
                except ValueError:
                    pass
            year = date[:4]
            if not year:
                y = re.search(r'(?:^|/)((?:19|20)\d{2})(?:/|\.zip)', relative)
                year = y[1] if y else ''
            category = classify(relative, member)
            title = ('人民日报 · ' + date + (' · ' + Path(name).stem[8:] if len(Path(name).stem) > 8 else '')) if date and category == '人民日报' else Path(name).stem
            display = relative + (' / ' + member if member else '')
            records.append((ident, relative, member, title, display, category, year, date, signature, stamp, 10 if not member else 0))
            if len(records) >= 250:
                flush()
            self.state['scanned'] += 1

        for source in sorted(self.root.rglob('*.pdf')):
            if self.data.parent in source.parents:
                continue
            relative = source.relative_to(self.root).as_posix()
            loose_keys.add(relative.casefold())
            s = source.stat()
            add(source, '', relative, f'{s.st_size}:{s.st_mtime_ns}')
        for source in sorted(self.root.rglob('*.zip')):
            if self.data.parent in source.parents:
                continue
            self.state['current'] = source.name
            try:
                s = source.stat()
                with zipfile.ZipFile(source) as z:
                    for info in z.infolist():
                        member = info.filename
                        if info.is_dir() or not member.lower().endswith('.pdf'):
                            continue
                        virtual = member.replace('\\', '/').lstrip('/')
                        if not virtual.startswith(source.stem + '/'):
                            virtual = source.stem + '/' + virtual
                        key = (source.parent.relative_to(self.root).as_posix() + '/' + virtual).lstrip('./')
                        if key.casefold() in loose_keys:
                            continue
                        add(source, member, member, f'{s.st_size}:{s.st_mtime_ns}:{info.CRC}:{info.file_size}')
            except Exception as e:
                errors.append(source.name + ': ' + str(e))
                LOG.exception('Archive inventory failed: %s', source)
                # Preserve earlier records when an archive is temporarily unreadable.
                with self.db() as c:
                    c.execute('UPDATE documents SET stamp=? WHERE source=?', (stamp, source.relative_to(self.root).as_posix()))
        flush()
        with self.db() as c:
            c.execute('UPDATE documents SET present=0 WHERE stamp<>?', (stamp,))
        self.state.update(error='；'.join(errors), current='')

    def document(self, ident):
        with self.db() as c:
            row = c.execute('SELECT * FROM documents WHERE id=? AND present=1', (ident,)).fetchone()
        if not row:
            raise ValueError('资料不存在或已移走')
        return dict(row)

    def open_pdf(self, doc):
        path = (self.root / doc['source']).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError('无效的文件路径')
        if doc['member']:
            with zipfile.ZipFile(path) as z:
                return fitz.open(stream=z.read(doc['member']), filetype='pdf')
        return fitz.open(path)

    def extract(self, doc):
        self.state.update(phase='extracting', current=doc['title'])
        with self.db() as c:
            c.execute("UPDATE documents SET status='indexing' WHERE id=?", (doc['id'],))
        records = []
        with self.lock, self.open_pdf(doc) as pdf:
            if pdf.needs_pass:
                raise ValueError('PDF 有密码，无法读取')
            for n, page in enumerate(pdf, 1):
                text, damaged = extract_page(page)
                compact = normalize(text)
                # Very short text on an image page is usually just a watermark.
                scan = damaged or (len(compact) < 30 and bool(page.get_images()))
                records.append((doc['id'], n, text, compact, 'pending' if scan else 'text'))
        with self.db() as c:
            c.execute('DELETE FROM pages WHERE doc_id=?', (doc['id'],))
            c.executemany('INSERT INTO pages(doc_id,number,text,normalized,method) VALUES(?,?,?,?,?)', records)
            c.execute('UPDATE documents SET pages=?,status=?,error=? WHERE id=?',
                      (len(records), 'ocr_pending' if any(r[-1] == 'pending' for r in records) else 'ready', '', doc['id']))

    def ocr_page(self, doc, number):
        self.state.update(phase='ocr', current=f"{doc['title']} · 第 {number} 页")
        if self.ocr_engine is None:
            from rapidocr_onnxruntime import RapidOCR
            self.ocr_engine = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1, det_limit_side_len=2400)
        import numpy as np
        with self.lock, self.open_pdf(doc) as pdf:
            page = pdf[number - 1]
            scale = min(2.5, 3200 / max(page.rect.width, page.rect.height))
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, colorspace=fitz.csRGB)
            pixels = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
            image = pixels[:, :, ::-1].copy()
        result, _ = self.ocr_engine(image)
        text = '\n'.join(row[1] for row in (result or []))
        with self.db() as c:
            c.execute("UPDATE pages SET text=?,normalized=?,method='ocr',error='' WHERE doc_id=? AND number=?",
                      (text, normalize(text), doc['id'], number))
            left = c.execute("SELECT 1 FROM pages WHERE doc_id=? AND method='pending' LIMIT 1", (doc['id'],)).fetchone()
            if not left:
                c.execute("UPDATE documents SET status='ready' WHERE id=?", (doc['id'],))

    def worker(self):
        turn = 0
        while True:
            try:
                if self.scan_requested:
                    self.scan_requested = False
                    self.scan()
                cfg = self.settings()
                if cfg['paused']:
                    self.state.update(phase='paused', current='')
                    self.wake.wait(2)
                    self.wake.clear()
                    continue
                with self.db() as c:
                    pending = c.execute("SELECT * FROM documents WHERE present=1 AND status='pending' ORDER BY priority DESC, member<>'', path LIMIT 1").fetchone()
                    ocr = c.execute("SELECT d.*,p.number FROM documents d JOIN pages p ON d.id=p.doc_id WHERE d.present=1 AND p.method='pending' ORDER BY d.priority DESC,d.path,p.number LIMIT 1").fetchone() if cfg['ocr'] else None
                if pending and (turn % 50 != 49 or not ocr):
                    doc = dict(pending)
                    try:
                        self.extract(doc)
                    except Exception as e:
                        LOG.exception('PDF extraction failed')
                        with self.db() as c:
                            c.execute("UPDATE documents SET status='error',error=? WHERE id=?", (str(e), doc['id']))
                elif ocr:
                    doc = dict(ocr)
                    try:
                        self.ocr_page(doc, doc['number'])
                    except Exception as e:
                        LOG.exception('OCR failed')
                        with self.db() as c:
                            c.execute("UPDATE pages SET method='ocr_error',error=? WHERE doc_id=? AND number=?", (str(e), doc['id'], doc['number']))
                            left = c.execute("SELECT 1 FROM pages WHERE doc_id=? AND method='pending'", (doc['id'],)).fetchone()
                            if not left:
                                c.execute("UPDATE documents SET status='partial',error='部分页面识别失败，可重试' WHERE id=?", (doc['id'],))
                        self.state['error'] = '文字识别失败：' + str(e)
                else:
                    self.state.update(phase='idle', current='')
                    self.wake.wait(3)
                    self.wake.clear()
                turn += 1
            except Exception as e:
                LOG.exception('Index worker failed')
                self.state.update(phase='error', error=str(e))
                self.wake.wait(5)
                self.wake.clear()

    def stats(self):
        with self.db() as c:
            statuses = dict(c.execute('SELECT status,count(*) FROM documents WHERE present=1 GROUP BY status').fetchall())
            # Read the small covering index, not every page's large text payload.
            methods = dict(c.execute('SELECT p.method,count(*) FROM pages p INDEXED BY pages_method WHERE p.doc_id IN (SELECT id FROM documents WHERE present=1) GROUP BY p.method').fetchall())
            years = [r[0] for r in c.execute("SELECT DISTINCT year FROM documents WHERE present=1 AND year<>'' ORDER BY year")]
            count = c.execute('SELECT count(*) FROM bookmarks').fetchone()[0]
        return dict(self.state, statuses=statuses, methods=methods, total=sum(statuses.values()),
                    indexed_pages=methods.get('text', 0) + methods.get('ocr', 0),
                    pending_pages=methods.get('pending', 0), years=years, bookmarks=count, settings=self.settings())

    def prioritize(self, ident, retry=False):
        self.document(ident)
        with self.db() as c:
            c.execute('UPDATE documents SET priority=? WHERE id=?', (int(time.time()), ident))
            if retry:
                c.execute("UPDATE pages SET method='pending',error='' WHERE doc_id=? AND method='ocr_error'", (ident,))
                c.execute("UPDATE documents SET status=CASE WHEN status='error' THEN 'pending' WHEN status='partial' THEN 'ocr_pending' ELSE status END,error='' WHERE id=?", (ident,))
        self.wake.set()

    def search(self, args):
        q = str(args.get('q', '')).strip()[:300]
        terms = list(dict.fromkeys(normalize(t) for t in q.split() if normalize(t)))[:12]
        mode = 'any' if args.get('mode') == 'any' else 'all'
        kind = args.get('kind', 'content')
        offset = max(0, min(int(args.get('offset', 0)), 1000000))
        limit = 24
        where, values = ['d.present=1'], []
        for key in ('year',):
            if args.get(key):
                where.append(f'd.{key}=?')
                values.append(args[key])
        if args.get('category'):
            categories = category_values(args['category'])
            where.append('d.category IN (' + ','.join('?' for _ in categories) + ')')
            values.extend(categories)
        if args.get('doc'):
            where.append('d.id=?')
            values.append(args['doc'])
        joiner = ' OR ' if mode == 'any' else ' AND '
        with self.db() as c:
            if kind == 'files' or not terms:
                if terms:
                    where.append('(' + joiner.join('instr(d.path,?)>0 OR instr(d.title,?)>0' for _ in terms) + ')')
                    # Group each term so AND/OR has its intended precedence.
                    where[-1] = '(' + joiner.join('(instr(normalize(d.path),?)>0 OR instr(normalize(d.title),?)>0)' for _ in terms) + ')'
                    for term in terms:
                        values.extend([term, term])
                if args.get('status'):
                    where.append('d.status=?')
                    values.append(args['status'])
                clause = ' AND '.join(where)
                total = c.execute('SELECT count(*) FROM documents d WHERE ' + clause, values).fetchone()[0]
                rows = c.execute('SELECT d.* FROM documents d WHERE ' + clause + " ORDER BY d.member<>'',d.path LIMIT ? OFFSET ?", values + [limit, offset]).fetchall()
                return dict(kind='files', total=total, offset=offset, limit=limit, terms=terms, items=[dict(r) for r in rows])
            long = [t for t in terms if len(t) >= 3]
            if long and (mode == 'all' or len(long) == len(terms)):
                query = (' OR ' if mode == 'any' else ' AND ').join('"' + t.replace('"', '""') + '"' for t in long)
                where.append('p.id IN (SELECT rowid FROM page_fts WHERE page_fts MATCH ?)')
                values.append(query)
            where.append('(' + joiner.join('instr(p.normalized,?)>0' for _ in terms) + ')')
            values.extend(terms)
            clause = ' AND '.join(where)
            source = ' FROM pages p JOIN documents d ON p.doc_id=d.id WHERE ' + clause
            total = c.execute('SELECT count(*)' + source, values).fetchone()[0]
            rows = c.execute('SELECT d.id,d.title,d.path,d.year,d.category,d.pages,d.status,p.number,p.normalized,p.method' + source + ' ORDER BY d.date,d.path,p.number LIMIT ? OFFSET ?', values + [limit, offset]).fetchall()
            items = []
            for r in rows:
                item = dict(r)
                content = item.pop('normalized')
                positions = [content.find(t) for t in terms if t in content]
                start = max(0, min(positions, default=0) - 75)
                item['snippet'] = ('…' if start else '') + content[start:start+270] + ('…' if start+270 < len(content) else '')
                items.append(item)
        return dict(kind='content', total=total, offset=offset, limit=limit, terms=terms, items=items)
