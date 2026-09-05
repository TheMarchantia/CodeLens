"""
inserter.py
-----------
Takes the original source code, the list of CodeBlock objects (from
code_parser.py), and the generated comments (from commenter.py), and
produces a new version of the source with a comment inserted directly
above each function/class definition.

Design goal: NEVER touch, reorder, or reformat any existing line of code.
We only insert new comment lines. Black formatting (a separate, later step
in formatter.py) is what makes the final output look clean.
"""

from typing import Dict, List

from code_parser import CodeBlock


def insert_comments(
    source_code: str, blocks: List[CodeBlock], comments: Dict[int, str]
) -> str:
    """
    Insert a `# comment` line directly above each block's def/class line.

    Args:
        source_code: original file content (unmodified).
        blocks: list of CodeBlock objects describing each function/class.
        comments: dict mapping block.start_line -> generated comment text.

    Returns:
        A new string containing the original code plus inserted comments.
    """
    lines = source_code.splitlines()

    # Map start_line -> comment line(s) to insert immediately before it.
    insertions: Dict[int, List[str]] = {}
    for block in blocks:
        comment_text = comments.get(block.start_line)
        if not comment_text:
            continue
        comment_line = f"{block.indent}# {comment_text}"
        insertions[block.start_line] = [comment_line]

    new_lines: List[str] = []
    for i, line in enumerate(lines, start=1):
        if i in insertions:
            # Only skip insertion if the line directly above is EXACTLY the
            # comment we would insert — i.e. this block was already processed.
            # A pre-existing unrelated comment must NOT block insertion.
            expected_comment = insertions[i][0].strip()
            prev_line = new_lines[-1].strip() if new_lines else ""
            if prev_line != expected_comment:
                new_lines.extend(insertions[i])
        new_lines.append(line)

    return "\n".join(new_lines) + "\n"
