"""一時的: e-Stat の統計表IDを探すための調査用（結果はログにだけ出す。調査後に削除）。"""
from __future__ import annotations
import os
from pathlib import Path
import pandas as pd
import requests

SOURCE = "zz_estat_probe_tmp"
Q = [("出生 月次", "00450011"), ("速報", "00450011"), ("月報", "00450011"), ("住宅数 空き家", "00200522")]


def fetch(raw_dir: Path):
    app = os.environ.get("ESTAT_APP_ID", "")
    for word, code in Q:
        try:
            r = requests.get("https://api.e-stat.go.jp/rest/3.0/app/json/getStatsList",
                             params={"appId": app, "searchWord": word, "statsCode": code, "limit": 40}, timeout=120)
            tl = r.json()["GET_STATS_LIST"].get("DATALIST_INF", {}).get("TABLE_INF", [])
            tl = tl if isinstance(tl, list) else [tl]
            print(f"### {word} ({code}): {len(tl)}件")
            for t in tl:
                g = lambda k: (t.get(k) or {}).get("$", "") if isinstance(t.get(k), dict) else (t.get(k) or "")
                print(f"  {t.get('@id')} | {g('SURVEY_DATE')} | {g('CYCLE')} | {g('STATISTICS_NAME')} | {g('TITLE')}"[:220])
        except Exception as e:  # noqa: BLE001
            print(f"!! {word}: {str(e).replace(app, '***')[:200]}")
    for sid in ["0004021660"]:
        js = requests.get("https://api.e-stat.go.jp/rest/3.0/app/json/getMetaInfo", params={"appId": app, "statsDataId": sid}, timeout=120).json()
        for c in js["GET_META_INFO"]["METADATA_INF"]["CLASS_INF"]["CLASS_OBJ"]:
            it = c.get("CLASS"); it = it if isinstance(it, list) else [it]
            print(f"  META {sid} {c['@id']} {c.get('@name')} {len(it)}: " + " / ".join(f"{i.get('@code')}:{i.get('@name')}" for i in it[:12])[:400])
    raise RuntimeError("調査用モジュール（データなし）")
