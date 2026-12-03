"""Use explicit definitions verbatim instead of asking a tiny model to rewrite them."""
import re
from ai_retrieval import CONCEPT_BOOKS
from library import normalize

def definition_answer(question,sources):
    if not re.search('如何理解|什么是|是什么|含义|定义|解释',question) or re.search('比较|区别|关系|为何|为什么',question):return None
    concepts=[t for t in CONCEPT_BOOKS if t in question]
    if len(concepts)!=1:return None
    concept=concepts[0]
    for i,source in enumerate(sources,1):
        text=normalize(source['excerpt'])
        match=re.search(r'[^。！？…]{0,25}'+re.escape(concept)+r'(?:就是|是指|指的是)[^。！？…]{15,260}[。！？]',text)
        if match:
            return dict(answer='原文对“'+concept+'”的直接说明是：\n\n“'+match[0]+'” ['+str(i)+']',sources=sources,
                        generated=False,response_kind='definition',time_evidence=[],retrieval={'scope':'经典著作原文定义'},
                        note='以上直接引用已检索原文，避免小模型改写时混淆概念。可展开来源阅读前后文；OCR与排版提取可能有误，请核对原页。')
    return None
