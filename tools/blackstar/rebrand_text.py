"""Replace the user-visible product name "Frigate" with "Black Star".

Only the standalone word is replaced. Left untouched:
  * "Frigate+" / "Frigate Plus" (the separate Frigate+ cloud service, named for compatibility)
  * code identifiers such as FrigateConfig (no word boundary) and lowercase "frigate"
    (Python package, MQTT topics, paths, URLs)
Python files: only string literals are edited, never code.

Usage: python rebrand_text.py <repo-root>
"""
import io
import re
import sys
import tokenize
from pathlib import Path

ROOT = Path(sys.argv[1])
NEW = "Black Star"
WORD = re.compile(r"\bFrigate\b(?!\+| ?Plus)")
counts = {}


def bump(kind, n):
    counts[kind] = counts.get(kind, 0) + n


# 1) translation files: keys never contain the standalone word, so text-level is safe
for f in (ROOT / "web/public/locales").rglob("*.json"):
    text = f.read_text(encoding="utf-8")
    new, n = WORD.subn(NEW, text)
    if n:
        f.write_text(new, encoding="utf-8", newline="")
        bump("locale strings", n)

# 2) the few hard-coded UI strings
for rel in [
    "web/src/components/config-form/sections/BaseSection.tsx",
    "web/src/components/config-form/theme/fields/DetectorHardwareField.tsx",
    "web/src/components/overlay/LogInfoDialog.tsx",
]:
    f = ROOT / rel
    text = f.read_text(encoding="utf-8")
    new, n = WORD.subn(NEW, text)
    f.write_text(new, encoding="utf-8", newline="")
    bump("ui source strings", n)

# 3) backend: string literals only (messages, config help text, logs), via tokenize
STRING_TYPES = {tokenize.STRING}
if hasattr(tokenize, "FSTRING_MIDDLE"):
    STRING_TYPES.add(tokenize.FSTRING_MIDDLE)

for f in (ROOT / "frigate").rglob("*.py"):
    if "test" in f.parts:
        continue
    src = f.read_text(encoding="utf-8")
    lines = src.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))

    edits = []
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type in STRING_TYPES and WORD.search(tok.string):
            start = offsets[tok.start[0] - 1] + tok.start[1]
            end = offsets[tok.end[0] - 1] + tok.end[1]
            if src[start:end] == tok.string:
                edits.append((start, end, WORD.sub(NEW, tok.string)))

    if edits:
        for start, end, rep in sorted(edits, reverse=True):
            src = src[:start] + rep + src[end:]
        compile(src, str(f), "exec")  # make sure nothing broke
        f.write_text(src, encoding="utf-8", newline="")
        bump("backend string literals", len(edits))

for k, v in counts.items():
    print(f"{k}: {v}")
