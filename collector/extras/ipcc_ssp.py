"""IPCC SSPシナリオ（SSP1〜5）別の国別 人口・出生率・寿命・教育の2100年までの予測。

出典: Wittgenstein Centre Human Capital Data Explorer v3 (2023)。
IPCCのSSP人口シナリオの元データそのもの（IIASA SSP Database の人口はこれ）。
取得元: wcde Rパッケージの公式ミラー https://github.com/guyabel/wcde-data （.rds）
必要: pip install pyreadr

GDPのSSPシナリオ（IIASA/OECD）は利用登録＋手動ダウンロードが必要なため別途。
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "ipcc_ssp"
BASE = "https://raw.githubusercontent.com/guyabel/wcde-data/master/wcde-v3-batch"
URL = "https://dataexplorer.wittgensteincentre.org/"
LICENSE = "Wittgenstein Centre (2023) Human Capital Data Explorer v3。出典明記（ライセンス表記は要確認）"
SCEN = {1: "SSP1", 2: "SSP2", 3: "SSP3", 4: "SSP4", 5: "SSP5"}
SCEN_JA = {1: "持続可能", 2: "中道", 3: "分断", 4: "格差", 5: "化石燃料依存の高成長"}
# wcde指標 -> (指標コード, 日本語名, 絞り込み条件)
IND = {
    "pop-total": ("pop", "人口(千人)", {}),
    "tfr": ("tfr", "合計特殊出生率(5年平均)", {}),
    "e0": ("e0", "平均寿命(5年平均)", {}),  # 男女別のみ
    "mage": ("mage", "年齢中央値", {}),
    "odr": ("odr", "老年人口指数(65+/15-64)", {}),
    "bmys": ("mys25", "平均教育年数(25歳以上)", {"age": "25+", "sex": "Both"}),
}


def _read_rds(path: Path) -> pd.DataFrame:
    import pyreadr  # 遅延import（このソースだけの依存）
    return pyreadr.read_r(str(path))[None]


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    iso = json.loads((Path(__file__).parent / "iso_numeric.json").read_text())
    frames, meta = [], []
    for s, sname in SCEN.items():
        for f, (code, ja, filt) in IND.items():
            p = save(raw_dir, f"{sname}_{f}.rds", get(f"{BASE}/{s}/{f}.rds").content)
            d = _read_rds(p)
            for k, v in filt.items():
                d = d[d[k] == v]
            valcol = f if f in d else d.columns[-1]
            if "period" in d:  # "2020-2025" -> 期首年
                d["year"] = d["period"].str[:4].astype(int)
            parts = [("", d)] if "sex" not in d or filt.get("sex") else \
                [(f"_{sx.lower()}", d[d["sex"] == sx]) for sx in ("Male", "Female")]
            for suffix, dd in parts:
                ind = f"{sname}_{code}{suffix}"
                cc = dd["country_code"].astype(int)
                frames.append(pd.DataFrame({
                    "source": SOURCE, "indicator": ind,
                    "country_code": cc.astype(str).map(iso).fillna("WIC" + cc.astype(str)),
                    "country_name": dd["name"].values, "date": dd["year"].astype(int).values,
                    "value": dd[valcol].astype(float).values}))
                sx = {"_male": "・男性", "_female": "・女性"}.get(suffix, "")
                meta.append({"indicator": ind, "theme": "将来シナリオ",
                             "name": f"{sname}({SCEN_JA[s]}) {ja}{sx}", "source": SOURCE,
                             "url": URL, "license": LICENSE})
    return pd.concat(frames, ignore_index=True), pd.DataFrame(meta)
