"""What changed, how to cut it into review packets, and which files belong together.

All deterministic. The model never decides scope.
"""
from __future__ import annotations

import ast
import fnmatch
import hashlib
import os
import re
import stat
import subprocess
from collections import defaultdict, deque
from itertools import combinations
from pathlib import Path, PurePosixPath

CHARS_PER_TOKEN = 3.5

LANG = {
    ".py": "python", ".pyw": "python", ".js": "javascript", ".mjs": "javascript",
    ".cjs": "javascript", ".jsx": "javascript", ".ts": "typescript", ".tsx": "typescript",
    ".gd": "gdscript", ".cs": "csharp", ".rs": "rust", ".go": "go", ".java": "java",
    ".kt": "kotlin", ".swift": "swift", ".c": "c", ".h": "c", ".cc": "cpp", ".cpp": "cpp",
    ".hpp": "cpp", ".rb": "ruby", ".php": "php", ".ps1": "powershell", ".psm1": "powershell",
    ".sh": "shell", ".bash": "shell", ".lua": "lua", ".dart": "dart", ".vue": "vue",
    ".svelte": "svelte", ".sql": "sql",
}
NAMESPACE_LANGS = {"csharp", "rust", "go", "java", "kotlin", "swift", "c", "cpp", "dart"}


class GitError(Exception):
    pass


def _git(root: Path, *args: str) -> str:
    try:
        # stdin=DEVNULL: inside an MCP stdio server on Windows, a child that inherits the
        # server's stdin pipe can block the server (observed with MCP SDK 1.x).
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                             stdin=subprocess.DEVNULL, timeout=30,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        raise GitError(str(exc)) from None
    if out.returncode != 0:
        raise GitError(out.stderr.decode("utf-8", "replace").strip()[:300])
    return out.stdout.decode("utf-8", "replace")


def repo_root(path: str | os.PathLike) -> Path | None:
    try:
        return Path(_git(Path(path), "rev-parse", "--show-toplevel").strip())
    except GitError:
        return None


def head(root: Path) -> str | None:
    try:
        return _git(root, "rev-parse", "HEAD").strip()
    except GitError:
        return None


class StaleInput(ValueError):
    """File bytes differ from the revision admitted for review."""


def _content_hash(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()[:16]


def file_hash(path: Path) -> str | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    return _content_hash(data)


def composite_hash(files: dict[str, str]) -> str:
    joined = "\n".join(f"{p}:{h}" for p, h in sorted(files.items()))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def _is_code(rel: str, cfg: dict) -> bool:
    gate = cfg["gate"]
    if any(fnmatch.fnmatch(rel, g) for g in gate.get("exclude_globs", [])):
        return False
    return PurePosixPath(rel).suffix.lower() in set(gate.get("code_extensions", []))


def base_ref(root: Path, base_commit: str | None) -> str | None:
    return base_commit or ("HEAD" if head(root) else None)


def safe_path(root: Path, rel: str) -> Path:
    """A repository-relative path that stays inside the repository and passes through no
    symlink. Raises ValueError otherwise. Symlinks are links, not permission to read
    their targets."""
    rel = (rel or "").replace("\\", "/")
    if not rel or rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        raise ValueError(f"{rel!r}: not a repository-relative path")
    parts = PurePosixPath(rel).parts
    if ".." in parts:
        raise ValueError(f"{rel!r}: path leaves the repository")
    cur = Path(root)
    for part in parts:
        cur = cur / part
        try:
            info = cur.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"{rel}: symlink; not followed")
    full = Path(root) / PurePosixPath(rel)
    try:
        full.resolve().relative_to(Path(root).resolve())
    except ValueError:
        raise ValueError(f"{rel}: resolves outside the repository") from None
    return full


def old_blob(root: Path, ref: str | None, rel: str) -> str | None:
    if not ref:
        return None
    try:
        return _git(root, "rev-parse", f"{ref}:{rel}").strip() or None
    except GitError:
        return None


