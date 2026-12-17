"""FAO食料価格指数（月次1990〜、品目別: 食料全体・肉・乳製品・穀物・油脂・砂糖。2014-2016=100）。

ページ: https://www.fao.org/worldfoodsituation/foodpricesindex/en/ （CSVリンクのURLは毎月変わるのでページから探す）
ライセンス: FAOの統計データは CC BY 4.0（FAO Statistical Database Terms of Use）。出典明記。
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "fao_food"
PAGE = "https://www.fao.org/worldfoodsituation/foodpricesindex/en/"
FALLBACK = "https://www.fao.org/media/docs/worldfoodsituationlibraries/wfs-library/food_price_indices_data.csv"
JA = {"food price index": "食料価格指数(全体)", "meat": "食肉価格指数", "dairy": "乳製品価格指数",
      "cereals": "穀物価格指数", "oils": "植物油価格指数", "sugar": "砂糖価格指数"}
UA = {"User-Agent": "Mozilla/5.0"}


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    urls = []
    try:
        html = get(PAGE, headers=UA).text
        urls = [u.replace("&amp;", "&") for u in re.findall(r'(https?://[^"\']*food_price_indices_data\.csv[^"\']*)', html)]
        urls += ["https://www.fao.org" + u.replace("&amp;", "&") for u in re.findall(r'"(/media/[^"]*food_price_indices_data\.csv[^"]*)"', html)]
    except Exception as e:  # noqa: BLE001
        print(f"   ページ取得失敗: {e}")
    c = None
    for u in urls + [FALLBACK]:
        try:
            c = get(u, headers=UA, retries=1).content
            break
        except Exception as e:  # noqa: BLE001
            print(f"   !! {u}: {e}")
    if c is None:
        raise RuntimeError("FAO食料価格指数のCSVが取れません")
    save(raw_dir, "food_price_indices_data.csv", c)
    lines = c.decode("utf-8-sig", errors="ignore").splitlines()
    hdr = next(i for i, l in enumerate(lines[:30]) if l.lower().startswith("date"))
    d = pd.read_csv(io.StringIO("\n".join(lines[hdr:])))
    d.columns = [x.strip() for x in d.columns]
    date = pd.to_datetime(d.iloc[:, 0], errors="coerce", format="mixed")
    frames, meta = [], []
    for col in d.columns[1:]:
        v = pd.to_numeric(d[col], errors="coerce")
        if v.notna().sum() == 0:
            continue
        key = col.lower().strip()
        ind = "fao_ffpi_" + re.sub(r"[^a-z0-9]+", "_", key).strip("_")
        frames.append(pd.DataFrame({"indicator": ind, "date": date.dt.strftime("%Y-%m-01"), "value": v}))
        meta.append({"indicator": ind, "theme": "資源・環境", "name": f"FAO {JA.get(key, col)}（2014-16=100、月次）"})
    obs = pd.concat(frames, ignore_index=True).dropna(subset=["date", "value"])
    obs["source"], obs["country_code"], obs["country_name"] = SOURCE, "WLD", "World"
    m = pd.DataFrame(meta)
    m["source"], m["url"], m["license"] = SOURCE, PAGE, "CC BY 4.0（FAO統計、出典明記）"
    return obs, m
