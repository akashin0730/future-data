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

from ._common import fred_csv, get, save

SOURCE = "nyfed_recession"
URLS = ["https://www.newyorkfed.org/medialibrary/media/research/capital_markets/Prob_Rec.xlsx",
        "https://www.newyorkfed.org/medialibrary/media/research/capital_markets/Prob_Rec.xls"]


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    last = None
    for u in URLS:
        try:
            c = get(u, headers={"User-Agent": "Mozilla/5.0"}).content
            if c[:2] != b"PK" and c[:4] != b"\xd0\xcf\x11\xe0":  # xlsx / xls 以外（ブロック画面のHTMLなど）
                raise ValueError(f"Excelではない応答: {c[:60]!r}")
            break
        except Exception as e:  # noqa: BLE001
            last = e
    else:
        print(f"   NY連銀のファイルを取得できないため、同じモデルをFREDの金利から再計算: {last}")
        return _recompute(raw_dir)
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


def _recompute(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """NY連銀モデル P = Φ(-0.5333 - 0.6330 × (10年 - 3ヶ月))。10年=GS10、3ヶ月=TB3MS を債券換算利回りに変換。
    日付は12ヶ月後（予測対象月）にずらす。"""
    from statistics import NormalDist
    cols = {}
    for sid in ("GS10", "TB3MS"):
        c = fred_csv(sid)
        save(raw_dir, f"{sid}.csv", c)
        d = pd.read_csv(io.BytesIO(c))
        cols[sid] = pd.Series(pd.to_numeric(d[sid], errors="coerce").values, index=pd.to_datetime(d.iloc[:, 0]))
    df = pd.DataFrame(cols).dropna()
    tb = df["TB3MS"] / 100
    bey = 100 * 365 * tb / (360 - 91 * tb)  # 割引利回り→債券換算利回り
    spread = df["GS10"] - bey
    nd = NormalDist()
    prob = (-0.5333 - 0.6330 * spread).map(nd.cdf) * 100
    dates = (prob.index + pd.DateOffset(months=12)).strftime("%Y-%m-%d")
    obs = pd.DataFrame({"source": SOURCE, "indicator": "nyfed_rec_prob_12m", "country_code": "USA",
                        "country_name": "United States", "date": dates, "value": prob.values})
    meta = pd.DataFrame([{"indicator": "nyfed_rec_prob_12m", "theme": "リセッション",
                          "name": "NY連銀モデルの12ヶ月後の景気後退確率(%、FREDの金利から再計算。日付は予測対象月)",
                          "source": SOURCE, "url": "https://www.newyorkfed.org/research/capital_markets/ycfaq",
                          "license": "モデル式はNY連銀、金利はFRED（公的データ）"}])
    return obs, meta
