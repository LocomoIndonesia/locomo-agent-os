"""cli/graph_scanner.py — Zero-dependency Host-Side Graphify Scanner (Windows & WSL2).

Scans any local project directory (including Windows C:/, D:/ or external WSL paths)
to extract AST/regex symbol index (`symbols.json`) and Zero-Body `repo-map.txt`,
ready to be pushed to Locomo Gateway (`POST /graph/{project_code}/ingest-symbols`).
"""
from __future__ import annotations

import ast
import hashlib
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Set, Tuple

IGNORED_DIRS: Set[str] = {
    ".git", ".svn", ".hg", "node_modules", "vendor", "venv", ".venv", "env",
    "__pycache__", ".pytest_cache", ".mypy_cache", "dist", "build", "target",
    "bin", "obj", ".next", ".nuxt", ".output", "coverage", ".idea", ".vscode",
    ".locomo.agent", ".antigravity", ".agents", ".docs", ".db-migrations",
    ".reports", ".scratch", ".locomo-cache",
}

SOURCE_EXTS: Set[str] = {".py", ".ts", ".tsx", ".js", ".jsx", ".php", ".cs", ".go", ".sql"}

_GENERIC_TYPE_RE = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?(?:public\s+|private\s+|protected\s+|abstract\s+|final\s+|sealed\s+|partial\s+)*"
    r"(class|interface|struct|enum|trait|record)\s+([A-Za-z_][A-Za-z0-9_]*)"
    r"(?:\s*(?:extends|implements|:)\s*([A-Za-z0-9_.,\s<>]+?))?(?:\s*\{|\s*$)"
)
_GENERIC_FN_RE = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:public\s+|private\s+|protected\s+|static\s+)*"
    r"(?:function|func|fn)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\("
)
_CS_METHOD_RE = re.compile(
    r"^\s*(?:public|private|protected|internal)\s+(?:static\s+|async\s+|virtual\s+|override\s+)*"
    r"[A-Za-z_][A-Za-z0-9_<>\[\]?]*\s+([A-Za-z_][A-Za-z0-9_]*)\s*\("
)
_JS_IMPORT_RE = re.compile(r"^\s*import\s+.*?\s+from\s+['\"]([^'\"]+)['\"]")
_JS_REQUIRE_RE = re.compile(r"require\(\s*['\"]([^'\"]+)['\"]\s*\)")
_PHP_USE_RE = re.compile(r"^\s*use\s+([A-Za-z0-9_\\]+)")
_CS_USING_RE = re.compile(r"^\s*using\s+(?:static\s+)?([A-Za-z0-9_.]+)\s*;")
_GO_IMPORT_RE = re.compile(r"^\s*\"([^\"]+)\"")

_KEYWORDS = {"if", "for", "while", "switch", "catch", "return", "new", "sizeof", "typeof"}


def _scan_python(content: str, rel_path: str, max_edges_left: int) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    syms: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []
    map_lines: List[str] = []
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return syms, edges, map_lines

    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.Import) and len(edges) < max_edges_left:
            for alias in node.names:
                edges.append({"type": "IMPORTS", "source_file": rel_path, "target_module": alias.name, "line": node.lineno})
        elif isinstance(node, ast.ImportFrom) and node.module and len(edges) < max_edges_left:
            edges.append({"type": "IMPORTS", "source_file": rel_path, "target_module": node.module, "line": node.lineno})
        elif isinstance(node, ast.ClassDef):
            syms.append({"name": node.name, "kind": "class", "file": rel_path, "line": node.lineno})
            map_lines.append(f"  class {node.name}")
            if len(edges) < max_edges_left:
                edges.append({"type": "DEFINES", "source_file": rel_path, "target_symbol": node.name, "target_kind": "class", "line": node.lineno})
                for base in node.bases:
                    bname = base.id if isinstance(base, ast.Name) else (base.attr if isinstance(base, ast.Attribute) else None)
                    if bname:
                        edges.append({"type": "INHERITS", "source_file": rel_path, "source_symbol": node.name, "target_symbol": bname, "line": node.lineno})
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qname = f"{node.name}.{sub.name}"
                    syms.append({"name": qname, "kind": "method", "file": rel_path, "line": sub.lineno})
                    map_lines.append(f"    def {sub.name}(...)")
                    if len(edges) < max_edges_left:
                        edges.append({"type": "DEFINES", "source_file": rel_path, "target_symbol": qname, "target_kind": "method", "line": sub.lineno})
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            syms.append({"name": node.name, "kind": "function", "file": rel_path, "line": node.lineno})
            map_lines.append(f"  def {node.name}(...)")
            if len(edges) < max_edges_left:
                edges.append({"type": "DEFINES", "source_file": rel_path, "target_symbol": node.name, "target_kind": "function", "line": node.lineno})
                for inner in ast.walk(node):
                    if isinstance(inner, ast.Call) and len(edges) < max_edges_left:
                        callee = inner.func.id if isinstance(inner.func, ast.Name) else (inner.func.attr if isinstance(inner.func, ast.Attribute) else None)
                        if callee and callee not in _KEYWORDS and callee != node.name:
                            edges.append({"type": "CALLS", "source_file": rel_path, "source_symbol": node.name, "target_symbol": callee, "line": getattr(inner, "lineno", node.lineno)})
    return syms, edges, map_lines


