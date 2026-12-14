"""Quy tắc kiến trúc (docs/ARCHITECTURE.md phần C).

Vi phạm còn lại nằm trong `EXCEPTIONS`, kèm lý do (ARCHITECTURE phần E). Thêm vi phạm mới thì
test đỏ; sửa xong mà không xoá khỏi `EXCEPTIONS` cũng đỏ, nên danh sách chỉ ngắn đi.
"""

import ast
import re
from pathlib import Path

APP = Path(__file__).resolve().parents[2]

# Package sẽ gộp vào package khác theo kế hoạch: coi như một khối ngay từ giờ.
GROUP: dict[str, str] = {}
# Tầng được import gì (ngoài chính nó). Điểm vào (api) không giới hạn.
ALLOWED = {
    "domain": set(),
    "core": {"domain"},
    "storage": {"core", "domain"},
    "ingestion": {"storage", "core", "domain"},
    "retrieval": {"storage", "core", "domain"},
    "generation": {"core", "domain"},
    "review": {"storage", "ingestion", "core", "domain"},
    "tools": {"retrieval", "review", "storage", "core", "domain"},
    "agent": {"tools", "generation", "core", "domain"},
}

EXCEPTIONS: dict[str, str] = {}


def _imports(path: Path) -> list[str]:
    modules = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "scripts":
                modules += [f"scripts.{alias.name}" for alias in node.names]
            else:
                modules.append(node.module)
        elif isinstance(node, ast.Import):
            modules += [alias.name for alias in node.names]
    return modules


def _package(path: Path) -> str:
    parts = path.relative_to(APP / "src").parts
    top = parts[0] if len(parts) > 1 else path.stem
    return GROUP.get(top, top)


def _violations() -> set[str]:
    found = set()
    for path in sorted((APP / "src").rglob("*.py")):
        rel = path.relative_to(APP).as_posix()
        me = _package(path)
        text = path.read_text(encoding="utf-8")
        for module in _imports(path):
            root = module.split(".")[0]
            if root == "scripts":
                found.add(f"src imports scripts: {rel}")
            if root == "src" and me in ALLOWED:
                target = GROUP.get(module.split(".")[1], module.split(".")[1])
                if target != me and target not in ALLOWED[me]:
                    found.add(f"import {me} -> {target}: {rel}")
            in_sql_free = rel.startswith(("src/api/routes/", "src/tools/"))
            if root == "sqlalchemy" and in_sql_free and not module.startswith("sqlalchemy.exc"):
                found.add(f"sql: {rel}")
            if root == "dotenv":
                found.add(f"yaml: {rel}")
        if rel != "src/core/config.py" and re.search(r"\byaml\.(safe_)?load\(", text):
            found.add(f"yaml: {rel}")
    for path in sorted((APP / "scripts").glob("*.py")):
        for module in _imports(path):
            if module.startswith("scripts.") and not module.startswith("scripts.scape"):
                found.add(f"script: {path.name} -> {module}")
    return found


def test_architecture_rules_hold_except_listed_exceptions():
    found = _violations()
    new = sorted(found - EXCEPTIONS.keys())
    fixed = sorted(EXCEPTIONS.keys() - found)
    assert not new, "Vi phạm kiến trúc mới (xem docs/ARCHITECTURE.md phần C):\n" + "\n".join(new)
    assert not fixed, "Đã sửa, xoá khỏi EXCEPTIONS:\n" + "\n".join(fixed)


def _heads(versions: Path) -> set[str]:
    revisions, parents = set(), set()
    for path in versions.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        revision = re.search(r'^revision\s*(?::[^=]*)?=\s*"([^"]+)"', text, re.M)
        down = re.search(r"^down_revision\s*(?::[^=]*)?=\s*(.+)$", text, re.M)
        assert revision and down, f"{path.name}: thiếu revision/down_revision"
        revisions.add(revision.group(1))
        parents.update(re.findall(r'"([^"]+)"', down.group(1)))
    return revisions - parents


def test_alembic_chain_has_one_head():
    heads = _heads(APP / "migrations" / "versions")
    assert len(heads) == 1, f"migrations: {sorted(heads)}; thêm migration merge"
