"""Код должен работать на Python 3.9 (python3 из Apple Command Line Tools)."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

FILES = sorted(Path("tools").glob("*.py")) + sorted(Path("tests").glob("*.py"))


def _has_future_annotations(tree: ast.Module) -> bool:
    return any(isinstance(n, ast.ImportFrom) and n.module == "__future__"
               and any(a.name == "annotations" for a in n.names) for n in tree.body)


def _annotations(tree: ast.AST):
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = n.args
            for a in args.posonlyargs + args.args + args.kwonlyargs + [args.vararg, args.kwarg]:
                if a is not None and a.annotation is not None:
                    yield a.annotation
            if n.returns is not None:
                yield n.returns
        elif isinstance(n, ast.AnnAssign):
            yield n.annotation


def _has_bitor(node: ast.AST) -> bool:
    return any(isinstance(x, ast.BinOp) and isinstance(x.op, ast.BitOr) for x in ast.walk(node))


@pytest.mark.parametrize("path", FILES, ids=str)
def test_file_parses_as_python39(path):
    ast.parse(path.read_text("utf-8"), filename=str(path), feature_version=(3, 9))


@pytest.mark.parametrize("path", FILES, ids=str)
def test_pep604_annotations_need_future_import(path):
    tree = ast.parse(path.read_text("utf-8"))
    if any(_has_bitor(a) for a in _annotations(tree)):
        assert _has_future_annotations(tree), f"{path}: X | Y в аннотации без from __future__ import annotations"


@pytest.mark.parametrize("path", FILES, ids=str)
def test_no_pep604_unions_at_runtime(path):
    """isinstance(x, A | B) и подобное падает на 3.9 даже с __future__."""
    tree = ast.parse(path.read_text("utf-8"))
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and getattr(n.func, "id", None) in ("isinstance", "issubclass"):
            assert not _has_bitor(n.args[1]), f"{path}:{n.lineno}: isinstance с X | Y"
