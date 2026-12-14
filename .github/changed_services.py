"""Decides which services CI tests and builds, from the files a push or pull request changed.

A change inside src/<service>/ tests and builds only that service, so for example new RAG documents rebuild the rag
image and run its tests but leave the model service alone. The frontend has no Python tests of its own; its page is
tested by the api's browser tests (src/api/tests/test_system.py), so a frontend change also runs the api tests.
A change to CI itself runs everything; a change to docs only runs nothing here (lint always runs).

Usage in ci.yml:  git diff --name-only <base> <head> | python3 .github/changed_services.py >> "$GITHUB_OUTPUT"
With --all (the base is unknown, e.g. the first push of a new branch) it picks every service.
"""
import json
import sys

# Services with Python tests, and the package pytest measures coverage for.
TESTED = {"api": "beyond_eta_api", "data": "beyond_eta_data", "model-deploy": "beyond_eta_model",
          "model-training": "src", "rag": "beyond_eta_rag"}

# Services with a Docker image to build.
BUILT = ["data", "model-training", "model-deploy", "rag", "api", "frontend"]

# Files that change how CI itself works: any of them runs everything.
SHARED = (".github/workflows/", ".github/changed_services.py", "ruff.toml")


# What it does: Maps a list of changed file paths to the services to test and to build.
# In the project: The "changes" job of ci.yml runs it first; the test and build jobs then use its lists as their
#   matrix, so each component is built and tested on its own and only when its files changed.
def pick(paths: list[str], everything: bool = False) -> tuple[list[str], list[str]]:
    if everything or any(p.startswith(SHARED) for p in paths):
        return list(TESTED), list(BUILT)
    touched = {p.split("/")[1] for p in paths if p.startswith("src/") and p.count("/") >= 2}
    test = [s for s in TESTED if s in touched or (s == "api" and "frontend" in touched)]
    build = [s for s in BUILT if s in touched]
    return test, build


def main() -> None:
    everything = "--all" in sys.argv
    paths = [] if everything else [line.strip() for line in sys.stdin if line.strip()]
    test, build = pick(paths, everything)
    print("test=" + json.dumps([{"service": s, "package": TESTED[s]} for s in test]))
    print("build=" + json.dumps(build))


if __name__ == "__main__":
    main()
