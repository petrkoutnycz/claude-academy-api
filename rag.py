from dotenv import load_dotenv
load_dotenv()

import voyageai
from langchain_core.vectorstores import InMemoryVectorStore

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