def _try_dynamic_ast_pack(
    project_dir: str,
    max_symbols: int,
    max_edges: int,
    max_map_lines: int,
) -> Dict[str, Any] | None:
    """Resolve an optional AST parser pack dynamically by capability (zero hardcoding)."""
    try:
        try:
            from .pack_registry import load_entrypoint, resolve_capability
        except ImportError:
            from pack_registry import load_entrypoint, resolve_capability  # type: ignore[no-redef]
        pack = resolve_capability("graph.ast_parse", verify_health=True)
        if pack is None:
            return None
        fn = load_entrypoint(pack)
        if fn is None:
            return None
        res = fn(
            project_dir=project_dir,
            max_symbols=max_symbols,
            max_edges=max_edges,
            max_map_lines=max_map_lines,
            pack_dir=pack.pack_dir,
        )
        if isinstance(res, dict) and "repo_map" in res and "symbols" in res:
            return res
    except Exception:
        return None
    return None


def scan_project_for_graph(
    project_dir: str,
    max_symbols: int = 2500,
    max_edges: int = 5000,
    max_map_lines: int = 800,
) -> Dict[str, Any]:
    """Scan local project directory (Windows or WSL2) and return repo_map + symbols dict."""
    delegated = _try_dynamic_ast_pack(project_dir, max_symbols, max_edges, max_map_lines)
    if delegated is not None:
        return delegated
    root = os.path.abspath(project_dir)
    symbols: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []
    repo_map_lines: List[str] = []
    file_count = 0
    truncated = False

    for cur_dir, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS and not d.startswith("."))
        for fname in sorted(files):
            _, ext = os.path.splitext(fname)
            ext = ext.lower()
            if ext not in SOURCE_EXTS:
                continue
            full_path = os.path.join(cur_dir, fname)
            rel_path = os.path.relpath(full_path, root).replace("\\", "/")
            try:
                if os.path.getsize(full_path) > 512_000:
                    continue
                with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
            except OSError:
                continue

            file_count += 1
            file_map_lines: List[str] = []
            if ext == ".py":
                p_syms, p_edges, file_map_lines = _scan_python(content, rel_path, max_edges - len(edges))
                symbols.extend(p_syms)
                edges.extend(p_edges)
            else:
                for idx, line in enumerate(content.splitlines(), 1):
                    if len(edges) < max_edges:
                        if ext in (".ts", ".tsx", ".js", ".jsx"):
                            mi = _JS_IMPORT_RE.match(line) or _JS_REQUIRE_RE.search(line)
                            if mi:
                                edges.append({"type": "IMPORTS", "source_file": rel_path, "target_module": mi.group(1), "line": idx})
                        elif ext == ".php":
                            mi = _PHP_USE_RE.match(line)
                            if mi:
                                edges.append({"type": "IMPORTS", "source_file": rel_path, "target_module": mi.group(1), "line": idx})
                        elif ext == ".cs":
                            mi = _CS_USING_RE.match(line)
                            if mi:
                                edges.append({"type": "IMPORTS", "source_file": rel_path, "target_module": mi.group(1), "line": idx})
                        elif ext == ".go":
                            mi = _GO_IMPORT_RE.match(line)
                            if mi and "/" in mi.group(1):
                                edges.append({"type": "IMPORTS", "source_file": rel_path, "target_module": mi.group(1), "line": idx})

                    mt = _GENERIC_TYPE_RE.match(line)
                    if mt:
                        t_kind, t_name, t_base = mt.group(1), mt.group(2), mt.group(3)
                        symbols.append({"name": t_name, "kind": t_kind, "file": rel_path, "line": idx})
                        file_map_lines.append(f"  {t_kind} {t_name}")
                        if len(edges) < max_edges:
                            edges.append({"type": "DEFINES", "source_file": rel_path, "target_symbol": t_name, "target_kind": t_kind, "line": idx})
                            if t_base:
                                for b in t_base.split(","):
                                    b_clean = b.strip().split()[0] if b.strip() else ""
                                    if b_clean:
                                        edges.append({"type": "INHERITS", "source_file": rel_path, "source_symbol": t_name, "target_symbol": b_clean, "line": idx})
                        continue

                    mf = _GENERIC_FN_RE.match(line)
                    if mf and mf.group(1) not in _KEYWORDS:
                        fn_name = mf.group(1)
                        symbols.append({"name": fn_name, "kind": "function", "file": rel_path, "line": idx})
                        file_map_lines.append(f"  function {fn_name}(...)")
                        if len(edges) < max_edges:
                            edges.append({"type": "DEFINES", "source_file": rel_path, "target_symbol": fn_name, "target_kind": "function", "line": idx})
                        continue

                    if ext == ".cs":
                        mc = _CS_METHOD_RE.match(line)
                        if mc and mc.group(1) not in _KEYWORDS:
                            m_name = mc.group(1)
                            symbols.append({"name": m_name, "kind": "method", "file": rel_path, "line": idx})
                            file_map_lines.append(f"  method {m_name}(...)")
                            if len(edges) < max_edges:
                                edges.append({"type": "DEFINES", "source_file": rel_path, "target_symbol": m_name, "target_kind": "method", "line": idx})

            if file_map_lines and len(repo_map_lines) < max_map_lines:
                repo_map_lines.append(f"# {rel_path}")
                repo_map_lines.extend(file_map_lines[:30])

            if len(symbols) >= max_symbols:
                symbols = symbols[:max_symbols]
                truncated = True
                break
        if truncated:
            break

    return {
        "repo_map": "\n".join(repo_map_lines),
        "symbols": {
            "generated_at": datetime.now().isoformat(),
            "file_count": file_count,
            "symbol_count": len(symbols),
            "edge_count": len(edges),
            "truncated": truncated,
            "symbols": symbols,
            "edges": edges,
        },
    }


