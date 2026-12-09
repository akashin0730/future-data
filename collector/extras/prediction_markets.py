"""予測市場（Polymarket）の確率スナップショット。毎回の実行で「その日の確率」を履歴に追記します。

- 対象: 取引中のイベントのうち出来高上位（スポーツ・暗号資産・芸能などは除外）
- 形式: indicator = pm_<市場ID>、country_code は空、country_name = イベント名、
        date = 取得日(YYYY-MM-DD)、value = 「Yes」の確率(0〜1)。指標メタの name に質問文
- 履歴: data/raw/prediction_markets/history.csv に蓄積（APIは現在値しか返さないため、
        定期実行するほど推移が溜まる）。collect_extras.py を毎日/毎週タスクで回すと効果的
API: https://docs.polymarket.com/ （Gamma API、認証不要）
利用: 公式の利用許諾はないため「出典: Polymarket（取得日）」を明記して動画で引用する扱い。
      データそのものの再配布（CSV公開など）はしない。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "prediction_markets"
API = "https://gamma-api.polymarket.com/events"
LICENSE = "Polymarket（公式の再配布許諾なし。出典・取得日を明記して引用のみ）"
EXCLUDE = ("sport", "nba", "nfl", "nhl", "mlb", "soccer", "football", "tennis", "golf", "ufc", "f1",
           "esport", "crypto", "bitcoin", "ethereum", "solana", "pop-culture", "celebrit", "movies",
           "music", "awards", "tweet", "mention")
N_EVENTS = 150


def _excluded(ev: dict) -> bool:
    slugs = " ".join((t.get("slug") or "") + " " + (t.get("label") or "").lower() for t in ev.get("tags") or [])
    return any(x in slugs for x in EXCLUDE)


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    today = date.today().isoformat()
    events, offset = [], 0
    while len(events) < N_EVENTS and offset < 1000:
        batch = get(API, {"closed": "false", "active": "true", "order": "volume", "ascending": "false",
                          "limit": 100, "offset": offset}).json()
        if not batch:
            break
        events += [e for e in batch if not _excluded(e)]
        offset += 100
    events = events[:N_EVENTS]
    save(raw_dir, f"events_{today}.json", json.dumps(events, ensure_ascii=False).encode("utf-8"))

    rows, meta = [], []
    for ev in events:
        tags = ",".join(t.get("label", "") for t in ev.get("tags") or [])
        for m in ev.get("markets") or []:
            if m.get("closed"):
                continue
            try:
                outcomes = json.loads(m.get("outcomes") or "[]")
                prices = [float(p) for p in json.loads(m.get("outcomePrices") or "[]")]
            except (ValueError, TypeError):
                continue
            if "Yes" not in outcomes or len(prices) != len(outcomes):
                continue
            ind = f"pm_{m['id']}"
            rows.append({"source": SOURCE, "indicator": ind, "country_code": "",
                         "country_name": ev.get("title", ""), "date": today,
                         "value": prices[outcomes.index("Yes")]})
            meta.append({"indicator": ind, "theme": "予測市場", "name": m.get("question", ""),
                         "source": SOURCE, "url": f"https://polymarket.com/event/{ev.get('slug', '')}",
                         "license": LICENSE, "tags": tags, "end_date": m.get("endDate", ""),
                         "volume_usd": m.get("volumeNum") or m.get("volume")})

    hist_path = raw_dir / "history.csv"
    new = pd.DataFrame(rows)
    if hist_path.exists():
        old = pd.read_csv(hist_path, dtype={"country_code": str}, keep_default_na=False)
        new = pd.concat([old[old["date"] != today], new], ignore_index=True)
    new.to_csv(hist_path, index=False, encoding="utf-8-sig")

    meta_path = raw_dir / "markets.csv"
    meta_df = pd.DataFrame(meta)
    if meta_path.exists():  # 終了した市場のメタも残す
        old = pd.read_csv(meta_path, keep_default_na=False)
        meta_df = pd.concat([old[~old["indicator"].isin(meta_df["indicator"])], meta_df], ignore_index=True)
    meta_df.to_csv(meta_path, index=False, encoding="utf-8-sig")
    return new, meta_df
