"""GitHub Actions の実行結果ページに、ソースごとの成功/失敗を表で出す。"""
import json
from pathlib import Path

d = Path("data")
print("## 取得結果\n")
print("| 種類 | ソース | 状態 | 件数 | エラー |")
print("|---|---|---|---:|---|")
for fname, kind in (("manifest.json", "基本"), ("manifest_extras.json", "追加")):
    p = d / fname
    if not p.exists():
        print(f"| {kind} | - | 結果ファイルなし | | |")
        continue
    m = json.loads(p.read_text(encoding="utf-8"))
    items = m.get("sources", m)
    for name, r in items.items():
        if not isinstance(r, dict):
            continue
        ok = "✅" if r.get("status") == "ok" else "❌"
        err = str(r.get("error", "")).replace("|", "/").replace("\n", " ")[:120]
        print(f"| {kind} | {name} | {ok} | {r.get('rows', '')} | {err} |")
