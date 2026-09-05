"""
analyzer.py
-----------
Performs deep AST-based analysis of Python code blocks to extract
structural and complexity metrics. These metrics are fed as enriched
context into the comment generation prompts, enabling the LLM to write
far more accurate, specific comments than it could from raw source alone.

Metrics computed per block:
  - Cyclomatic complexity (McCabe)
  - Parameter count + names
  - Return type annotation presence
  - Raises / exception types
  - Nested function/class depth
  - Decorator names
  - Type annotation coverage
  - Async status
  - Whether it calls super()
  - Line count
"""

import ast
import textwrap
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class BlockMetrics:
    """Holds all structural metrics for a single function or class block."""

    name: str
    kind: str  # "function" or "class"

    # Size
    line_count: int = 0

    # Function-specific
    param_names: List[str] = field(default_factory=list)
    param_count: int = 0
    has_return_annotation: bool = False
    return_annotation: str = ""
    raises: List[str] = field(default_factory=list)
    is_async: bool = False
    calls_super: bool = False
    has_yield: bool = False
    has_type_annotations: bool = False

    # Decorators
    decorator_names: List[str] = field(default_factory=list)

    # Complexity
    cyclomatic_complexity: int = 1
    max_nesting_depth: int = 0

    # Class-specific
    method_names: List[str] = field(default_factory=list)
    has_init: bool = False
    base_classes: List[str] = field(default_factory=list)

    def complexity_label(self) -> str:
        """Return a human-readable complexity label."""
        cc = self.cyclomatic_complexity
        if cc <= 2:
            return "simple"
        elif cc <= 5:
            return "moderate"
        elif cc <= 10:
            return "complex"
        else:
            return "highly complex"

    def to_context_string(self) -> str:
        """
        Build a compact natural-language summary of this block's metrics to
        prepend to the LLM prompt, giving the model structural context that
        is not obvious from just reading the raw source.
        """
        parts = []

        if self.kind == "function":
            if self.is_async:
                parts.append("async function")
            if self.param_count > 0:
                param_str = ", ".join(self.param_names)
                parts.append(f"takes {self.param_count} parameter(s): [{param_str}]")
            if self.has_return_annotation:
                parts.append(f"returns {self.return_annotation}")
            if self.raises:
                parts.append(f"may raise: {', '.join(self.raises)}")
            if self.has_yield:
                parts.append("is a generator (uses yield)")
            if self.calls_super:
                parts.append("calls super()")
            if self.decorator_names:
                parts.append(f"decorated with: {', '.join(self.decorator_names)}")
            cc = self.cyclomatic_complexity
            parts.append(f"cyclomatic complexity: {cc} ({self.complexity_label()})")
            if self.max_nesting_depth > 2:
                parts.append(f"max nesting depth: {self.max_nesting_depth}")
        else:
            # Class
            if self.base_classes:
                parts.append(f"inherits from: {', '.join(self.base_classes)}")
            if self.has_init:
                parts.append("has __init__")
            if self.method_names:
                parts.append(f"methods: {', '.join(self.method_names[:8])}")
            if self.decorator_names:
                parts.append(f"decorated with: {', '.join(self.decorator_names)}")

        parts.append(f"line count: {self.line_count}")
        return "; ".join(parts) + "."


def _count_cyclomatic_complexity(node: ast.AST) -> int:
    """
    Compute McCabe cyclomatic complexity for a function or class AST node.
    Complexity = 1 + number of branches (if, elif, for, while, except,
    with, assert, and/or boolean ops, ternary expressions).
    """
    complexity = 1
    for child in ast.walk(node):
        if isinstance(
            child,
            (
                ast.If,
                ast.For,
                ast.While,
                ast.ExceptHandler,
                ast.With,
                ast.Assert,
                ast.comprehension,
            ),
        ):
            complexity += 1
        elif isinstance(child, ast.BoolOp):
            # Each `and`/`or` adds complexity equal to number of extra values
            complexity += len(child.values) - 1
        elif isinstance(child, ast.IfExp):
            # Ternary expression
            complexity += 1
    return complexity


