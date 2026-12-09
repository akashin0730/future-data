"""NY連銀の「12ヶ月後の米景気後退確率」（10年-3ヶ月金利差モデル、月次。12ヶ月先の予測値を含む）。

https://www.newyorkfed.org/research/capital_markets/ycfaq （Prob_Rec.xlsx）
ライセンス: 米連邦準備銀行の公開資料。出典明記で利用。
ファイル形式が変わることがあるため、「日付列」と「確率らしい列」を自動で探します。
必要: openpyxl（pip install openpyxl）
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "nyfed_recession"
URLS = ["https://www.newyorkfed.org/medialibrary/media/research/capital_markets/Prob_Rec.xlsx",
        "https://www.newyorkfed.org/medialibrary/media/research/capital_markets/Prob_Rec.xls"]


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    last = None
    for u in URLS:
        try:
            c = get(u).content
            break
        except Exception as e:  # noqa: BLE001
            last = e
    else:
        raise last  # type: ignore[misc]
    save(raw_dir, Path(u).name, c)
    sheets = pd.read_excel(io.BytesIO(c), sheet_name=None, header=None)
    for _, s in sheets.items():
        # ヘッダー行を探す（"date" と "prob" を含む行）
        for i in range(min(15, len(s))):
            row = s.iloc[i].astype(str).str.lower()
            if row.str.contains("date").any() and row.str.contains("prob|rec", regex=True).any():
                d = s.iloc[i + 1:].copy()
                d.columns = row.values
                dcol = next(c for c in d.columns if "date" in c)
                pcol = next(c for c in d.columns if "prob" in c or "rec_" in c)
                out = pd.DataFrame({"date": pd.to_datetime(d[dcol], errors="coerce"),
                                    "value": pd.to_numeric(d[pcol], errors="coerce")}).dropna()
                if out["value"].max() <= 1.0:
                    out["value"] *= 100
                obs = pd.DataFrame({"source": SOURCE, "indicator": "nyfed_rec_prob_12m", "country_code": "USA",
                                    "country_name": "United States", "date": out["date"].dt.strftime("%Y-%m-%d"),
                                    "value": out["value"]})
                meta = pd.DataFrame([{"indicator": "nyfed_rec_prob_12m", "theme": "リセッション",
                                      "name": "NY連銀 12ヶ月後の景気後退確率(%、金利差モデル。日付は予測対象月)",
                                      "source": SOURCE, "url": "https://www.newyorkfed.org/research/capital_markets/ycfaq",
                                      "license": "NY連銀 公開資料（出典明記）"}])
                return obs, meta
    raise ValueError("Prob_Rec の表が見つかりません（形式変更の可能性）")
