"""Recover missing PDF Unicode maps using an exact installed font face.

Several historical newspapers use Identity CIDs equal to SimHei/SimSun glyph
IDs. PyMuPDF's text trace preserves these IDs even when normal extraction emits
unrelated Unicode characters. Unknown faces are left for OCR, never guessed.
"""
import os
import re
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=12)
def font_map(name):
    from fontTools.ttLib import TTFont
    faces = {
        'SimHei': ('simhei.ttf', 0),
        'SimSun': ('simsun.ttc', 0),
        'NSimSun': ('simsun.ttc', 1),
        'FangSong': ('simfang.ttf', 0),
        'KaiTi': ('simkai.ttf', 0),
    }
    filename, face = faces.get(name, ('', 0))
    path = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts' / filename
    if not filename or not path.is_file():
        return {}
    with TTFont(path, fontNumber=face) as font:
        cmap = font.getBestCmap() or {}
        return {font.getGlyphID(glyph): chr(code) for code, glyph in cmap.items()}


def extract_page(page):
    spans = page.get_texttrace()
    total = sum(len(s['chars']) for s in spans)
    missing = sum(code == 65533 for s in spans for code, *_ in s['chars'])
    if not missing:
        # Content stream order usually preserves newspaper article columns better
        # than globally sorting every line by Y then X.
        text = page.get_text(sort=False)
        return text.strip().replace('\x00', ''), False
    chunks, unresolved = [], 0
    for span in spans:
        mapping = font_map(span['font'].split('+')[-1])
        chars = []
        for code, glyph, *_ in span['chars']:
            if code == 65533:
                char = mapping.get(glyph)
                if char is None:
                    char = '�'
                    unresolved += 1
            else:
                char = chr(code) if code >= 32 or code in (9, 10, 13) else ''
            chars.append(char)
        text = ''.join(chars).strip()
        if text:
            chunks.append(text)
    text = '\n'.join(chunks)
    text = re.sub(r'(?<=[\u3400-\u9fff])[^\S\n]+(?=[\u3400-\u9fff])', '', text)
    return text, unresolved > max(8, total * .02)
