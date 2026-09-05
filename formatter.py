"""
formatter.py
------------
Runs the final commented source code through `black` to guarantee clean,
consistent formatting. This is a REQUIRED step in the pipeline (not
optional) - every output file must be black-formatted before being shown
or downloaded.
"""

from typing import Tuple

import black


def format_with_black(source_code: str) -> Tuple[str, bool]:
    """
    Format `source_code` using black's default style.

    Returns a (code, formatted_ok) tuple. If black fails to parse/format the
    code, the original (unformatted, but still fully commented) source is
    returned unchanged with formatted_ok=False, so the caller can still show
    the user their commented code instead of losing all generated comments
    to a hard crash.
    """
    try:
        mode = black.Mode()
        formatted = black.format_str(source_code, mode=mode)
        return formatted, True
    except black.InvalidInput:
        return source_code, False