def _get_max_nesting_depth(node: ast.AST, current_depth: int = 0) -> int:
    """Recursively compute the deepest nesting level of control-flow blocks."""
    max_depth = current_depth
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.If, ast.For, ast.While, ast.With, ast.Try)):
            child_depth = _get_max_nesting_depth(child, current_depth + 1)
            max_depth = max(max_depth, child_depth)
        else:
            child_depth = _get_max_nesting_depth(child, current_depth)
            max_depth = max(max_depth, child_depth)
    return max_depth


def _annotation_to_str(annotation: Optional[ast.expr]) -> str:
    """Convert an AST annotation node to a readable string."""
    if annotation is None:
        return ""
    try:
        return ast.unparse(annotation)
    except Exception:
        return ""


def analyze_block(source: str, name: str, kind: str) -> BlockMetrics:
    """
    Parse `source` with the AST and extract all structural metrics,
    returning a populated BlockMetrics instance.

    Args:
        source: The raw source code of the function or class block.
        name: The function/class name (used as a fallback label).
        kind: "function" or "class".

    Returns:
        A BlockMetrics instance with all metrics populated.
    """
    metrics = BlockMetrics(name=name, kind=kind)
    metrics.line_count = source.count("\n") + 1

    # Dedent so ast.parse can handle method bodies extracted with indentation
    try:
        dedented = textwrap.dedent(source)
        tree = ast.parse(dedented)
    except SyntaxError:
        return metrics  # Return with defaults on parse failure

    # Find the top-level function or class node
    target_node: Optional[ast.AST] = None
    for node in ast.walk(tree):
        if kind == "function" and isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            target_node = node
            break
        elif kind == "class" and isinstance(node, ast.ClassDef):
            target_node = node
            break

    if target_node is None:
        return metrics

    # --- Decorators ---
    for dec in getattr(target_node, "decorator_list", []):
        if isinstance(dec, ast.Name):
            metrics.decorator_names.append(dec.id)
        elif isinstance(dec, ast.Attribute):
            metrics.decorator_names.append(f"{ast.unparse(dec)}")
        elif isinstance(dec, ast.Call):
            func = dec.func
            if isinstance(func, ast.Name):
                metrics.decorator_names.append(func.id)
            elif isinstance(func, ast.Attribute):
                metrics.decorator_names.append(ast.unparse(func))

    if kind == "function":
        fn_node = target_node

        # Async
        metrics.is_async = isinstance(fn_node, ast.AsyncFunctionDef)

        # Parameters
        args = fn_node.args
        all_args = (
            args.args
            + args.posonlyargs
            + args.kwonlyargs
            + ([args.vararg] if args.vararg else [])
            + ([args.kwarg] if args.kwarg else [])
        )
        param_names = [a.arg for a in all_args if a.arg != "self" and a.arg != "cls"]
        metrics.param_names = param_names
        metrics.param_count = len(param_names)

        # Type annotations
        annotated = sum(1 for a in all_args if a.annotation is not None)
        metrics.has_type_annotations = annotated > 0

        # Return annotation
        if fn_node.returns is not None:
            metrics.has_return_annotation = True
            metrics.return_annotation = _annotation_to_str(fn_node.returns)

        # Cyclomatic complexity
        metrics.cyclomatic_complexity = _count_cyclomatic_complexity(fn_node)

        # Max nesting depth
        metrics.max_nesting_depth = _get_max_nesting_depth(fn_node)

        # Raises
        for node in ast.walk(fn_node):
            if isinstance(node, ast.Raise) and node.exc is not None:
                exc_str = _annotation_to_str(node.exc)
                if exc_str and exc_str not in metrics.raises:
                    metrics.raises.append(exc_str)

        # Yield (generator)
        for node in ast.walk(fn_node):
            if isinstance(node, (ast.Yield, ast.YieldFrom)):
                metrics.has_yield = True
                break

        # Calls super()
        for node in ast.walk(fn_node):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name) and func.id == "super":
                    metrics.calls_super = True
                    break

    else:
        # Class node
        class_node = target_node

        # Base classes
        for base in class_node.bases:
            try:
                metrics.base_classes.append(ast.unparse(base))
            except Exception:
                pass

        # Methods
        for item in class_node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                metrics.method_names.append(item.name)
                if item.name == "__init__":
                    metrics.has_init = True

        # Complexity of whole class
        metrics.cyclomatic_complexity = _count_cyclomatic_complexity(class_node)

    return metrics