def old_text(root: Path, ref: str | None, rel: str) -> str:
    """The version of a deleted file at the session base."""
    if not ref:
        return ""
    try:
        return _git(root, "show", f"{ref}:{rel}").replace("\r\n", "\n")
    except GitError:
        return ""


def removal_references(root: Path, rel: str, old: str, lang: str, limit: int = 80):
    """The callers visible to a removal reviewer and the revision of each caller."""
    names = {n for n in declared_names(old, lang) if len(n) >= 4}
    stem = PurePosixPath(rel).stem
    if len(stem) >= 3 and stem != "__init__":
        names.add(stem)
    if not names:
        return [], {}
    patterns = [arg for name in sorted(names)[:40] for arg in ("-e", name)]
    result = subprocess.run(["git", "-C", str(root), "grep", "-z", "-n", "-I", "-w",
                             "--untracked", *patterns, "--", ".", ":(exclude).crosscheck/**"],
                            capture_output=True, stdin=subprocess.DEVNULL, timeout=30,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode not in (0, 1):
        raise GitError("unable to verify callers of deleted file " + rel)
    references, callers = [], {}
    cached_path, source_lines = None, []
    for match in re.finditer(rb"([^\0]+)\0(\d+)\0([^\n]*)\n", result.stdout):
        path = os.fsdecode(match[1])
        number = match[2].decode("ascii")
        snippet = match[3].rstrip(b"\r").decode("utf-8", "replace")
        if path != rel:
            if path != cached_path:
                try:
                    data = safe_path(root, path).read_bytes()
                except FileNotFoundError as exc:
                    raise StaleInput(f"caller of {rel} disappeared during reference discovery: {path}") from exc
                callers[path] = _content_hash(data)
                source_lines = data.split(b"\n")
                cached_path = path
            index = int(number) - 1
            if not 0 <= index < len(source_lines) or source_lines[index].rstrip(b"\r") != match[3].rstrip(b"\r"):
                raise StaleInput(f"caller of {rel} changed during reference discovery: {path}")
            if len(references) < limit:
                references.append(f"{path}:{number}:{snippet}"[:240])
    return references, callers


def fingerprint(root: Path, rel: str, ref: str | None) -> str | None:
    """Content identity of a path in scope: sha of the file, or 'deleted:<blob>' for a
    file removed since the base. None when unreadable."""
    full = safe_path(root, rel)
    if full.exists():
        return file_hash(full) if full.is_file() else None
    blob = old_blob(root, ref, rel)
    if not blob:
        return "deleted:unknown"
    _, callers = removal_references(root, rel, old_text(root, ref, rel),
                                    LANG.get(PurePosixPath(rel).suffix.lower(), "text"))
    return f"deleted:{blob[:16]}:{composite_hash(callers)}"


def changed_files(root: Path, cfg: dict, base_commit: str | None = None,
                  warnings: list[str] | None = None) -> dict[str, dict]:
    """Changed code files (relative posix paths) -> {hash, lines_changed, status}.

    With base_commit, includes everything changed since that commit, committed or not,
    so committing mid-session does not hide work from the gate. Deleted files stay in
    scope with status "deleted" and a fingerprint of the removed version: a deletion is
    a change that can break callers. Symlinks, paths outside the repository and
    unreadable files are reported in warnings, never silently dropped.
    """
    warn = warnings if warnings is not None else []
    names: dict[str, str] = {}
    raw = _git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    parts = raw.split("\0")
    i = 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        xy, path = entry[:2], entry[3:]
        if "R" in xy or "C" in xy:
            if "R" in xy and i < len(parts) and parts[i]:
                names.setdefault(parts[i], "deleted")  # a rename removes the old path
            i += 1
        if xy == "??":
            names[path] = "untracked"
        elif "D" in xy:
            names[path] = "deleted"
        else:
            names[path] = xy.strip()
    if base_commit:
        try:
            for path in _git(root, "diff", "--name-only", "-z", base_commit).split("\0"):
                if path:
                    names.setdefault(path, "committed")
        except GitError as exc:
            # Fail closed: an unreadable base is not "nothing was committed".
            warn.append(f"could not diff against the session base {base_commit[:12]} "
                        f"({exc}); work committed this session may be missing from "
                        "review. Re-run crosscheck_session_start after checking history.")
    ref = base_ref(root, base_commit)
    numstat: dict[str, int] = {}
    try:
        if ref:
            for line in _git(root, "diff", "--numstat", ref).splitlines():
                bits = line.split("\t")
                if len(bits) == 3 and bits[0].isdigit() and bits[1].isdigit():
                    numstat[bits[2]] = int(bits[0]) + int(bits[1])
    except GitError:
        pass
    out: dict[str, dict] = {}
    for rel, status in names.items():
        rel = rel.replace("\\", "/")
        if not _is_code(rel, cfg):
            continue
        try:
            full = safe_path(root, rel)
        except ValueError as exc:
            warn.append(f"{exc}; not reviewed")
            continue
        if not full.exists():
            if status in ("deleted", "committed") or old_blob(root, ref, rel):
                out[rel] = {"hash": fingerprint(root, rel, ref),
                            "lines_changed": numstat.get(rel, 0), "status": "deleted"}
            else:
                long = os.name == "nt" and len(str(full)) >= 260
                warn.append(f"{rel}: listed by git but not readable on disk"
                            + ("; path exceeds Windows MAX_PATH, enable long paths "
                               "(git config core.longpaths true and the OS setting)"
                               if long else ""))
            continue
        if not full.is_file():
            continue
        digest = file_hash(full)
        if digest is None:
            warn.append(f"{rel}: unreadable; not reviewed")
            continue
        lines = numstat.get(rel)
        if lines is None:
            try:
                lines = full.read_bytes().count(b"\n") + 1
            except OSError:
                lines = 0
        out[rel] = {"hash": digest, "lines_changed": lines, "status": status}
    return out


def read_text(path: Path, expected: str | None = None) -> str:
    data = path.read_bytes()
    if expected is not None and _content_hash(data) != expected:
        raise StaleInput(f"stale ticket or packet: {path.name} changed before read")
    for enc in ("utf-8-sig", "utf-16"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = data.decode("utf-8", "replace")
    return text.replace("\r\n", "\n")


def tokens(text: str) -> int:
    return int(len(text) / CHARS_PER_TOKEN) + 1


def number_lines(lines: list[str], start: int = 1) -> str:
    width = len(str(start + len(lines)))
    return "\n".join(f"{str(n).rjust(width)}| {line}" for n, line in enumerate(lines, start))


# ---------------------------------------------------------------- interfaces

_SIG_PATTERNS = [
    re.compile(r"^\s*(export\s+)?(default\s+)?(async\s+)?function\*?\s+\w+"),
    re.compile(r"^\s*(export\s+)?(const|let|var)\s+\w+\s*=\s*(async\s*)?(\(|function|\w+\s*=>)"),
    re.compile(r"^\s*(export\s+)?(abstract\s+)?(class|interface|type|enum)\s+\w+"),
    re.compile(r"^\s*(static\s+)?func\s+\w+"),
    re.compile(r"^\s*(signal|class_name|extends)\s+\S+"),
    re.compile(r"^\s*(pub(\(\w+\))?\s+)?(async\s+)?fn\s+\w+"),
    re.compile(r"^\s*(public|private|protected|internal)\s+[\w<>\[\],\s]+\("),
    re.compile(r"^\s*func\s+(\(\w+\s+\*?\w+\)\s+)?\w+\("),
    re.compile(r"^\s*function\s+[\w-]+"),
]


def interface(text: str, lang: str) -> list[str]:
    """Signature lines with line numbers: what other files can see of this one."""
    lines = text.split("\n")
    if lang == "python":
        try:
            tree = ast.parse(text)
        except SyntaxError:
            tree = None
        if tree is not None:
            sigs = []
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    sigs.append(f"{node.lineno}| {lines[node.lineno - 1].strip()}")
                elif isinstance(node, ast.Assign) and node.col_offset == 0:
                    for t in node.targets:
                        if isinstance(t, ast.Name) and t.id.isupper():
                            sigs.append(f"{node.lineno}| {lines[node.lineno - 1].strip()[:160]}")
            return sorted(sigs, key=lambda s: int(s.split("|")[0]))
    return [f"{n}| {line.strip()[:160]}" for n, line in enumerate(lines, 1)
            if any(p.match(line) for p in _SIG_PATTERNS)]


def declared_names(text: str, lang: str) -> set[str]:
    names = set()
    if lang == "python":
        try:
            tree = ast.parse(text)
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    if not node.name.startswith("_"):
                        names.add(node.name)
        except SyntaxError:
            pass
        return names
    for m in re.finditer(r"^\s*(?:class_name|class|interface|struct|enum|export\s+class|"
                         r"export\s+function|export\s+const|func|fn|pub\s+fn|function)\s+"
                         r"([A-Za-z_]\w{2,})", text, re.MULTILINE):
        names.add(m.group(1))
    return names


# ---------------------------------------------------------------- import edges

def _py_module_names(rel: str) -> set[str]:
    p = PurePosixPath(rel).with_suffix("")
    parts = list(p.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return {".".join(parts[i:]) for i in range(len(parts))}


def _py_imports(rel: str, text: str) -> set[str]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set()
    pkg = list(PurePosixPath(rel).parent.parts)
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = pkg[: len(pkg) - (node.level - 1)] if node.level > 1 else pkg
                prefix = ".".join(base)
                mod = f"{prefix}.{node.module}" if node.module else prefix
                mods.add(mod)
                for a in node.names:
                    mods.add(f"{mod}.{a.name}")
            elif node.module:
                mods.add(node.module)
                for a in node.names:
                    mods.add(f"{node.module}.{a.name}")
    return mods


_JS_IMPORT = re.compile(
    r"""(?:import|export)[^'"`;]*?from\s*['"](\.{1,2}/[^'"]+)['"]|"""
    r"""require\(\s*['"](\.{1,2}/[^'"]+)['"]\s*\)|import\(\s*['"](\.{1,2}/[^'"]+)['"]\s*\)""")
_GD_IMPORT = re.compile(r"""(?:preload|load)\(\s*["']res://([^"']+)["']|extends\s+["']res://([^"']+)["']""")


def _js_targets(rel: str, text: str) -> set[str]:
    out = set()
    base = PurePosixPath(rel).parent
    for m in _JS_IMPORT.finditer(text):
        spec = next(g for g in m.groups() if g)
        target = os.path.normpath(str(base / spec)).replace("\\", "/")
        out.add(target)
    return out


def edges(root: Path, files: list[str]) -> set[tuple[str, str]]:
    texts, langs = {}, {}
    for rel in files:
        try:
            texts[rel] = read_text(safe_path(root, rel))
        except OSError:
            texts[rel] = ""
        langs[rel] = LANG.get(PurePosixPath(rel).suffix.lower(), "other")
    found: set[tuple[str, str]] = set()
    py_index = {rel: _py_module_names(rel) for rel in files if langs[rel] == "python"}
    stems = {rel: str(PurePosixPath(rel).with_suffix("")) for rel in files}
    declared = {rel: declared_names(texts[rel], langs[rel]) for rel in files}
    for a in files:
        la, ta = langs[a], texts[a]
        if la == "python":
            imports = _py_imports(a, ta)
            for b, names in py_index.items():
                if b != a and imports & names:
                    found.add(tuple(sorted((a, b))))
        elif la in ("javascript", "typescript", "vue", "svelte"):
            for t in _js_targets(a, ta):
                for b in files:
                    if b != a and (stems[b] == t or stems[b] == t + "/index"
                                   or b == t):
                        found.add(tuple(sorted((a, b))))
        elif la == "gdscript":
            for m in _GD_IMPORT.finditer(ta):
                target = next(g for g in m.groups() if g)
                for b in files:
                    if b != a and (b.endswith(target) or target.endswith(b)):
                        found.add(tuple(sorted((a, b))))
        # Declared-name references catch class_name (GDScript), C#, Rust, Go, Java.
        for b in files:
            if b == a:
                continue
            for name in declared[b]:
                if len(name) >= 4 and re.search(rf"\b{re.escape(name)}\b", ta):
                    found.add(tuple(sorted((a, b))))
                    break
    return found


def clusters(root: Path, files: list[str], max_size: int = 6) -> list[list[str]]:
    """Groups of related changed files (size >= 2). Singletons need no seam review."""
    parent = {f: f for f in files}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    adj = defaultdict(set)
    for a, b in edges(root, files):
        union(a, b)
        adj[a].add(b)
        adj[b].add(a)
    # Namespace languages without resolvable imports: same directory = related.
    by_dir = defaultdict(list)
    for f in files:
        if LANG.get(PurePosixPath(f).suffix.lower()) in NAMESPACE_LANGS and not adj[f]:
            by_dir[str(PurePosixPath(f).parent)].append(f)
    for group in by_dir.values():
        for f in group[1:]:
            union(group[0], f)
    groups = defaultdict(list)
    for f in files:
        groups[find(f)].append(f)
    out = []
    for members in groups.values():
        if len(members) < 2:
            continue
        members.sort()
        if len(members) <= max_size:
            out.append(members)
            continue
        # Split big components along adjacency (BFS order) into chunks of max_size.
        seen, order = set(), []
        for start in members:
            if start in seen:
                continue
            queue = deque([start])
            seen.add(start)
            while queue:
                cur = queue.popleft()
                order.append(cur)
                for n in sorted(adj[cur]):
                    if n in members and n not in seen:
                        seen.add(n)
                        queue.append(n)
        # Even split so no chunk is a lone file or exceeds max_size.
        n_chunks = -(-len(order) // max_size)
        size, extra = divmod(len(order), n_chunks)
        start = 0
        for index in range(n_chunks):
            end = start + size + (index < extra)
            out.append(sorted(order[start:end]))
            start = end
    covered = {tuple(sorted((a, b))) for group in out for a in group for b in group if a != b}
    for a, neighbors in sorted(adj.items()):
        missing = [b for b in sorted(neighbors) if tuple(sorted((a, b))) not in covered]
        for index in range(0, len(missing), max(1, max_size - 1)):
            group = [a, *missing[index:index + max(1, max_size - 1)]]
            out.append(sorted(group))
            covered.update(combinations(sorted(group), 2))
    return sorted(out)


# ---------------------------------------------------------------- packets

def t0_units(root: Path, rel: str, budget_tokens: int) -> list[dict]:
    """One packet per file, or overlapping line windows when the file is too big."""
    return text_units(rel, read_text(safe_path(root, rel)), budget_tokens)


def text_units(rel, text, budget_tokens):
    lines = text.split("\n")
    lang = LANG.get(PurePosixPath(rel).suffix.lower(), "text")
    if sum(len(line) + len(str(i)) + 4 for i, line in enumerate(lines, 1)) <= budget_tokens * CHARS_PER_TOKEN:
        return [{"file": rel, "lang": lang, "start": 1, "end": len(lines), "chunks": 1,
                 "chunk": 1}]
    capacity = max(1, int(budget_tokens * CHARS_PER_TOKEN))
    units, start = [], 0
    while start < len(lines):
        end, used = start, 0
        while end < len(lines):
            cost = len(lines[end]) + len(str(end + 1)) + 4
            if end > start and used + cost > capacity:
                break
            used += cost
            end += 1
        units.append({"file": rel, "lang": lang, "start": start + 1, "end": end,
                      "oversized_line": used > capacity})
        if end == len(lines):
            break
        start = end - min(15, (end - start) // 5)
    for i, u in enumerate(units, 1):
        u["chunks"], u["chunk"] = len(units), i
    return units
