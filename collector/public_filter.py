#!/usr/bin/env python3
"""公開用に、再配布できないデータを取り除く（GitHub Actions の公開前に実行）。

- RESTRICTED_SOURCES のソースは丸ごと削除（Yahoo株価・予測市場・SPDR など。引用のみで再配布不可）
- 指標名に「※」が付いたもの（FRED経由の Moody's / ICE / S&P / Cboe / ミシガン大 等の第三者著作権系列）も削除
これらはPCでの実行時だけ取得・利用する。

使い方: python collector/public_filter.py [--out data]
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
RESTRICTED_SOURCES = ["market_prices", "stock_prices", "prediction_markets", "ai_sp500_weight", "gold_etf", "bdc_discount"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(HERE.parent / "data"))
    out = Path(ap.parse_args().out)

    db = out / "future_data.sqlite"
    marked: set[tuple[str, str]] = set()
    if db.exists():
        with sqlite3.connect(db) as con:
            cur = con.cursor()
            q = ",".join("?" * len(RESTRICTED_SOURCES))
            for t in ("observations", "indicators"):
                cur.execute(f"delete from {t} where source in ({q})", RESTRICTED_SOURCES)
            marked = set(cur.execute("select source, indicator from indicators where name like '%※%'").fetchall())
            for s, i in marked:
                cur.execute("delete from observations where source=? and indicator=?", (s, i))
            cur.execute("delete from indicators where name like '%※%'")
            con.commit()
            con.execute("vacuum")
        by = {}
        for src, _ in marked:
            by[src] = by.get(src, 0) + 1
        # ※は「第三者著作権のため引用のみ」の印。注記（予測含む等）に※を使うと公開データから消えるので内訳を出す
        print(f"sqlite: 制限ソース{len(RESTRICTED_SOURCES)}件と ※指標{len(marked)}件を削除 {by}")

    for s in RESTRICTED_SOURCES:
        (out / "tidy" / f"{s}.csv").unlink(missing_ok=True)
    by_source: dict[str, set[str]] = {}
    for s, i in marked:
        by_source.setdefault(s, set()).add(i)
    for s, inds in by_source.items():
        p = out / "tidy" / f"{s}.csv"
        if p.exists():
            df = pd.read_csv(p, dtype=str, encoding="utf-8-sig")
            df[~df["indicator"].isin(inds)].to_csv(p, index=False, encoding="utf-8-sig")
    p = out / "indicators.csv"
    if p.exists():
        df = pd.read_csv(p, dtype=str, encoding="utf-8-sig")
        df = df[~df["source"].isin(RESTRICTED_SOURCES) & ~df["name"].fillna("").str.contains("※")]
        df.to_csv(p, index=False, encoding="utf-8-sig")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
