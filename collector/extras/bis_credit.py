"""BIS（国際決済銀行）の信用・バブル関連の国別統計（四半期）。

- WS_CREDIT_GAP: 与信GDP比ギャップ（バブル警戒の代表指標。+10%ptを超えると危険域とされる）
- WS_TC: 民間・家計・企業・政府への与信残高（GDP比など）
- WS_DSR: 債務返済比率（家計・企業）
- WS_SPP: 住宅価格（実質・名目）
一括ダウンロード: https://data.bis.org/static/bulk/<FLOW>_csv_flat.zip
利用条件: BISのデータは出典明記で再利用可（https://www.bis.org/terms_conditions.htm）。
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "bis_credit"
FLOWS = {"WS_CREDIT_GAP": "与信GDP比ギャップ", "WS_TC": "与信残高", "WS_DSR": "債務返済比率", "WS_SPP": "住宅価格"}
BULK = "https://data.bis.org/static/bulk/{}_csv_flat.zip"


def _code(v) -> str:
    return str(v).split(":")[0].strip()


def _label(v) -> str:
    s = str(v)
    return s.split(":", 1)[1].strip() if ":" in s else s


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    iso2 = json.loads((Path(__file__).parent / "iso2.json").read_text())
    frames, meta = [], []
    for flow, ja in FLOWS.items():
        try:
            z = get(BULK.format(flow), timeout=300).content
        except Exception as e:  # noqa: BLE001
            print(f"   !! {flow}: {e}")
            continue
        save(raw_dir, f"{flow}.zip", z)
        with zipfile.ZipFile(io.BytesIO(z)) as zf:
            name = next(n for n in zf.namelist() if n.endswith(".csv"))
            d = pd.read_csv(zf.open(name), dtype=str, low_memory=False)
        cols = list(d.columns)
        tcol = next(c for c in cols if c.upper().startswith("TIME_PERIOD"))
        vcol = next(c for c in cols if c.upper().startswith("OBS_VALUE"))
        ccol = next(c for c in cols if any(k in c.upper() for k in ("BORROWERS_CTY", "REF_AREA")))
        fcol = next((c for c in cols if c.upper().startswith("FREQ")), None)
        if fcol:
            d = d[d[fcol].map(_code) == "Q"]
        skip = {tcol, vcol, ccol, fcol}
        dims = [c for c in cols[: cols.index(tcol)] if c not in skip and not c.upper().startswith(("KEY", "STRUCTURE", "ACTION", "UNIT_MULT", "TITLE"))]
        d["_ind"] = flow + "_" + d[dims].apply(lambda r: "_".join(_code(x) for x in r), axis=1)
        d["_name"] = ja + ": " + d[dims].apply(lambda r: " / ".join(_label(x) for x in r), axis=1)
        cc2 = d[ccol].map(_code)
        q = d[tcol].str.replace(r"-Q(\d)", lambda m: "-" + f"{(int(m.group(1)) - 1) * 3 + 1:02d}", regex=True)
        frames.append(pd.DataFrame({"indicator": d["_ind"], "country_code": cc2.map(iso2).fillna(cc2),
                                    "country_name": d[ccol].map(_label), "date": pd.to_datetime(q, errors="coerce").dt.strftime("%Y-%m-%d"),
                                    "value": pd.to_numeric(d[vcol], errors="coerce")}))
        mm = d.drop_duplicates("_ind")[["_ind", "_name"]].rename(columns={"_ind": "indicator", "_name": "name"})
        mm["theme"] = "信用・バブル"
        meta.append(mm)
        print(f"   {flow}: {len(d):,} 行, {len(mm)} 系列")
    obs = pd.concat(frames, ignore_index=True)
    obs["source"] = SOURCE
    m = pd.concat(meta, ignore_index=True)
    m["source"], m["url"], m["license"] = SOURCE, "https://data.bis.org/", "BIS（出典明記で再利用可）"
    return obs, m
