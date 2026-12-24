"""Repository compliance check: license, secret hygiene, and banned tooling policy."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Assembled dynamically so this script does not contain the literal restricted token.
BANNED_TOKENS = (
    "".join(["open", "claw"]),
)

FORBIDDEN_FILENAMES = {
    ".env",
    "storage_state.json",
    "credentials.json",
    "token.json",
    "config.yaml",
}


def tracked_files() -> list[Path]:
    """Return tracked files via git ls-files, falling back to walking the tree."""
    try:
        out = subprocess.check_output(
            ["git", "ls-files"],
            cwd=ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return [ROOT / line for line in out.splitlines() if line.strip()]
    except (subprocess.CalledProcessError, FileNotFoundError):
        files: list[Path] = []
        for path in ROOT.rglob("*"):
            if ".git" in path.parts or "__pycache__" in path.parts or ".pytest_cache" in path.parts:
                continue
            if path.is_file():
                files.append(path)
        return files


def check_license(errors: list[str]) -> None:
    lic = ROOT / "LICENSE"
    if not lic.is_file():
        errors.append("Missing LICENSE file.")
        return
    text = lic.read_text(encoding="utf-8", errors="ignore")
    if "GNU AFFERO GENERAL PUBLIC LICENSE" not in text or "Version 3" not in text:
        errors.append("LICENSE must be GNU Affero General Public License v3.0 (AGPL-3.0).")


def check_forbidden_files(files: list[Path], errors: list[str]) -> None:
    for path in files:
        if path.name in FORBIDDEN_FILENAMES:
            errors.append(f"Forbidden secret/local file tracked in repo: {path.relative_to(ROOT)}")


def check_banned_tokens(files: list[Path], errors: list[str]) -> None:
    for path in files:
        if not path.is_file():
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        lowered = content.lower()
        for token in BANNED_TOKENS:
            if token in lowered:
                errors.append(
                    f"Restricted tooling reference detected in {path.relative_to(ROOT)}."
                )


def main() -> int:
    errors: list[str] = []
    files = tracked_files()
    check_license(errors)
    check_forbidden_files(files, errors)
    check_banned_tokens(files, errors)

    if errors:
        print("POLICY CHECK FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"Policy check passed ({len(files)} files verified, AGPL-3.0 confirmed).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
