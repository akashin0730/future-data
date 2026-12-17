"""WRI Aqueduct 4.0: 国別の水ストレス・干ばつ・洪水リスク（現状）と、水ストレスの将来予測
（2030/2050/2080年 × 楽観・現状維持・悲観シナリオ）。スコア0〜5（4以上が「極めて高い」）。

出典: World Resources Institute, Aqueduct 4.0 country rankings（2023-07版）
取得元: datahub.io 整形版 https://github.com/datasets/water-risk-by-country
ライセンス: CC BY 4.0（Kuzma et al. 2023, WRI）。現状値の date は基準期間の終わり 2019 年にしている。
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "wri_aqueduct"
GH = "https://raw.githubusercontent.com/datasets/water-risk-by-country/main/data/"
JA_IND = {"bws": "水ストレス", "water_stress": "水ストレス", "drought_risk": "干ばつリスク", "riverine_flood_risk": "河川洪水リスク"}
JA_SC = {"optimistic": "楽観", "business_as_usual": "現状維持", "pessimistic": "悲観"}


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    frames, meta = [], []
    b = get(GH + "baseline.csv").content
    save(raw_dir, "baseline.csv", b)
    d = pd.read_csv(io.BytesIO(b))
    d["ind"] = "aq_" + d["indicator"] + "_" + d["weight"].astype(str)
    frames.append(pd.DataFrame({"indicator": d["ind"], "country_code": d["country_code"], "country_name": d["country"],
                                "date": "2019-01-01", "value": pd.to_numeric(d["score"], errors="coerce")}))
    for ind, i, w in d[["ind", "indicator", "weight"]].drop_duplicates().itertuples(index=False):
        meta.append({"indicator": ind, "name": f"Aqueduct {JA_IND.get(i, i)} スコア0-5（現状、重み: {w}）"})

    f = get(GH + "future-water-stress.csv").content
    save(raw_dir, "future-water-stress.csv", f)
    d = pd.read_csv(io.BytesIO(f))
    d["ind"] = "aq_future_water_stress_" + d["scenario"] + "_" + d["weight"].astype(str)
    frames.append(pd.DataFrame({"indicator": d["ind"], "country_code": d["country_code"], "country_name": d["country"],
                                "date": d["year"].astype(int).astype(str) + "-01-01",
                                "value": pd.to_numeric(d["score"], errors="coerce")}))
    for ind, sc, w in d[["ind", "scenario", "weight"]].drop_duplicates().itertuples(index=False):
        meta.append({"indicator": ind, "name": f"Aqueduct 水ストレス将来予測 スコア0-5（{JA_SC.get(sc, sc)}シナリオ、重み: {w}）"})
    obs = pd.concat(frames, ignore_index=True)
    obs["source"] = SOURCE
    m = pd.DataFrame(meta)
    m["theme"], m["source"] = "資源・環境", SOURCE
    m["url"], m["license"] = "https://www.wri.org/aqueduct", "CC BY 4.0（WRI Aqueduct 4.0、Kuzma et al. 2023）"
    return obs, m
