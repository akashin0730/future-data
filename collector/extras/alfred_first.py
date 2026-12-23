"""「当時発表された数字」＝初回発表値（ALFRED、セントルイス連銀のリアルタイム・アーカイブ）。

雇用者数や失業率は後から何度も改定される。いまの数字で過去を振り返ると「当時は見えていなかったもの」が混ざり、
サインやモデルの的中率がよく見えすぎる。そこで各月の値を「最初に発表されたときの数字」で持っておく。

FRED API の output_type=4（Initial Release Only）を使う。FRED_API_KEY が必要（GitHub Actions のSecretsに登録済み）。
  <SID>            初回発表値
  <SID>_lag_days   対象月（週）の初日から初回発表日までの日数（発表の遅れ。リアルタイム検証で使う）
ALFRED に記録がない古い時期（系列によって1960年代以前）は含まれない。
ライセンス: FRED/ALFRED（公的統計。出典明記）。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "alfred_first"
API = "https://api.stlouisfed.org/fred/series/observations"
SERIES = {
    "PAYEMS": "非農業部門雇用者数（初回発表値、千人）",
    "UNRATE": "失業率（初回発表値、%）",
    "INDPRO": "鉱工業生産指数（初回発表値）",
    "ICSA": "新規失業保険申請件数（初回発表値、週次）",
}


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    key = os.environ.get("FRED_API_KEY")
    if not key:
        raise RuntimeError("FRED_API_KEY が必要です（ALFREDの初回発表値はAPIでしか取れない）")
    frames, meta, errors = [], [], []
    for sid, ja in SERIES.items():
        try:
            r = get(API, {"series_id": sid, "api_key": key, "file_type": "json", "output_type": 4,
                          "realtime_start": "1776-07-04", "realtime_end": "9999-12-31"}, timeout=120)
            obs = r.json().get("observations", [])
            save(raw_dir, f"{sid}.json", json.dumps(obs).encode("utf-8"))
            d = pd.DataFrame(obs)
            d["value"] = pd.to_numeric(d["value"], errors="coerce")
            d = d.dropna(subset=["value"])
            d["lag"] = (pd.to_datetime(d["realtime_start"]) - pd.to_datetime(d["date"])).dt.days
            for ind, col in ((sid, "value"), (f"{sid}_lag_days", "lag")):
                frames.append(pd.DataFrame({"source": SOURCE, "indicator": ind, "country_code": "USA",
                                            "country_name": "United States", "date": d["date"], "value": d[col]}))
            url = f"https://alfred.stlouisfed.org/series?seid={sid}"
            meta.append({"indicator": sid, "theme": "リセッション", "name": ja, "source": SOURCE, "url": url,
                         "license": "FRED/ALFRED（出典明記）"})
            meta.append({"indicator": f"{sid}_lag_days", "theme": "リセッション", "name": f"{ja}の発表までの日数",
                         "source": SOURCE, "url": url, "license": "FRED/ALFRED（出典明記）"})
            print(f"   alfred {sid}: {len(d)} 件 {d['date'].min()}〜{d['date'].max()}")
        except Exception as e:  # noqa: BLE001
            errors.append(sid)
            print(f"   !! alfred {sid}: {e}")
    if not frames:
        raise RuntimeError(f"取得失敗: {errors}")
    return pd.concat(frames, ignore_index=True), pd.DataFrame(meta)
