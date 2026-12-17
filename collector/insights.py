"""公開データから「今日の示唆」を自動で作る（build_site.py から呼ぶ）。

ニュースや非公開データは使わず、SQLite にある公開データだけから、
「歴史の中でいまどこにいるか」「節目を越えたか」「1年でどれだけ動いたか」を数字にして文章にする。
各示唆には意外さの点数（score）を付け、点数の高い順にサイトのトップに並べる。
"""
from __future__ import annotations

import math

import pandas as pd


def load(con, source: str, indicator: str, country: str | None = None) -> pd.Series:
    q = "select date, value from observations where source=? and indicator=?"
    params: list = [source, indicator]
    if country:
        q += " and country_code=?"
        params.append(country)
    df = pd.read_sql(q, con, params=params)
    if df.empty:
        return pd.Series(dtype=float)
    d = df["date"].astype(str)
    d = d.where(d.str.len() != 4, d + "-01-01").where(d.str.len() != 7, d + "-01")
    s = pd.Series(df["value"].values, index=pd.to_datetime(d.str[:10], format="%Y-%m-%d", errors="coerce"))
    s = s[s.index.notna()].dropna().sort_index()
    return s[~s.index.duplicated(keep="last")]


def monthly(s: pd.Series) -> pd.Series:
    return s.resample("ME").last().dropna() if len(s) else s


def pct_rank(s: pd.Series) -> float:
    """最新値が過去全体の何%の位置か（0〜100）。"""
    return float((s < s.iloc[-1]).mean() * 100)


def ym(ts) -> str:
    return f"{ts.year}年{ts.month}月"


def fmt(v: float, digits: int = 1) -> str:
    a = abs(v)
    if a >= 1e12:
        return f"{v / 1e12:.{digits}f}兆"
    if a >= 1e8:
        return f"{v / 1e8:.{digits}f}億"
    if a >= 1e4:
        return f"{v / 1e4:.{digits}f}万"
    if a >= 100:
        return f"{v:,.0f}"
    return f"{v:.{digits}f}"


def _item(theme, title, figure, label, ids, key, score, asof, codes=None):
    codes = [c for c in (codes or []) if c]
    href = f"#/d/{ids[key]}" + (f"?c={','.join(codes)}" if codes else "") if key in ids else ""
    return {"theme": theme, "title": title, "figure": figure, "label": label,
            "href": href, "score": round(float(score), 1), "asof": asof}


def rank_insight(con, ids, theme, src, ind, name, unit, start_label, high_is="割高", country=None, digits=1):
    """歴史の中での位置（上位・下位○%）。端に近いほど点数が高い。"""
    s = monthly(load(con, src, ind, country))
    if len(s) < 120:
        return None
    r = pct_rank(s)
    last = s.iloc[-1]
    extreme = max(r, 100 - r)
    if extreme < 85:
        return None
    side = f"上位{max(1, round(100 - r))}%" if r >= 50 else f"下位{max(1, round(r))}%"
    word = high_is if r >= 50 else {"割高": "割安", "高い": "低い", "強い": "弱い"}.get(high_is, "低い")
    title = f"{name}は{fmt(last, digits)}{unit}。{start_label}以降で{side}の{word}水準"
    return _item(theme, title, f"{side}", f"{name} {fmt(last, digits)}{unit}（{ym(s.index[-1])}）",
                 ids, (src, ind), 40 + (extreme - 85) * 3, ym(s.index[-1]), [country] if country else None)


def high_insight(con, ids, theme, src, ind, name, unit):
    """過去最高値の更新・最高値からの距離。"""
    s = monthly(load(con, src, ind))
    if len(s) < 24:
        return None
    last, peak = s.iloc[-1], s.max()
    peak_at = s.idxmax()
    yoy = s.iloc[-1] / s.iloc[-13] - 1 if len(s) > 13 and s.iloc[-13] > 0 else None
    yoy_txt = f"1年で{yoy * 100:+.0f}%" if yoy is not None else ""
    if last >= peak * 0.999:
        title = f"{name}は{fmt(last)}{unit}で過去最高値を更新。{yoy_txt}"
        return _item(theme, title, yoy_txt or "最高値", f"{name} {fmt(last)}{unit}（{ym(s.index[-1])}）", ids, (src, ind),
                     70 + min(30, abs(yoy or 0) * 60), ym(s.index[-1]))
    dd = last / peak - 1
    if dd < -0.05:
        title = f"{name}は{ym(peak_at)}の最高値{fmt(peak)}{unit}から{dd * 100:.0f}%。{yoy_txt}"
        return _item(theme, title, f"{dd * 100:.0f}%", f"最高値からの下落（{ym(s.index[-1])}時点）", ids, (src, ind),
                     45 + min(40, -dd * 100), ym(s.index[-1]))
    return None


