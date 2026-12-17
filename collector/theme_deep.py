"""リセッション・S&P500・AIバブルの掘り下げ（build_site.py から呼ぶ）。金は gold_deep.py。

テーマごとの問いに数字で答える材料を、公開データ（FRED・Shiller・SEC決算・SPF）だけから毎回計算する。
「最高値から−○%」のような1つの数字で終わらせず、次の順に並べる。
  いまの位置（複数の物差しと、歴史の中での順位）→ 過去と比べる（同じ局面の後に何が起きたか）
  → サイン（点灯・消灯と、過去の的中・空振りの実績）→ 先の見通し（公式見通し・単純な試算）

出力はテーマごとに {"q": 問い, "lit": 点灯数の説明, "sections": [...]}。
section は {"h": 見出し, "sub": 説明, "blocks": [...]}、block は次のどれか（app.js の deepView が描く）。
  {"t": "kpis",  "items": [[ラベル, 値, 補足], ...]}
  {"t": "table", "title": 表題, "cols": [...], "rows": [[...], ...], "hl": [強調する行番号], "note": 注}
  {"t": "signals", "items": [{"name", "value", "rule", "on", "asof", "track"}]}
  {"t": "p", "text": 文章}   {"t": "links", "items": [[指標id, 表示名], ...]}
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from gold_deep import episodes
from insights import load, monthly, ym

DISCLAIMER = "ここの数字は動画の材料で、売買や予測の助言ではありません。公開データから毎回自動で計算しています。"


# ---------- 共通 ----------
def _f(v, d=1, unit="", sign=False):
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return "―"
    s = f"{v:+,.{d}f}" if sign else f"{v:,.{d}f}"
    return s + unit


def pct_rank(s: pd.Series, v: float | None = None) -> float:
    v = s.iloc[-1] if v is None else v
    return float((s < v).mean() * 100)


def rank_txt(s: pd.Series, v: float | None = None) -> str:
    r = pct_rank(s, v)
    return f"上位{max(1, round(100 - r))}%" if r >= 50 else f"下位{max(1, round(r))}%"


def quarterly(s: pd.Series) -> pd.Series:
    return s.resample("QE").last().dropna() if len(s) else s


def rec_starts(con) -> list[pd.Timestamp]:
    r = monthly(load(con, "fred", "USREC"))
    return [t for t, v in r.diff().items() if v == 1]


def in_recession(con) -> pd.Series:
    return monthly(load(con, "fred", "USREC"))


def onsets(on: pd.Series, gap: int = 6) -> list[pd.Timestamp]:
    """サインが点灯した月（直前 gap か月は消えていた月）。"""
    out, off = [], gap
    for t, v in on.items():
        if v and off >= gap:
            out.append(t)
        off = 0 if v else off + 1
    return out


def track(on: pd.Series, events: list[pd.Timestamp], window: int = 24, gap: int = 6) -> dict:
    """サインの過去の実績。events（景気後退の始まり・暴落の始まり）の前 window か月以内に点灯していたか、
    何か月前だったか、点灯したのに window か月以内に何も起きなかった回数（空振り）。"""
    on = on.dropna().astype(bool)
    if on.empty:
        return {}
    start = on.index[0] + pd.DateOffset(months=12)
    evs = [e for e in events if e >= start]
    ons = onsets(on, gap)
    hits, leads = 0, []
    for e in evs:
        w = on[(on.index > e - pd.DateOffset(months=window)) & (on.index <= e)]
        if w.any():
            hits += 1
            first = [o for o in ons if e - pd.DateOffset(months=window) < o <= e]
            t0 = first[0] if first else w[w].index[0]
            leads.append(round((e - t0).days / 30.4))
    false = 0
    last = on.index[-1]
    for o in ons:
        if o < start or o > last - pd.DateOffset(months=window):
            continue
        if not any(o <= e <= o + pd.DateOffset(months=window) for e in events):
            false += 1
    return {"n": len(evs), "hits": hits, "lead_med": int(np.median(leads)) if leads else None,
            "lead_min": min(leads) if leads else None, "lead_max": max(leads) if leads else None, "false": false,
            "since": on.index[0].year}


def track_txt(tr: dict, what: str) -> str:
    if not tr or not tr.get("n"):
        return "実績を数えるにはデータが短い"
    s = f"{tr['since']}年以降の{what}{tr['n']}回中{tr['hits']}回で事前に点灯"
    if tr["lead_med"] is not None:
        s += f"（{tr['lead_min']}〜{tr['lead_max']}か月前、中央値{tr['lead_med']}か月）"
    s += f"。空振り{tr['false']}回"
    return s


def streak(on: pd.Series) -> int:
    n = 0
    for v in on[::-1]:
        if not v:
            break
        n += 1
    return n


def sig_item(name, s: pd.Series, on: pd.Series, value: str, rule: str, events, what, window=24) -> dict | None:
    on = on.dropna()
    if on.empty:
        return None
    now = bool(on.iloc[-1])
    st = streak(on.astype(bool))
    v = value + (f"（{st}か月連続）" if now and st > 1 else "")
    return {"name": name, "value": v, "rule": rule, "on": now, "asof": ym(on.index[-1]),
            "track": track_txt(track(on, events, window), what), "_on": on.astype(bool)}


def strip(items):
    return [{k: v for k, v in i.items() if not k.startswith("_")} for i in items if i]


def link_block(ids, pairs):
    items = [[ids[k], t] for k, t in pairs if k in ids]
    return {"t": "links", "items": items} if items else None


def sec(h, sub, *blocks):
    return {"h": h, "sub": sub, "blocks": [b for b in blocks if b]}


# ---------- リセッション ----------
def recession_signals(con):
    starts = rec_starts(con)
    out = []
    gs, tb = monthly(load(con, "fred_themes", "GS10")), monthly(load(con, "fred_themes", "TB3MS"))
    sp = (gs - tb).dropna()
    if len(sp):
        out.append(sig_item("長短金利差（10年−3か月）", sp, sp < 0, f"{sp.iloc[-1]:+.2f}%", "マイナス（逆イールド）",
                            starts, "景気後退"))
    sahm = monthly(load(con, "fred_themes", "SAHMREALTIME"))
    if len(sahm):
        out.append(sig_item("サーム・ルール", sahm, sahm >= 0.5, f"{sahm.iloc[-1]:.2f}", "0.5以上", starts, "景気後退"))
    ic = load(con, "fred_themes", "ICSA").resample("ME").mean().dropna()
    if len(ic) > 24:
        low = ic.rolling(12).min()
        ch = ic / low - 1
        out.append(sig_item("新規失業保険申請", ic, (ch >= 0.2).where(low.notna()),
                            f"{ic.iloc[-1] / 1000:,.0f}千件（1年の最低から{ch.iloc[-1] * 100:+.0f}%）", "1年の最低から20%以上増える",
                            starts, "景気後退"))
    pay = monthly(load(con, "fred_themes", "PAYEMS"))
    if len(pay) > 24:
        d3 = pay.diff().rolling(3).mean()
        out.append(sig_item("雇用者数（3か月平均の増減）", d3, (d3 < 0).where(d3.notna()), f"{d3.iloc[-1]:+,.0f}千人/月",
                            "マイナス", starts, "景気後退"))
    th = monthly(load(con, "fred_themes", "TEMPHELPS"))
    if len(th) > 24:
        y = th.pct_change(12) * 100
        out.append(sig_item("派遣雇用（前年比）", y, (y <= -3).where(y.notna()), f"{y.iloc[-1]:+.1f}%", "−3%以下",
                            starts, "景気後退"))
    pm = monthly(load(con, "fred_themes", "PERMIT"))
    if len(pm) > 24:
        y = (pm.rolling(3).mean().pct_change(12)) * 100
        out.append(sig_item("住宅着工許可（3か月平均・前年比）", y, (y <= -20).where(y.notna()), f"{y.iloc[-1]:+.1f}%",
                            "−20%以下", starts, "景気後退"))
    ip = monthly(load(con, "fred_themes", "INDPRO"))
    if len(ip) > 24:
        y = ip.pct_change(12) * 100
        out.append(sig_item("鉱工業生産（前年比）", y, (y < -1).where(y.notna()), f"{y.iloc[-1]:+.1f}%", "−1%未満",
                            starts, "景気後退"))
    cf = monthly(load(con, "fred_themes", "CFNAIMA3"))
    if len(cf):
        out.append(sig_item("シカゴ連銀 全米活動指数（3か月平均）", cf, cf <= -0.7, f"{cf.iloc[-1]:+.2f}", "−0.7以下",
                            starts, "景気後退"))
    nf = load(con, "fred_themes", "NFCI").resample("ME").mean().dropna()
    if len(nf):
        out.append(sig_item("金融環境（シカゴ連銀 NFCI）", nf, nf > 0, f"{nf.iloc[-1]:+.2f}", "0超（平均より引き締まり）",
                            starts, "景気後退"))
    eb = monthly(load(con, "fed_ebp", "fed_ebp"))
    if len(eb):
        out.append(sig_item("社債の超過プレミアム（EBP）", eb, eb >= 0.5, f"{eb.iloc[-1]:+.2f}%pt", "0.5%pt以上（貸し手が慎重）",
                            starts, "景気後退"))
    sl = quarterly(load(con, "fred_themes", "DRTSCILM"))
    if len(sl):
        slm = sl.resample("ME").ffill()
        out.append(sig_item("銀行の企業向け融資基準（SLOOS）", slm, slm >= 20, f"厳格化超 {sl.iloc[-1]:+.0f}%",
                            "厳格化超が20%以上", starts, "景気後退"))
    return [x for x in out if x]


def recession(con, ids) -> dict | None:
    sigs = recession_signals(con)
    if not sigs:
        return None
    starts = rec_starts(con)
    rec = in_recession(con)
    lit = sum(1 for x in sigs if x["on"])

    # 過去の景気後退の6か月前に、いまと同じサインのうちいくつ点灯していたか
    before = []
    for e in starts:
        t = e - pd.DateOffset(months=6)
        have = [x for x in sigs if x["_on"].index[0] <= t - pd.DateOffset(months=12)]
        if len(have) >= 5:
            n_on = sum(bool(x["_on"].asof(t)) for x in have)
            before.append((e, n_on, len(have)))

    # 確率
    probs = []
    ny = load(con, "nyfed_recession", "nyfed_rec_prob_12m")
    if len(ny):
        ny.index = ny.index - pd.DateOffset(months=12)
        probs.append(("NY連銀（長短金利差モデル）", ny.iloc[-1], ny, f"{ym(ny.index[-1] + pd.DateOffset(months=12))}までの12か月"))
    fe = monthly(load(con, "fed_ebp", "fed_est_prob")) * 100
    if len(fe):
        probs.append(("FRB（社債プレミアムEBPモデル）", fe.iloc[-1], fe, f"{ym(fe.index[-1])}から12か月"))
    spf = load(con, "spf_forecasts", "spf_recess5")
    if len(spf):
        probs.append(("エコノミスト調査（SPF、4四半期先のGDP減少）", spf.iloc[-1], spf, f"{spf.index[-1].year}年{spf.index[-1].quarter}Q調査"))
    cp = monthly(load(con, "fred_themes", "RECPROUSM156N"))
    if len(cp):
        probs.append(("いま景気後退中の確率（Chauvet-Piger）", cp.iloc[-1], cp, ym(cp.index[-1])))

    def before_avg(s):
        vals = [s.asof(e - pd.DateOffset(months=6)) for e in starts if e - pd.DateOffset(months=6) > s.index[0]]
        vals = [v for v in vals if v is not None and not pd.isna(v)]
        return np.mean(vals) if vals else None

    prob_rows = [[n, _f(v, 0, "%"), rank_txt(s), _f(before_avg(s), 0, "%"), w] for n, v, s, w in probs]

    # 過去の景気後退の一覧
    un = monthly(load(con, "fred", "UNRATE"))
    spx = monthly(load(con, "market_history", "sp500_price"))
    gs, tb = monthly(load(con, "fred_themes", "GS10")), monthly(load(con, "fred_themes", "TB3MS"))
    curve = (gs - tb).dropna()
    hist = []
    for e in starts:
        if e.year < 1957:
            continue
        after = rec[rec.index >= e]
        end = after[after == 0].index[0] if (after == 0).any() else None
        dur = round(((end or rec.index[-1]) - e).days / 30.4)
        u0 = un[(un.index >= e - pd.DateOffset(months=12)) & (un.index <= e)].min()
        u1 = un[(un.index >= e) & (un.index <= e + pd.DateOffset(months=dur + 18))].max()
        p0 = spx[(spx.index >= e - pd.DateOffset(months=12)) & (spx.index <= e)].max()
        p1 = spx[(spx.index >= e - pd.DateOffset(months=12)) & (spx.index <= e + pd.DateOffset(months=dur + 12))].min()
        inv = curve[(curve.index >= e - pd.DateOffset(months=30)) & (curve.index <= e) & (curve < 0)]
        lead = f"{round((e - inv.index[0]).days / 30.4)}か月前" if len(inv) else "逆転なし"
        b = next((f"{n}/{m}" for t, n, m in before if t == e), "―")
        hist.append([ym(e), f"{dur}か月", _f(u1 - u0, 1, "pt", sign=True), _f((p1 / p0 - 1) * 100, 0, "%"), lead, b])

    # いまの局面：逆イールドが解けてからの月数（トップの示唆と同じ計算を使う）
    from insights import curve_insight
    ci = curve_insight(con, ids)
    curve_p = ci["title"] + "。" if ci else None

    # 見通し
    outlook = []
    for ind, name in (("UNRATEMD", "失業率"), ("GDPC1MD", "実質GDP成長率"), ("PCECTPIMD", "PCEインフレ率"), ("FEDTARMD", "政策金利")):
        s = load(con, "fred_themes", ind)
        if len(s):
            outlook.append([f"FOMC見通し: {name}"] + [_f(s.get(pd.Timestamp(f"{y}-01-01")), 1, "%") for y in (2026, 2027, 2028)])
    for ind, name in (("spf_unempa", "SPF: 失業率（今年）"), ("spf_unempb", "SPF: 失業率（来年）")):
        s = load(con, "spf_forecasts", ind)
        if len(s):
            outlook.append([name, _f(s.iloc[-1], 1, "%"), "", ""])
    un_now = un.iloc[-1] if len(un) else None

    # 信用・家計の傷み
    credit = []
    for ind, name in (("DRCCLACBS", "クレジットカード延滞率"), ("DRCLACBS", "消費者ローン延滞率"), ("DRBLACBS", "企業向け融資延滞率"),
                      ("DRSFRMACBS", "住宅ローン延滞率"), ("TDSP", "家計の債務返済比率")):
        s = quarterly(load(con, "fred_themes", ind))
        if len(s) > 8:
            pk = s[(s.index.year >= 2007) & (s.index.year <= 2010)].max()
            credit.append([name, _f(s.iloc[-1], 2, "%"), _f(s.iloc[-1] - s.iloc[-5], 2, "pt", sign=True), rank_txt(s),
                           _f(pk, 2, "%") if not pd.isna(pk) else "―"])

    now_n = len([x for x in sigs])
    bavg = np.mean([n / m for _, n, m in before]) if before else None
    kp = [["点灯しているサイン", f"{lit} / {now_n}", (f"過去の景気後退の半年前は平均{bavg * now_n:.1f}個" if bavg is not None else "")]]
    for n, v, s, w in probs[:3]:
        kp.append([n.split("（")[0] + " 景気後退確率", _f(v, 0, "%"), f"{rank_txt(s)}・{w}"])
    if un_now is not None:
        low = un[un.index >= un.index[-1] - pd.DateOffset(months=12)].min()
        kp.append(["失業率", _f(un_now, 1, "%"), f"1年の最低{low:.1f}%から{un_now - low:+.1f}pt（{ym(un.index[-1])}）"])

    sections = [
        sec("いまの位置", "景気後退の「確率」と「サインの数」を、過去の景気後退の直前と並べる。", {"t": "kpis", "items": kp},
            {"t": "table", "title": "景気後退確率を並べる", "cols": ["推計", "いま", "過去の中で", "過去の景気後退の半年前（平均）", "対象"],
             "rows": prob_rows, "note": "推計の方法で差が大きい。金利差モデルは低め、エコノミストは高めに出やすい。"}),
        sec("サイン一覧", f"過去の景気後退の前に点灯してきたサイン。{len(sigs)}個中{lit}個が点灯。実績は「景気後退の始まりの24か月前までに点灯していたか」と「点灯したのに24か月以内に何も起きなかった回数（空振り）」。",
            {"t": "signals", "items": strip(sigs)},
            link_block(ids, [(("fred_themes", "T10Y3M"), "長短金利差"), (("fred_themes", "SAHMREALTIME"), "サーム・ルール"),
                             (("fred_themes", "ICSA"), "失業保険申請"), (("fred_themes", "PAYEMS"), "雇用者数"),
                             (("fred_themes", "NFCI"), "金融環境"), (("fed_ebp", "fed_ebp"), "EBP")])),
        sec("過去の景気後退と比べる", "1957年以降の景気後退。失業率の上昇幅と株価の下落幅は、始まりの前後で測った大まかな目安。",
            {"t": "table", "cols": ["始まり", "長さ", "失業率の上昇", "S&P500の下落（月平均）", "長短金利の逆転（始まりの何か月前）", "半年前に点灯していたサイン"],
             "rows": hist},
            {"t": "p", "text": curve_p} if curve_p else None),
        sec("公式・専門家の見通し", "FOMC（FRB）とエコノミスト調査（フィラデルフィア連銀 SPF）は景気後退を前提にしていない。"
            f"いまの失業率は{_f(un_now, 1, '%')}。", {"t": "table", "cols": ["", "2026年", "2027年", "2028年"], "rows": outlook}) if outlook else None,
        sec("家計と企業の傷み（信用）", "延滞率は景気後退の入口で急に上がる。2007〜2010年の最悪値と並べる。",
            {"t": "table", "cols": ["", "いま", "1年で", "過去の中で", "2007〜10年の最悪"], "rows": credit}) if credit else None,
    ]
    return {"q": "次の景気後退はいつ来るのか", "lit": f"サイン{len(sigs)}個中{lit}個点灯",
            "sections": [s for s in sections if s], "note": DISCLAIMER,
            "summary": {"lit": lit, "n": len(sigs), "before_avg": round(bavg * len(sigs), 1) if bavg is not None else None,
                        "probs": [(n, round(float(v), 1)) for n, v, _, _ in probs]}}


# ---------- S&P500 ----------
def sp500(con, ids) -> dict | None:
    p = monthly(load(con, "market_history", "sp500_price"))
    if len(p) < 600:
        return None
    rp = monthly(load(con, "market_history", "sp500_real_price"))
    dv = monthly(load(con, "market_history", "sp500_dividend"))
    eps = monthly(load(con, "market_history", "sp500_eps"))
    cape = monthly(load(con, "market_history", "sp500_cape"))
    gap = monthly(load(con, "market_history", "sp500_cape_yield_gap"))

    # 割高度の物差し
    def at(s, y0, y1):
        x = s[(s.index.year >= y0) & (s.index.year <= y1)]
        return x.max() if len(x) else None

    val_rows = []

    def vrow(name, s, d=1, unit="倍", low_is_rich=False):
        s = s.dropna()
        if len(s) < 60:
            return
        f = (lambda y0, y1: s[(s.index.year >= y0) & (s.index.year <= y1)].min()) if low_is_rich else (lambda y0, y1: at(s, y0, y1))
        val_rows.append([name, _f(s.iloc[-1], d, unit), _f(s.median(), d, unit), rank_txt(s) + ("（低いほど割高）" if low_is_rich else ""),
                         _f(f(1929, 1929), d, unit) if s.index[0].year <= 1929 else "―", _f(f(1999, 2000), d, unit), _f(f(2021, 2021), d, unit),
                         str(s.index[0].year)])
    vrow("シラーPER（CAPE）", cape)
    pe = (p / eps.reindex(p.index).ffill()).dropna()
    vrow("PER（実績）", pe)
    ncb = quarterly(load(con, "fred_themes", "NCBEILQ027S"))
    gdp = quarterly(load(con, "fred_themes", "GDP"))
    buff = (ncb / 1000 / gdp * 100).dropna()
    vrow("バフェット指標（株式時価総額÷GDP）", buff, 0, "%")
    vrow("CAPE益回り − 長期金利", gap, 2, "%pt", low_is_rich=True)
    dy = (dv.reindex(p.index).ffill() / p * 100).dropna()
    vrow("配当利回り", dy, 2, "%", low_is_rich=True)
    mg = quarterly(load(con, "fred_themes", "BOGZ1FL663067003Q"))
    vrow("信用取引の借入（GDP比）", (mg / 1000 / gdp * 100).dropna(), 2, "%")

    # CAPE別のその後10年の実質リターン（配当込み）
    defl = (p / rp).dropna()
    tr = (p + dv.reindex(p.index).ffill().fillna(0) / 12) / p.shift(1)
    tr = tr.fillna(1).cumprod()
    real_tr = (tr / defl).dropna()
    fwd = ((real_tr.shift(-120) / real_tr) ** (1 / 10) - 1) * 100
    df = pd.concat({"cape": cape, "fwd": fwd}, axis=1).dropna()
    buckets = [(0, 10), (10, 15), (15, 20), (20, 25), (25, 30), (30, 35), (35, 100)]
    c_now = cape.iloc[-1]
    brows, hl = [], []
    for k, (a, b) in enumerate(buckets):
        x = df[(df.cape >= a) & (df.cape < b)]["fwd"]
        if len(x) == 0:
            continue
        if a <= c_now < b:
            hl.append(len(brows))
        brows.append([f"{a}〜{b}倍" if b < 100 else f"{a}倍以上", f"{len(x)}か月", _f(x.median(), 1, "%"), _f(x.min(), 1, "%"),
                      _f(x.max(), 1, "%"), f"{(x < 0).mean() * 100:.0f}%"])
    near = df[(df.cape >= c_now * 0.85)]["fwd"]
    near_txt = (f"いまのCAPE {c_now:.1f}倍に近い（{c_now * 0.85:.0f}倍以上の）{len(near)}か月では、その後10年の実質リターンは年"
                f"{near.min():.1f}〜{near.max():.1f}%（中央値{near.median():.1f}%）。マイナスだったのは{(near < 0).mean() * 100:.0f}%。"
                f"ただし1999〜2000年とその前後に偏っており、独立した例は少ない。") if len(near) else None

    # 過去の下落局面（月平均で20%以上）
    rec = in_recession(con)
    eps_ = episodes_dd(p, 0.20)
    peak = p.max()
    erows, ehl = [], []
    for e in eps_:
        pt = pd.Timestamp(e["_pt"])
        with_rec = "あり" if rec[(rec.index >= pt) & (rec.index <= pd.Timestamp(e["_tt"]) + pd.DateOffset(months=6))].any() else "なし"
        c_at = cape.asof(pt)
        if e["ongoing"]:
            ehl.append(len(erows))
        erows.append([f"{e['peak']}〜" + ("（今回）" if e["ongoing"] else ""), _f(c_at, 1, "倍"), f"{e['dd']}%",
                      f"{e['to_trough']}か月" + ("（途中）" if e["ongoing"] else ""),
                      f"{e['recover']}か月" if e["recover"] is not None else "―", with_rec,
                      _f(peak * (1 + e["dd"] / 100), 0) if not e["ongoing"] else "―"])
    past = [e for e in eps_ if not e["ongoing"] and e["_pt"].year >= 1950]
    dd_rec = [e["dd"] for e in past if rec[(rec.index >= e["_pt"]) & (rec.index <= e["_tt"] + pd.DateOffset(months=6))].any()]
    dd_no = [e["dd"] for e in past if e["dd"] not in dd_rec]
    dd_txt = (f"1950年以降、景気後退を伴った下落は平均{np.mean(dd_rec):.0f}%、伴わなかった下落は平均{np.mean(dd_no):.0f}%。"
              f"今回の最高値{peak:,.0f}（{ym(p.idxmax())}）に当てると、それぞれ{peak * (1 + np.mean(dd_rec) / 100):,.0f}、"
              f"{peak * (1 + np.mean(dd_no) / 100):,.0f}。") if dd_rec and dd_no else None

    # 崩れのサイン（過去の20%下落の始まりに対する実績）
    events = [pd.Timestamp(e["_pt"]) for e in eps_ if not e["ongoing"]]
    sigs = []
    ma = p.rolling(10).mean()
    sigs.append(sig_item("株価が10か月平均を下回る", p, (p < ma).where(ma.notna()), f"{p.iloc[-1]:,.0f} / 平均 {ma.iloc[-1]:,.0f}",
                         "下回る（上昇トレンドが崩れる）", events, "20%下落", 12))
    ff = monthly(load(con, "fred", "FEDFUNDS"))
    if len(ff) > 24:
        c12 = ff.diff(12)
        sigs.append(sig_item("FRBの利上げ（1年の変化）", c12, (c12 >= 1).where(c12.notna()), f"{ff.iloc[-1]:.2f}%（1年で{c12.iloc[-1]:+.2f}pt）",
                             "1年で+1pt以上", events, "20%下落"))
    e12 = (eps.pct_change(12) * 100).dropna()
    if len(e12):
        sigs.append(sig_item("1株利益（前年比）", e12, e12 < 0, f"{e12.iloc[-1]:+.1f}%（{ym(e12.index[-1])}）", "マイナス", events, "20%下落"))
    fm = monthly(load(con, "finra_margin", "finra_debit_balances_in_customers_securities_margin_acco"))
    if len(fm) > 24:
        y = fm.pct_change(12) * 100
        c3 = fm.pct_change(3) * 100
        on = ((y.rolling(6).max() >= 25) & (c3 < 0)).where(y.notna())
        sigs.append(sig_item("信用買い残の頭打ち（FINRA）", fm, on, f"前年比{y.iloc[-1]:+.0f}%・3か月で{c3.iloc[-1]:+.0f}%",
                             "半年内に前年比+25%超→3か月で減少", events, "20%下落"))
    if len(gap):
        sigs.append(sig_item("株の益回りが長期金利を下回る", gap, gap < 0, f"{gap.iloc[-1]:+.2f}%pt", "CAPE益回り−長期金利がマイナス",
                             events, "20%下落"))
    gs, tb = monthly(load(con, "fred_themes", "GS10")), monthly(load(con, "fred_themes", "TB3MS"))
    sp = (gs - tb).dropna()
    if len(sp):
        sigs.append(sig_item("長短金利の逆転", sp, sp < 0, f"{sp.iloc[-1]:+.2f}%", "マイナス", events, "20%下落"))
    sigs = [x for x in sigs if x]
    lit = sum(1 for x in sigs if x["on"])

    # 利益の裏付け
    yrs = 5
    pg = (p.iloc[-1] / p.iloc[-1 - 12 * yrs]) ** (1 / yrs) - 1
    e_last = eps.dropna()
    eg = (e_last.iloc[-1] / e_last.iloc[-1 - 12 * yrs]) ** (1 / yrs) - 1
    cp = quarterly(load(con, "fred_themes", "CP"))
    cp_share = (cp / gdp * 100).dropna()

    yoy = p.iloc[-1] / p.iloc[-13] - 1
    kp = [["S&P500（月平均）", _f(p.iloc[-1], 0), f"{ym(p.index[-1])}・1年で{yoy * 100:+.0f}%・最高値から{(p.iloc[-1] / peak - 1) * 100:+.0f}%"],
          ["シラーPER（CAPE）", _f(c_now, 1, "倍"), f"1881年以降で{rank_txt(cape)}・長期中央値{cape.median():.1f}倍"],
          ["バフェット指標", _f(buff.iloc[-1], 0, "%"), f"1945年以降で{rank_txt(buff)}（{buff.index[-1].year}年{buff.index[-1].quarter}Q）"] if len(buff) else None,
          ["過去5年の伸び（年率）", f"株価{pg * 100:+.1f}%", f"1株利益は{eg * 100:+.1f}%"],
          ["崩れのサイン", f"{lit} / {len(sigs)}", "下の一覧"]]
    sections = [
        sec("いまの位置", "割高度は1つの物差しでは決まらないので、6つ並べて歴史の天井（1929年・2000年・2021年）と比べる。",
            {"t": "kpis", "items": [k for k in kp if k]},
            {"t": "table", "title": "割高度の物差し", "cols": ["物差し", "いま", "長期の中央値", "過去の中で", "1929年", "1999〜2000年", "2021年", "データ開始"],
             "rows": val_rows, "note": "天井の列はその年の最も割高だった値。CAPE益回り−長期金利・配当利回りは低いほど割高。"}),
        sec("割高だとその後どうなったか", "CAPEの水準別に、その月に買って10年持った場合の実質リターン（配当込み・年率）。1881年以降の月次。",
            {"t": "table", "cols": ["CAPE", "月数", "中央値", "最悪", "最良", "マイナスの割合"], "rows": brows, "hl": hl},
            {"t": "p", "text": near_txt} if near_txt else None),
        sec("崩れるとしたらどこまで", "月平均で20%以上下げた局面（名目）。月平均なので日中の最大下落より浅く出る。",
            {"t": "table", "cols": ["局面", "天井のCAPE", "下落率", "底まで", "高値を取り戻すまで", "景気後退", "同じ深さを今回の最高値に当てると"],
             "rows": erows, "hl": ehl},
            {"t": "p", "text": dd_txt} if dd_txt else None),
        sec("崩れのサイン", f"過去の20%下落の前に点灯してきたサイン。{len(sigs)}個中{lit}個が点灯。実績は「下落の始まりの24か月前まで（株価の平均線は12か月）に点灯していたか」。",
            {"t": "signals", "items": strip(sigs)},
            link_block(ids, [(("market_history", "sp500_cape"), "CAPE"), (("market_history", "sp500_cape_yield_gap"), "益回り−長期金利"),
                             (("finra_margin", "finra_debit_balances_in_customers_securities_margin_acco"), "信用買い残"),
                             (("fred_themes", "NCBEILQ027S"), "株式時価総額")])),
        sec("利益の裏付け", f"株価の上昇が利益の伸びで説明できるか。過去{yrs}年は株価が年{pg * 100:+.1f}%、1株利益が年{eg * 100:+.1f}%。"
            f"米企業利益（税引後）のGDP比は{cp_share.iloc[-1]:.1f}%で、1947年以降で{rank_txt(cp_share)}。" if len(cp_share) else "",
            {"t": "p", "text": "利益率が歴史的な高さにあるときは、株価の割高度（PER）だけでなく利益そのものが平均に戻るリスクも重なる。"
                               "CAPEは過去10年の平均利益で割るので、この影響を一部ならしている。"}),
    ]
    return {"q": "米国株は割高なのか、崩れるのか", "lit": f"崩れのサイン{len(sigs)}個中{lit}個点灯",
            "sections": sections, "note": DISCLAIMER + " 株価・CAPEは Robert Shiller のデータ（月平均）。",
            "summary": {"cape": round(float(c_now), 1), "cape_rank": rank_txt(cape),
                        "near_med": round(float(near.median()), 1) if len(near) else None,
                        "near_neg": round(float((near < 0).mean() * 100)) if len(near) else None, "near_n": len(near),
                        "lit": lit, "n": len(sigs)}}


def episodes_dd(p: pd.Series, dd: float) -> list[dict]:
    import gold_deep
    old = gold_deep.DD_MIN
    gold_deep.DD_MIN = dd
    try:
        rows = episodes(p)
    finally:
        gold_deep.DD_MIN = old
    # 年月の文字列から日付に戻す（表示用の文字列は episodes が作る）
    for r in rows:
        r["_pt"] = _parse_ym(r["peak"])
        r["_tt"] = _parse_ym(r["trough"])
    return [r for r in rows if r["dd"] <= -dd * 100 or r["ongoing"]]


def _parse_ym(s: str) -> pd.Timestamp:
    y, m = s.replace("月", "").split("年")
    return pd.Timestamp(int(y), int(m), 1) + pd.offsets.MonthEnd(0)


# ---------- AIバブル ----------
def sec_q(con, ticker: str, item: str) -> pd.Series:
    s = load(con, "sec_ai_capex", f"{ticker}_{item}")
    if s.empty:
        return s
    # 決算期末を暦の四半期にそろえる
    s.index = s.index.to_period("Q")
    return s[~s.index.duplicated(keep="last")]


def ai(con, ids, hyperscalers) -> dict | None:
    rows, tot = [], {}
    for t in hyperscalers:
        cx, ocf, rev = sec_q(con, t, "capex_q"), sec_q(con, t, "ocf_q"), sec_q(con, t, "revenue_q")
        dep, debt, cash = sec_q(con, t, "dep_q"), sec_q(con, t, "lt_debt"), sec_q(con, t, "cash")
        if len(cx) < 8:
            continue
        c4, c4p = cx.iloc[-4:].sum(), cx.iloc[-8:-4].sum()
        o4 = ocf.iloc[-4:].sum() if len(ocf) >= 4 else np.nan
        r4 = rev.iloc[-4:].sum() if len(rev) >= 4 else np.nan
        d_y = (dep.iloc[-4:].sum() / dep.iloc[-8:-4].sum() - 1) * 100 if len(dep) >= 8 else np.nan
        debt_ch = (debt.iloc[-1] - debt.iloc[-5]) / 1e9 if len(debt) >= 5 else np.nan
        rows.append([t, _f(c4 / 1e9, 0), _f((c4 / c4p - 1) * 100, 0, "%", sign=True), _f(c4 / o4 * 100, 0, "%"),
                     _f((o4 - c4) / 1e9, 0), _f(c4 / r4 * 100, 0, "%"), _f(d_y, 0, "%", sign=True), _f(debt_ch, 0, sign=True),
                     str(cx.index[-1])])
        for k, s in (("cx", cx), ("ocf", ocf), ("rev", rev), ("dep", dep)):
            if len(s):
                tot.setdefault(k, []).append(s.rename(t))
    if not rows:
        return None

    def agg(k):
        if not tot.get(k):
            return pd.Series(dtype=float)
        df = pd.concat(tot[k], axis=1)
        return df.dropna().sum(axis=1)
    cx, ocf, rev, dep = agg("cx"), agg("ocf"), agg("rev"), agg("dep")
    dep_who = "・".join(s.name for s in tot.get("dep", []))
    # 減価償却は取れる会社だけ。売上も同じ会社で比べる
    rev_d = pd.concat([s for s in tot["rev"] if s.name in dep_who.split("・")], axis=1).dropna().sum(axis=1) if dep_who else rev
    revdy = (rev_d.rolling(4).sum().pct_change(4) * 100).dropna()
    ratio = (cx.rolling(4).sum() / ocf.rolling(4).sum() * 100).dropna()
    cxy = (cx.rolling(4).sum().pct_change(4) * 100).dropna()
    revy = (rev.rolling(4).sum().pct_change(4) * 100).dropna()
    depy = (dep.rolling(4).sum().pct_change(4) * 100).dropna()
    qrows = []
    for q in cx.index[-8:]:
        qrows.append([str(q), _f(cx[q] / 1e9, 0), _f(cxy.get(q), 0, "%", sign=True), _f(ratio.get(q), 0, "%"),
                      _f(revy.get(q), 0, "%", sign=True), _f(depy.get(q), 0, "%", sign=True) + (f"（{dep_who}）" if q == cx.index[-1] and dep_who else "")])

    # 売る側
    sell = []
    for t in ["NVDA", "AVGO", "AMD", "MU", "ANET", "VRT", "CRWV", "DELL", "SMCI"]:
        r, op = sec_q(con, t, "revenue_q"), sec_q(con, t, "op_income_q")
        if len(r) < 5:
            continue
        y = (r.iloc[-1] / r.iloc[-5] - 1) * 100
        y_prev = (r.iloc[-2] / r.iloc[-6] - 1) * 100 if len(r) >= 6 else np.nan
        m = op.iloc[-1] / r.iloc[-1] * 100 if len(op) else np.nan
        sell.append([t, _f(r.iloc[-1] / 1e9, 1), _f(y, 0, "%", sign=True), _f(y_prev, 0, "%", sign=True), _f(m, 0, "%"), str(r.index[-1])])

    # GDP の中のAI関連投資と、2000年のITバブルとの比較
    eq = quarterly(load(con, "fred_themes", "A679RC1Q027SBEA"))
    sw = quarterly(load(con, "fred_themes", "B985RC1Q027SBEA"))
    gdp = quarterly(load(con, "fred_themes", "GDP"))
    inv = (eq + sw).dropna()
    share = (inv / gdp * 100).dropna()
    gdp_rows, gdp_p, scen = [], None, []
    if len(share) > 40:
        contrib = ((inv - inv.shift(4)) / gdp.shift(4) * 100).dropna()
        growth = (gdp.pct_change(4) * 100).dropna()
        pk00 = share[(share.index.year >= 1999) & (share.index.year <= 2001)]
        eq00 = eq[(eq.index.year >= 2000) & (eq.index.year <= 2003)]
        drop00 = (eq00.min() / eq00[eq00.index.year == 2000].max() - 1) * 100 if len(eq00) else np.nan
        inv00 = inv[(inv.index.year >= 2000) & (inv.index.year <= 2003)]
        idrop00 = (inv00.min() / inv00[inv00.index.year == 2000].max() - 1) * 100 if len(inv00) else np.nan
        sh = share.iloc[-1]
        gdp_rows = [["情報処理機器＋ソフトウェア投資のGDP比", _f(sh, 2, "%"), _f(pk00.max(), 2, "%"), rank_txt(share)],
                    ["その1年の増加がGDP成長に占める分", f"{contrib.iloc[-1]:.2f}pt（名目成長{growth.iloc[-1]:.1f}%のうち）",
                     _f(contrib[(contrib.index.year >= 1999) & (contrib.index.year <= 2000)].max(), 2, "pt"), rank_txt(contrib)]]
        gdp_p = (f"2000〜2002年のITバブル崩壊では、情報処理機器への投資が{-drop00:.0f}%、ソフトウェアと合わせて{-idrop00:.0f}%減った。"
                 f"いまのGDP比{sh:.2f}%のまま同じだけ減ると、GDPを約{-sh * idrop00 / 100:.1f}%押し下げる計算になる（波及効果は含まない単純計算）。")
        for d in (10, 25, 40):
            scen.append([f"IT投資（機器＋ソフト）が{d}%減る", f"GDPを約{sh * d / 100:.2f}%押し下げ"])
        c4 = cx.iloc[-4:].sum()
        g4 = gdp.iloc[-1] * 1e9
        scen.append(["参考: 大手5社の1年の設備投資", f"{c4 / 1e8:,.0f}億ドル = GDPの{c4 / g4 * 100:.2f}%（一部は海外・土地で、GDP統計の投資とは一致しない）"])

    # 実需のサイン
    sigs = []
    ev = []  # AIの「事件」は過去にないので実績は出さない
    if len(cxy) >= 3:
        sl = cxy.iloc[-1] < cxy.iloc[-3]
        sigs.append({"name": "5社の設備投資の伸び（4四半期合計・前年比）", "value": f"{cxy.iloc[-1]:+.0f}%（半年前{cxy.iloc[-3]:+.0f}%）",
                     "rule": "伸びが半年前より鈍る", "on": bool(sl), "asof": str(cxy.index[-1]), "track": ""})
    if len(ratio):
        sigs.append({"name": "設備投資÷営業キャッシュフロー（5社）", "value": f"{ratio.iloc[-1]:.0f}%（1年前{ratio.iloc[-5]:.0f}%）" if len(ratio) >= 5 else f"{ratio.iloc[-1]:.0f}%",
                     "rule": "80%以上（稼いだ現金の大半を投資に回す）", "on": bool(ratio.iloc[-1] >= 80), "asof": str(ratio.index[-1]), "track": ""})
    if len(depy) and len(revy):
        sigs.append({"name": f"減価償却の伸び vs 売上の伸び（{dep_who}）", "value": f"償却{depy.iloc[-1]:+.0f}% / 売上{revdy.iloc[-1]:+.0f}%",
                     "rule": "償却の伸びが売上の伸びを上回る（将来の利益を圧迫）", "on": bool(depy.iloc[-1] > revdy.iloc[-1]),
                     "asof": str(depy.index[-1]), "track": ""})
    nv = sec_q(con, "NVDA", "revenue_q")
    if len(nv) >= 7:
        y1, y2 = nv.iloc[-1] / nv.iloc[-5] - 1, nv.iloc[-2] / nv.iloc[-6] - 1
        y3 = nv.iloc[-3] / nv.iloc[-7] - 1
        sigs.append({"name": "NVIDIAの売上の伸び（前年同期比）", "value": f"{y1 * 100:+.0f}%（前期{y2 * 100:+.0f}%、前々期{y3 * 100:+.0f}%）",
                     "rule": "2四半期続けて鈍る", "on": bool(y1 < y2 < y3), "asof": str(nv.index[-1]), "track": ""})
    cu = monthly(load(con, "fred_themes", "CAPUTLG3344S"))
    if len(cu) > 12:
        sigs.append({"name": "半導体・電子部品の設備稼働率", "value": f"{cu.iloc[-1]:.1f}%（半年前{cu.iloc[-7]:.1f}%）",
                     "rule": "半年で3pt以上低下", "on": bool(cu.iloc[-1] <= cu.iloc[-7] - 3), "asof": ym(cu.index[-1]), "track": ""})
    pp = monthly(load(con, "fred_themes", "PCU334413334413"))
    if len(pp) > 13:
        y = (pp.iloc[-1] / pp.iloc[-13] - 1) * 100
        sigs.append({"name": "半導体の生産者物価（前年比）", "value": f"{y:+.1f}%", "rule": "マイナス（値崩れ）", "on": bool(y < 0),
                     "asof": ym(pp.index[-1]), "track": ""})
    lit = sum(1 for x in sigs if x["on"])

    # 実需（電力・雇用）
    real = []
    for ind, name in (("IPG2211S", "電力生産指数"), ("CES5051800001", "データ処理・ホスティング業の雇用"), ("IPG3344S", "半導体・電子部品の生産指数")):
        s = monthly(load(con, "fred_themes", ind))
        if len(s) > 60:
            real.append([name, _f((s.iloc[-1] / s.iloc[-13] - 1) * 100, 1, "%", sign=True), _f((s.iloc[-1] / s.iloc[-61]) ** (1 / 5) * 100 - 100, 1, "%", sign=True),
                         ym(s.index[-1])])

    c4 = cx.iloc[-4:].sum()
    kp = [["大手5社の設備投資（直近1年）", f"{c4 / 1e8:,.0f}億ドル", f"前年比{cxy.iloc[-1]:+.0f}%（{cx.index[-1]}まで）"],
          ["設備投資÷営業CF", _f(ratio.iloc[-1], 0, "%"), "稼いだ現金のうち投資に回した割合"],
          ["IT投資（機器＋ソフト）のGDP比", _f(share.iloc[-1], 2, "%") if len(share) else "―",
           f"2000年のITバブル期の最高 {share[(share.index.year >= 1999) & (share.index.year <= 2001)].max():.2f}%" if len(share) else ""],
          ["減速のサイン", f"{lit} / {len(sigs)}", "下の一覧"]]
    sections = [
        sec("いまの位置", "AI投資の大きさを「会社の体力」と「米国経済の中の重み」の2つで測る。", {"t": "kpis", "items": kp}),
        sec("お金の出どころ（大手5社）", "直近4四半期の合計（決算期は暦の四半期にそろえた）。設備投資÷営業CFが100%を超えると、借入や手元資金で投資している。",
            {"t": "table", "cols": ["会社", "設備投資（10億ドル）", "前年比", "÷営業CF", "フリーCF（10億ドル）", "÷売上", "減価償却の伸び", "長期債務1年の増減（10億ドル）", "最新期"],
             "rows": rows},
            {"t": "table", "title": "5社合計の推移", "cols": ["四半期", "その四半期の設備投資（10億ドル）", "4四半期合計の前年比", "÷営業CF（4四半期）", "売上の伸び（4四半期）", "減価償却の伸び（4四半期）"],
             "rows": qrows, "hl": [len(qrows) - 1]},
            {"t": "p", "text": "データセンターの一部は特別目的会社（SPV）やリースで持つため、決算の設備投資に出ない分がある（簿外）。"
                               "ここの数字は「少なくともこれだけ」の下限。"}),
        sec("売る側の勢い", "AI投資を受け取る側（半導体・ネットワーク・電源・データセンター）。投資が鈍ると最初に売上の伸びが落ちる。",
            {"t": "table", "cols": ["会社", "直近四半期の売上（10億ドル）", "前年同期比", "前期の前年同期比", "営業利益率", "期"], "rows": sell}) if sell else None,
        sec("米国経済への重みと、ITバブルとの比較", "GDP統計の「情報処理機器＋ソフトウェア」への民間投資（名目）。",
            {"t": "table", "cols": ["", "いま", "1999〜2000年の最高", "過去の中で"], "rows": gdp_rows},
            {"t": "p", "text": gdp_p} if gdp_p else None,
            {"t": "table", "title": "投資が減ったらGDPはどれだけ減るか（単純計算）", "cols": ["シナリオ", "影響"], "rows": scen} if scen else None) if gdp_rows else None,
        sec("減速のサイン", f"AI投資の減速を早めに知らせそうなサイン。{len(sigs)}個中{lit}個が点灯。過去に同じ規模のAI投資の調整はないので、的中実績は出していない。",
            {"t": "signals", "items": sigs},
            {"t": "table", "title": "実需の手がかり", "cols": ["", "前年比", "5年の年率", "時点"], "rows": real} if real else None,
            link_block(ids, [(("fred_themes", "IPG2211S"), "電力生産"), (("fred_themes", "CAPUTLG3344S"), "半導体の稼働率"),
                             (("fred_themes", "A679RC1Q027SBEA"), "情報処理機器投資"), (("fred_themes", "B985RC1Q027SBEA"), "ソフトウェア投資")])),
    ]
    return {"q": "AI投資は続くのか、バブルなのか", "lit": f"減速のサイン{len(sigs)}個中{lit}個点灯",
            "sections": [s for s in sections if s], "note": DISCLAIMER + " 会社の数字は SEC に提出された決算（XBRL）。",
            "summary": {"capex4": round(float(c4 / 1e9)), "capex_yoy": round(float(cxy.iloc[-1])), "ratio": round(float(ratio.iloc[-1])),
                        "ratio_prev": round(float(ratio.iloc[-5])) if len(ratio) >= 5 else None, "q": str(cx.index[-1]),
                        "share": round(float(share.iloc[-1]), 2) if len(share) else None,
                        "share00": round(float(share[(share.index.year >= 1999) & (share.index.year <= 2001)].max()), 2) if len(share) else None,
                        "lit": lit, "n": len(sigs)}}


def build(con, ids, hyperscalers) -> dict:
    out = {}
    for key, f in (("recession", lambda: recession(con, ids)), ("sp500", lambda: sp500(con, ids)), ("ai", lambda: ai(con, ids, hyperscalers))):
        try:
            r = f()
        except Exception as e:  # noqa: BLE001  1テーマの失敗でサイトを止めない
            import traceback
            traceback.print_exc()
            print(f"  {key} の掘り下げの作成に失敗: {e}")
            r = None
        if r:
            out[key] = r
    return out
