"""世界最大の金ETF「SPDR Gold Shares (GLD)」の発行口数・純資産（日次、2004年〜。SPDR版CSVが取れればトン数も）＝投資マネーの金への流出入。

URL: https://www.spdrgoldshares.com/assets/dynamic/GLD/GLD_US_archive_EN.csv
ライセンス: World Gold Council/SSGAの公開データ。出典明記で引用（再配布はしない）。
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "gold_etf"
URL = "https://www.spdrgoldshares.com/assets/dynamic/GLD/GLD_US_archive_EN.csv"
URLS = [URL,  # 2026-12 時点でPDFが返るため、xlsx版とssga版も順に試す
        "https://www.spdrgoldshares.com/assets/dynamic/GLD/GLD_US_archive_EN.xlsx",
        "https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/etfs/us/navhist-us-en-gld.xlsx"]


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    c, tried = None, []
    for u in URLS:
        try:
            b = get(u, headers={"User-Agent": "Mozilla/5.0"}, retries=1).content
        except Exception as e:  # noqa: BLE001
            tried.append(f"{u}: {e}")
            continue
        if b[:4] == b"%PDF":
            tried.append(f"{u}: PDF")
            continue
        if b[:2] == b"PK":  # xlsx → CSV文字列に変換して下の処理に流す
            sheets = pd.read_excel(io.BytesIO(b), sheet_name=None, header=None)
            b = max(sheets.values(), key=len).to_csv(index=False, header=False).encode()
        c = b
        break
    if c is None:
        raise ValueError("GLDの保有量データが取れません: " + " / ".join(tried))
    save(raw_dir, "GLD_archive.csv", c)
    txt = c.decode("utf-8", errors="ignore").splitlines()
    hdr = next((i for i, l in enumerate(txt[:40]) if l.strip().strip('"').lower().startswith("date")), None)
    if hdr is None:  # CSVでない応答（ブロック画面など）。原因が分かるよう先頭を出す
        raise ValueError(f"CSVの見出し行が見つかりません（{len(c)} bytes）: {c[:120]!r}")
    d = pd.read_csv(io.StringIO("\n".join(txt[hdr:])))
    d.columns = [x.strip() for x in d.columns]
    date = pd.to_datetime(d["Date"], errors="coerce", format="mixed")
    # 列名 → (指標, 日本語)。SPDR版(トン)とSSGA版(純資産・口数・NAV)の両方に対応
    want = [(("tonnes",), "gld_tonnes", "GLD 金保有量(トン)"),
            (("total net asset",), "gld_total_net_assets_usd", "GLD 純資産総額(USD)"),
            (("total", "nav"), "gld_total_net_assets_usd", "GLD 純資産総額(USD)"),
            (("shares outstanding",), "gld_shares_outstanding", "GLD 発行口数（増減＝投資マネーの流出入）"),
            (("nav",), "gld_nav_per_share", "GLD 1口あたりNAV(USD)")]
    frames, meta, used = [], [], set()
    for col in d.columns:
        low = col.lower()
        for keys, ind, ja in want:
            if all(k in low for k in keys) and ind not in used and col not in used:
                v = pd.to_numeric(d[col].astype(str).str.replace(r"[,$\s]", "", regex=True), errors="coerce")
                if v.notna().sum() == 0:
                    continue
                used.update({ind, col})
                frames.append(pd.DataFrame({"indicator": ind, "date": date.dt.strftime("%Y-%m-%d"), "value": v}))
                meta.append({"indicator": ind, "theme": "金・コモディティ", "name": ja + "(日次)"})
    if not frames:
        raise ValueError(f"列が見つかりません: {list(d.columns)}")
    obs = pd.concat(frames, ignore_index=True).dropna(subset=["date", "value"])
    obs["source"], obs["country_code"], obs["country_name"] = SOURCE, "WLD", "World"
    m = pd.DataFrame(meta)
    m["source"], m["url"], m["license"] = SOURCE, URL, "SPDR/World Gold Council（引用のみ）"
    return obs, m
