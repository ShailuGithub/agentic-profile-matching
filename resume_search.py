"""RAG search over resumes: meaning (embeddings) + exact words (BM25), ranked per candidate."""
from __future__ import annotations

import re
from pathlib import Path

import fs_tools

DB_DIR = Path(__file__).parent / "chroma_db"
COLLECTION = "resumes"
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
SECTIONS = ("SUMMARY", "SKILLS", "EXPERIENCE", "EDUCATION")
RRF_K = 60  # standard constant for reciprocal rank fusion


def parse_resume(filename: str, text: str) -> dict:
    """Split one resume into its profile fields and sections."""
    lines = [line.strip() for line in text.splitlines()]
    years = re.search(r"Total experience:\s*(\d+)", text)
    sections: dict[str, list[str]] = {}
    current = None
    for line in lines:
        if line in SECTIONS:
            current = line
            sections[current] = []
        elif current:
            sections[current].append(line)
    sections = {name: "\n".join(body).strip() for name, body in sections.items()}
    return {
        "id": Path(filename).stem.split("_")[0],
        "file": filename,
        "name": lines[0],
        "title": lines[1],
        "years": int(years.group(1)) if years else 0,
        "skills": [s.strip() for s in sections.get("SKILLS", "").split(",") if s.strip()],
        "sections": sections,
    }


def load_resumes(directory: str = "resumes") -> dict[str, dict]:
    """Read every resume through the Module 4 file tools."""
    files = fs_tools.list_files(directory)
    if isinstance(files, dict):
        raise FileNotFoundError(files["error"])
    profiles = {}
    for entry in files:
        result = fs_tools.read_file(entry["path"])
        if not result["success"]:
            raise ValueError(f"{entry['name']}: {result['error']}")
        profile = parse_resume(entry["name"], result["content"])
        profiles[profile["id"]] = profile
    return profiles


def build_chunks(profiles: dict[str, dict]) -> list[dict]:
    return [{"id": f"{p['id']}:{section}", "candidate_id": p["id"],
             "text": f"{p['title']} - {section}\n{body}"}
            for p in profiles.values() for section, body in p["sections"].items() if body]


def tokenize(text: str) -> list[str]:
    # Keeps c#, c++, .net and node.js as single words.
    return [w.rstrip(".") for w in re.findall(r"\.?[a-z0-9]+(?:\.[a-z0-9]+)*[#+]*", text.lower())]


class ResumeSearch:
    def __init__(self, profiles: dict[str, dict] | None = None, collection=None, embedder=None):
        from rank_bm25 import BM25Okapi

        self.profiles = profiles if profiles is not None else load_resumes()
        self.chunks = build_chunks(self.profiles)
        self.embedder = embedder or self._default_embedder()
        self.collection = collection if collection is not None else self._default_collection()
        self.bm25 = BM25Okapi([tokenize(c["text"]) for c in self.chunks])
        self._index()

    @staticmethod
    def _default_embedder():
        from sentence_transformers import SentenceTransformer

        return SentenceTransformer(EMBEDDING_MODEL)

    @staticmethod
    def _default_collection():
        import chromadb

        client = chromadb.PersistentClient(path=str(DB_DIR))
        return client.get_or_create_collection(
            COLLECTION, embedding_function=None, metadata={"hnsw:space": "cosine"})

    def _index(self) -> None:
        """Embed only what is new or changed, and drop chunks of removed resumes."""
        stored = self.collection.get(include=["documents"])
        known = dict(zip(stored["ids"], stored["documents"]))
        stale = set(known) - {c["id"] for c in self.chunks}
        if stale:
            self.collection.delete(ids=list(stale))
        changed = [c for c in self.chunks if known.get(c["id"]) != c["text"]]
        if changed:
            texts = [c["text"] for c in changed]
            self.collection.upsert(
                ids=[c["id"] for c in changed], documents=texts,
                embeddings=self.embedder.encode(texts, normalize_embeddings=True).tolist(),
                metadatas=[{"candidate_id": c["candidate_id"]} for c in changed])

    def _semantic_ranking(self, query: str) -> list[str]:
        vector = self.embedder.encode([query], normalize_embeddings=True).tolist()
        found = self.collection.query(query_embeddings=vector, n_results=len(self.chunks))
        return _unique(chunk_id.split(":")[0] for chunk_id in found["ids"][0])

    def _keyword_ranking(self, query: str) -> list[str]:
        scores = self.bm25.get_scores(tokenize(query))
        order = sorted(range(len(self.chunks)), key=lambda i: scores[i], reverse=True)
        return _unique(self.chunks[i]["candidate_id"] for i in order if scores[i] > 0)

    def search(self, query: str, top_k: int = 10, min_years: int = 0) -> list[dict]:
        """Best candidates for a query. Experience is a hard filter, not a score."""
        fused: dict[str, float] = {}
        for ranking in (self._semantic_ranking(query), self._keyword_ranking(query)):
            eligible = [c for c in ranking if self.profiles[c]["years"] >= min_years]
            for rank, candidate_id in enumerate(eligible, start=1):
                fused[candidate_id] = fused.get(candidate_id, 0.0) + 1 / (RRF_K + rank)
        best = sorted(fused, key=lambda c: (-fused[c], c))[:top_k]
        return [{**{k: self.profiles[c][k] for k in ("id", "name", "title", "years", "skills", "file")},
                 "score": round(fused[c], 5)} for c in best]


def _unique(items) -> list:
    return list(dict.fromkeys(items))


if __name__ == "__main__":
    for hit in ResumeSearch().search("React developer", top_k=10, min_years=3):
        print(f"{hit['id']}  {hit['name']:<20} {hit['years']:>2} yrs  {', '.join(hit['skills'])}")
