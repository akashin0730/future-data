#!/usr/bin/env python3
"""e-Stat の統計表を探す・中身（分類項目）を確かめるための補助スクリプト。

    python collector/estat_probe.py --ids 0000010101 0003427113
    python collector/estat_probe.py --search "人口推計 年齢" --stats-code 00200524

環境変数 ESTAT_APP_ID が必要。アプリケーションIDは出力しない。
"""
from __future__ import annotations

import argparse
import os
import sys

import requests

BASE = "https://api.e-stat.go.jp/rest/3.0/app/json/"


def call(api: str, **params) -> dict:
    app_id = os.environ.get("ESTAT_APP_ID", "")
    if not app_id:
        sys.exit("ESTAT_APP_ID が未設定です")
    try:
        r = requests.get(BASE + api, params={"appId": app_id, **params}, timeout=120)
        r.raise_for_status()
        return r.json()
    except Exception as e:  # エラー文にIDが入らないようにする
        sys.exit(f"{api} 失敗: {str(e).replace(app_id, '***')}")


def as_list(x):
    return x if isinstance(x, list) else [x] if x else []


def txt(x):
    return x.get("$", "") if isinstance(x, dict) else (x or "")


def show_meta(sid: str, n_items: int) -> None:
    js = call("getMetaInfo", statsDataId=sid)["GET_META_INFO"]
    res = js["RESULT"]
    if str(res.get("STATUS")) != "0":
        print(f"## {sid}: エラー {res.get('ERROR_MSG')}")
        return
    t = js["METADATA_INF"]["TABLE_INF"]
    print(f"## {sid}: {txt(t.get('STAT_NAME'))} / {txt(t.get('TITLE'))}")
    print(f"   周期={t.get('CYCLE')} 調査年月={t.get('SURVEY_DATE')} 更新={t.get('UPDATED_DATE')} 総件数={t.get('OVERALL_TOTAL_NUMBER')}")
    for c in as_list(js["METADATA_INF"]["CLASS_INF"]["CLASS_OBJ"]):
        items = as_list(c.get("CLASS"))
        print(f"   - {c.get('@id')} 「{c.get('@name')}」 {len(items)}項目")
        show = items if len(items) <= n_items else items[: n_items // 2] + items[-n_items // 2:]
        for it in show:
            print(f"       {it.get('@code')}: {it.get('@name')} [{it.get('@unit', '')}] lv{it.get('@level', '')}")


def search(word: str, stats_code: str | None, limit: int) -> None:
    params = {"searchWord": word, "limit": limit}
    if stats_code:
        params["statsCode"] = stats_code
    js = call("getStatsList", **params)["GET_STATS_LIST"]
    print(f"## 検索「{word}」 statsCode={stats_code}: {js['DATALIST_INF'].get('NUMBER')} 件")
    for t in as_list(js["DATALIST_INF"].get("TABLE_INF")):
        print(f"   {t.get('@id')} | {txt(t.get('STAT_NAME'))} | {txt(t.get('TITLE'))} | 周期={t.get('CYCLE')} "
              f"調査={t.get('SURVEY_DATE')} 更新={t.get('UPDATED_DATE')} 件数={t.get('OVERALL_TOTAL_NUMBER')}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", nargs="*", default=[])
    ap.add_argument("--search", action="append", default=[], help="検索語。'語|統計コード' の形で政府統計コードも指定可")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--items", type=int, default=40)
    a = ap.parse_args()
    for s in a.search:
        word, _, code = s.partition("|")
        search(word.strip(), code.strip() or None, a.limit)
    for sid in a.ids:
        show_meta(sid, a.items)
    return 0


if __name__ == "__main__":
    sys.exit(main())
