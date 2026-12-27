"""commit-msg hook: drop "Co-authored-by: ... Copilot ..." trailers.

Editors can add a Copilot co-author line to commits on their own; this repo
lists only the people (and Claude) who wrote the code.
"""

import re
import sys

path = sys.argv[1]
with open(path, encoding="utf-8") as f:
    lines = f.readlines()
kept = [
    line for line in lines if not re.match(r"(?i)\s*co-authored-by:.*copilot", line)
]
if kept != lines:
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(kept)
    print("removed a Copilot co-author line from the commit message")
