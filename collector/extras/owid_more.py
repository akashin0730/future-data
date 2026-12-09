"""Our World in Data のチャートをまとめて追加（一般リストの多くを一気にカバー）。

AI投資（Stanford AI Index）、都市化(2050年予測)、幸福度、格差(WID)、難民、特許、R&D、教育、再エネ・EV、水資源など。
URL: https://ourworldindata.org/grapher/<slug>.csv?v=1&csvType=full&useColumnShortNames=true
取得できないslugは飛ばして続行（slugはOWID側で変わることがある）。
ライセンス: OWIDの図表・データは CC BY 4.0（元データの条件はチャートページで確認）。
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "owid_more"
CHARTS = {
    # AI
    "private-investment-in-artificial-intelligence": "AI・テック投資",
    "private-investment-in-artificial-intelligence-by-focus-area": "AI・テック投資",
    "newly-funded-artificial-intelligence-companies": "AI・テック投資",
    "corporate-investment-in-artificial-intelligence-by-type": "AI・テック投資",
    "artificial-intelligence-number-intelligent-systems": "AI・テック投資",
    "annual-patent-applications-for-artificial-intelligence": "AI・テック投資",
    # 技術・産業
    "patent-applications-per-million": "技術・産業", "research-spending-gdp": "技術・産業",
    "researchers-in-rd-per-million-people": "技術・産業",
    "installed-solar-pv-capacity": "エネルギー転換", "cumulative-installed-wind-energy-capacity-gigawatts": "エネルギー転換",
    "electric-car-sales-share": "エネルギー転換", "electric-car-stocks": "エネルギー転換",
    "electricity-demand": "エネルギー転換", "share-electricity-low-carbon": "エネルギー転換",
    # 社会・人の動き
    "urban-and-rural-population-2050": "社会", "share-of-population-urban": "社会",
    "happiness-cantril-ladder": "社会", "economic-inequality-gini-index": "社会",
    "income-share-top-1-before-tax-wid": "社会", "share-of-wealth-held-by-the-top-1": "社会",
    "refugee-population-by-country-or-territory-of-origin": "社会",
    "refugee-population-by-country-or-territory-of-asylum": "社会",
    "mean-years-of-schooling-long-run": "社会", "share-of-the-population-with-completed-tertiary-education": "社会",
    "projections-of-the-rate-of-tertiary-education": "社会",
    # 資源・環境
    "water-withdrawals-per-capita": "資源・環境", "freshwater-withdrawals-as-a-share-of-internal-resources": "資源・環境",
    "cereal-yield": "資源・環境", "food-supply-kcal": "資源・環境", "share-of-population-undernourished": "資源・環境",
    "military-expenditure-share-gdp": "安全保障", "nuclear-warhead-stockpiles": "安全保障",
}
URL = "https://ourworldindata.org/grapher/{}.csv"
PARAMS = {"v": "1", "csvType": "full", "useColumnShortNames": "true"}


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    frames, meta, errs = [], [], []
    for slug, theme in CHARTS.items():
        try:
            c = get(URL.format(slug), PARAMS, headers={"User-Agent": "Mozilla/5.0"}, retries=2).content
            save(raw_dir, f"{slug}.csv", c)
            d = pd.read_csv(io.BytesIO(c))
        except Exception as e:  # noqa: BLE001
            errs.append(slug)
            print(f"   !! {slug}: {e}")
            continue
        cols = {x.lower(): x for x in d.columns}
        ent, code = cols.get("entity"), cols.get("code")
        tcol = cols.get("year") or cols.get("day") or cols.get("date")
        vals = [x for x in d.columns if x not in (ent, code, tcol)]
        for v in vals:
            num = pd.to_numeric(d[v], errors="coerce")
            if num.notna().sum() == 0:
                continue
            ind = f"owid_{slug}" if len(vals) == 1 else f"owid_{slug}__{v}"
            frames.append(pd.DataFrame({"indicator": ind[:120],
                                        "country_code": d[code].fillna("") if code else "",
                                        "country_name": d[ent], "date": d[tcol].astype(str), "value": num}))
            meta.append({"indicator": ind[:120], "theme": theme, "name": f"{slug} / {v}",
                         "url": f"https://ourworldindata.org/grapher/{slug}"})
        print(f"   {slug}: {len(d):,} 行")
    if errs:
        print(f"   失敗: {errs}")
    obs = pd.concat(frames, ignore_index=True)
    obs["country_code"] = obs["country_code"].replace({"OWID_WRL": "WLD"})
    obs["source"] = SOURCE
    m = pd.DataFrame(meta)
    m["source"], m["license"] = SOURCE, "CC BY 4.0（Our World in Data。元データ条件は各ページ）"
    return obs, m
