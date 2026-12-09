#!/usr/bin/env python3
"""公開サイト（GitHub Pages）を作る。public_filter.py の後に実行すること。

data/future_data.sqlite から主要グラフ用のJSONと指標一覧を書き出し、site/ に静的サイトを作る。
使い方: python collector/build_site.py [--data data] [--out site] [--release-url URL]
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import shutil
import sqlite3
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
HYPERSCALERS = ["MSFT", "GOOGL", "AMZN", "META", "ORCL"]

# (テーマ, グラフ名, 説明, [(source, indicator, 凡例, 国コード or None)], 開始年)
CHARTS = [
    ("リセッション", "米国の長短金利差（10年−3ヶ月）", "マイナス（逆イールド）が続いた後に景気後退が来ることが多い。灰色は景気後退期。",
     [("fred_themes", "T10Y3M", "10年−3ヶ月 金利差(%)", None)], 1982),
    ("リセッション", "12ヶ月後の景気後退確率", "NY連銀（金利差モデル）とFRB（社債プレミアムモデル）の推計。",
     [("nyfed_recession", "nyfed_rec_prob_12m", "NY連銀モデル", None), ("fed_ebp", "fed_est_prob", "FRB EBPモデル", None)], 1975),
    ("リセッション", "サーム・ルール指標", "0.5を超えると景気後退入りのサインとされる。",
     [("fred_themes", "SAHMREALTIME", "サーム・ルール", None)], 1960),
    ("リセッション", "米失業率", "", [("fred", "UNRATE", "失業率(%)", None)], 1948),
    ("金", "金価格（USD/トロイオンス）", "世界銀行 Pink Sheet の月次価格。",
     [("commodities", "Gold", "金", None), ("market_history", "gold_usd_oz", "金(datahub)", None)], 1960),
    ("金", "米10年実質金利", "金と逆に動きやすいとされる指標。",
     [("fred_themes", "DFII10", "10年実質金利(%)", None)], 2003),
    ("S&P500", "S&P500 シラーPER（CAPE）", "過去10年の実質利益で見た割高度。長期平均は約17倍。",
     [("market_history", "sp500_cape", "CAPE", None)], 1881),
    ("S&P500", "S&P500 株価と1株利益（月次）", "Robert Shiller のデータ。",
     [("market_history", "sp500_price", "株価", None), ("market_history", "sp500_eps", "1株利益(12ヶ月)", None)], 1950),
    ("AI投資", "米大手5社の設備投資（四半期、10億ドル）", "Microsoft・Alphabet・Amazon・Meta・Oracle の合計（SEC決算）。",
     [("sec_ai_capex", "__hyperscaler_capex__", "5社合計", None)], 2015),
    ("AI投資", "米国の情報処理機器・ソフトウェア投資（名目）", "GDP統計のAI関連投資。",
     [("fred_themes", "A679RC1Q027SBEA", "情報処理機器", None), ("fred_themes", "B985RC1Q027SBEA", "ソフトウェア", None)], 2000),
]


def series(con, source, ind, start):
    if ind == "__hyperscaler_capex__":
        q = ",".join("?" * len(HYPERSCALERS))
        df = pd.read_sql(f"select date, sum(value)/1e9 as value, count(*) n from observations "
                         f"where source=? and indicator in ({q}) group by date",
                         con, params=[source] + [f"{t}_capex_q" for t in HYPERSCALERS])
        df = df[df["n"] == len(HYPERSCALERS)]
    else:
        df = pd.read_sql("select date, value from observations where source=? and indicator=?", con, params=[source, ind])
    if df.empty:
        return []
    df["date"] = pd.to_datetime(df["date"].astype(str).str[:10], errors="coerce")
    df = df.dropna().sort_values("date")
    df = df[df["date"].dt.year >= start]
    if len(df) > 3000:  # 日次は月末値に間引く
        df = df.set_index("date").resample("ME").last().dropna().reset_index()
    return [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in zip(df["date"], df["value"])]


def recessions(con):
    df = pd.read_sql("select date, value from observations where source='fred' and indicator='USREC' order by date", con)
    out, start = [], None
    for d, v in zip(df["date"], df["value"]):
        if v == 1 and start is None:
            start = d
        if v == 0 and start is not None:
            out.append([start[:10], d[:10]]); start = None
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(HERE.parent / "data"))
    ap.add_argument("--out", default=str(HERE.parent / "site"))
    ap.add_argument("--release-url", default="")
    a = ap.parse_args()
    data, out = Path(a.data), Path(a.out)
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(HERE.parent / "site_template", out)
    db = data / "future_data.sqlite"
    charts, rec, inds = [], [], pd.DataFrame()
    if db.exists():
        with sqlite3.connect(db) as con:
            for theme, title, desc, specs, start in CHARTS:
                lines = [{"label": lab, "data": series(con, s, i, start)} for s, i, lab, _ in specs]
                lines = [l for l in lines if l["data"]]
                if lines:
                    charts.append({"theme": theme, "title": title, "desc": desc, "series": lines})
            try:
                rec = recessions(con)
            except Exception:  # noqa: BLE001
                rec = []
            inds = pd.read_sql("select * from indicators", con)
            counts = pd.read_sql("select source, indicator, count(*) as rows, min(date) as first, max(date) as last "
                                 "from observations group by source, indicator", con)
            inds = inds.merge(counts, on=["source", "indicator"], how="inner")
    manifests = {}
    for f in ("manifest.json", "manifest_extras.json"):
        p = data / f
        if p.exists():
            manifests[f] = json.loads(p.read_text(encoding="utf-8"))
    keep = [c for c in ["source", "indicator", "theme", "name", "rows", "first", "last", "url"] if c in inds]
    payload = {
        "updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        "release_url": a.release_url,
        "charts": charts,
        "recessions": rec,
        "indicators": inds[keep].fillna("").astype(str).to_dict("records") if not inds.empty else [],
        "manifests": manifests,
    }
    (out / "data.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(f"site: グラフ{len(charts)}件、指標{len(payload['indicators'])}件 → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
