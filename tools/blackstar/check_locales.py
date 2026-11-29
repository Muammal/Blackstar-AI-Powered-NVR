import json, subprocess, sys
from pathlib import Path
root = Path(sys.argv[1])
def keys(o, p=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from keys(v, p + "/" + k)
    else:
        yield p
bad = 0
for f in (root / "web/public/locales").rglob("*.json"):
    rel = f.relative_to(root).as_posix()
    new = json.loads(f.read_text(encoding="utf-8"))
    old = json.loads(subprocess.run(["git", "-C", str(root), "show", f"HEAD:{rel}"], capture_output=True, text=True, encoding="utf-8").stdout)
    if set(keys(new)) != set(keys(old)):
        bad += 1; print("KEY MISMATCH", rel)
print("locale files checked; mismatches:", bad)
