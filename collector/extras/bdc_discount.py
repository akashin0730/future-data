"""上場BDCの株価÷1口あたり純資産（P/NAV）。1を下回る＝市場がファンドの評価額を割り引いている。

株価: Yahoo Finance の月末終値（引用のみ。数値の再配布はしないため public_filter の RESTRICTED_SOURCES に入れている）
NAV: 米SEC EDGAR の NetAssetValuePerShare（四半期末）。次の四半期末までは直近の値を使う
     （実際のNAV公表は四半期末の4〜6週間後なので、公表前の月は「後から分かった値」で割っている点に注意）
指標: <TICKER>_p_nav（会社ごと）、bdc_p_nav_median（取れた会社の中央値）、bdc_share_below_nav（NAV割れの会社の割合%）
参考: BIZD（上場BDCのETF）の月末価格 bizd_price
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from ._common import sec_companyfacts, yahoo_monthly
from .sec_ai_capex import _instant
from .sec_bdc import LISTED, _series, _ticker_ciks

SOURCE = "bdc_discount"
THEME = "信用・バブル"
LIC = "株価: Yahoo Finance（引用のみ）、NAV: 米SEC EDGAR（パブリックドメイン）"
START = "2012-01-01"


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    tick = _ticker_ciks()
    ratios, meta = {}, []
    for tic, name in LISTED.items():
        if tic not in tick:
            continue
        try:
            f = sec_companyfacts(tick[tic]).get("facts", {}).get("us-gaap", {})
            nav = _series(f, ["NetAssetValuePerShare"], _instant, "USD/shares")
            px = yahoo_monthly(tic)
        except Exception as e:  # noqa: BLE001
            print(f"   !! {tic}: {e}")
            continue
        if nav.empty or px.empty:
            print(f"   !! {tic}: NAV {len(nav)}期 / 株価 {len(px)}月")
            continue
        # 月初日付の株価に、その月末時点で最新の四半期末NAVを当てる
        month_end = px.index + pd.offsets.MonthEnd(0)
        nav_m = nav.reindex(nav.index.union(month_end)).sort_index().ffill().reindex(month_end)
        r = pd.Series(px.values / nav_m.values, index=px.index)
        r = r[(r.index >= START) & (r > 0.1) & (r < 3)].dropna()
        if r.empty:
            continue
        ratios[tic] = r
        meta.append({"indicator": f"{tic}_p_nav", "theme": THEME, "name": f"{name} 株価÷1口あたり純資産(P/NAV、倍)",
                     "url": f"https://finance.yahoo.com/quote/{tic}", "license": LIC})
    if not ratios:
        raise RuntimeError("P/NAV を1社も計算できなかった")
    df = pd.DataFrame(ratios)
    rows = [pd.DataFrame({"indicator": f"{t}_p_nav", "date": s.index, "value": s.values}) for t, s in ratios.items()]
    enough = df.count(axis=1) >= 5  # 5社以上そろった月だけ集計
    med = df.median(axis=1)[enough]
    below = (df.lt(1).sum(axis=1) / df.count(axis=1) * 100)[enough]
    rows += [pd.DataFrame({"indicator": "bdc_p_nav_median", "date": med.index, "value": med.values}),
             pd.DataFrame({"indicator": "bdc_share_below_nav", "date": below.index, "value": below.values})]
    meta += [{"indicator": "bdc_p_nav_median", "theme": THEME, "name": "上場BDC 株価÷純資産の中央値(倍)",
              "url": "https://www.sec.gov/", "license": LIC},
             {"indicator": "bdc_share_below_nav", "theme": THEME, "name": "上場BDCのうち株価が純資産を下回る会社の割合(%)",
              "url": "https://www.sec.gov/", "license": LIC}]
    try:
        bizd = yahoo_monthly("BIZD")
        bizd = bizd[bizd.index >= START]
        rows.append(pd.DataFrame({"indicator": "bizd_price", "date": bizd.index, "value": bizd.values}))
        meta.append({"indicator": "bizd_price", "theme": THEME, "name": "上場BDC ETF（BIZD）月末価格(USD)",
                     "url": "https://finance.yahoo.com/quote/BIZD", "license": LIC})
    except Exception as e:  # noqa: BLE001
        print(f"   !! BIZD: {e}")
    print(f"   P/NAV: {len(ratios)}社")
    obs = pd.concat(rows, ignore_index=True)
    obs["date"] = pd.to_datetime(obs["date"]).dt.strftime("%Y-%m-%d")
    obs["country_code"], obs["country_name"], obs["source"] = "USA", "United States", SOURCE
    m = pd.DataFrame(meta)
    m["source"] = SOURCE
    return obs, m
