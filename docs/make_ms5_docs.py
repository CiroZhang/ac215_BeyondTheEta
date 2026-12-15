"""Copies the documents Milestone 5 is graded on into docs/ms5/, as a snapshot next to docs/ms4/.

Each copy starts with a line naming its source (the live version, which keeps changing), and its relative links and
images are rewritten so they still work from docs/ms5/: a link to another copied document points to its copy, any other
link to the file it pointed to. docs/ms5/README.md lists the copies by MS5 requirement.

Run from the repo root after changing any of them:  python3 docs/make_ms5_docs.py
"""
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "ms5"
# (copy's name, source, what it covers for MS5)
DOCS = [
    ("ci.md", ".github/ci.md", "CI: every check, the test strategy, coverage (at least 70%) and what is not unit tested"),
    ("kubernetes.md", "k8s/README.md", "Kubernetes: the GKE cluster, deploy on merge, the scaling demo and its results"),
    ("cd.md", ".github/cd.md", "CD: deploy on merge and retraining on code changes, and their setup"),
    ("testing.md", "docs/testing.md", "every test in the repo, by service and file, with its level"),
    ("integration_tests.md", "tests/integration/README.md", "integration tests against the running API (every pull request)"),
    ("ml_pipeline.md", "src/pipeline/README.md", "ML workflow: preprocessing, training, evaluation, the go-live gate and its thresholds, triggers"),
]
COPIES = {(ROOT / source).resolve(): name for name, source, _ in DOCS}
LINK = re.compile(r"(\]\(|src=\"|href=\")([^)\"\s]+)")


# What it does: Rewrites one link target found in `source` so it works from docs/ms5/.
def relink(target: str, source: Path) -> str:
    if re.match(r"^[a-z]+:|^#", target):  # web addresses, mailto:, anchors on the same page
        return target
    path, _, anchor = target.partition("#")
    resolved = (source.parent / path).resolve()
    new = COPIES.get(resolved) or os.path.relpath(resolved, OUT)
    return new + (f"#{anchor}" if anchor else "")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, source, covers in DOCS:
        src = ROOT / source
        text = LINK.sub(lambda m, src=src: m.group(1) + relink(m.group(2), src), src.read_text())
        live = os.path.relpath(src, OUT)
        header = f"> Milestone 5 snapshot of [`{source}`]({live}) (made by `docs/make_ms5_docs.py`).\n\n"
        (OUT / name).write_text(header + text)
        rows.append(f"| [{name}]({name}) | {covers} | [`{source}`]({live}) |")
    index = ["# Milestone 5 documents", "",
             "Copies of the documents Milestone 5 is graded on, taken from where they live in the repo (rerun",
             "`python3 docs/make_ms5_docs.py` after changing them). The repo's [README](../../README.md) is the entry point.", "",
             "**Evidence:** screenshots and logs for each requirement are in [evidence.md](evidence.md).", "",
             "Also here: the video slides ([`slides/`](slides/)), the blog post ([`blog/`](blog/)) and its diagrams ([`diagrams/`](diagrams/)).", "",
             "| Document | Covers | Live version |", "| --- | --- | --- |", *rows, ""]
    (OUT / "README.md").write_text("\n".join(index))
    print(f"wrote {len(DOCS)} documents and README.md to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