def curve_insight(con, ids):
    """長短金利差（10年−3ヶ月）：逆転が解けてからの月数と、過去に解けた後に景気後退が始まるまでの月数。"""
    s = monthly(load(con, "fred_themes", "T10Y3M"))
    rec = monthly(load(con, "fred", "USREC"))
    if len(s) < 120 or rec.empty:
        return None
    neg = s < 0
    last = s.iloc[-1]
    # 逆転（3か月以上マイナス）が解けた月を探す
    ends, run = [], 0
    for t, v in neg.items():
        if v:
            run += 1
        else:
            if run >= 3:
                ends.append(t)
            run = 0
    starts = [t for t, v in rec.diff().items() if v == 1]
    lags = []
    # いまの局面（最後に解けた回）は除き、過去の回だけで数える
    for e in (ends[:-1] if last >= 0 else ends):
        nxt = [r for r in starts if r >= e - pd.DateOffset(months=3)]
        if nxt and (nxt[0] - e).days < 365 * 3:
            lags.append(max(0, round((nxt[0] - e).days / 30.4)))
    if last < 0:
        months = int(neg[::-1].cumprod().sum())
        title = f"長短金利差は{last:.2f}%で逆転中（{months}か月連続）。過去の景気後退の多くは逆転の後に来ている"
        return _item("リセッション", title, f"{last:.2f}%", f"10年−3ヶ月 金利差（{ym(s.index[-1])}）", ids,
                     ("fred_themes", "T10Y3M"), 60, ym(s.index[-1]))
    if not ends:
        return None
    since = round((s.index[-1] - ends[-1]).days / 30.4)
    if since > 48:
        return None
    score = 55
    if not lags:
        title = f"長短金利差の逆転が解けて{since}か月（{ym(ends[-1])}〜）"
    elif since > max(lags):
        title = (f"長短金利差の逆転が解けて{since}か月。過去{len(lags)}回は解けてから{min(lags)}〜{max(lags)}か月で"
                 f"景気後退入りしたが、今回はまだ来ていない")
        score = 80
    else:
        title = (f"長短金利差の逆転が解けて{since}か月。過去{len(lags)}回は解けてから{min(lags)}〜{max(lags)}か月で"
                 f"景気後退入り。いまはその範囲の中")
        score = 75 if since >= min(lags) else 60
    return _item("リセッション", title, f"{since}か月", f"逆転が解けてからの月数（{ym(ends[-1])}〜、金利差 {last:.2f}%）", ids,
                 ("fred_themes", "T10Y3M"), score, ym(s.index[-1]))


def sahm_insight(con, ids):
    s = monthly(load(con, "fred_themes", "SAHMREALTIME"))
    if len(s) < 24:
        return None
    last = s.iloc[-1]
    prev = s.iloc[-4] if len(s) > 4 else s.iloc[0]
    if last >= 0.5:
        title = f"サーム・ルール指標が{last:.2f}で、景気後退のサイン（0.5）を超えている"
        score = 90
    elif last >= 0.3 or last - prev >= 0.2:
        title = f"サーム・ルール指標は{last:.2f}。3か月で{last - prev:+.2f}、景気後退のサイン0.5まであと{0.5 - last:.2f}"
        score = 55 + max(0, (last - prev)) * 80
    else:
        return None
    return _item("リセッション", title, f"{last:.2f}", f"サーム・ルール指標（{ym(s.index[-1])}）", ids,
                 ("fred_themes", "SAHMREALTIME"), score, ym(s.index[-1]))


def recprob_insight(con, ids):
    s = load(con, "nyfed_recession", "nyfed_rec_prob_12m")
    if len(s) < 24:
        return None
    last, t = s.iloc[-1], s.index[-1]
    r = pct_rank(s)
    if last < 25 and r < 80:
        return None
    title = f"NY連銀モデルの景気後退確率は{last:.0f}%（{ym(t)}まで）。1960年以降で上位{max(1, round(100 - r))}%"
    return _item("リセッション", title, f"{last:.0f}%", f"12か月後の景気後退確率（NY連銀）", ids,
                 ("nyfed_recession", "nyfed_rec_prob_12m"), 40 + last * 0.6, ym(t))


