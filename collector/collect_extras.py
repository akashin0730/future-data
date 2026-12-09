"""追加データソース（毎日少しずつ追加していくもの）の収集スクリプト。

collect.py 本体には手を入れず、extras/ フォルダの各モジュールを実行して
同じ縦持ち形式（source, indicator, country_code, country_name, date, value）で保存します。

使い方:
    py collect_extras.py                 # extras/ の全ソース
    py collect_extras.py --only ipcc_ssp # 一部だけ
    py collect_extras.py --list          # 追加済みソース一覧

出力:
    data/tidy/<source>.csv            ソース別データ
    data/raw/<source>/                元ファイル
    data/future_data.sqlite           observations / indicators に追記（同じsourceの行は入れ替え）
    data/manifest_extras.json         取得日時・成否・件数

各モジュール（extras/<name>.py）の約束:
    SOURCE = "<name>"
    def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]
        1つ目: 観測値（source, indicator, country_code, country_name, date, value）
        2つ目: 指標メタ（indicator, theme, name, source, url, license）
"""
from __future__ import annotations

import argparse
import importlib
import json
import sqlite3
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
OBS_COLS = ["source", "indicator", "country_code", "country_name", "date", "value"]


def list_sources() -> list[str]:
    return sorted(p.stem for p in (HERE / "extras").glob("*.py") if not p.stem.startswith("_"))


def merge_sqlite(db: Path, source: str, obs: pd.DataFrame, meta: pd.DataFrame) -> None:
    with sqlite3.connect(db) as con:
        cur = con.cursor()
        tables = {r[0] for r in cur.execute("select name from sqlite_master where type='table'")}
        for table, df in (("observations", obs), ("indicators", meta)):
            if table not in tables:
                df.to_sql(table, con, index=False)
                continue
            cols = [r[1] for r in cur.execute(f"pragma table_info({table})")]
            df = df.copy()
            if table == "observations" and "is_country" in cols and "is_country" not in df:
                # 既存データの国コード→is_country対応を流用（集計地域は0）
                m = dict(cur.execute("select country_code, max(is_country) from observations group by country_code").fetchall())
                guess = df["country_code"].str.fullmatch(r"[A-Z]{3}") & ~df["country_code"].isin(["WLD"])
                df["is_country"] = df["country_code"].map(m).fillna(guess.astype(int)).astype(int)
            if "source" in cols:
                cur.execute(f"delete from {table} where source = ?", (source,))
            df[[c for c in cols if c in df]].to_sql(table, con, if_exists="append", index=False)
        con.commit()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(HERE.parent / "data"))
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.list:
        print("\n".join(list_sources()))
        return 0
    out = Path(args.out)
    (out / "tidy").mkdir(parents=True, exist_ok=True)
    man_path = out / "manifest_extras.json"
    manifest = json.loads(man_path.read_text(encoding="utf-8")) if man_path.exists() else {}
    failed = 0
    for name in args.only or list_sources():
        print(f"== {name}")
        try:
            mod = importlib.import_module(f"extras.{name}")
            raw = out / "raw" / name
            raw.mkdir(parents=True, exist_ok=True)
            obs, meta = mod.fetch(raw)
            obs = obs[OBS_COLS].dropna(subset=["value"])
            obs.to_csv(out / "tidy" / f"{name}.csv", index=False, encoding="utf-8-sig")
            merge_sqlite(out / "future_data.sqlite", name, obs, meta)
            manifest[name] = {"status": "ok", "rows": len(obs), "indicators": int(obs["indicator"].nunique()),
                              "at": datetime.now(timezone.utc).isoformat()}
            print(f"   ok: {len(obs):,} rows, {obs['indicator'].nunique()} indicators")
        except Exception as e:  # noqa: BLE001
            failed += 1
            traceback.print_exc()
            manifest[name] = {"status": "error", "error": str(e)[:500], "at": datetime.now(timezone.utc).isoformat()}
    man_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
