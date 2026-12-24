from langchain_core.documents import Document
from typing import List
from langchain_community.retrievers import BM25Retriever

'''
BM25 usage:
 vector_db  = VectorDB()
 documents = vector_db.get_documents()
 BM25_search = BM25KeywordSearch(documents)
'''


import copy

class BM25KeywordSearch:
    def __init__(self, documents: List[Document], k: int = 40):
        # Copy docs so other retrievers (e.g. Vector) are not mutated;
        # only BM25 receives the extra OCR context.
        enriched_docs = []
        for doc in documents:
            new_doc = copy.copy(doc) # Shallow copy is enough to change page_content without touching meta
            ocr_text = doc.metadata.get("ocr_content")
            if ocr_text:
                # Merge OCR content into text so BM25 can match slide terms
                new_doc.page_content = f"{doc.page_content}\n[OCR Context]: {ocr_text}"
            enriched_docs.append(new_doc)

        self.retriever = BM25Retriever.from_documents(enriched_docs, k=k)

    def get_retriever(self):
        return self.retriever
