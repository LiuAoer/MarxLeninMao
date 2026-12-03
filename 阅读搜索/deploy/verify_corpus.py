"""Verify uploaded PDF copies against the generated SHA-256 manifest."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = (HERE / 'library').resolve()
MANIFEST = HERE / 'corpus-manifest.json'


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def main():
    manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
    files = manifest['files']
    total = 0
    for item in files:
        path = (ROOT / item['path']).resolve()
        if not path.is_relative_to(ROOT) or not path.is_file():
            raise SystemExit(f"Missing or invalid path: {item['path']}")
        if path.stat().st_size != item['bytes'] or digest(path) != item['sha256']:
            raise SystemExit(f"Size or SHA-256 mismatch: {item['path']}")
        total += item['bytes']
    if (ROOT / 'RMRB').exists():
        raise SystemExit('RMRB must not be included in the deployment library.')
    print(f"Verified {len(files)} PDFs ({total} bytes); no RMRB directory found.")


if __name__ == '__main__':
    main()
