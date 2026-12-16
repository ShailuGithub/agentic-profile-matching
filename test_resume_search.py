"""Search tests with a fake embedder, so they run without downloading a model."""
import uuid

import chromadb
import numpy as np

from resume_search import ResumeSearch, load_resumes, parse_resume, tokenize

SAMPLE = """Asha Rao
Frontend Developer
asha.rao@example.com
Total experience: 4 years

SKILLS
React, CSS

EXPERIENCE
- Built features.
"""


class FakeEmbedder:
    def encode(self, texts, normalize_embeddings=True):
        vectors = np.array([[tokenize(t).count("react") + 0.1, tokenize(t).count("java") + 0.1] for t in texts])
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def search_over(profiles):
    collection = chromadb.EphemeralClient().create_collection(
        uuid.uuid4().hex, embedding_function=None, metadata={"hnsw:space": "cosine"})
    return ResumeSearch(profiles, collection, FakeEmbedder())


def test_parse_resume():
    profile = parse_resume("c007_asha_rao.txt", SAMPLE)
    assert (profile["id"], profile["name"], profile["years"]) == ("c007", "Asha Rao", 4)
    assert profile["skills"] == ["React", "CSS"]


def test_tokenize_keeps_tech_names():
    assert tokenize("C#, .NET and Node.js.") == ["c#", ".net", "and", "node.js"]


def test_one_hundred_resumes_load():
    profiles = load_resumes()
    assert len(profiles) == 100
    assert profiles["c001"]["name"] == "John Mathew"


def test_search_respects_min_years_and_returns_each_candidate_once():
    hits = search_over(load_resumes()).search("React", top_k=10, min_years=5)
    assert len(hits) == 10 == len({h["id"] for h in hits})
    assert all(h["years"] >= 5 for h in hits)
    # "React Native" also matches the word; exact must-have checks belong to the ranking step.
    assert all(any(s.startswith("React") for s in h["skills"]) for h in hits)
