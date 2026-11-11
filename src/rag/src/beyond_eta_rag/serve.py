"""Serve /search?q=... so the api can look up construction passages."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import chromadb

from .config import COLLECTION, DATA


def main():
    collection = chromadb.PersistentClient(path=str(DATA / "chroma")).get_collection(COLLECTION)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            question = parse_qs(urlsplit(self.path).query).get("q", [""])[0]
            if not question:
                return self.send_error(400, "Use /search?q=...")
            results = collection.query(query_texts=[question], n_results=3)
            body = [{"text": text, "report": f"{m['report_year']} {m['report_label']}", "page": m["page"], "url": m["source_url"]}
                    for text, m in zip(results["documents"][0], results["metadatas"][0])]
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

    print("RAG search running on port 8001", flush=True)
    HTTPServer(("0.0.0.0", 8001), Handler).serve_forever()


# Cloud Run starts only the search server: uv run python -m beyond_eta_rag.serve
if __name__ == "__main__":
    main()
