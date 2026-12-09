"""Static structure of a Python repository: modules, classes, functions, imports, calls.

Call resolution is deliberately conservative and every CALLS edge records how it was resolved:
  exact - name / module attribute resolved through the import graph (incl. star re-exports)
  self  - self.method() / cls.method() resolved through the class and its in-repo bases
  typed - var.method() where var's class is known from `var = Cls(...)`, `with Cls() as var`
          or an annotation `var: Cls`
  name  - fallback: the method name is unique across the repository
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

SKIP_DIRS = {".git", ".venv", "venv", "build", "dist", "docs", "__pycache__", "node_modules"}
# Method names too generic to resolve by name alone.
NAME_FALLBACK_STOPLIST = {
    "get", "set", "read", "write", "close", "open", "send", "update", "items", "keys", "values",
    "copy", "pop", "append", "extend", "encode", "decode", "join", "split", "format", "start",
    "stop", "run", "call", "request", "stream", "iter", "next", "aclose", "aread", "raise_for_status",
}


@dataclass
class FunctionInfo:
    id: str
    name: str
    kind: str  # function | method | test
    module: str  # module id (path)
    class_id: str | None
    signature: str
    doc: str
    lineno: int
    end_lineno: int
    source: str
    node: ast.AST = field(repr=False)


@dataclass
class ClassInfo:
    id: str
    name: str
    module: str
    lineno: int
    base_exprs: list[ast.expr] = field(repr=False)
    bases: list[str] = field(default_factory=list)
    methods: dict[str, str] = field(default_factory=dict)  # name -> function id


@dataclass
class ModuleInfo:
    id: str  # path relative to repo root
    dotted: str
    is_test: bool
    loc: int
    tree: ast.Module = field(repr=False)
    defs: dict[str, str] = field(default_factory=dict)  # local name -> class/function id
    aliases: dict[str, str] = field(default_factory=dict)  # local name -> dotted target
    star_from: list[str] = field(default_factory=list)  # dotted modules imported with *
    all_names: list[str] | None = None
    imports: set[str] = field(default_factory=set)  # module ids


@dataclass
class CodeGraph:
    modules: dict[str, ModuleInfo] = field(default_factory=dict)
    classes: dict[str, ClassInfo] = field(default_factory=dict)
    functions: dict[str, FunctionInfo] = field(default_factory=dict)
    calls: dict[tuple[str, str], dict] = field(default_factory=dict)  # (caller, callee) -> props
    public: set[str] = field(default_factory=set)


@dataclass
class _Ctx:
    module: str
    class_id: str | None
    vars: dict[str, str]


def _decorator_names(node) -> list[str]:
    out = []
    for d in node.decorator_list:
        d = d.func if isinstance(d, ast.Call) else d
        out.append(d.attr if isinstance(d, ast.Attribute) else getattr(d, "id", ""))
    return out


def _dotted(path: Path) -> str:
    parts = list(path.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _is_test_module(path: Path) -> bool:
    return path.parts[0] in {"tests", "test"} or path.name.startswith("test_")


class RepoParser:
    def __init__(self, root: Path, include: list[str]):
        self.root = root
        self.include = include
        self.g = CodeGraph()
        self.by_dotted: dict[str, str] = {}  # dotted module -> module id
        self._names_index: dict[str, list[str]] = {}
        self._properties: set[str] = set()
        self._subclasses: dict[str, set[str]] = {}
        self._attr_types: dict[str, dict[str, str]] = {}

    # ---------------------------------------------------------------- discovery
    def parse(self) -> CodeGraph:
        for top in self.include:
            for path in sorted((self.root / top).rglob("*.py")):
                rel = path.relative_to(self.root)
                if any(p in SKIP_DIRS for p in rel.parts):
                    continue
                self._load_module(rel)
        for mod in self.g.modules.values():
            self._collect_imports(mod)
        for cls in self.g.classes.values():
            cls.bases = [b for b in (self._resolve_expr(cls.module, e) for e in cls.base_exprs)
                         if b in self.g.classes]
        for cls in self.g.classes.values():  # transitive subclasses for Class Hierarchy Analysis
            stack, seen = list(cls.bases), set()
            while stack:
                b = stack.pop()
                if b in seen:
                    continue
                seen.add(b)
                self._subclasses.setdefault(b, set()).add(cls.id)
                stack.extend(self.g.classes[b].bases)
        for fn in self.g.functions.values():
            self._names_index.setdefault(fn.name, []).append(fn.id)
        self._collect_attr_types()
        for fn in self.g.functions.values():
            self._collect_calls(fn)
        self._mark_public()
        return self.g

    def _load_module(self, rel: Path) -> None:
        text = (self.root / rel).read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return
        mid = rel.as_posix()
        mod = ModuleInfo(mid, _dotted(rel), _is_test_module(rel), text.count("\n") + 1, tree)
        self.g.modules[mid] = mod
        self.by_dotted[mod.dotted] = mid
        lines = text.splitlines()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fid = f"{mod.dotted}.{node.name}"
                kind = "test" if mod.is_test and node.name.startswith("test") else "function"
                self._add_function(fid, node, mod, None, kind, lines)
                mod.defs[node.name] = fid
            elif isinstance(node, ast.ClassDef):
                cid = f"{mod.dotted}.{node.name}"
                cls = ClassInfo(cid, node.name, mid, node.lineno, list(node.bases))
                self.g.classes[cid] = cls
                mod.defs[node.name] = cid
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        decos = _decorator_names(sub)
                        if "setter" in decos or "deleter" in decos or "overload" in decos:
                            continue  # keep the property getter / implementation under the shared qualname
                        fid = f"{cid}.{sub.name}"
                        if "property" in decos or "cached_property" in decos:
                            self._properties.add(fid)
                        is_test = mod.is_test and node.name.startswith("Test") and sub.name.startswith("test")
                        self._add_function(fid, sub, mod, cid, "test" if is_test else "method", lines)
                        cls.methods[sub.name] = fid
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "__all__" and isinstance(node.value, (ast.List, ast.Tuple)):
                        mod.all_names = [e.value for e in node.value.elts
                                         if isinstance(e, ast.Constant) and isinstance(e.value, str)]

    def _add_function(self, fid, node, mod, class_id, kind, lines) -> None:
        sig = f"({ast.unparse(node.args)})"
        if node.returns is not None:
            sig += f" -> {ast.unparse(node.returns)}"
        end = getattr(node, "end_lineno", node.lineno) or node.lineno
        self.g.functions[fid] = FunctionInfo(
            id=fid, name=node.name, kind=kind, module=mod.id, class_id=class_id, signature=sig,
            doc=(ast.get_docstring(node) or "").strip()[:600], lineno=node.lineno, end_lineno=end,
            source="\n".join(lines[node.lineno - 1:min(end, node.lineno + 24)]), node=node,
        )

    # ---------------------------------------------------------------- imports
    def _resolve_relative(self, mod: ModuleInfo, level: int, target: str | None) -> str:
        pkg = mod.dotted.split(".")
        if not mod.id.endswith("__init__.py"):
            pkg = pkg[:-1]
        if level > 1:
            pkg = pkg[: len(pkg) - (level - 1)]
        return ".".join(pkg + ([target] if target else []))

    def _collect_imports(self, mod: ModuleInfo) -> None:
        for node in ast.walk(mod.tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.asname:
                        mod.aliases[a.asname] = a.name
                    else:
                        top = a.name.split(".")[0]
                        mod.aliases.setdefault(top, top)
                    self._link_import(mod, a.name)
            elif isinstance(node, ast.ImportFrom):
                base = self._resolve_relative(mod, node.level, node.module) if node.level else (node.module or "")
                self._link_import(mod, base)
                for a in node.names:
                    if a.name == "*":
                        mod.star_from.append(base)
                        continue
                    full = f"{base}.{a.name}"
                    mod.aliases[a.asname or a.name] = full
                    self._link_import(mod, full)

    def _link_import(self, mod: ModuleInfo, dotted: str) -> None:
        target = self.by_dotted.get(dotted)
        if target and target != mod.id:
            mod.imports.add(target)

    # ---------------------------------------------------------------- symbol resolution
    def resolve_symbol(self, dotted: str, _depth: int = 0) -> str | None:
        """Map a dotted name (e.g. 'httpx.Client') to a class/function id, following re-exports."""
        if _depth > 12:
            return None
        if dotted in self.g.functions or dotted in self.g.classes:
            return dotted
        if dotted in self.by_dotted:
            return None  # a module, not a symbol
        head, _, name = dotted.rpartition(".")
        if not head:
            return None
        # attribute of a class (method)
        if head in self.g.classes:
            return self.method_of(head, name)
        mid = self.by_dotted.get(head)
        if mid is None:
            owner = self.resolve_symbol(head, _depth + 1)
            return self.method_of(owner, name) if owner in self.g.classes else None
        return self._lookup_in_module(self.g.modules[mid], name, _depth + 1)

    def _lookup_in_module(self, mod: ModuleInfo, name: str, depth: int) -> str | None:
        if name in mod.defs:
            return mod.defs[name]
        if name in mod.aliases:
            return self.resolve_symbol(mod.aliases[name], depth)
        for star in mod.star_from:
            mid = self.by_dotted.get(star)
            if mid:
                hit = self._lookup_in_module(self.g.modules[mid], name, depth + 1)
                if hit:
                    return hit
        return None

    def method_of(self, class_id: str, name: str, _seen: frozenset = frozenset()) -> str | None:
        cls = self.g.classes.get(class_id)
        if cls is None or class_id in _seen:
            return None
        if name in cls.methods:
            return cls.methods[name]
        for base in cls.bases:
            hit = self.method_of(base, name, _seen | {class_id})
            if hit:
                return hit
        return None

    def _resolve_expr(self, module_id: str, expr: ast.expr) -> str | None:
        """Resolve a Name/Attribute expression in a module's namespace to a symbol id."""
        mod = self.g.modules[module_id]
        if isinstance(expr, ast.Name):
            return self._lookup_in_module(mod, expr.id, 0)
        if isinstance(expr, ast.Attribute):
            chain = []
            cur: ast.expr = expr
            while isinstance(cur, ast.Attribute):
                chain.append(cur.attr)
                cur = cur.value
            if isinstance(cur, ast.Name):
                root = mod.aliases.get(cur.id) or (mod.defs.get(cur.id))
                if root:
                    return self.resolve_symbol(".".join([root] + chain[::-1]))
        return None

    # ---------------------------------------------------------------- type inference
    def _ann_type(self, module_id: str, ann: ast.expr | None) -> str | None:
        """Repository class named by an annotation: X, "X", X | None, Optional[X], Union[X, ...], typing.Type[X]."""
        if ann is None:
            return None
        if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
            try:
                ann = ast.parse(ann.value, mode="eval").body
            except SyntaxError:
                return None
        if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
            return self._ann_type(module_id, ann.left) or self._ann_type(module_id, ann.right)
        if isinstance(ann, ast.Subscript):
            head = ann.value.attr if isinstance(ann.value, ast.Attribute) else getattr(ann.value, "id", "")
            if head in ("Optional", "Union", "Type", "Annotated"):
                elts = ann.slice.elts if isinstance(ann.slice, ast.Tuple) else [ann.slice]
                for e in elts:
                    t = self._ann_type(module_id, e)
                    if t:
                        return t
            return None
        t = self._resolve_expr(module_id, ann)
        return t if t in self.g.classes else None

    def _return_type(self, fid: str | None) -> str | None:
        f = self.g.functions.get(fid) if fid else None
        if f is None:
            return None
        if f.name == "__init__" and f.class_id:
            return f.class_id
        return self._ann_type(f.module, f.node.returns)

    def _attr_type(self, class_id: str, attr: str, _seen: frozenset = frozenset()) -> str | None:
        if class_id in _seen:
            return None
        t = self._attr_types.get(class_id, {}).get(attr)
        if t:
            return t
        for base in self.g.classes[class_id].bases:
            t = self._attr_type(base, attr, _seen | {class_id})
            if t:
                return t
        return None

    def infer(self, expr: ast.expr, ctx: "_Ctx") -> str | None:
        """Best-effort static type (a repository class id) of an expression."""
        if isinstance(expr, ast.Name):
            if expr.id in ("self", "cls") and ctx.class_id:
                return ctx.class_id
            return ctx.vars.get(expr.id)
        if isinstance(expr, ast.Await):
            return self.infer(expr.value, ctx)
        if isinstance(expr, ast.Call):
            sym = self._resolve_expr(ctx.module, expr.func)
            if sym in self.g.classes:
                return sym
            return self._return_type(self.resolve_callee(expr.func, ctx)[0])
        if isinstance(expr, ast.Attribute):
            owner = self.infer(expr.value, ctx)
            if owner:
                fid = self.method_of(owner, expr.attr)
                if fid in self._properties:
                    return self._return_type(fid)
                return self._attr_type(owner, expr.attr)
            sym = self._resolve_expr(ctx.module, expr)
            return sym if sym in self.g.classes else None
        if isinstance(expr, ast.Subscript):
            owner = self.infer(expr.value, ctx)
            return self._return_type(self.method_of(owner, "__getitem__")) if owner else None
        return None

    def resolve_callee(self, func: ast.expr, ctx: "_Ctx") -> tuple[str | None, str | None]:
        if isinstance(func, ast.Attribute):
            v = func.value
            if (isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "super"
                    and ctx.class_id):
                for base in self.g.classes[ctx.class_id].bases:
                    hit = self.method_of(base, func.attr)
                    if hit:
                        return hit, "self"
                return None, None
            owner = self.infer(v, ctx)
            if owner:
                hit = self.method_of(owner, func.attr)
                if hit:
                    return hit, ("self" if isinstance(v, ast.Name) and v.id in ("self", "cls") else "typed")
        sym = self._resolve_expr(ctx.module, func)
        if sym in self.g.functions:
            return sym, "exact"
        if sym in self.g.classes:
            return self.method_of(sym, "__init__"), "exact"
        if isinstance(func, ast.Attribute):
            name = func.attr
            cands = [c for c in self._names_index.get(name, []) if self.g.functions[c].kind != "test"]
            if len(cands) == 1 and name not in NAME_FALLBACK_STOPLIST and not name.startswith("__"):
                return cands[0], "name"
        return None, None

    def _ctx_for(self, fn: FunctionInfo) -> "_Ctx":
        ctx = _Ctx(fn.module, fn.class_id, {})
        a = fn.node.args
        for arg in a.posonlyargs + a.args + a.kwonlyargs:
            t = self._ann_type(fn.module, arg.annotation)
            if t:
                ctx.vars[arg.arg] = t
        return ctx

    def _collect_attr_types(self) -> None:
        """Types of instance attributes: `self.x = Cls(...)`, `self.x = param: Cls`, `x: Cls` in the class body."""
        self._attr_types: dict[str, dict[str, str]] = {}
        for _ in range(2):  # second pass resolves attributes typed through other attributes
            for cls in self.g.classes.values():
                types = self._attr_types.setdefault(cls.id, {})
                for name, fid in cls.methods.items():
                    fn = self.g.functions[fid]
                    ctx = self._ctx_for(fn)
                    for node in ast.walk(fn.node):
                        targets, value, ann = [], None, None
                        if isinstance(node, ast.Assign):
                            targets, value = node.targets, node.value
                        elif isinstance(node, ast.AnnAssign):
                            targets, value, ann = [node.target], node.value, node.annotation
                        for tgt in targets:
                            if (isinstance(tgt, ast.Attribute) and isinstance(tgt.value, ast.Name)
                                    and tgt.value.id == "self"):
                                t = self._ann_type(fn.module, ann) or (self.infer(value, ctx) if value else None)
                                if t:
                                    types.setdefault(tgt.attr, t)
            for mod in self.g.modules.values():
                for node in ast.walk(mod.tree):
                    if isinstance(node, ast.ClassDef):
                        cid = f"{mod.dotted}.{node.name}"
                        for stmt in node.body:
                            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                                t = self._ann_type(mod.id, stmt.annotation)
                                if t and cid in self._attr_types:
                                    self._attr_types[cid].setdefault(stmt.target.id, t)

    def _overrides(self, fid: str) -> list[str]:
        """Class Hierarchy Analysis: a call to Base.m may dispatch to any subclass override of m."""
        f = self.g.functions[fid]
        if not f.class_id:
            return []
        return [self.g.classes[s].methods[f.name] for s in self._subclasses.get(f.class_id, ())
                if f.name in self.g.classes[s].methods]

    # ---------------------------------------------------------------- calls
    def _collect_calls(self, fn: FunctionInfo) -> None:
        ctx = self._ctx_for(fn)

        def edge(callee: str | None, line: int, how: str | None) -> None:
            if not callee or callee == fn.id:
                return
            self.g.calls.setdefault((fn.id, callee), {"line": line, "resolution": how})
            for o in self._overrides(callee):
                if o != fn.id:
                    self.g.calls.setdefault((fn.id, o), {"line": line, "resolution": "override"})

        def dunder(owner: str | None, name: str, line: int) -> None:
            if owner:
                edge(self.method_of(owner, name), line, "dunder")

        nodes = [n for n in ast.walk(fn.node) if n is not fn.node]
        nodes.sort(key=lambda n: (getattr(n, "lineno", 0), getattr(n, "col_offset", 0)))
        for node in nodes:
            line = getattr(node, "lineno", fn.lineno)
            if isinstance(node, ast.Assign):
                t = self.infer(node.value, ctx)
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and t:
                        ctx.vars[tgt.id] = t
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                t = self._ann_type(fn.module, node.annotation) or (
                    self.infer(node.value, ctx) if node.value else None)
                if t:
                    ctx.vars[node.target.id] = t
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                is_async = isinstance(node, ast.AsyncWith)
                for item in node.items:
                    t = self.infer(item.context_expr, ctx)
                    dunder(t, "__aenter__" if is_async else "__enter__", line)
                    dunder(t, "__aexit__" if is_async else "__exit__", line)
                    if t and isinstance(item.optional_vars, ast.Name):
                        enter = self.method_of(t, "__aenter__" if is_async else "__enter__")
                        ctx.vars[item.optional_vars.id] = self._return_type(enter) or t
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                dunder(self.infer(node.iter, ctx),
                       "__aiter__" if isinstance(node, ast.AsyncFor) or getattr(node, "is_async", 0) else "__iter__",
                       getattr(node, "lineno", getattr(node.iter, "lineno", line)))
            elif isinstance(node, ast.Call):
                callee, how = self.resolve_callee(node.func, ctx)
                edge(callee, line, how)
                if isinstance(node.func, ast.Name) and node.args:
                    special = {"str": "__str__", "repr": "__repr__", "len": "__len__", "bool": "__bool__",
                               "iter": "__iter__", "next": "__next__", "hash": "__hash__"}.get(node.func.id)
                    if special:
                        dunder(self.infer(node.args[0], ctx), special, line)
            elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                owner = self.infer(node.value, ctx)
                if owner:
                    fid = self.method_of(owner, node.attr)
                    if fid in self._properties:
                        edge(fid, line, "property")
            elif isinstance(node, ast.Subscript):
                name = {ast.Load: "__getitem__", ast.Store: "__setitem__", ast.Del: "__delitem__"}[type(node.ctx)]
                dunder(self.infer(node.value, ctx), name, line)
            elif isinstance(node, ast.Compare):
                for op, right in zip(node.ops, node.comparators):
                    if isinstance(op, (ast.In, ast.NotIn)):
                        dunder(self.infer(right, ctx), "__contains__", line)
                    elif isinstance(op, (ast.Eq, ast.NotEq)):
                        dunder(self.infer(node.left, ctx), "__eq__", line)
            elif isinstance(node, ast.FormattedValue):
                dunder(self.infer(node.value, ctx), "__str__", line)
            elif isinstance(node, (ast.If, ast.While, ast.IfExp)):
                dunder(self.infer(node.test, ctx), "__bool__", line)
            elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
                dunder(self.infer(node.operand, ctx), "__bool__", line)
            elif isinstance(node, ast.BoolOp):
                for v in node.values:
                    dunder(self.infer(v, ctx), "__bool__", line)

    # ---------------------------------------------------------------- public API
    def _mark_public(self) -> None:
        for mod in self.g.modules.values():
            if mod.is_test or mod.all_names is None or "." in mod.dotted:
                continue  # only top-level package __all__ defines the public surface
            for name in mod.all_names:
                sym = self._lookup_in_module(mod, name, 0)
                if sym in self.g.functions:
                    self.g.public.add(sym)
                elif sym in self.g.classes:
                    self._mark_class_public(sym, set())

    def _mark_class_public(self, cid: str, seen: set) -> None:
        if cid in seen:
            return
        seen.add(cid)
        cls = self.g.classes[cid]
        for name, fid in cls.methods.items():
            if not name.startswith("_") or name == "__init__":
                self.g.public.add(fid)
        for b in cls.bases:
            self._mark_class_public(b, seen)


def parse_repo(root: Path, include: list[str]) -> CodeGraph:
    return RepoParser(root, include).parse()
