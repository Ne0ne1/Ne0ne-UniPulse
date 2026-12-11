"""Local RAG over ChSU demo regulations & institutional memory (past resolved incidents)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from backend.core.embeddings import rank_texts
from backend.core.schemas import RagSource

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data"


class LocalKnowledgeBase:
    def __init__(self, kb_path: Optional[Path] = None) -> None:
        data_dir = Path(os.getenv("DATA_DIR", str(DEFAULT_DATA_DIR)))
        self.kb_path = kb_path or (data_dir / "kb_regulations.json")
        self._docs: list[dict] = []
        self._load()

    def _load(self) -> None:
        if self.kb_path.exists():
            self._docs = json.loads(self.kb_path.read_text(encoding="utf-8"))
        else:
            self._docs = []

    def search(
        self,
        query: str,
        category: Optional[str] = None,
        top_k: int = 2,
        min_score: float = 0.12,
    ) -> list[RagSource]:
        if not self._docs:
            return []
        corpus = [f"{d.get('title', '')}. {d.get('text', '')}" for d in self._docs]
        scores = rank_texts(query, corpus)

        ranked: list[tuple[float, dict]] = []
        for doc, base_score in zip(self._docs, scores):
            score = base_score
            if category and doc.get("category") == category:
                score = min(1.0, score + 0.18)
            if score >= min_score:
                ranked.append((score, doc))

        ranked.sort(key=lambda x: x[0], reverse=True)
        out: list[RagSource] = []
        for score, doc in ranked[:top_k]:
            text = doc.get("text", "")
            snippet = text[:220] + ("…" if len(text) > 220 else "")
            out.append(
                RagSource(
                    doc_id=doc["doc_id"],
                    title=doc["title"],
                    snippet=snippet,
                    source_type=doc.get("source_type", "regulation"),
                    score=round(float(score), 3),
                    source_url=str(doc.get("source_url", "")),
                    is_demo=bool(doc.get("is_demo", True)),
                )
            )
        return out


_KB_SINGLETON: Optional[LocalKnowledgeBase] = None


def get_kb() -> LocalKnowledgeBase:
    global _KB_SINGLETON
    if _KB_SINGLETON is None:
        _KB_SINGLETON = LocalKnowledgeBase()
    return _KB_SINGLETON