def capex_insight(con, ids, hyperscalers):
    q = ",".join("?" * len(hyperscalers))
    df = pd.read_sql(f"select indicator, date, value from observations where source='sec_ai_capex' and indicator in ({q})",
                     con, params=[f"{t}_capex_q" for t in hyperscalers])
    if df.empty:
        return None
    df["q"] = pd.to_datetime(df["date"].str[:10]).dt.to_period("Q")
    df = df.drop_duplicates(["indicator", "q"], keep="last")
    g = df.groupby("q").agg(v=("value", "sum"), n=("indicator", "nunique"))
    g = g[g["n"] == len(hyperscalers)]["v"]
    if len(g) < 8:
        return None
    last, ago = g.iloc[-1], g.iloc[-5]
    yoy = last / ago - 1
    year = g.iloc[-4:].sum()
    title = f"米大手5社の設備投資は直近1四半期で{last / 1e8:,.0f}億ドル（前年同期比{yoy * 100:+.0f}%）、1年間で{year / 1e8:,.0f}億ドル"
    it = _item("AIバブル", title, f"{yoy * 100:+.0f}%", f"5社の設備投資 前年同期比（{g.index[-1]}）", ids,
               None, 50 + min(40, abs(yoy) * 50), str(g.index[-1]))
    it["href"] = "#/t/ai"
    return it


def japan_insight(con, ids):
    """日本の人口：国連推計で次の節目（1億人割れなど）までの年数。"""
    s = load(con, "un_wpp", "TPopulation1July", "JPN")
    if len(s) < 50:
        return None
    s = s * 1000
    now_year = pd.Timestamp.today().year
    cur = s[s.index.year <= now_year]
    if cur.empty:
        return None
    last = cur.iloc[-1]
    below = s[(s.index.year > now_year) & (s < 1e8)]
    if below.empty:
        return None
    y = below.index[0].year
    p2050 = s[s.index.year == 2050]
    extra = f"、2050年には{p2050.iloc[0] / 1e8:.2f}億人" if not p2050.empty else ""
    title = f"日本の人口は{last / 1e8:.2f}億人。国連の推計では{y}年に1億人を割る（あと{y - now_year}年）{extra}"
    return _item("人口", title, f"あと{y - now_year}年", "1億人割れまで（国連 世界人口推計・中位）", ids,
                 ("un_wpp", "TPopulation1July"), 50, str(now_year), ["JPN"])


def gold_insight(con, ids, gold):
    """金：最高値からの下落を、過去の大調整・下値の目安・買い時のサインと並べて出す（gold_deep.py の結果を使う）。"""
    if not gold or not gold.get("downside"):
        return high_insight(con, ids, "金", "commodities", "wb_gold", "金価格", "ドル")
    n, d, sig = gold["now"], gold["downside"], gold["signals"]
    if n["dd"] > -5:
        return high_insight(con, ids, "金", "commodities", "wb_gold", "金価格", "ドル")
    lit = sum(1 for x in sig if x["on"])
    title = (f"金は{n['peak_at']}の最高値{n['peak']:,}ドルから{n['dd']:.0f}%。過去{d['n']}回の大調整は"
             f"{d['max_dd']:.0f}〜{d['min_dd']:.0f}%で、同じ深さなら{d['hi']:,}〜{d['lo']:,}ドル。買い時のサインは{len(sig)}つ中{lit}つ点灯")
    it = _item("金", title, f"{n['dd']:.0f}%", f"金価格 {n['price']:,}ドル（{n['asof']}、月平均）", ids, ("commodities", "wb_gold"),
               45 + min(40, -n["dd"]), n["asof"])
    it["href"] = "#/t/gold"
    return it


def deep_recession_insight(r):
    """リセッション：サインの数を過去の景気後退の直前と比べ、確率を並べる（theme_deep.py の結果を使う）。"""
    s = r["summary"]
    probs = "・".join(f"{n.split('（')[0]}{v:.0f}%" for n, v in s["probs"][:3])
    before = f"（過去の景気後退の半年前は平均{s['before_avg']}個）" if s.get("before_avg") is not None else ""
    title = f"景気後退のサインは{s['n']}個中{s['lit']}個点灯{before}。12か月の景気後退確率は{probs}"
    return {"theme": "リセッション", "title": title, "figure": f"{s['lit']}/{s['n']}", "label": "点灯しているサイン",
            "href": "#/t/recession", "score": 65 + s["lit"] * 5, "asof": ""}


