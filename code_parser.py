"""
code_parser.py
--------------
Uses Python's built-in `ast` module to parse a Python source file and
identify every function and class definition, along with the exact
source lines that make up each block.

Renamed from parser.py to avoid shadowing Python's stdlib `parser` module.
This module does NOT modify any code — it only reads and analyzes it.
"""

import ast
from dataclasses import dataclass
from typing import List


@dataclass
class CodeBlock:
    """Represents a single function or class definition found in the source."""
    name: str                 # function/class name
    kind: str                 # "function" or "class"
    start_line: int            # 1-indexed line where "def"/"class" starts
    end_line: int               # 1-indexed last line of the block (inclusive)
    indent: str                 # leading whitespace of the def/class line
    source: str                  # the exact source code of this block


def _get_indent(line: str) -> str:
    """Return the leading whitespace (spaces/tabs) of a line."""
    return line[: len(line) - len(line.lstrip())]


def extract_code_blocks(
    source_code: str,
    skip_trivial: bool = False,
    top_level_only: bool = False,
) -> List[CodeBlock]:
    """
    Parse `source_code` and return a list of CodeBlock objects, one for each
    function/class definition found.

    Args:
        source_code: the full text of the .py file.
        skip_trivial: if True, skip one-line functions (e.g. `def f(): pass`).
        top_level_only: if True, skip functions/classes that are nested
            inside another function (helper closures). Top-level functions,
            top-level classes, and methods defined directly inside a class
            are still included either way - only defs nested inside a
            function body are affected by this flag.

    Returns:
        A list of CodeBlock instances, ordered by their appearance in the file.
    """
    tree = ast.parse(source_code)
    lines = source_code.splitlines()
    blocks: List[CodeBlock] = []

    def _make_block(node) -> CodeBlock:
        # node.lineno points to the `def`/`class` line itself, NOT any
        # decorators above it. If we insert a comment there, it ends up
        # sandwiched between the decorators and the def/class line
        # (e.g. "@staticmethod" / "# comment" / "def foo():"), which is
        # syntactically valid but looks wrong. Instead, anchor the
        # comment above the first decorator when decorators are present.
        if getattr(node, "decorator_list", None):
            start_line = min(dec.lineno for dec in node.decorator_list)
        else:
            start_line = node.lineno  # 1-indexed
        end_line = getattr(node, "end_lineno", node.lineno)  # Python 3.8+

        kind = "class" if isinstance(node, ast.ClassDef) else "function"
        def_line = lines[start_line - 1]
        indent = _get_indent(def_line)
        block_source = "\n".join(lines[start_line - 1 : end_line])

        return CodeBlock(
            name=node.name,
            kind=kind,
            start_line=start_line,
            end_line=end_line,
            indent=indent,
            source=block_source,
        )

    def visit(node, inside_function: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if top_level_only and inside_function:
                    # This def/class is nested inside a function (a helper
                    # closure) - skip it entirely, including any further
                    # nesting inside it, when top_level_only is set.
                    continue

                # Use the real def/class line (not the decorator-adjusted
                # start) to judge triviality, so a decorated one-liner like
                # "@property\ndef f(): return 1" is still correctly seen as
                # trivial rather than "non-trivial" just because it has a
                # decorator above it.
                end_line = getattr(child, "end_lineno", child.lineno)
                is_trivial = end_line - child.lineno < 1
                if not (skip_trivial and is_trivial):
                    blocks.append(_make_block(child))

                is_function = isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                visit(child, inside_function=inside_function or is_function)
            else:
                visit(child, inside_function=inside_function)

    visit(tree, inside_function=False)

    # Sort by start_line so insertion logic can process top-to-bottom safely.
    blocks.sort(key=lambda b: b.start_line)
    return blocks


def validate_python_syntax(source_code: str) -> bool:
    """Return True if source_code is syntactically valid Python."""
    try:
        ast.parse(source_code)
        return True
    except SyntaxError:
        return False
