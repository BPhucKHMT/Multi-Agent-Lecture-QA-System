from langchain_classic.retrievers import EnsembleRetriever

'''
Ensemble retriever usage:
 vector_db  = VectorDB()
 documents = vector_db.get_documents()
 BM25_search = BM25KeywordSearch(documents)

 keyword_retriever = BM25_search.get_retriever()
 vector_retriever = vector_db.get_retriever()

 ==> hybrid_search = HybridSearch(vector_retriever, keyword_retriever)

'''


class HybridSearch:
    def __init__(self,
                 vector_retriever,
                 keyword_retriever,
                 k=40):
        self.retriever = EnsembleRetriever(
            retrievers=[vector_retriever, keyword_retriever],
            weights=[0.5, 0.5],  # adjust weights as needed,
            k=k
        )

    def get_retriever(self):
        return self.retriever