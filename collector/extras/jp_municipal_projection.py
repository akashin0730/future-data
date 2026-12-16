"""日本の市区町村別 将来推計人口（社人研「日本の地域別将来推計人口（令和5年推計）」、2020〜2050年、5年ごと）。

指標（市区町村・都道府県ごと）:
  jp_pop_total            総人口
  jp_pop_65plus_pct       65歳以上の割合(%)
  jp_women_20_39          20〜39歳の女性人口
  jp_women_20_39_chg_pct  20〜39歳女性の2020年比の増減率(%)。2050年に −50% 以下＝いわゆる「消滅可能性自治体」の基準
country_code は "JP" + 全国地方公共団体コード5桁（例 JP01100=札幌市）、country_name は「都道府県 市区町村」。
福島県浜通り13市町村は個別推計なし（地域計のみ）。
出典: 国立社会保障・人口問題研究所 https://www.ipss.go.jp/pp-shicyoson/j/shicyoson23/t-page.asp
利用: 出典明記で利用可（社人研サイトの利用規約）。必要: openpyxl
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pandas as pd

from ._common import get, save

SOURCE = "jp_municipal_projection"
URL = "https://www.ipss.go.jp/pp-shicyoson/j/shicyoson23/3kekka/suikei_kekka.xlsx"
PAGE = "https://www.ipss.go.jp/pp-shicyoson/j/shicyoson23/t-page.asp"


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    c = get(URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=300).content
    save(raw_dir, "suikei_kekka.xlsx", c)
    raw = pd.read_excel(io.BytesIO(c), header=None)
    hdr = next(i for i in range(10) if str(raw.iloc[i, 0]).strip() == "コード")
    block = raw.iloc[hdr].ffill()                 # 総数 / 男 / 女 …
    ages = raw.iloc[hdr + 1].map(lambda x: "" if pd.isna(x) else str(x).strip())
    body = raw.iloc[hdr + 2:].reset_index(drop=True)
    body = body[pd.to_numeric(body[0], errors="coerce").notna()]

    def cols(sex_kw: str, age_pred) -> list[int]:
        return [j for j in range(5, raw.shape[1]) if sex_kw in str(block.iloc[j]) and age_pred(ages.iloc[j])]

    def lo(a: str) -> int | None:
        m = re.match(r"(\d+)", str(a))
        return int(m.group(1)) if m else None

    total = cols("総数", lambda a: a == "計")
    if not total:
        raise ValueError(f"総数・計の列が見つかりません: {block.tolist()[:20]}")
    p65 = cols("総数", lambda a: lo(a) is not None and lo(a) >= 65)
    w2039 = cols("女", lambda a: lo(a) in (20, 25, 30, 35))
    if len(w2039) != 4 or not p65:
        raise ValueError(f"年齢列の判定に失敗: 女20-39={w2039}, 65+={len(p65)} / 見出し {block.unique().tolist()}")

    num = body.apply(pd.to_numeric, errors="coerce")
    code = "JP" + num[0].astype(int).astype(str).str.zfill(5)
    name = (body[2].astype(str) + " " + body[3].fillna("").astype(str)).str.strip()
    year = body[4].astype(str).str.extract(r"(\d{4})")[0]
    tot = num[total[0]]
    w = num[w2039].sum(axis=1)
    base = pd.DataFrame({"code": code, "w": w, "year": year}).query("year == '2020'").set_index("code")["w"]
    chg = (w / code.map(base) - 1) * 100

    rows = []
    for ind, v in (("jp_pop_total", tot), ("jp_pop_65plus_pct", num[p65].sum(axis=1) / tot * 100),
                   ("jp_women_20_39", w), ("jp_women_20_39_chg_pct", chg)):
        rows.append(pd.DataFrame({"indicator": ind, "country_code": code.values, "country_name": name.values,
                                  "date": (year + "-10-01").values, "value": v.values}))
    obs = pd.concat(rows, ignore_index=True).dropna(subset=["value", "date"])
    obs["source"] = SOURCE
    m = pd.DataFrame([
        {"indicator": "jp_pop_total", "name": "市区町村別 将来推計人口（総数）"},
        {"indicator": "jp_pop_65plus_pct", "name": "市区町村別 65歳以上人口の割合(%)"},
        {"indicator": "jp_women_20_39", "name": "市区町村別 20〜39歳女性人口"},
        {"indicator": "jp_women_20_39_chg_pct", "name": "20〜39歳女性の2020年比増減率(%)（2050年に−50%以下＝消滅可能性自治体の基準）"},
    ])
    m["theme"], m["source"], m["url"] = "日本・地域", SOURCE, PAGE
    m["license"] = "国立社会保障・人口問題研究所（出典明記）"
    return obs, m
