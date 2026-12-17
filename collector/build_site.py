#!/usr/bin/env python3
"""公開サイト（GitHub Pages）「静かな水の未来予測」を作る。public_filter.py の後に実行すること。

data/future_data.sqlite から次のファイルを site/ に書き出す。
  index.json   … テーマ別グラフ、指標一覧（検索用）、国・地域の一覧、取得状況
  s/<source>__<indicator>.json … 指標ごとの時系列（国コード → [[日付, 値], ...]）。指標ページを開いたときだけ読む

使い方: python collector/build_site.py [--data data] [--out site] [--release-url URL]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import sqlite3
from pathlib import Path

import pandas as pd

from gold_deep import US_GOLD_OZ
from gold_deep import build as build_gold
from insights import build as build_insights
from insights import load as load_src
from insights import monthly
from theme_deep import build as build_deep

HERE = Path(__file__).resolve().parent
HYPERSCALERS = ["MSFT", "GOOGL", "AMZN", "META", "ORCL"]

# 動画で扱うテーマ。related は指標一覧の theme のうち、このテーマの「関連データ」に並べるもの
THEMES = [
    {"key": "recession", "name": "リセッション", "lead": "次の景気後退はいつ来るのか",
     "related": ["リセッション", "米国経済", "信用・バブル", "金融市場", "予測値・見通し"]},
    {"key": "gold", "name": "金", "lead": "金価格はどこまで上がるのか",
     "related": ["金・マクロ", "金・コモディティ"]},
    {"key": "sp500", "name": "S&P500", "lead": "米国株は割高なのか",
     "related": ["株式・バリュエーション"]},
    {"key": "ai", "name": "AIバブル", "lead": "AI投資は持続するのか",
     "related": ["AI・テック投資", "技術・産業"]},
    {"key": "private_credit", "name": "プライベートクレジット", "lead": "解約殺到は金融危機の入口か",
     "related": ["信用・バブル"]},
    {"key": "population", "name": "人口", "lead": "日本の人口はこの先どうなるのか",
     "related": ["日本・人口", "人口", "日本・地域", "日本・都道府県", "将来シナリオ"]},
]

# (テーマkey, グラフ名, 説明, [(source, indicator, 凡例[, 倍率])], 開始年)。各テーマの最初のグラフの最初の線をトップの「いまの数値」に使う
CHARTS = [
    ("recession", "米国の長短金利差（10年−3ヶ月）", "マイナス（逆イールド）が続いた後に景気後退が来ることが多い。灰色は景気後退期。",
     [("fred_themes", "T10Y3M", "10年−3ヶ月 金利差(%)")], 1982),
    ("recession", "12ヶ月後の景気後退確率", "NY連銀（金利差モデル）とFRB（社債プレミアムモデル）の推計。",
     [("nyfed_recession", "nyfed_rec_prob_12m", "NY連銀モデル(%)"), ("fed_ebp", "fed_est_prob", "FRB EBPモデル(%)", 100)], 1975),
    ("recession", "サーム・ルール指標", "0.5を超えると景気後退入りのサインとされる。",
     [("fred_themes", "SAHMREALTIME", "サーム・ルール")], 1960),
    ("recession", "米失業率", "", [("fred", "UNRATE", "失業率(%)")], 1948),
    ("private_credit", "個人向けプライベートクレジットの解約請求（発行済口数比%）",
     "非上場BDC（富裕層向けの融資ファンド）が四半期ごとに受けた解約請求。多くは5%までしか応じない。SECの公開買付け報告から自動で読み取り。",
     [("sec_bdc", "BCRED_tender_request_pct", "Blackstone BCRED"), ("sec_bdc", "OCIC_tender_request_pct", "Blue Owl OCIC"),
      ("sec_bdc", "ADS_tender_request_pct", "Apollo ADS"), ("sec_bdc", "ASIF_tender_request_pct", "Ares ASIF")], 2022),
    ("private_credit", "社債のスプレッドと超過プレミアム（EBP）", "信用不安が広がると上がる。EBPが0.5%ptを超えると、その後の景気後退が増える（FRB）。灰色は景気後退期。",
     [("fed_ebp", "fed_gz_spread", "GZスプレッド(%pt)"), ("fed_ebp", "fed_ebp", "EBP(%pt)")], 1973),
    ("private_credit", "銀行の企業向け融資の延滞率", "", [("fred_themes", "DRBLACBS", "延滞率(%)")], 1987),
    ("population", "日本の出生数：実績と国連の推計", "実績は人口動態統計（e-Stat）、推計は国連 世界人口推計2024（中位）。国連は75万人前後で下げ止まると仮定している。",
     [("estat", "0003411561:00110@JPN", "実績(人)"), ("un_wpp", "Births@JPN", "国連の推計(人)", 1000)], 1990),
    ("population", "日本の人口（2100年まで、国連推計・中位）", "", [("un_wpp", "TPopulation1July@JPN", "総人口(人)", 1000)], 1950),
    ("population", "合計特殊出生率：日本・韓国・中国・イタリア", "国連 世界人口推計2024（2024年以降は推計）。",
     [("un_wpp", "TFR@JPN", "日本"), ("un_wpp", "TFR@KOR", "韓国"), ("un_wpp", "TFR@CHN", "中国"), ("un_wpp", "TFR@ITA", "イタリア")], 1950),
    ("gold", "金価格（USD/トロイオンス）", "世界銀行 Pink Sheet の月次価格。",
     [("commodities", "wb_gold", "金(USD/oz)")], 1960),
    ("gold", "金の実質価格（いまのドル換算）", "米CPIで物価を調整した金価格。1980年の天井と今を同じ物差しで比べられる。",
     [("commodities", "__gold_real__", "実質金価格(USD/oz)")], 1970),
    ("gold", "米10年実質金利", "金と逆に動きやすいとされる指標。",
     [("fred_themes", "DFII10", "10年実質金利(%)")], 2003),
    ("gold", "金銀比価（金価格÷銀価格）", "高いほど銀が金より割安。80倍超は歴史的に銀が割安な水準。",
     [("commodities", "__gold_silver__", "金銀比価(倍)")], 1970),
    ("gold", "米国の保有金 ÷ M2", "米国の公的金保有（8,133トン）の時価が、マネーサプライM2の何%に当たるか。過去の天井は1980年と2011年。",
     [("commodities", "__gold_m2__", "保有金の時価÷M2(%)")], 1970),
    ("sp500", "S&P500 シラーPER（CAPE）", "過去10年の実質利益で見た割高度。長期平均は約17倍。",
     [("market_history", "sp500_cape", "CAPE")], 1881),
    ("sp500", "S&P500 株価と1株利益（月次）", "Robert Shiller のデータ。",
     [("market_history", "sp500_price", "株価"), ("market_history", "sp500_eps", "1株利益(12ヶ月)")], 1950),
    ("ai", "米大手5社の設備投資（四半期、10億ドル）", "Microsoft・Alphabet・Amazon・Meta・Oracle の合計（SEC決算）。決算期のずれは暦の四半期にそろえています。",
     [("sec_ai_capex", "__hyperscaler_capex__", "5社合計")], 2015),
    ("ai", "米国の情報処理機器・ソフトウェア投資（名目）", "GDP統計のAI関連投資。",
     [("fred_themes", "A679RC1Q027SBEA", "情報処理機器"), ("fred_themes", "B985RC1Q027SBEA", "ソフトウェア")], 2000),
]

# 国ページで最初に並べる指標（あるものだけ表示）
COUNTRY_KEY = [
    ("worldbank", "SP.POP.TOTL"), ("un_wpp", "TPopulation1July"), ("ipcc_ssp", "SSP2_pop"),
    ("worldbank", "SP.DYN.TFRT.IN"), ("worldbank", "SP.POP.65UP.TO.ZS"), ("worldbank", "NY.GDP.MKTP.KD.ZG"),
    ("imf", "NGDP_RPCH"), ("worldbank", "FP.CPI.TOTL.ZG"), ("worldbank", "SL.UEM.TOTL.ZS"),
    ("worldbank", "GC.DOD.TOTL.GD.ZS"), ("bis_credit", "WS_TC_P_A_M_770_A"), ("bis_credit", "WS_SPP_R_628"),
]

# 英語のままの指標名を日本語にする（表示用。元の名前も検索対象に残す）
JA_NAMES = {
    "owid_co2:co2": "CO2排出量(百万トン)",
    "owid_co2:co2_per_capita": "1人当たりCO2排出量(トン)",
    "owid_co2:share_global_co2": "世界のCO2排出に占める割合(%)",
    "owid_co2:total_ghg": "温室効果ガス総排出量(百万トンCO2換算)",
    "owid_co2:ghg_per_capita": "1人当たり温室効果ガス排出量(トンCO2換算)",
    "owid_co2:co2_per_gdp": "GDP当たりCO2排出量(kg/ドル)",
    "owid_co2:consumption_co2": "消費ベースのCO2排出量(百万トン)",
    "owid_energy:primary_energy_consumption": "一次エネルギー消費量(TWh)",
    "owid_energy:energy_per_capita": "1人当たりエネルギー消費量(kWh)",
    "owid_energy:fossil_share_energy": "一次エネルギーに占める化石燃料の割合(%)",
    "owid_energy:renewables_share_energy": "一次エネルギーに占める再エネの割合(%)",
    "owid_energy:low_carbon_share_energy": "一次エネルギーに占める低炭素エネルギーの割合(%)",
    "owid_energy:electricity_generation": "発電量(TWh)",
    "owid_energy:nuclear_share_elec": "発電に占める原子力の割合(%)",
    "owid_energy:solar_share_elec": "発電に占める太陽光の割合(%)",
    "owid_energy:wind_share_elec": "発電に占める風力の割合(%)",
    "owid_energy:oil_production": "石油生産量(TWh)",
    "owid_energy:gas_production": "天然ガス生産量(TWh)",
    "owid_energy:coal_production": "石炭生産量(TWh)",
    "owid_private-investment-in-artificial-intelligence": "AIへの民間投資額",
    "owid_private-investment-in-artificial-intelligence-by-focus-area": "AIへの民間投資額（分野別）",
    "owid_corporate-investment-in-artificial-intelligence-by-type": "AIへの企業投資額（種類別）",
    "owid_patent-applications-per-million": "人口100万人当たり特許出願数",
    "owid_research-spending-gdp": "研究開発費(GDP比%)",
    "owid_researchers-in-rd-per-million-people": "人口100万人当たり研究者数",
    "owid_installed-solar-pv-capacity": "太陽光発電の設備容量(GW)",
    "owid_cumulative-installed-wind-energy-capacity-gigawatts": "風力発電の設備容量(GW)",
    "owid_electric-car-sales-share": "新車販売に占めるEVの割合(%)",
    "owid_electric-car-stocks": "EVの保有台数",
    "owid_electricity-demand": "電力需要(TWh)",
    "owid_share-electricity-low-carbon": "発電に占める低炭素電源の割合(%)",
    "owid_urban-and-rural-population-2050__rural_population": "農村人口（2050年までの推計込み）",
    "owid_urban-and-rural-population-2050__urban_population": "都市人口（2050年までの推計込み）",
    "owid_share-of-population-urban": "都市に住む人の割合(%)",
    "owid_happiness-cantril-ladder": "幸福度（キャントリル・ラダー）",
    "owid_economic-inequality-gini-index": "所得格差 ジニ係数",
    "owid_income-share-top-1-before-tax-wid": "上位1%の所得シェア（税引前、%）",
    "owid_refugee-population-by-country-or-territory-of-origin__refugees": "難民数（出身国別）",
    "owid_refugee-population-by-country-or-territory-of-asylum": "難民数（受け入れ国別）",
    "owid_mean-years-of-schooling-long-run": "平均教育年数（15〜64歳）",
    "owid_share-of-the-population-with-completed-tertiary-education": "高等教育を修了した人の割合(25〜64歳、%)",
    "owid_water-withdrawals-per-capita": "1人当たり取水量",
    "owid_freshwater-withdrawals-as-a-share-of-internal-resources": "水ストレス（淡水取水量÷水資源、%）",
    "owid_cereal-yield": "穀物の収量(トン/ha)",
    "owid_food-supply-kcal": "1人1日当たり供給カロリー(kcal)",
    "owid_military-expenditure-share-gdp__share_gdp": "軍事費(GDP比%)",
    "owid_nuclear-warhead-stockpiles": "核弾頭の保有数",
    "WS_TC_P_A_M_770_A": "民間非金融部門への与信(GDP比%)",
    "WS_TC_H_A_M_770_A": "家計の債務(GDP比%)",
    "WS_TC_N_A_M_770_A": "企業の債務(GDP比%)",
    "WS_TC_G_A_M_770_A": "政府の債務(GDP比%、時価)",
    "WS_TC_G_A_N_770_A": "政府の債務(GDP比%、額面)",
    "WS_CREDIT_GAP_P_A_C": "与信GDP比ギャップ(実績−トレンド、%pt)",
    "WS_DSR_P": "民間の債務返済比率(%)",
    "WS_DSR_H": "家計の債務返済比率(%)",
    "WS_DSR_N": "企業の債務返済比率(%)",
    "WS_SPP_R_628": "実質住宅価格指数(2010=100)",
    "WS_SPP_N_628": "名目住宅価格指数(2010=100)",
    "WS_SPP_R_771": "実質住宅価格(前年比%)",
    "WS_SPP_N_771": "名目住宅価格(前年比%)",
}

SHORT_JA = {"USA": "アメリカ", "GBR": "イギリス", "ARE": "UAE", "KOR": "韓国", "PRK": "北朝鮮"}
WORLD = {"WLD", "OWID_WRL", "World", "XW", "1X"}
# 主要国・地域（国の選択欄で先頭に並べる）
MAJOR = ["JPN", "USA", "CHN", "WLD", "IND", "DEU", "GBR", "FRA", "KOR", "EMU", "RUS", "BRA", "CAN", "AUS", "ITA", "TWN"]
REGION_JA = {"EMU": "ユーロ圏", "EUU": "EU", "European Union (27)": "EU(27か国)", "OED": "OECD加盟国",
             "G20": "G20", "EAS": "東アジア・太平洋", "SAS": "南アジア", "SSF": "サハラ以南アフリカ",
             "LCN": "中南米・カリブ", "MEA": "中東・北アフリカ", "ECS": "欧州・中央アジア", "NAC": "北米",
             "ARB": "アラブ諸国", "HIC": "高所得国", "XD": "高所得国", "MIC": "中所得国", "LMY": "低・中所得国",
             "XM": "低所得国", "LDC": "後発開発途上国", "Asia": "アジア", "Europe": "ヨーロッパ", "Africa": "アフリカ",
             "North America": "北米", "South America": "南米", "Oceania": "オセアニア",
             "High-income countries": "高所得国", "Low-income countries": "低所得国",
             "EMG": "新興国", "ADV": "全報告国(BIS)", "USSR": "ソ連"}


def date_kind(df: pd.DataFrame) -> str:
    return "year" if df["date"].astype(str).str.fullmatch(r"-?\d{1,6}").all() else "date"


def to_series(df: pd.DataFrame, start: int | None = None, kind: str | None = None) -> tuple[str, list]:
    """日付と値のDataFrameを [[x, y], ...] にする。年だけの日付は数値の年、それ以外は YYYY-MM-DD。"""
    dates = df["date"].astype(str)
    if (kind or date_kind(df)) == "year":
        years = dates.astype(int)
        keep = years >= start if start else years == years
        return "year", [[int(y), round(float(v), 6)] for y, v in zip(years[keep], df["value"][keep])]
    # e-Stat の月次は YYYY-MM、年だけの行が混ざることもあるので YYYY-MM-DD にそろえる
    dates = dates.str[:10].map(lambda x: x if len(x) == 10 else x + "-01" if len(x) == 7 else x + "-01-01" if len(x) == 4 else x)
    d = pd.to_datetime(dates, format="%Y-%m-%d", errors="coerce")
    df = pd.DataFrame({"date": d, "value": df["value"].values}).dropna().sort_values("date")
    if start:
        df = df[df["date"].dt.year >= start]
    if len(df) > 3000:  # 日次・週次は月末値に間引く
        df = df.set_index("date").resample("ME").last().dropna().reset_index()
    return "date", [[x.strftime("%Y-%m-%d"), round(float(v), 6)] for x, v in zip(df["date"], df["value"])]


def gold_derived(con, ind: str) -> pd.DataFrame:
    """金の派生系列（実質価格・金銀比価・保有金÷M2）を月次で作る。"""
    g = monthly(load_src(con, "commodities", "wb_gold"))
    if ind == "__gold_real__":
        cpi = monthly(load_src(con, "fred", "CPIAUCSL"))
        v = (g * cpi.iloc[-1] / cpi).dropna() if len(cpi) else g.iloc[0:0]
    elif ind == "__gold_silver__":
        v = (g / monthly(load_src(con, "commodities", "wb_silver"))).dropna()
    else:
        m2 = monthly(load_src(con, "fred_themes", "M2SL")) * 1e9
        v = (US_GOLD_OZ * g / m2).dropna() * 100
    return pd.DataFrame({"date": v.index.strftime("%Y-%m-%d"), "value": v.values})


def chart_series(con, source, ind, start):
    if ind.startswith("__gold_"):
        df = gold_derived(con, ind)
        return to_series(df, start)[1] if not df.empty else []
    if ind == "__hyperscaler_capex__":
        q = ",".join("?" * len(HYPERSCALERS))
        df = pd.read_sql(f"select indicator, date, value from observations where source=? and indicator in ({q})",
                         con, params=[source] + [f"{t}_capex_q" for t in HYPERSCALERS])
        if df.empty:
            return []
        # 決算期末が社ごとに違う（Oracleは5・8・11・2月末）ので、期末日を含む暦の四半期にそろえて合計する
        df["q"] = pd.to_datetime(df["date"].str[:10]).dt.to_period("Q")
        df = df.drop_duplicates(["indicator", "q"], keep="last")
        g = df.groupby("q").agg(value=("value", "sum"), n=("indicator", "nunique")).reset_index()
        g = g[g["n"] == len(HYPERSCALERS)]
        df = pd.DataFrame({"date": g["q"].dt.end_time.dt.strftime("%Y-%m-%d"), "value": g["value"] / 1e9})
    else:
        ind, _, cc = ind.partition("@")  # "指標@国コード" は1か国だけ
        df = pd.read_sql("select date, value from observations where source=? and indicator=?" + (" and country_code=?" if cc else ""),
                         con, params=[source, ind] + ([cc] if cc else []))
    if df.empty:
        return []
    return to_series(df, start)[1]


def recessions(con):
    df = pd.read_sql("select date, value from observations where source='fred' and indicator='USREC' order by date", con)
    out, start = [], None
    for d, v in zip(df["date"], df["value"]):
        if v == 1 and start is None:
            start = d
        if v == 0 and start is not None:
            out.append([start[:10], d[:10]]); start = None
    return out


def country_table(con) -> tuple[list, dict]:
    """国・地域の一覧（日本語名つき）と、元コード→表示コードの対応（世界の表記ゆれをまとめる）。"""
    ja = json.loads((HERE / "countries_ja.json").read_text(encoding="utf-8"))
    rows = con.execute("select country_code, max(country_name) from observations "
                       "where country_code is not null group by country_code").fetchall()
    alias, out = {}, {}
    for code, en in rows:
        code = code or ""
        if code == "":
            continue
        disp = "WLD" if code in WORLD else code
        alias[code] = disp
        if disp in out:
            continue
        if disp == "WLD":
            out[disp] = {"code": "WLD", "ja": "世界", "en": "World", "kind": "region"}
        elif disp.startswith("JP-"):  # e-Stat の都道府県・地域（名前は日本語）
            out[disp] = {"code": disp, "ja": en or disp, "en": "", "kind": "pref"}
        elif disp in ja:
            out[disp] = {"code": disp, "ja": SHORT_JA.get(disp, ja[disp]), "en": en or "", "kind": "country"}
        else:
            out[disp] = {"code": disp, "ja": REGION_JA.get(disp, ""), "en": en or disp, "kind": "region"}
    return list(out.values()), alias


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(HERE.parent / "data"))
    ap.add_argument("--out", default=str(HERE.parent / "site"))
    ap.add_argument("--release-url", default="")
    a = ap.parse_args()
    data, out = Path(a.data), Path(a.out)
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(HERE.parent / "site_template", out)
    (out / "s").mkdir()

    themes = [{k: t[k] for k in ("key", "name", "lead", "related")} | {"charts": []} for t in THEMES]
    by_key = {t["key"]: t for t in themes}
    rec, inds, countries = [], [], []
    db = data / "future_data.sqlite"
    if db.exists():
        with sqlite3.connect(db) as con:
            for key, title, desc, specs, start in CHARTS:
                lines = []
                for s, i, lab, *mult in specs:
                    pts = chart_series(con, s, i, start)
                    if pts and mult:
                        pts = [[x, round(y * mult[0], 6)] for x, y in pts]
                    if pts:
                        lines.append({"label": lab, "data": pts, "src": s, "ind": i})
                if lines:
                    by_key[key]["charts"].append({"title": title, "desc": desc, "series": lines})
            try:
                rec = recessions(con)
            except Exception:  # noqa: BLE001
                rec = []
            countries, alias = country_table(con)
            cidx = {c["code"]: n for n, c in enumerate(countries)}
            meta = pd.read_sql("select * from indicators", con).drop_duplicates(["source", "indicator"])
            ids, used = {}, set()
            for src, ind in (con.execute(
                    "select distinct source, indicator from observations order by source, indicator").fetchall()):
                # ファイル名は source と indicator から作る（指標が増えても動画の概要欄に貼ったリンクが変わらないように）
                n = re.sub(r"[^A-Za-z0-9_.-]+", "_", f"{src}__{ind}")[:120]
                while n in used:
                    n += "_"
                used.add(n)
                df = pd.read_sql("select country_code, date, value from observations where source=? and indicator=?",
                                 con, params=[src, ind])
                df["country_code"] = df["country_code"].fillna("").map(lambda c: alias.get(c, c))
                kind, series = date_kind(df), {}
                for code, g in df.groupby("country_code", sort=False):
                    _, pts = to_series(g, kind=kind)
                    if pts:
                        series[code] = sorted(pts, key=lambda p: p[0])
                if not series:
                    continue
                m = meta[(meta["source"] == src) & (meta["indicator"] == ind)]
                row = m.iloc[0].to_dict() if not m.empty else {}
                orig = str(row.get("name") or ind)
                name = JA_NAMES.get(ind, orig)
                first = min(p[0] for v in series.values() for p in v)
                last = max(p[0] for v in series.values() for p in v)
                codes = [c for c in series if c]
                ids[(src, ind)] = n
                inds.append({
                    "id": n, "n": name, "o": orig if orig != name else "", "t": str(row.get("theme") or ""),
                    "s": src, "i": ind, "u": str(row.get("url") or ""), "x": kind,
                    "f": str(first)[:7], "l": str(last)[:7], "r": int(len(df)),
                    "c": sorted(cidx[c] for c in codes if c in cidx),
                })
                (out / "s" / f"{n}.json").write_text(
                    json.dumps({"x": kind, "d": series}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            for t in themes:
                for c in t["charts"]:
                    for s in c["series"]:
                        s["id"] = ids.get((s.pop("src"), s.pop("ind").split("@")[0]))
            country_key = [ids[k] for k in COUNTRY_KEY if k in ids]
            try:
                gold = build_gold(con, ids)
            except Exception as e:  # noqa: BLE001  金の掘り下げが失敗してもサイトは作る
                print(f"  金の掘り下げの作成に失敗: {e}")
                gold = None
            deep = build_deep(con, ids, HYPERSCALERS)
            insights = build_insights(con, ids, HYPERSCALERS, gold, deep)
    else:
        country_key, insights, gold, deep = [], [], None, {}

    manifests = {}
    for f in ("manifest.json", "manifest_extras.json"):
        p = data / f
        if p.exists():
            manifests[f] = json.loads(p.read_text(encoding="utf-8"))
    payload = {
        "updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        "release_url": a.release_url,
        "themes": themes,
        "recessions": rec,
        "countries": countries,
        "major": [c for c in MAJOR if any(x["code"] == c for x in countries)],
        "country_key": country_key,
        "insights": insights[:8],
        "gold": gold,
        "deep": deep,
        "inds": inds,
        "manifests": manifests,
    }
    (out / "index.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file()) / 1e6
    print(f"site: テーマ{len(themes)}件、グラフ{sum(len(t['charts']) for t in themes)}件、"
          f"示唆{len(insights)}件、指標{len(inds)}件、国・地域{len(countries)}件、合計{size:.1f}MB → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
