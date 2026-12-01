# RAG — Milestone 2 materials

These come from one full run of the RAG container (`docker compose run --build --rm --no-deps rag`).

- `last_run.txt`: the full log from that run.
- `sample_pdfs/`: the three PDFs that the example results below came from.
- Data version: we used the 134 construction PDFs (2022–2026) we had downloaded as of Oct 15, 2026.

## Example retrieval

Input: `Construction on Mount Auburn Street`

Output (top 3 of 2,870 chunks):

| Report | Page | Passage |
|---|---|---|
| 2025 Week of May 12 (`2025-7eb93f9f69615a15.pdf`) | 7 | Mt Auburn St (from Gibson St to Willard St) … Mt. Auburn Cemetery (Aberdeen) – excavated ductbank with sidewalk closure … daily single lane closure at Mt. Auburn Street |
| 2025 Week of July 21 (`2025-c475a089dc34e6e0.pdf`) | 1 | 221 Mt Auburn: 9-story structure evacuated due to structural issues; full street closure in effect as of July 19 |
| 2025 Week of July 28 (`2025-e9c43e719d86c1fc.pdf`) | 1 | Same 221 Mt Auburn closure announcement, repeated in the following week's minutes |

Full run log is in `last_run.txt`.