_MD_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")


def _compact_digest(lines: List[str], max_chars: int = 420) -> str:
    text = re.sub(r"```[\s\S]*?```", " [code] ", "\n".join(lines))
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3].rstrip() + "..."


def scan_docs_for_knowledge(
    project_dir: str,
    max_files: int = 60,
    max_sections: int = 200,
) -> List[Dict[str, Any]]:
    """Split .docs/**/*.md by headings into compact, token-budgeted section digests + pointers."""
    root = os.path.abspath(project_dir)
    docs_root = os.path.join(root, ".docs")
    if not os.path.isdir(docs_root):
        return []

    sections: List[Dict[str, Any]] = []
    files_seen = 0
    for cur_dir, dirs, files in os.walk(docs_root):
        dirs[:] = sorted(d for d in dirs if d != ".locomo" and not d.startswith("."))
        for fname in sorted(files):
            if not fname.lower().endswith(".md"):
                continue
            full_path = os.path.join(cur_dir, fname)
            rel_path = os.path.relpath(full_path, root).replace("\\", "/")
            try:
                if os.path.getsize(full_path) > 512_000:
                    continue
                raw_lines = open(full_path, "r", encoding="utf-8", errors="ignore").read().splitlines()
            except OSError:
                continue

            files_seen += 1
            cur_heading = os.path.splitext(fname)[0]
            cur_start = 1
            buf: List[str] = []

            def _flush(end_line: int) -> None:
                digest = _compact_digest(buf)
                if not digest or len(digest) < 15:
                    return
                c_hash = hashlib.sha256(f"{rel_path}::{cur_heading}::{digest}".encode("utf-8")).hexdigest()
                sections.append({
                    "file": rel_path,
                    "heading": cur_heading[:160],
                    "line_start": cur_start,
                    "line_end": max(cur_start, end_line),
                    "digest": digest,
                    "content_hash": c_hash,
                })

            for idx, ln in enumerate(raw_lines, 1):
                m = _MD_HEADING_RE.match(ln)
                if m:
                    if buf:
                        _flush(idx - 1)
                    cur_heading = m.group(2).strip()
                    cur_start = idx
                    buf = []
                else:
                    buf.append(ln)
                if len(sections) >= max_sections:
                    break
            if buf and len(sections) < max_sections:
                _flush(len(raw_lines))

            if files_seen >= max_files or len(sections) >= max_sections:
                break
        if files_seen >= max_files or len(sections) >= max_sections:
            break

    return sections
