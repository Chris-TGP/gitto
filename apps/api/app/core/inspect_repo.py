from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.core.overview import build_repo_overview


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect a local repository and print a Gitto overview JSON document.")
    parser.add_argument("repo_path", help="Path to the repository to inspect.")
    parser.add_argument("--repo-id", default="local", help="Identifier to include in the overview output.")
    parser.add_argument("--repo-name", help="Display name for the repository. Defaults to the directory name.")
    parser.add_argument("--pretty", action="store_true", help="Pretty-print JSON output.")
    args = parser.parse_args()

    repo_path = Path(args.repo_path).resolve()
    repo_name = args.repo_name or repo_path.name
    overview = build_repo_overview(args.repo_id, repo_name, repo_path)
    indent = 2 if args.pretty else None
    print(json.dumps(overview, indent=indent, sort_keys=args.pretty))


if __name__ == "__main__":
    main()
