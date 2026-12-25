# -*- coding: utf-8 -*-
import json
import re
from pathlib import Path

ROOT = Path(__file__).parent
HTML = ROOT / "index.html"
DATA = ROOT / "tables.json"

html = HTML.read_text(encoding="utf-8")
data = json.loads(DATA.read_text(encoding="utf-8"))
# compact payload; keep the source path out of the browser data
payload = {
    "total": data["total"],
    "tables": data["tables"],
}
text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
text = text.replace("</", "<\\/")

if "__TABLES_DATA__" in html:
    html = html.replace("__TABLES_DATA__", text, 1)
else:
    pattern = re.compile(
        r'(<script id="fd-data" type="application/json">).*?(</script>)',
        re.S,
    )
    if not pattern.search(html):
        raise SystemExit("fd-data script block not found")
    html = pattern.sub(lambda m: m.group(1) + text + m.group(2), html, count=1)

HTML.write_text(html, encoding="utf-8")
print("injected", len(text), "chars; html", HTML.stat().st_size, "bytes")
