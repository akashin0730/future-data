"""金テーマの掘り下げ（build_site.py から呼ぶ）。サイトの「金」ページに出す数字を公開データから作る。

問いは2つ。
  1. 金はいつが買い時か（まだ下がるのか）… 過去の大調整との比較、下値の目安、買い時のサイン
  2. 長期でどこまで上がり得るか … 米国の保有金がマネー（M2）をどれだけ裏付けるかで、過去の天井を今の価格に換算

公開データ（世界銀行 Pink Sheet の月次金・銀価格、FRED）だけで計算する。
金融機関の予想など報道ベースの数字は collector/notes/gold_outlook.json に手で書き、出典と日付を付けて出す。
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from insights import load, monthly, ym

HERE = Path(__file__).resolve().parent
US_GOLD_OZ = 261.5e6   # 米国の公的金保有 8,133.5トン（1970年代からほぼ不変）
DD_MIN = 0.30          # 大調整とみなす下落率


def _r(v, d=0):
    return None if v is None or pd.isna(v) else round(float(v), d) if d else int(round(float(v)))


def episodes(g: pd.Series) -> list[dict]:
    """月次価格から、最高値から DD_MIN 以上下げた局面を探す。最後の局面はまだ回復していなくてもよい。"""
    out, peak_t, peak_v, trough_t, trough_v = [], g.index[0], g.iloc[0], None, None
    for t, v in g.items():
        if v > peak_v:
            if trough_v is not None and 1 - trough_v / peak_v >= DD_MIN:
                out.append((peak_t, peak_v, trough_t, trough_v, t))
            peak_t, peak_v, trough_t, trough_v = t, v, None, None
        elif trough_v is None or v < trough_v:
            trough_t, trough_v = t, v
    if trough_v is not None and 1 - trough_v / peak_v >= 0.10:
        out.append((peak_t, peak_v, trough_t, trough_v, None))
    rows = []
    for pt, pv, tt, tv, rt in out:
        months = lambda a, b: (b.year - a.year) * 12 + b.month - a.month  # noqa: E731
        rows.append({"peak": ym(pt), "peak_v": _r(pv), "trough": ym(tt), "trough_v": _r(tv),
                     "dd": _r((tv / pv - 1) * 100, 1), "to_trough": months(pt, tt),
                     "recover": months(pt, rt) if rt is not None else None, "ongoing": rt is None})
    return rows


def signals(con, g: pd.Series, gs: pd.Series | None) -> list[dict]:
    """過去の底入れでそろってきた「悪化が止まる」サイン。on=True が点灯（買い時寄り）。"""
    out = []

    def add(name, value, rule, on, asof):
        out.append({"name": name, "value": value, "rule": rule, "on": on, "asof": asof})

    ff = monthly(load(con, "fred", "FEDFUNDS"))
    if len(ff) > 4:
        ch = ff.iloc[-1] - ff.iloc[-4]
        add("FRBの政策金利", f"{ff.iloc[-1]:.2f}%（3か月で{ch:+.2f}pt）", "利上げが止まる・利下げに転じる",
            bool(ch <= 0.05), ym(ff.index[-1]))
    ry = monthly(load(con, "fred_themes", "DFII10"))
    if len(ry) > 7:
        hi = ry.iloc[-7:].max()
        add("米10年実質金利（TIPS）", f"{ry.iloc[-1]:.2f}%（半年の高値 {hi:.2f}%）", "半年の高値から0.25pt以上下がる（ピークアウト）",
            bool(ry.iloc[-1] <= hi - 0.25), ym(ry.index[-1]))
    dx = monthly(load(con, "fred_themes", "DTWEXBGS"))
    if len(dx) > 4:
        ch = dx.iloc[-1] / dx.iloc[-4] - 1
        add("ドル指数（広義）", f"{dx.iloc[-1]:.1f}（3か月で{ch * 100:+.1f}%）", "3か月で2%以上のドル安",
            bool(ch <= -0.02), ym(dx.index[-1]))
    if len(g) > 10:
        ma = g.iloc[-10:].mean()
        add("金の10か月移動平均（≒200日線）", f"価格 {g.iloc[-1]:,.0f} / 平均 {ma:,.0f}ドル", "価格が移動平均を上回る（下げ止まり）",
            bool(g.iloc[-1] > ma), ym(g.index[-1]))
    if gs is not None and len(gs) > 120:
        r = gs.iloc[-1]
        pct = (gs < r).mean() * 100
        add("金銀比価", f"{r:.0f}倍（1960年以降で上位{max(1, round(100 - pct))}%）", "80倍超は銀が金より割安な水準",
            bool(r >= 80), ym(gs.index[-1]))
    return out


def upside(con, g: pd.Series) -> dict | None:
    """米国の保有金の時価 ÷ M2。過去の天井（1980年・2011年）の比率を今のM2に当てはめた金価格。"""
    m2 = monthly(load(con, "fred_themes", "M2SL")) * 1e9
    if len(m2) < 240:
        return None
    df = pd.concat({"g": g, "m2": m2}, axis=1).dropna()
    cov = US_GOLD_OZ * df["g"] / df["m2"]
    m2_now = m2.iloc[-1]
    yrs = 10
    cagr = (m2.iloc[-1] / m2.iloc[-1 - 12 * yrs]) ** (1 / yrs) - 1
    target_year = m2.index[-1].year + 4
    m2_future = m2_now * (1 + cagr) ** (target_year - m2.index[-1].year)

    def peak_in(years):
        c = cov[(cov.index.year >= years[0]) & (cov.index.year <= years[1])]
        return (c.idxmax(), c.max()) if len(c) else (None, None)

    rows = [{"name": "いま", "when": ym(g.index[-1]), "cov": _r(US_GOLD_OZ * g.iloc[-1] / m2_now * 100, 1), "price": _r(g.iloc[-1]),
             "future": None}]
    recent_t, recent_c = peak_in((2020, 2100))
    if recent_t is not None:
        rows.append({"name": "今回の高値", "when": ym(recent_t), "cov": _r(recent_c * 100, 1), "price": _r(g[recent_t]), "future": None})
    for name, yrs_ in (("2011年型の天井", (2011, 2012)), ("1980年型の熱狂", (1979, 1981))):
        t, c = peak_in(yrs_)
        if t is not None:
            rows.append({"name": name, "when": ym(t), "cov": _r(c * 100, 1),
                         "price": _r(c * m2_now / US_GOLD_OZ), "future": _r(c * m2_future / US_GOLD_OZ)})
    rows.append({"name": "中間（10%）", "when": "", "cov": 10.0, "price": _r(0.10 * m2_now / US_GOLD_OZ),
                 "future": _r(0.10 * m2_future / US_GOLD_OZ)})
    return {"m2": _r(m2_now / 1e12, 1), "m2_asof": ym(m2.index[-1]), "cagr": _r(cagr * 100, 1),
            "target_year": target_year, "rows": rows}


def build(con, ids: dict) -> dict | None:
    g = monthly(load(con, "commodities", "wb_gold"))
    g = g[g.index.year >= 1968]  # それ以前は1オンス35ドルの固定相場
    if len(g) < 240:
        return None
    s = monthly(load(con, "commodities", "wb_silver"))
    cpi = monthly(load(con, "fred", "CPIAUCSL"))
    gs = (g / s).dropna() if len(s) else None
    gs = gs[gs.index.year >= 1960] if gs is not None else None

    last_t, last = g.index[-1], g.iloc[-1]
    peak_t, peak = g.idxmax(), g.max()
    yoy = last / g.iloc[-13] - 1 if len(g) > 13 else None
    now = {"price": _r(last), "asof": ym(last_t), "peak": _r(peak), "peak_at": ym(peak_t),
           "dd": _r((last / peak - 1) * 100, 1), "yoy": _r(yoy * 100, 1) if yoy is not None else None}
    if gs is not None and len(gs):
        now["gs"] = _r(gs.iloc[-1], 1)
        now["gs_at_peak"] = _r(gs.get(peak_t), 1) if peak_t in gs.index else None
        now["silver"] = _r(s.iloc[-1], 1)
        now["silver_dd"] = _r((s.iloc[-1] / s.max() - 1) * 100, 1)
        now["silver_peak_at"] = ym(s.idxmax())
    if len(cpi) > 240:
        c_now = cpi.iloc[-1]
        p80 = g[(g.index.year == 1980) & (g.index.month == 1)]
        if len(p80) and pd.Timestamp("1980-01-31") in cpi.index:
            now["real_1980"] = _r(p80.iloc[0] * c_now / cpi[pd.Timestamp("1980-01-31")])

    eps = episodes(g)
    past = [e for e in eps if not e["ongoing"]]
    cur = next((e for e in eps if e["ongoing"]), None)
    for e in eps:
        e["if_now"] = _r(peak * (1 + e["dd"] / 100)) if not e["ongoing"] else None
    downside = None
    if past:
        dds = [e["dd"] for e in past]
        downside = {"min_dd": min(dds), "max_dd": max(dds), "n": len(past),
                    "lo": _r(peak * (1 + min(dds) / 100)), "hi": _r(peak * (1 + max(dds) / 100))}

    notes_path = HERE / "notes" / "gold_outlook.json"
    notes = json.loads(notes_path.read_text(encoding="utf-8")) if notes_path.exists() else None
    if notes and notes.get("wgc_scenarios"):
        # 報道ベースの「いまの価格」から WGC のシナリオを価格に直す
        base = notes.get("spot", {}).get("price") or last
        for sc in notes["wgc_scenarios"]:
            sc["lo_price"] = _r(base * (1 + sc["lo"] / 100))
            sc["hi_price"] = _r(base * (1 + sc["hi"] / 100))

    return {"now": now, "episodes": eps, "current": cur, "downside": downside,
            "signals": signals(con, g, gs), "upside": upside(con, g), "notes": notes,
            "links": {k: ids.get(v) for k, v in {"gold": ("commodities", "wb_gold"), "silver": ("commodities", "wb_silver"),
                                                  "ry": ("fred_themes", "DFII10"), "m2": ("fred_themes", "M2SL"),
                                                  "ff": ("fred", "FEDFUNDS"), "dx": ("fred_themes", "DTWEXBGS")}.items()}}
