"""AST 架构边界守卫：确保任何业务模块只能导入其他模块的 `public_api`。"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULES_DIR = ROOT / "modules"


def _iter_module_py_files() -> list[tuple[str, Path]]:
    items: list[tuple[str, Path]] = []
    if not MODULES_DIR.is_dir():
        return items
    for mod_dir in sorted(MODULES_DIR.iterdir()):
        if not mod_dir.is_dir() or mod_dir.name.startswith(("_", ".")):
            continue
        for py in sorted(mod_dir.rglob("*.py")):
            items.append((mod_dir.name, py))
    return items


def _check_import_target(owner_mod: str, target_parts: list[str], file_path: Path, lineno: int) -> list[str]:
    violations: list[str] = []
    if len(target_parts) >= 2 and target_parts[0] == "modules":
        other_mod = target_parts[1]
        if other_mod != owner_mod:
            # 仅允许 `modules.<other>.public_api`
            if len(target_parts) == 2 or target_parts[2] != "public_api":
                dotted = ".".join(target_parts)
                violations.append(
                    f"{file_path.relative_to(ROOT)}:{lineno} 模块 '{owner_mod}' 禁止跨模块导入 '{dotted}'（仅允许 modules.{other_mod}.public_api）"
                )
    return violations


def test_cross_module_imports_only_use_public_api() -> None:
    violations: list[str] = []
    for owner_mod, py_file in _iter_module_py_files():
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    parts = alias.name.split(".")
                    violations.extend(_check_import_target(owner_mod, parts, py_file, node.lineno))
            elif isinstance(node, ast.ImportFrom):
                if node.level and node.level > 0:
                    # 相对导入超过模块根目录时检查是否越界
                    rel_parts = py_file.relative_to(MODULES_DIR / owner_mod).parts
                    if node.level > len(rel_parts):
                        violations.append(
                            f"{py_file.relative_to(ROOT)}:{node.lineno} 相对导入层级越出模块 '{owner_mod}'"
                        )
                    continue
                if node.module:
                    parts = node.module.split(".")
                    if len(parts) == 2 and parts[0] == "modules" and parts[1] != owner_mod:
                        for alias in node.names:
                            if alias.name != "public_api":
                                violations.append(
                                    f"{py_file.relative_to(ROOT)}:{node.lineno} 模块 '{owner_mod}' 禁止 from {node.module} import {alias.name}"
                                )
                    else:
                        violations.extend(_check_import_target(owner_mod, parts, py_file, node.lineno))
    assert not violations, "\n".join(violations)


def test_all_registered_modules_have_contract_files() -> None:
    for mod_dir in sorted(MODULES_DIR.iterdir()):
        if not mod_dir.is_dir() or mod_dir.name.startswith(("_", ".")):
            continue
        assert (mod_dir / "MODULE.md").is_file(), f"{mod_dir.name} 缺少 MODULE.md"
        assert (mod_dir / "public_api.py").is_file(), f"{mod_dir.name} 缺少 public_api.py"
        assert (mod_dir / "routes.py").is_file(), f"{mod_dir.name} 缺少 routes.py"
        assert (mod_dir / "web" / "index.js").is_file(), f"{mod_dir.name} 缺少 web/index.js"
