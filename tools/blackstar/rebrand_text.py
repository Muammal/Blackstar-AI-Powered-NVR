"""Replace the user-visible product name "Frigate" with "Black Star".

Only the standalone word is replaced. Left untouched:
  * "Frigate+" / "Frigate Plus" (the separate Frigate+ cloud service, named for compatibility)
  * code identifiers such as FrigateConfig (no word boundary) and lowercase "frigate"
    (Python package, MQTT topics, paths, URLs)
Python files: only string literals are edited, never code.

Translations other than English also get inflected and unspaced forms: "Frigaten" (fi) becomes
"Black Starin", "Frigates" (da, de) "Black Stars", "Frigate를" (ko) "Black Star를", and
"管理者はFrigate UI" (ja) "管理者はBlack Star UI". English is maintained by hand: it names the
upstream Frigate project on purpose in a few places (documentation link, licence notes).

Usage: python rebrand_text.py <repo-root>              everything (after an upstream merge)
       python rebrand_text.py <repo-root> --locales    translations other than English only
"""
import io
import json
import re
import sys
import tokenize
from pathlib import Path

ROOT = Path(sys.argv[1])
LOCALES_ONLY = "--locales" in sys.argv[2:]
NEW = "Black Star"
WORD = re.compile(r"\bFrigate\b(?!\+| ?Plus)")
# In translations: also next to non-Latin text (CJK, Korean particles) and with endings.
LOCALE_WORD = re.compile(r"(?<![A-Za-z])Frigate(?!\+| ?Plus)([a-zà-öø-ÿ]*)")
VOWELS = set("aeiouyäöåæø")
counts = {}


def locale_sub(lang: str, text: str) -> tuple[str, int]:
    def rep(m: re.Match) -> str:
        ending = m.group(1)
        # Finnish adds an i between a consonant-final foreign name and its case ending
        if lang == "fi" and ending and ending[0] not in VOWELS:
            ending = "i" + ending
        return NEW + ending

    return LOCALE_WORD.subn(rep, text)


def bump(kind, n):
    counts[kind] = counts.get(kind, 0) + n


# 1) translation files (English excepted). Text-level is safe: the pattern needs "Frigate"
#    after a non-letter and not before "Plus", which no key contains (check_locales.py).
for f in (ROOT / "web/public/locales").rglob("*.json"):
    lang = f.relative_to(ROOT / "web/public/locales").parts[0]
    if lang == "en":
        continue
    text = f.read_text(encoding="utf-8")
    new, n = locale_sub(lang, text)
    if n:
        json.loads(new)  # still valid JSON
        f.write_text(new, encoding="utf-8", newline="")
        bump("locale strings", n)

if LOCALES_ONLY:
    for k, v in counts.items():
        print(f"{k}: {v}")
    sys.exit(0)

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
