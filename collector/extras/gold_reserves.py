"""各国の公的な金準備の価値（USD、年次1960〜）＝中央銀行の金買いの推移。

計算: 世界銀行WDI「総準備（金を含む）」FI.RES.TOTL.CD − 「総準備（金を除く）」FI.RES.XGLD.CD
注意: 金額は時価なので金価格の上昇でも増える。トン数での比較には金価格（market_history/commodities）で割る。
       あわせて「準備に占める金の比率(%)」も出す（ドル離れの指標）。
ライセンス: CC BY 4.0（世界銀行）。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "gold_reserves"
API = "https://api.worldbank.org/v2/country/all/indicator/{}"


def _wb(code: str, raw_dir: Path) -> pd.DataFrame:
    rows, page = [], 1
    while True:
        r = get(API.format(code), {"format": "json", "per_page": 20000, "page": page, "date": "1960:2030"})
        save(raw_dir, f"{code}_{page}.json", r.content)
        meta, data = r.json()
        rows += [{"country_code": x["countryiso3code"] or x["country"]["id"], "country_name": x["country"]["value"],
                  "date": f"{x['date']}-01-01", "value": x["value"]} for x in data or [] if x["value"] is not None]
        if page >= meta.get("pages", 1):
            break
        page += 1
    return pd.DataFrame(rows).set_index(["country_code", "country_name", "date"])["value"]


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    tot, xg = _wb("FI.RES.TOTL.CD", raw_dir), _wb("FI.RES.XGLD.CD", raw_dir)
    j = pd.concat({"tot": tot, "xg": xg}, axis=1).dropna()
    gold = (j["tot"] - j["xg"]).clip(lower=0)
    share = gold / j["tot"] * 100
    obs = pd.concat([
        gold.rename("value").reset_index().assign(indicator="gold_reserves_usd"),
        share.rename("value").reset_index().assign(indicator="gold_share_of_reserves_pct"),
    ], ignore_index=True)
    obs["source"] = SOURCE
    m = pd.DataFrame([
        {"indicator": "gold_reserves_usd", "theme": "金・コモディティ", "name": "公的金準備の価値(USD、時価、年末)"},
        {"indicator": "gold_share_of_reserves_pct", "theme": "金・コモディティ", "name": "外貨準備に占める金の比率(%)"},
    ])
    m["source"], m["url"], m["license"] = SOURCE, "https://data.worldbank.org/indicator/FI.RES.TOTL.CD", "CC BY 4.0（世界銀行）"
    return obs, m
