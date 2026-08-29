import re

from dotenv import load_dotenv
load_dotenv()

import voyageai
from langchain_core.vectorstores import InMemoryVectorStore
from rank_bm25 import BM25Okapi

# max_retries lets the SDK retry rate-limit (429), service-unavailable, and
# timeout errors with exponential backoff + jitter; it defaults to 0 (no retry).
voyage_client = voyageai.Client(max_retries=5)


def embed(texts, input_type="document", model="voyage-3.5-lite"):
    """Return a list of embedding vectors for the given text(s) via Voyage AI.

    `input_type` is "document" when embedding corpus chunks, "query" when
    embedding a search query, or None for no task prefix.
    """
    if isinstance(texts, str):
        texts = [texts]
    result = voyage_client.embed(texts, model=model, input_type=input_type)
    return result.embeddings


def chunk_by_sections(text, heading_prefix="## "):
    """Split text into chunks, starting a new chunk at each top-level heading line.

    Lines before the first heading become a leading preamble chunk. Subheadings
    (e.g. "### ") stay inside their parent section. Empty chunks are dropped.
    """
    chunks = []
    current = []

    for line in text.splitlines():
        if line.startswith(heading_prefix) and current:
            chunks.append("\n".join(current).strip())
            current = [line]
        else:
            current.append(line)

    if current:
        chunks.append("\n".join(current).strip())

    return [chunk for chunk in chunks if chunk]


def tokenize(text):
    """Split text into lowercased alphanumeric word tokens for lexical matching.

    Deliberately minimal: no stemming, no stopword removal. The same tokenizer
    must run over the corpus and the query so their terms line up.
    """
    return re.findall(r"\w+", text.lower())


def build_bm25_index(chunks):
    """Build a BM25 Okapi lexical index over the corpus chunks.

    BM25Okapi precomputes each term's IDF, the per-document term frequencies,
    and the average document length at construction time, so scoring a query
    against it later is cheap.
    """
    return BM25Okapi([tokenize(chunk) for chunk in chunks])


def bm25_rank(bm25_index, query):
    """Return every chunk index ordered by descending BM25 lexical score.

    This is the lexical counterpart to a dense vector similarity search: it
    ranks the whole corpus by exact term overlap (weighted by term rarity and
    document length) rather than by embedding proximity. A full ranking is
    returned, not a top-k, because Reciprocal Rank Fusion needs a rank position
    for every chunk.
    """
    scores = bm25_index.get_scores(tokenize(query))
    return sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)


def semantic_rank(query_embedding):
    """Return every chunk index ordered by descending Voyage cosine similarity.

    The main flow below only pulls the top 2 semantic hits; fusion needs a rank
    position for every chunk, so ask the store for as many hits as it holds and
    read back their integer ids.
    """
    hits = index.similarity_search_with_score_by_vector(
        query_embedding, k=len(index.store)
    )
    return [int(doc.id) for doc, _score in hits]


def reciprocal_rank_fusion(rankings, k=60):
    """Fuse several ranked lists of chunk indices into one combined ranking.

    Each ranking contributes 1 / (k + rank) to a chunk's fused score, where
    rank is 0-based. The constant k (60, from the original RRF paper) damps the
    weight of the very top positions so no single ranker dominates. Returns
    chunk indices ordered by descending fused score.
    """
    fused = {}
    for ranking in rankings:
        for rank, idx in enumerate(ranking):
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (k + rank)
    return sorted(fused, key=fused.get, reverse=True)


with open("assets/distributed-systems.md", "r") as f:
    content = f.read()

chunks = chunk_by_sections(content)
print(f"Number of chunks: {len(chunks)}")

# InMemoryVectorStore normally embeds text itself; we pass embedding=None
# because we insert precomputed Voyage vectors straight into its .store dict.
index = InMemoryVectorStore(embedding=None)

# One batched Voyage call for all chunks (order is preserved).
chunk_embeddings = embed(chunks, input_type="document")

for i, (chunk, vector) in enumerate(zip(chunks, chunk_embeddings)):
    index.store[str(i)] = {
        "id": str(i),
        "vector": vector,
        "text": chunk,
        "metadata": {},
    }
    preview = chunk[:60].replace("\n", " ")
    print(f"[{i}] {preview!r} -> {vector[:3]}")

print(f"Indexed {len(index.store)} chunks in the vector store")

# The store was built with embedding=None, so similarity_search() (which would
# embed the query itself) can't be used. Embed the query with Voyage and search
# by vector instead.
query = "Why is database sharding important?"
query_embedding = embed(query, input_type="query")[0]
results = index.similarity_search_by_vector(query_embedding, k=2)

print(f"\nQuery: {query!r}")
for rank, doc in enumerate(results, start=1):
    print(f"\n--- Result {rank} ---")
    print(doc.page_content[:200])

# --- Hybrid retrieval: fuse the Voyage semantic ranking with a BM25 lexical one ---
# Dense embeddings match on meaning; BM25 matches on exact wording. Reciprocal
# Rank Fusion blends both rankings so a chunk that either retriever favours rises.
bm25_index = build_bm25_index(chunks)

semantic_ranking = semantic_rank(query_embedding)
lexical_ranking = bm25_rank(bm25_index, query)
hybrid_ranking = reciprocal_rank_fusion([semantic_ranking, lexical_ranking])

print(f"\nSemantic ranking: {semantic_ranking}")
print(f"Lexical ranking:  {lexical_ranking}")
print(f"Hybrid ranking:   {hybrid_ranking}")

print(f"\nHybrid (RRF) results for {query!r}")
for rank, idx in enumerate(hybrid_ranking[:2], start=1):
    print(f"\n--- Hybrid Result {rank} (chunk {idx}) ---")
    print(chunks[idx][:200])
