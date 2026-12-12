#!/usr/bin/env python3
"""オントロジー（指標・概念・つながりの地図）を点検して、まとめた ontology.json を作る。

地図の本体は ontology/ の4つのCSV（人が読んで直せるようにCSVにしている）:
  concepts.csv        … テーマと概念（id, kind, name, description）
  relations.csv       … 概念どうしのつながり（from, relation, to, lag_months, confidence, evidence, note）
  indicator_links.csv … 指標がどの概念を測っているか（source, indicator, country_code, concept, role, threshold, note）
  events.csv          … 過去の出来事・時期（景気後退期など）

使い方:
  python collector/ontology.py [--db data/future_data.sqlite] [--json site/ontology.json] [--report status/ontology_check.md]

--db（SQLiteの indicators 表を読む。追加データも含む）か --indicators（CSV）を渡すと、地図にある指標が実際のデータに存在するかと、
地図にまだつながっていない指標の数を調べる。問題があっても止めずに報告だけする
（--strict のときだけ、壊れた参照があれば終了コード1）。
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ONT = ROOT / "ontology"

ROLES = {"先行", "一致", "遅行", "背景", "予測", "材料"}
CONFIDENCE = {"強い", "諸説あり", "仮説"}


def read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]


def load(ont_dir: Path = ONT) -> dict:
    return {
        "concepts": read_csv(ont_dir / "concepts.csv"),
        "relations": read_csv(ont_dir / "relations.csv"),
        "indicator_links": read_csv(ont_dir / "indicator_links.csv"),
        "events": read_csv(ont_dir / "events.csv"),
    }


def check(ont: dict, indicators: list[dict] | None) -> tuple[list[str], list[str], dict]:
    """(壊れた参照, 注意, 集計) を返す。"""
    errors, warnings = [], []
    ids = [c["id"] for c in ont["concepts"]]
    for i, n in Counter(ids).items():
        if n > 1:
            errors.append(f"concepts.csv: id `{i}` が{n}回出てくる")
    idset = set(ids)
    for r in ont["relations"]:
        for side in ("from", "to"):
            if r[side] not in idset:
                errors.append(f"relations.csv: `{r[side]}` は concepts.csv にない（{r['from']} → {r['to']}）")
        if r["confidence"] not in CONFIDENCE:
            warnings.append(f"relations.csv: 確からしさ `{r['confidence']}` は {sorted(CONFIDENCE)} のどれでもない")
        if not r["evidence"]:
            warnings.append(f"relations.csv: {r['from']} → {r['to']} に根拠URLがない")
    for l in ont["indicator_links"]:
        if l["concept"] not in idset:
            errors.append(f"indicator_links.csv: 概念 `{l['concept']}` は concepts.csv にない（{l['source']}/{l['indicator']}）")
        if l["role"] not in ROLES:
            warnings.append(f"indicator_links.csv: 役割 `{l['role']}` は {sorted(ROLES)} のどれでもない（{l['indicator']}）")

    stats: dict = {"concepts": len(ids), "relations": len(ont["relations"]),
                   "linked_indicators": len({(l['source'], l['indicator']) for l in ont["indicator_links"]})}
    if indicators is not None:
        known = {(r["source"], r["indicator"]): r for r in indicators}
        linked = {(l["source"], l["indicator"]) for l in ont["indicator_links"]}
        for key in sorted(linked - set(known)):
            warnings.append(f"indicator_links.csv: `{key[0]}/{key[1]}` は今回のデータにない（名前の変更・取得失敗・非公開データの可能性）")
        unlinked = [k for k in known if k not in linked]
        stats["all_indicators"] = len(known)
        stats["unlinked_by_source"] = dict(Counter(s for s, _ in unlinked).most_common())
    return errors, warnings, stats


def to_json(ont: dict, indicators: list[dict] | None) -> dict:
    meta = {(r["source"], r["indicator"]): r for r in (indicators or [])}
    links = defaultdict(list)
    for l in ont["indicator_links"]:
        m = meta.get((l["source"], l["indicator"]), {})
        links[l["concept"]].append({**l, "name": m.get("name", ""), "url": m.get("url", "")})
    concepts = []
    for c in ont["concepts"]:
        concepts.append({
            **c,
            "indicators": links.get(c["id"], []),
            "out": [r for r in ont["relations"] if r["from"] == c["id"]],
            "in": [r for r in ont["relations"] if r["to"] == c["id"]],
        })
    return {"concepts": concepts, "relations": ont["relations"], "events": ont["events"]}


def report_md(errors, warnings, stats) -> str:
    lines = ["# オントロジーの点検結果", "",
             f"- 概念・テーマ: {stats['concepts']}", f"- つながり: {stats['relations']}",
             f"- 地図につながっている指標: {stats['linked_indicators']}"]
    if "all_indicators" in stats:
        lines.append(f"- データにある指標: {stats['all_indicators']}（地図にまだつながっていないものはソース別に下）")
    lines += ["", "## 壊れた参照", ""] + ([f"- {e}" for e in errors] or ["なし"])
    lines += ["", "## 注意", ""] + ([f"- {w}" for w in warnings] or ["なし"])
    if stats.get("unlinked_by_source"):
        lines += ["", "## 地図にまだつながっていない指標（ソース別の数）", "", "| ソース | 数 |", "|---|---|"]
        lines += [f"| {s} | {n} |" for s, n in stats["unlinked_by_source"].items()]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", help="data/future_data.sqlite（indicators 表を読む）")
    ap.add_argument("--indicators", help="指標一覧のCSV（--db が無いとき）")
    ap.add_argument("--json", help="まとめた ontology.json の書き出し先")
    ap.add_argument("--report", help="点検結果（Markdown）の書き出し先")
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()

    ont = load()
    indicators = None
    if a.db and Path(a.db).exists():
        con = sqlite3.connect(a.db)
        con.row_factory = sqlite3.Row
        indicators = [{k: (r[k] or "") for k in r.keys()} for r in con.execute("SELECT * FROM indicators")]
    elif a.indicators and Path(a.indicators).exists():
        indicators = read_csv(Path(a.indicators))
    errors, warnings, stats = check(ont, indicators)
    md = report_md(errors, warnings, stats)
    print(md)
    if a.report:
        Path(a.report).parent.mkdir(parents=True, exist_ok=True)
        Path(a.report).write_text(md, encoding="utf-8")
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps(to_json(ont, indicators), ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if (a.strict and errors) else 0


if __name__ == "__main__":
    sys.exit(main())
