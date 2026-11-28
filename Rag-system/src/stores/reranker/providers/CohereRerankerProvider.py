import logging
from typing import List

import cohere

from ..RerankerInterface import RerankerInterface


class CohereRerankerProvider(RerankerInterface):

    def __init__(self, api_key: str, default_model_id: str = "rerank-v5.0-fast",
                 max_chars_per_doc: int = 2000, timeout: float = 30.0):
        self.logger = logging.getLogger("CohereRerankerProvider")
        self.max_chars = max_chars_per_doc
        self.model_id = None
        self.client = cohere.Client(api_key=api_key, timeout=timeout) if api_key else None
        self.set_model(default_model_id)

    def set_model(self, model_id: str):
        self.model_id = model_id

    def rerank(self, query: str, documents: List, top_k: int = 5):
        if not documents:
            return []
        if not self.client:
            self.logger.error("Cohere client was not initialized (missing COHERE_API_KEY)")
            return documents[:top_k]
        try:
            response = self.client.rerank(
                model=self.model_id,
                query=query,
                documents=[d.text[: self.max_chars] for d in documents],
                top_n=min(top_k, len(documents)),
            )
            ranked = []
            for r in response.results:
                doc = documents[r.index]
                doc.rerank_score = float(r.relevance_score)
                ranked.append(doc)
            return ranked
        except Exception as e:
            self.logger.error(f"Cohere rerank failed: {e}")
            return documents[:top_k]