"""試し実行（--only）のときに、取れたデータの中身を実行ログで確かめる。
指標ごとに件数・期間・日本と米国の値（2024年前後）を出し、公開サイトのビルドも試す（公開はしない）。"""
import sqlite3
import sys
from pathlib import Path

db = Path("data/future_data.sqlite")
if not db.exists():
    sys.exit("SQLiteなし")
con = sqlite3.connect(db)
names = dict(((s, i), n) for s, i, n in con.execute("select source, indicator, name from indicators"))
for s, i, n, lo, hi, nc in con.execute(
        "select source, indicator, count(*), min(date), max(date), count(distinct country_code) "
        "from observations group by source, indicator order by source, indicator"):
    vals = []
    for c in ("JPN", "USA"):
        r = con.execute("select date, value from observations where source=? and indicator=? and country_code=? "
                        "and substr(date,1,4) in ('2024','2025') order by date limit 1", (s, i, c)).fetchone()
        vals.append(f"{c}={r[1]:.4g}({r[0]})" if r else f"{c}=なし")
    print(f"{s}/{i} [{names.get((s, i), '名前なし')}] {n}行 {lo}〜{hi} {nc}地域 " + " ".join(vals))