def deep_sp500_insight(r):
    s = r["summary"]
    if not s.get("near_n"):
        return None
    title = (f"S&P500のCAPEは{s['cape']}倍で1881年以降の{s['cape_rank']}。同じくらい割高だった{s['near_n']}か月は、"
             f"その後10年の実質リターンが中央値{s['near_med']:+.1f}%/年、{s['near_neg']}%がマイナス")
    return {"theme": "S&P500", "title": title, "figure": s["cape_rank"], "label": f"CAPE {s['cape']}倍・崩れのサイン{s['lit']}/{s['n']}",
            "href": "#/t/sp500", "score": 80, "asof": ""}


def deep_ai_insight(r):
    s = r["summary"]
    prev = f"（1年前{s['ratio_prev']}%）" if s.get("ratio_prev") is not None else ""
    gdp = (f"。IT投資のGDP比{s['share']}%は2000年のITバブル期の最高{s['share00']}%を上回る"
           if s.get("share") and s.get("share00") and s["share"] > s["share00"] else "")
    title = f"米大手5社の設備投資は1年で{s['capex4'] * 10:,}億ドル（前年比{s['capex_yoy']:+}%）。稼いだ現金の{s['ratio']}%を投資に回す{prev}{gdp}"
    return {"theme": "AIバブル", "title": title, "figure": f"{s['ratio']}%", "label": f"設備投資÷営業CF（{s['q']}まで1年）",
            "href": "#/t/ai", "score": 70 + min(20, max(0, s["ratio"] - 70) / 2), "asof": s["q"]}


def deep_pc_insight(r):
    s = r["summary"]
    if not s.get("n_funds"):
        return None
    title = (f"個人向けプライベートクレジット（非上場BDC）の解約請求は直近の中央値{s['rq_med']}%。"
             f"{s['n_funds']}本中{s['partial']}本が請求の全額に応じられていない")
    return {"theme": "プライベートクレジット", "title": title, "figure": f"{s['rq_med']}%", "label": "解約請求の中央値（発行済口数比）",
            "href": "#/t/private_credit", "score": 55 + min(30, s["rq_med"] * 3), "asof": ""}


def deep_pop_insight(r):
    s = r["summary"]
    if not s.get("births") or not s.get("births_un"):
        return None
    gap = (1 - s["births"] / s["births_un"]) * 100
    title = (f"日本の出生数は{s['births_year']}年に{s['births'] / 1e4:.1f}万人で、国連の推計（{s['births_un'] / 1e4:.1f}万人）を{gap:.0f}%下回る。"
             f"国連は下げ止まりを前提にしているが、過去5年のペース（年{s['cagr']}%）が続くと2040年は{s['b2040'] / 1e4:.0f}万人")
    return {"theme": "人口", "title": title, "figure": f"−{gap:.0f}%", "label": "出生数：実績と国連推計の差",
            "href": "#/t/population", "score": round(60 + min(30, gap * 2), 1), "asof": str(s["births_year"])}


def build(con, ids, hyperscalers, gold=None, deep=None) -> list[dict]:
    deep = deep or {}
    makers = [
        (lambda: deep_sp500_insight(deep["sp500"])) if "sp500" in deep else
        (lambda: rank_insight(con, ids, "S&P500", "market_history", "sp500_cape", "S&P500のシラーPER（CAPE）", "倍", "1881年")),
        lambda: gold_insight(con, ids, gold),
        lambda: rank_insight(con, ids, "金", "fred_themes", "DFII10", "米10年実質金利", "%", "2003年", high_is="高い", digits=2),
        (lambda: deep_recession_insight(deep["recession"])) if "recession" in deep else (lambda: recprob_insight(con, ids)),
        lambda: curve_insight(con, ids),
        lambda: sahm_insight(con, ids),
        (lambda: deep_ai_insight(deep["ai"])) if "ai" in deep else (lambda: capex_insight(con, ids, hyperscalers)),
        (lambda: None) if "sp500" in deep else (lambda: high_insight(con, ids, "S&P500", "market_history", "sp500_price", "S&P500", "")),
        lambda: rank_insight(con, ids, "リセッション", "fred", "UNRATE", "米失業率", "%", "1948年", high_is="高い"),
        (lambda: deep_pop_insight(deep["population"])) if "population" in deep else (lambda: japan_insight(con, ids)),
        (lambda: deep_pc_insight(deep["private_credit"])) if "private_credit" in deep else (lambda: None),
    ]
    out = []
    for f in makers:
        try:
            it = f()
        except Exception as e:  # noqa: BLE001  1つの失敗でサイト全体を止めない
            print(f"  示唆の作成に失敗: {e}")
            continue
        if it and it["href"] and not math.isnan(it["score"]):
            out.append(it)
    out.sort(key=lambda x: -x["score"])
    return out
