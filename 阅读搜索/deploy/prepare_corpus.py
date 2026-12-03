"""Stage only the selected non-newspaper PDFs, timeline, and local model."""
import json
import hashlib
import shutil
import sqlite3
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
SOURCE = APP.parent
DEPLOY = Path(__file__).resolve().parent
LIBRARY = DEPLOY / 'library'
STATE = DEPLOY / 'state'
COLLECTIONS = ('列宁全集', '马恩全集', '毛泽东著作与年谱', '中共党史')
MODEL_NAME = 'Qwen2.5-1.5B-Instruct-Q3_K_M.gguf'
MODEL_SIZE = 924_455_968


def main():
    files = []
    sources = [p for p in SOURCE.glob('*.pdf') if p.is_file()]
    for name in COLLECTIONS:
        folder = SOURCE / name
        if folder.is_dir():
            sources.extend(p for p in folder.rglob('*') if p.is_file() and p.suffix.lower() == '.pdf')
    sources.sort(key=lambda p: p.relative_to(SOURCE).as_posix().casefold())
    LIBRARY.mkdir(parents=True, exist_ok=True)
    total = 0
    for source in sources:
        relative = source.relative_to(SOURCE)
        target = LIBRARY / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        total += source.stat().st_size
        digest = hashlib.sha256()
        with target.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
        files.append({'path': relative.as_posix(), 'bytes': source.stat().st_size, 'sha256': digest.hexdigest()})
        if len(files) % 25 == 0:
            print(f'Prepared {len(files)} PDFs', flush=True)
    if not files:
        raise SystemExit('没有找到可准备的非报纸 PDF。')

    model_source = APP / 'data' / 'local-ai' / MODEL_NAME
    if not model_source.is_file() or model_source.stat().st_size != MODEL_SIZE:
        raise SystemExit(f'本地模型缺失或大小不符：{model_source}')
    local_ai = STATE / 'local-ai'
    local_ai.mkdir(parents=True, exist_ok=True)
    model_target = local_ai / MODEL_NAME
    if not model_target.exists():
        shutil.copy2(model_source, model_target)
    manifest_source = model_source.parent / 'manifest.json'
    if manifest_source.exists() and not (local_ai / 'manifest.json').exists():
        shutil.copy2(manifest_source, local_ai / 'manifest.json')

    timeline_source = APP / 'data' / 'timeline.sqlite3'
    timeline_target = STATE / 'timeline.sqlite3'
    if timeline_source.exists() and not timeline_target.exists():
        with sqlite3.connect(f'file:{timeline_source.as_posix()}?mode=ro', uri=True) as source_db:
            with sqlite3.connect(timeline_target) as target_db:
                source_db.backup(target_db)

    manifest = {'source': 'selected non-newspaper collections', 'pdf_count': len(files), 'pdf_bytes': total, 'files': files}
    (DEPLOY / 'corpus-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Prepared {len(files)} non-newspaper PDFs ({total / 1024**3:.2f} GiB). RMRB, old index, and OCR cache were excluded.')


if __name__ == '__main__':
    main()
