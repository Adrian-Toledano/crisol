"""
Tests for two prose rules of CLAUDE.md that no other tool enforces.

Each rule is a function that returns the offenders. It is run on the real
repository and on a fake one that holds an offender, so a guard that stops
finding anything fails too.

The file is ordered constants, then functions, then tests.
"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def find_web_assets(source_dir: Path) -> list[str]:
    """
    List the web asset files under a directory, at any depth.

    Web assets are HTML, CSS, JavaScript and TypeScript files, including the
    `.htm`, `.mjs`, `.cjs`, `.jsx` and `.tsx` variants. The suffix is
    compared without regard to case.

    :param Path source_dir: The directory to search.
    :returns: The offending paths relative to `source_dir`, sorted.
    :rtype: list[str]
    """
    web_suffixes = {
        ".cjs",
        ".css",
        ".htm",
        ".html",
        ".js",
        ".jsx",
        ".mjs",
        ".ts",
        ".tsx",
    }
    return sorted(
        path.relative_to(source_dir).as_posix()
        for path in source_dir.rglob("*")
        if path.is_file()
        if path.suffix.lower() in web_suffixes
    )


def test_the_real_src_holds_no_web_assets() -> None:
    """
    Crisol ships no web interface of its own.

    :returns: None. A pass means no web asset file exists under `src/`.
    :rtype: None
    """
    assert find_web_assets(REPO_ROOT / "src") == []


def test_web_assets_are_found_at_any_depth_and_in_any_case(
    tmp_path: Path,
) -> None:
    """
    The guard reports every web suffix and leaves other files alone.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: None. A pass means exactly the web asset files are listed.
    :rtype: None
    """
    offenders = [
        "a/b/c/app.JS",
        "a/index.html",
        "a/old.htm",
        "a/style.Css",
        "module.cjs",
        "module.mjs",
        "view.jsx",
        "view.ts",
        "view.tsx",
    ]
    allowed = ["a/code.py", "a/data.json", "a/html.py", "notes.md"]
    for relative_path in offenders + allowed:
        target = tmp_path / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("")

    assert find_web_assets(tmp_path) == offenders
