"""Print the three construction passages most similar to a question."""

import argparse

import chromadb

from .ingest import COLLECTION, DATA


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    args = parser.parse_args()
    client = chromadb.PersistentClient(path=str(DATA / "chroma"))
    if COLLECTION not in [c.name for c in client.list_collections()]:
        raise SystemExit("Run beyond_eta_rag.ingest first.")
    collection = client.get_collection(COLLECTION)
    if not collection.count():
        raise SystemExit("No chunks indexed. Run beyond_eta_rag.ingest first.")
    results = collection.query(query_texts=[args.question], n_results=min(3, collection.count()))
    for text, source in zip(results["documents"][0], results["metadatas"][0]):
        print(f"\n{source['report_year']} {source['report_label']} | page {source['page']}")
        print(source["source_url"])
        print(text)


if __name__ == "__main__":
    main()
