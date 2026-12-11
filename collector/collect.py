#!/usr/bin/env python3
"""未来予測用データ収集スクリプト

公開データソース（世界銀行 / IMF / 国連WPP / FRED / Our World in Data / e-Stat）から
指標を取得し、すべてを同じ「縦持ち（long）形式」にそろえて保存します。

使い方:
    pip install pandas requests
    python collect.py                       # 全ソースを取得
    python collect.py --only worldbank imf  # 一部のソースだけ
    python collect.py --out D:/data         # 保存先を変更

出力（--out 既定は ../data）:
    raw/<source>/...           取得したままのファイル（再現用）
    tidy/<source>.csv          整形済み（source, indicator, country_code, country_name, date, value）
    observations.csv           全ソースを結合した1ファイル
    future_data.sqlite         同じ内容のSQLite（テーブル observations / indicators）
    indicators.csv             指標の一覧（テーマ・日本語名・出典）
    manifest.json              取得日時・件数・成功/失敗の記録

1つのソースが失敗しても他のソースは続行します。
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import io
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

import pandas as pd
import requests

HERE = Path(__file__).resolve().parent
UA = {"User-Agent": "future-data-collector/1.0 (research script)"}
TIDY_COLS = ["source", "indicator", "country_code", "country_name", "date", "value"]


def get(url: str, params: dict | None = None, timeout: int = 120, retries: int = 3) -> requests.Response:
    last = None
    for i in range(retries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
            if r.status_code == 200:
                return r
            last = RuntimeError(f"HTTP {r.status_code}: {url}")
            if r.status_code in (400, 401, 403, 404):
                break
        except requests.RequestException as e:
            last = e
        time.sleep(2 * (i + 1))
    raise last  # type: ignore[misc]


def save_raw(out: Path, source: str, name: str, content: bytes) -> None:
    p = out / "raw" / source
    p.mkdir(parents=True, exist_ok=True)
    (p / name).write_bytes(content)


# ---------------------------------------------------------------- 世界銀行
def fetch_worldbank(cfg: dict, out: Path, meta: list) -> pd.DataFrame:
    frames = []
    groups = [(cfg["indicators"], None), (cfg.get("wgi_indicators", {}), "3")]
    for indicators, source_id in groups:
        for code, info in indicators.items():
            if code.startswith("_"):
                continue
            params = {"format": "json", "per_page": 20000, "date": cfg["date_range"]}
            if source_id:
                params["source"] = source_id
            rows, page = [], 1
            while True:
                params["page"] = page
                r = get(f"https://api.worldbank.org/v2/country/all/indicator/{code}", params)
                js = r.json()
                if not isinstance(js, list) or len(js) < 2 or js[1] is None:
                    break
                rows.extend(js[1])
                if page >= js[0].get("pages", 1):
                    break
                page += 1
            save_raw(out, "worldbank", f"{code}.json", json.dumps(rows, ensure_ascii=False).encode())
            df = pd.DataFrame(
                {
                    "indicator": code,
                    "country_code": [x.get("countryiso3code") or x["country"]["id"] for x in rows],
                    "country_name": [x["country"]["value"] for x in rows],
                    "date": [x["date"] for x in rows],
                    "value": [x["value"] for x in rows],
                }
            )
            frames.append(df)
            meta.append({"source": "worldbank", "indicator": code, **info,
                         "url": f"https://data.worldbank.org/indicator/{code}"})
            print(f"  worldbank {code}: {df['value'].notna().sum()} 件")
    df = pd.concat(frames, ignore_index=True)
    # WGI(source=3)は国コードが空で返るため、他の指標の国名→コード対応で補う
    known = df[df["country_code"].astype(bool)].drop_duplicates("country_name")
    name2code = dict(zip(known["country_name"], known["country_code"]))
    blank = ~df["country_code"].astype(bool)
    df.loc[blank, "country_code"] = df.loc[blank, "country_name"].map(name2code).fillna(df.loc[blank, "country_name"])
    df["source"] = "worldbank"
    return df


# ---------------------------------------------------------------- IMF WEO
def _imf_datamapper(code: str, names: dict) -> tuple[pd.DataFrame, bytes]:
    r = get(f"https://www.imf.org/external/datamapper/api/v1/{code}", retries=1)
    vals = r.json().get("values", {}).get(code, {})
    rows = [(iso, names.get(iso, iso), yr, v) for iso, series in vals.items() for yr, v in series.items()]
    return pd.DataFrame(rows, columns=["country_code", "country_name", "date", "value"]), r.content


def _imf_sdmx(code: str, templates: list) -> tuple[pd.DataFrame, bytes]:
    last = None
    for t in templates:
        url = t.format(code=code)
        try:
            r = requests.get(url, headers={**UA, "Accept": "application/vnd.sdmx.data+csv;version=1.0.0"}, timeout=180)
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}: {url}")
            raw = pd.read_csv(io.BytesIO(r.content), dtype=str)  # 年が 1987.0 にならないよう文字列で読む
            cols = {c.upper(): c for c in raw.columns}
            ccol = next(cols[k] for k in ("COUNTRY", "REF_AREA", "JURISDICTION") if k in cols)
            df = pd.DataFrame({"country_code": raw[ccol], "country_name": "",
                               "date": raw[cols["TIME_PERIOD"]], "value": raw[cols["OBS_VALUE"]]})
            return df, r.content
        except Exception as e:
            last = e
    raise RuntimeError(f"SDMXでも取得できず: {last}")


def fetch_imf(cfg: dict, out: Path, meta: list) -> pd.DataFrame:
    names = {}
    try:
        names = {k: v.get("label") for k, v in
                 get("https://www.imf.org/external/datamapper/api/v1/countries", retries=1).json()["countries"].items()}
    except Exception:
        pass
    frames = []
    for code, info in cfg["indicators"].items():
        try:
            df, content = _imf_datamapper(code, names)
            via = "datamapper"
        except Exception as e:
            print(f"  imf {code}: DataMapperが使えないためSDMX APIを試します ({e})")
            df, content = _imf_sdmx(code, cfg.get("sdmx_urls", []))
            via = "sdmx"
        save_raw(out, "imf", f"{code}.{'json' if via == 'datamapper' else 'csv'}", content)
        div = info.get("sdmx_divisor")
        if via == "sdmx" and div:
            # SDMX はそのままの単位（例: 4.2兆ドル）で返す。DataMapper と名前の単位（10億USD・百万人）にそろえる
            v = pd.to_numeric(df["value"], errors="coerce")
            if v.abs().median() > div / 1000:
                df["value"] = v / div
        df["indicator"] = code
        frames.append(df)
        meta.append({"source": "imf", "indicator": code, **{k: v for k, v in info.items() if k != "sdmx_divisor"},
                     "url": f"https://www.imf.org/external/datamapper/{code}"})
        print(f"  imf {code} ({via}): {len(df)} 件")
    df = pd.concat(frames, ignore_index=True)
    df["source"] = "imf"
    return df


# ---------------------------------------------------------------- 国連 WPP
def fetch_wpp(cfg: dict, out: Path, meta: list) -> pd.DataFrame:
    last_err = None
    for ed in cfg["editions"]:
        url = cfg["url_template"].format(edition=ed)
        try:
            r = get(url, timeout=600)
        except Exception as e:
            last_err = e
            print(f"  WPP{ed} は取得できず、前の版を試します ({e})")
            continue
        save_raw(out, "un_wpp", f"WPP{ed}_Demographic_Indicators_Medium.csv.gz", r.content)
        raw = pd.read_csv(io.BytesIO(gzip.decompress(r.content)), low_memory=False)
        raw = raw[raw["Variant"].eq("Medium")] if "Variant" in raw else raw
        cols = [c for c in cfg["columns"] if c in raw.columns]
        df = raw.melt(id_vars=["ISO3_code", "Location", "Time"], value_vars=cols,
                      var_name="indicator", value_name="value")
        df = df.rename(columns={"ISO3_code": "country_code", "Location": "country_name", "Time": "date"})
        df["country_code"] = df["country_code"].fillna(df["country_name"])
        for c in cols:
            meta.append({"source": "un_wpp", "indicator": c, "theme": "人口",
                         "name": f"{cfg['columns'][c]}（2100年までの推計・中位）", "edition": f"WPP{ed}",
                         "url": "https://population.un.org/wpp/"})
        print(f"  un_wpp WPP{ed}: {len(df)} 件")
        df["source"] = "un_wpp"
        return df
    raise RuntimeError(f"WPPを取得できませんでした: {last_err}")


# ---------------------------------------------------------------- FRED
def fetch_fred(cfg: dict, out: Path, meta: list) -> pd.DataFrame:
    frames = []
    for sid, info in cfg["series"].items():
        from extras._common import fred_csv  # FRED_API_KEY があれば公式API、無ければCSV
        content = fred_csv(sid)
        save_raw(out, "fred", f"{sid}.csv", content)
        raw = pd.read_csv(io.BytesIO(content))
        date_col = raw.columns[0]
        df = pd.DataFrame({"date": raw[date_col], "value": pd.to_numeric(raw[sid], errors="coerce")})
        df["indicator"], df["country_code"], df["country_name"] = sid, ("JPN" if "JP" in sid else "USA"), ""
        frames.append(df)
        meta.append({"source": "fred", "indicator": sid, **info,
                     "url": f"https://fred.stlouisfed.org/series/{sid}"})
        print(f"  fred {sid}: {df['value'].notna().sum()} 件")
    df = pd.concat(frames, ignore_index=True)
    df["source"] = "fred"
    return df


# ---------------------------------------------------------------- OWID
def _melt_owid(raw: pd.DataFrame, entity: str, code: str, year: str, prefix: str = "") -> pd.DataFrame:
    value_cols = [c for c in raw.columns if c not in (entity, code, year)
                  and pd.api.types.is_numeric_dtype(raw[c])]
    df = raw.melt(id_vars=[entity, code, year], value_vars=value_cols, var_name="indicator", value_name="value")
    df = df.rename(columns={entity: "country_name", code: "country_code", year: "date"})
    df["indicator"] = prefix + df["indicator"]
    df["country_code"] = df["country_code"].fillna(df["country_name"])
    return df.dropna(subset=["value"])


def fetch_owid(cfg: dict, out: Path, meta: list) -> pd.DataFrame:
    frames = []
    for slug, info in cfg["charts"].items():
        r = get(f"https://ourworldindata.org/grapher/{slug}.csv",
                {"v": 1, "csvType": "full", "useColumnShortNames": "true"})
        save_raw(out, "owid", f"{slug}.csv", r.content)
        raw = pd.read_csv(io.BytesIO(r.content))
        raw.columns = [c.lower() if c.lower() in ("entity", "code", "year") else c for c in raw.columns]
        df = _melt_owid(raw, "entity", "code", "year", prefix=f"{slug}:")
        frames.append(df)
        for ind in df["indicator"].unique():
            meta.append({"source": "owid", "indicator": ind, **info,
                         "url": f"https://ourworldindata.org/grapher/{slug}"})
        print(f"  owid {slug}: {len(df)} 件")
    df = pd.concat(frames, ignore_index=True)
    df["source"] = "owid"
    return df


def fetch_github_csv(cfg: dict, out: Path, meta: list) -> pd.DataFrame:
    frames = []
    for key, info in cfg["files"].items():
        if key.startswith("_"):
            continue
        r = get(info["url"], timeout=300)
        save_raw(out, "github_csv", f"{key}.csv", r.content)
        raw = pd.read_csv(io.BytesIO(r.content), low_memory=False)
        if info.get("columns"):
            raw = raw[["country", "iso_code", "year"] + [c for c in info["columns"] if c in raw.columns]]
        df = _melt_owid(raw, "country", "iso_code", "year", prefix=f"{key}:")
        frames.append(df)
        for ind in df["indicator"].unique():
            meta.append({"source": "github_csv", "indicator": ind, "theme": info["theme"],
                         "name": f"{info['name']}: {ind.split(':', 1)[1]}", "url": info["url"]})
        print(f"  github_csv {key}: {len(df)} 件")
    df = pd.concat(frames, ignore_index=True)
    df["source"] = "github_csv"
    return df


# ---------------------------------------------------------------- e-Stat
ESTAT_API = "https://api.e-stat.go.jp/rest/3.0/app/json/"


def _aslist(x):
    return x if isinstance(x, list) else [x] if x else []


def _estat_label(name: str) -> str:
    """「A1101_総人口」「0001 総合」のような先頭のコードを取り除く"""
    return re.sub(r"^[A-Za-z0-9]+[_ 　]+", "", str(name)).strip()


def _estat_date(code: str, name: str) -> str:
    m = re.search(r"(\d{4})年(?:度)?(?:(\d{1,2})月)?", str(name))
    if m:
        # 「2024年10月1日現在」は年次の基準日なので年だけにする
        if m.group(2) and "現在" not in name:
            return f"{m.group(1)}-{int(m.group(2)):02d}"
        return m.group(1)
    return str(code)[:4]


def _estat_area(code: str | None, name: str | None) -> tuple[str, str]:
    if not code or name in (None, "全国"):
        return "JPN", "Japan"
    if re.fullmatch(r"(0[1-9]|[1-3]\d|4[0-7])000", code):
        return f"JP-{code[:2]}", name  # 都道府県（ISO 3166-2:JP）
    return f"JP-area-{code}", name


def _estat_table(app_id: str, sid: str, info: dict, out: Path, meta: list) -> pd.DataFrame:
    def call(api: str, **params) -> dict:
        r = get(ESTAT_API + api, {"appId": app_id, **params}, timeout=300)
        return r.json(), r.content

    js, _ = call("getMetaInfo", statsDataId=sid)
    res = js["GET_META_INFO"]["RESULT"]
    if str(res.get("STATUS")) != "0":
        raise RuntimeError(f"{sid}: {res.get('ERROR_MSG')}")
    minf = js["GET_META_INFO"]["METADATA_INF"]
    tinf = minf["TABLE_INF"]
    title = tinf.get("TITLE")
    title = title.get("$") if isinstance(title, dict) else title
    classes = {c["@id"]: {"name": c.get("@name", ""),
                          "items": {i["@code"]: i for i in _aslist(c.get("CLASS"))}}
               for c in _aslist(minf["CLASS_INF"]["CLASS_OBJ"])}

    # 絞り込み: 項目名（先頭コードを除いたもの）の完全一致 exact / 部分一致 contains / コード直接指定 codes
    params = {}
    for dim, f in (info.get("filters") or {}).items():
        if dim not in classes:
            raise RuntimeError(f"{sid}: 分類 {dim} がありません（あるのは {list(classes)}）")
        items = classes[dim]["items"]
        picked = [c for c in f.get("codes", []) if c in items]
        for c, it in items.items():
            label = _estat_label(it.get("@name", ""))
            if label in f.get("exact", []) or any(k in label for k in f.get("contains", [])):
                picked.append(c)
        picked = list(dict.fromkeys(picked))
        missing = [x for x in f.get("exact", []) if x not in {_estat_label(items[c].get("@name", "")) for c in picked}]
        if missing:
            print(f"    ! {sid} {dim}: 見つからない項目 {missing}")
        if not picked:
            raise RuntimeError(f"{sid}: {dim} の絞り込みに一致する項目がありません")
        params["cd" + dim[0].upper() + dim[1:]] = ",".join(picked)

    values, start, pages = [], 1, 0
    while True:
        js, content = call("getStatsData", statsDataId=sid, metaGetFlg="N", cntGetFlg="N",
                           limit=100000, startPosition=start, **params)
        body = js["GET_STATS_DATA"]
        if str(body["RESULT"].get("STATUS")) not in ("0", "1"):
            raise RuntimeError(f"{sid}: {body['RESULT'].get('ERROR_MSG')}")
        sd = body.get("STATISTICAL_DATA", {})
        values.extend(_aslist(sd.get("DATA_INF", {}).get("VALUE")))
        save_raw(out, "estat", f"{sid}_{pages}.json", content.replace(app_id.encode(), b"***"))
        nxt = sd.get("RESULT_INF", {}).get("NEXT_KEY")
        pages += 1
        if not nxt or pages >= int(info.get("max_pages", 20)):
            break
        start = int(nxt)
    if not values:
        raise RuntimeError(f"{sid}: データが0件でした")

    raw = pd.DataFrame(values)
    dims = [d for d in classes if d not in ("area", "time") and "@" + d in raw.columns]
    # 項目が1つしかない分類は指標名から省く
    vary = [d for d in dims if raw["@" + d].nunique() > 1] or dims[-1:]

    def lab(dim: str, code: str) -> str:
        return _estat_label(classes[dim]["items"].get(code, {}).get("@name", code))

    key = raw[["@" + d for d in vary]].astype(str).agg("|".join, axis=1) if vary else pd.Series("", index=raw.index)
    area_codes = raw["@area"] if "@area" in raw.columns else pd.Series([None] * len(raw))
    area_items = classes.get("area", {}).get("items", {})
    areas = {c: _estat_area(c, area_items.get(c, {}).get("@name")) for c in area_codes.unique()}
    time_items = classes.get("time", {}).get("items", {})
    times = {c: _estat_date(c, time_items.get(c, {}).get("@name", "")) for c in raw["@time"].unique()}
    df = pd.DataFrame({
        "indicator": sid + ":" + key,
        "country_code": area_codes.map(lambda c: areas[c][0]),
        "country_name": area_codes.map(lambda c: areas[c][1]),
        "date": raw["@time"].map(times),
        "value": pd.to_numeric(raw["$"], errors="coerce"),
    }).dropna(subset=["value"])
    # 同じ年に複数の時点がある場合（年と年度など）は後のものを残す
    df = df.drop_duplicates(["indicator", "country_code", "date"], keep="last")

    units = raw.get("@unit")
    for k in df["indicator"].unique():
        codes = k.split(":", 1)[1].split("|") if vary else []
        labels = " / ".join(lab(d, c) for d, c in zip(vary, codes))
        unit = ""
        if units is not None:
            u = units[(sid + ":" + key) == k].dropna()
            unit = f"（{u.iloc[0]}）" if len(u) and u.iloc[0] else ""
        if not unit and vary:
            u = classes[vary[-1]]["items"].get(codes[-1], {}).get("@unit")
            unit = f"（{u}）" if u else ""
        meta.append({"source": "estat", "indicator": k, "theme": info.get("theme", "日本"),
                     "name": f"{info.get('name') or title}: {labels}{unit}".rstrip(": "),
                     "url": f"https://www.e-stat.go.jp/dbview?sid={sid}"})
    print(f"  estat {sid} {info.get('name') or title}: {len(df)} 件 / {df['indicator'].nunique()} 指標 / "
          f"{df['country_code'].nunique()} 地域 / {df['date'].min()}〜{df['date'].max()}")
    return df


def fetch_estat(cfg: dict, out: Path, meta: list) -> pd.DataFrame:
    app_id = (os.environ.get("ESTAT_APP_ID") or "").strip()
    ids = {k: v for k, v in cfg.get("stats_data_ids", {}).items() if not k.startswith("_")}
    if not app_id or not ids:
        raise RuntimeError("ESTAT_APP_ID が未設定、または stats_data_ids が空のためスキップ")
    frames, errors = [], []
    for sid, info in ids.items():
        try:
            frames.append(_estat_table(app_id, sid, info, out, meta))
        except Exception as e:  # エラー文（URLなど）にアプリケーションIDを残さない
            msg = str(e).replace(app_id, "***")
            errors.append(f"{sid}: {msg}")
            print(f"  !! estat {sid} 失敗: {msg}", file=sys.stderr)
    if not frames:
        raise RuntimeError("e-Stat を1表も取得できませんでした: " + " / ".join(errors)[:500])
    df = pd.concat(frames, ignore_index=True)
    df["source"] = "estat"
    return df


FETCHERS = {
    "worldbank": ("worldbank", fetch_worldbank),
    "imf": ("imf_weo", fetch_imf),
    "un_wpp": ("un_wpp", fetch_wpp),
    "fred": ("fred", fetch_fred),
    "owid": ("owid_grapher", fetch_owid),
    "github_csv": ("github_csv", fetch_github_csv),
    "estat": ("estat", fetch_estat),
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(HERE / "sources.json"))
    ap.add_argument("--out", default=str(HERE.parent / "data"))
    ap.add_argument("--only", nargs="*", choices=list(FETCHERS), help="取得するソースを限定")
    args = ap.parse_args()

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    out = Path(args.out)
    (out / "tidy").mkdir(parents=True, exist_ok=True)

    manifest = {"started_at": dt.datetime.now(dt.timezone.utc).isoformat(), "sources": {}}
    meta: list = []
    frames = []
    for name in args.only or FETCHERS:
        key, fn = FETCHERS[name]
        print(f"[{name}] 取得中…")
        try:
            df = fn(cfg[key], out, meta)
            df["value"] = pd.to_numeric(df["value"], errors="coerce")
            df = df.dropna(subset=["value"])[TIDY_COLS]
            df["date"] = df["date"].astype(str)
            df.to_csv(out / "tidy" / f"{name}.csv", index=False, encoding="utf-8-sig")
            manifest["sources"][name] = {"status": "ok", "rows": len(df)}
            frames.append(df)
        except Exception as e:  # 1ソースの失敗で全体を止めない
            manifest["sources"][name] = {"status": "error", "error": str(e)}
            print(f"  !! {name} 失敗: {e}", file=sys.stderr)

    # 今回取得しなかったソースは前回の tidy を引き継いで結合
    done = {n for n, s in manifest["sources"].items() if s["status"] == "ok"}
    for p in (out / "tidy").glob("*.csv"):
        if p.stem not in done:
            frames.append(pd.read_csv(p, dtype={"date": str}))

    if frames:
        allobs = pd.concat(frames, ignore_index=True)
        allobs.to_csv(out / "observations.csv", index=False, encoding="utf-8-sig")
        new_meta = pd.DataFrame(meta)
        meta_path = out / "indicators.csv"
        if meta_path.exists() and not new_meta.empty:
            old = pd.read_csv(meta_path)
            new_meta = pd.concat([old[~old["source"].isin(new_meta["source"])], new_meta], ignore_index=True)
        elif meta_path.exists():
            new_meta = pd.read_csv(meta_path)
        new_meta.to_csv(meta_path, index=False, encoding="utf-8-sig")
        with sqlite3.connect(out / "future_data.sqlite") as con:
            allobs.to_sql("observations", con, if_exists="replace", index=False)
            new_meta.to_sql("indicators", con, if_exists="replace", index=False)
            con.execute("CREATE INDEX IF NOT EXISTS ix_obs ON observations(indicator, country_code, date)")
        manifest["total_rows"] = len(allobs)

    manifest["finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest["sources"], ensure_ascii=False, indent=2))
    return 0 if any(s["status"] == "ok" for s in manifest["sources"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
