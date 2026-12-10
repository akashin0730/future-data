"""AI関連銘柄がS&P500に占める比率の推移（月次、2010年〜）。

作り方（無料データで近似）:
  時価総額 = 月末株価（Yahoo Finance、株式分割前の実株価に戻す）× 発行済株式数（SEC EDGAR dei、直近の報告値）
  分母 = 「現在の」S&P500構成銘柄の時価総額合計（datahub.io の構成銘柄リスト）
注意: 過去の構成入れ替えを反映しない（生存者バイアス）ため、古い時期ほど比率がずれます。
      浮動株調整もしていないので、S&P公式のウェイトとは数%ずれます。傾向を見る用途向け。
      株価はYahooの規約上、引用（グラフ表示）のみで、数値の再配布はしない。
所要: 約500社×2回の通信で10〜20分。
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from ._common import get, save, sec_companyfacts, yahoo_monthly

SOURCE = "ai_sp500_weight"
START = "2010-01-01"
CONSTITUENTS = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
BASKETS = {
    "mag7": ("マグニフィセント7", ["AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA", "TSLA"]),
    "ai_semis": ("AI半導体・インフラ", ["NVDA", "AVGO", "AMD", "MU", "ANET", "SMCI", "DELL", "VRT", "TSM", "INTC", "QCOM"]),
    "ai_all": ("AI関連全体", ["AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA", "TSLA", "AVGO", "ORCL", "AMD",
                            "PLTR", "MU", "ANET", "SMCI", "DELL", "CRM", "NOW", "INTC", "QCOM", "IBM", "ADBE"]),
}
LIC = "株価: Yahoo Finance（引用のみ）、株式数: 米SEC（パブリックドメイン）、構成銘柄: datahub.io"


def _shares(cik: int) -> pd.Series:
    j = sec_companyfacts(cik)
    facts = j.get("facts", {})
    items = facts.get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares", [])
    if not items:  # Alphabet・Meta など複数クラスの会社は dei に無いことがある → 決算の株式数で代用
        for tag in ("WeightedAverageNumberOfDilutedSharesOutstanding", "CommonStockSharesOutstanding",
                    "WeightedAverageNumberOfSharesOutstandingBasic"):
            items = facts.get("us-gaap", {}).get(tag, {}).get("units", {}).get("shares", [])
            if items:
                d = pd.DataFrame(items)
                d = d[d["form"].astype(str).str.match(r"10-[QK]")] if "form" in d else d
                d["end"] = pd.to_datetime(d["end"])
                return d.sort_values(["end", "filed"]).drop_duplicates("end", keep="last").set_index("end")["val"].astype(float)
    d = pd.DataFrame(items)
    if d.empty:
        return pd.Series(dtype=float)
    d = d.groupby(["accn", "end"], as_index=False)["val"].sum()  # 複数クラスは合算
    d["end"] = pd.to_datetime(d["end"])
    return d.sort_values("end").drop_duplicates("end", keep="last").set_index("end")["val"].astype(float)


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    c = get(CONSTITUENTS).content
    save(raw_dir, "constituents.csv", c)
    cons = pd.read_csv(io.BytesIO(c)).drop_duplicates("CIK")  # GOOGL/GOOG などは1社1回
    caps, names, errs = {}, {}, []
    for _, r in cons.iterrows():
        tic = r["Symbol"]
        try:
            px = yahoo_monthly(tic.replace(".", "-"))
            px = px[px.index >= START]
            sh = _shares(int(r["CIK"]))
            if sh.empty or px.empty:
                raise ValueError("株価か株式数が空")
            # 各月末時点で直近に報告された株式数を使う（最初の報告より前は最初の値で埋める）
            shm = sh.reindex(sh.index.union(px.index)).sort_index().ffill().bfill().reindex(px.index)
            caps[tic], names[tic] = px * shm, r["Security"]
        except Exception as e:  # noqa: BLE001
            errs.append(tic)
            print(f"   !! {tic}: {e}")
    print(f"   取得 {len(caps)}社 / 失敗 {len(errs)}社: {errs[:30]}")
    if len(caps) < 50:  # SEC拒否などでほぼ取れていない
        raise RuntimeError(f"時価総額を計算できた銘柄が{len(caps)}社だけ（SEC_USER_AGENT 未設定の可能性）")
    cap = pd.DataFrame(caps)
    total = cap.sum(axis=1, min_count=1)
    n = cap.notna().sum(axis=1)
    print(f"   月数 {len(n)}、銘柄数/月: 最小 {n.min()} 中央 {int(n.median())} 最大 {n.max()}、"
          f"期間 {cap.index.min()}〜{cap.index.max()}")
    # 各月の銘柄数が少なすぎる月は除外（現構成銘柄の4割未満）。古い時期は上場前の銘柄が抜けるため比率はやや過大になりうる
    total = total[n >= 0.4 * n.max()]
    dates = total.index.strftime("%Y-%m-%d")
    rows = [pd.DataFrame({"indicator": "sp500_total_cap", "country_name": "S&P500(現構成銘柄)",
                          "date": dates, "value": total.values / 1e9})]
    meta = [{"indicator": "sp500_total_cap", "theme": "株式・バリュエーション",
             "name": "S&P500 現構成銘柄の時価総額合計(十億ドル、近似)"}]
    for key, (ja, tics) in BASKETS.items():
        have = [t for t in tics if t in cap]
        share = cap[have].reindex(total.index).sum(axis=1) / total * 100
        rows.append(pd.DataFrame({"indicator": f"{key}_share_pct", "country_name": ja, "date": dates,
                                  "value": share.values}))
        meta.append({"indicator": f"{key}_share_pct", "theme": "AI・テック投資",
                     "name": f"{ja}のS&P500に占める比率(%、近似) 対象: {','.join(have)}"})
    top = sorted({t for _, ts in BASKETS.values() for t in ts if t in cap})
    for t in top:
        s = cap[t].reindex(total.index)
        rows.append(pd.DataFrame({"indicator": f"{t}_mktcap", "country_name": names[t], "date": dates,
                                  "value": s.values / 1e9}))
        rows.append(pd.DataFrame({"indicator": f"{t}_weight_pct", "country_name": names[t], "date": dates,
                                  "value": (s / total * 100).values}))
        meta += [{"indicator": f"{t}_mktcap", "theme": "AI・テック投資", "name": f"{names[t]} 時価総額(十億ドル、近似)"},
                 {"indicator": f"{t}_weight_pct", "theme": "AI・テック投資", "name": f"{names[t]} S&P500内ウェイト(%、近似)"}]
    obs = pd.concat(rows, ignore_index=True)
    obs["source"], obs["country_code"] = SOURCE, "USA"
    m = pd.DataFrame(meta)
    m["source"], m["url"], m["license"] = SOURCE, "https://github.com/datasets/s-and-p-500-companies", LIC
    return obs, m
