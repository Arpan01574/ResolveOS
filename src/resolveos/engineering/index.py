"""Bounded, data-only inspection of approved Python snapshots."""

import ast
import io
import re
import tokenize
from functools import lru_cache
from typing import NamedTuple

from pydantic import Field

from resolveos.memory.contracts import Data, Label, digest
from resolveos.sandbox.workspace import EDITABLE, EXPORT, FILE_LIMIT, Files
from resolveos.sandbox.workspace import digest as revision

from .models import Details


class Locate(Data):
    query: Label
    offset: int = Field(0, ge=0, le=1000)


class Inspect(Data):
    symbol: Label
    line: int = Field(0, ge=0, le=65536)


class Symbol(NamedTuple):
    path: str
    name: str
    kind: str
    start: int
    end: int
    signature: str
    doc: str
    calls: tuple[str, ...]
    imports: tuple[str, ...]
    sha: str

    @property
    def ref(self) -> str:
        return f"{self.path}:{self.name}"


def terms(s: str) -> set[str]:
    return {
        w.rstrip("s")
        for w in re.findall(r"[a-z]{3,}", s.casefold())
        if w
        not in {
            "and",
            "the",
            "for",
            "from",
            "with",
            "this",
            "are",
            "not",
            "that",
            "was",
            "has",
            "but",
            "all",
            "can",
        }
    }


@lru_cache(maxsize=64)
def parse(path: str, source: str) -> tuple[Symbol, ...]:
    if path not in EXPORT or not path.endswith(".py") or len(source.encode()) > FILE_LIMIT:
        raise ValueError("unknown source")
    try:
        # Bound even the pre-AST work, including long flat operator chains.
        operators = 0
        for i, token in enumerate(tokenize.generate_tokens(io.StringIO(source).readline)):
            operators += int(token.type == tokenize.OP)
            if i > 12000 or operators > 3000:
                raise ValueError("parse limit")
        tree = ast.parse(source)
        nodes = list(ast.walk(tree))
        if len(nodes) > 10000:
            raise ValueError("node limit")
        imports = []
        for node in nodes:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                imports.append(ast.unparse(node)[:140])
        result: list[Symbol] = []

        def visit(current: ast.AST, prefix: str = "", depth: int = 0) -> None:
            if depth > 64 or len(result) > 256:
                raise ValueError("tree limit")
            for n in ast.iter_child_nodes(current):
                name = prefix
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    name = prefix + n.name
                    kind = (
                        "class"
                        if isinstance(n, ast.ClassDef)
                        else ("async " if isinstance(n, ast.AsyncFunctionDef) else "")
                        + ("method" if prefix else "function")
                    )
                    signature = (
                        n.name
                        if isinstance(n, ast.ClassDef)
                        else n.name + "(" + ast.unparse(n.args) + ")"
                    )
                    calls = tuple(
                        dict.fromkeys(
                            ast.unparse(c.func)[:96]
                            if isinstance(c.func, (ast.Name, ast.Attribute))
                            else "<dynamic>"
                            for c in ast.walk(n)
                            if isinstance(c, ast.Call)
                        )
                    )
                    result.append(
                        Symbol(
                            path,
                            name,
                            kind,
                            min([n.lineno, *[d.lineno for d in n.decorator_list]]),
                            n.end_lineno or n.lineno,
                            signature[:200],
                            (ast.get_docstring(n) or "")[:160],
                            calls[:32],
                            tuple(imports[:20]),
                            digest(source),
                        )
                    )
                    name += "."
                visit(n, name, depth + 1)

        visit(tree)
        return tuple(result)
    except (SyntaxError, RecursionError, tokenize.TokenError, OverflowError, MemoryError):
        raise ValueError("invalid or complex source") from None


def symbols(files: Files) -> list[Symbol]:
    if set(files) != set(EXPORT):
        raise ValueError("unexpected snapshot")
    return [s for p in sorted(files) if p.endswith(".py") for s in parse(p, files[p])]


def overview(files: Files) -> Details:
    return dict(
        revision=revision(files),
        files=[dict(path=p, size=len(files[p].encode()), editable=p in EDITABLE) for p in EXPORT],
        entry="collection_crm/__main__.py",
    )


def locate(files: Files, request: Locate, symptom: str) -> Details:
    words = terms(request.query)
    context = terms(symptom[:2400])
    ranked: list[Details] = []
    for s in symbols(files):
        lines = files[s.path].splitlines()[s.start - 1 : s.end]
        line_hits = [terms(line) & (words | context) for line in lines]
        names = terms(s.name)
        matches = set().union(*line_hits)
        score = (
            6 * len(names & words)
            + 3 * len(matches & words)
            + 2 * len(terms(s.path) & words)
            + len(matches & context)
        )
        if score:
            ranked.append(
                dict(
                    symbol=s.ref,
                    start=s.start,
                    end=s.end,
                    sha=s.sha,
                    score=score,
                    matches=sorted(matches)[:10],
                    lines=sorted(
                        [s.start + i for i, h in enumerate(line_hits) if h],
                        key=lambda i: -len(line_hits[i - s.start]),
                    )[:5],
                )
            )
    ranked.sort(key=lambda x: (-x["score"], x["symbol"]))
    return dict(
        revision=revision(files),
        possible=ranked[request.offset : request.offset + 6],
        total=len(ranked),
        uncertainty="lexical overlap only",
    )


def inspect(files: Files, request: Inspect) -> Details:
    index = symbols(files)
    matches = [s for s in index if s.ref == request.symbol]
    if len(matches) != 1:
        raise ValueError("missing or ambiguous symbol")
    s = matches[0]
    start = request.line or s.start
    if not s.start <= start <= s.end:
        raise ValueError("line outside symbol")
    callers = [
        x.ref for x in index if any(c.split(".")[-1] == s.name.split(".")[-1] for c in x.calls)
    ]
    return dict(
        revision=revision(files),
        symbol=s.ref,
        sha=s.sha,
        kind=s.kind,
        start=s.start,
        end=s.end,
        signature=s.signature,
        doc=s.doc,
        calls=s.calls[:10],
        imports=s.imports[:6],
        possible_callers=callers[:6],
        uncertainty="static names only, dynamic dispatch unresolved",
        first=start,
        source="\n".join(files[s.path].splitlines()[start - 1 : min(start + 39, s.end)])[:1800],
    )
