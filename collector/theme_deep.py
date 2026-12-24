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
    """四半期ごとの最後の値。日付は実際の観測日のまま（四半期末にずらさない）。"""
    return s.dropna().groupby(s.dropna().index.to_period("Q")).tail(1) if len(s) else s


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
def own_model_section(con):
    """独自の確率モデル（recession_model.py）と、当時のデータだけで予測し直した過去検証。"""
    try:
        import recession_model as rm
        r = rm.run(con)
    except Exception as e:  # noqa: BLE001  モデルが落ちてもページ全体は出す
        print(f"   !! 独自モデル: {e}")
        return None, None
    if not r:
        return None, None

    def pct(v):
        return _f(v * 100, 0, "%") if v is not None and not pd.isna(v) else "―"

    def band(b):
        return f"・幅{b[0] * 100:.0f}〜{b[1] * 100:.0f}%" if b and not pd.isna(b[0]) else ""

    ln, sn = r["lead_now"], r["spread_now"]
    kp = [["今後12か月に始まる確率（金利差＋社債）", pct(ln["p"]), f"{ym(ln['t'])}時点{band(ln.get('band'))}"],
          ["同（金利差だけ）", pct(sn["p"]), f"{ym(sn['t'])}時点{band(sn.get('band'))}・NY連銀型"],
          ["参考: 平均（1968年以降の拡大期）", pct(r["rate"]), "毎月同じ確率を出した場合"]]
    lt = r.get("latest")
    if lt:
        day = f"{lt['t'].month}月{lt['t'].day}日まで"
        kp.insert(0, ["今月ここまでの金利で計算（金利差＋社債）", pct(lt["p"]), f"{day}{band(lt.get('band'))}"])
        kp.insert(1, ["同（金利差だけ）", pct(lt["p_spread"]), f"{day}{band(lt.get('band_spread'))}"])
    if "now_now" in r:
        kp.append(["もう始まっている確率（失業保険＋雇用）", pct(r["now_now"]["p"]), f"{ym(r['now_now']['t'])}時点"])
    before = [[ym(x["start"])] + [pct(x[(k, m)]) for k in ("lead", "spread") for m in (12, 6, "max")] for x in r["before"]]
    fa = [[x["name"], pct(x["lead"]), f"{x[('lead', 'n50')]}か月", pct(x["spread"]), f"{x[('spread', 'n50')]}か月"]
          for x in r["false"]]
    ev = []
    for tag, e in (("1985〜最新", r["ev"]), ("1985〜2021年", r["ev_pre22"])):
        for k, name in (("lead", "金利差＋社債"), ("spread", "金利差だけ")):
            x = e[k]
            ev.append([name, tag, f"{x['auc']:.2f}", _f(x["skill"] * 100, 0, "%", sign=True)])
    blocks = [{"t": "kpis", "items": kp},
              {"t": "table", "title": "過去の景気後退の前に、何%を出していたか（当時のデータだけで推定し直した値）",
               "cols": ["始まり", "金利差＋社債 12か月前", "6か月前", "直前1年の最大", "金利差だけ 12か月前", "6か月前", "直前1年の最大"],
               "rows": before},
              {"t": "table", "title": "空振りした時期（12か月以内に景気後退が来なかったのに確率が上がった）",
               "cols": ["時期", "金利差＋社債 最大", "50%超の月数", "金利差だけ 最大", "50%超の月数"], "rows": fa,
               "note": "2006年は景気後退が来たが、12か月より前に出た早すぎる警報。"},
              {"t": "table", "title": "検証の成績",
               "cols": ["モデル", "期間", "見分ける力（AUC、0.5=当てずっぽう、1=完璧）", "平均と比べた誤差の改善（ブライアスコア）"],
               "rows": ev, "note": "2022〜24年の長い逆イールドで確率がほぼ100%のまま景気後退が来ず、ここで成績が大きく落ちる。"}]
    if r.get("calib"):
        cal = []
        for x, y in zip(r["calib"]["lead"], r["calib"]["spread"]):
            def cell(v):
                return f"{v['n']}か月中 {v['freq'] * 100:.0f}%" if v["n"] else "―"
            cal.append([f"{x['lo'] * 100:.0f}〜{x['hi'] * 100:.0f}%", cell(x), cell(y)])
        blocks.append({"t": "table", "title": "確率の帯ごとの実績（その確率を出した月のうち、実際に12か月以内に始まった割合）",
                       "cols": ["モデルが出した確率", "金利差＋社債", "金利差だけ"], "rows": cal,
                       "note": "20%未満の帯は出した確率と実績がほぼ合っている。50%以上の帯は実績が35〜40%で、高い確率ほど出しすぎている"
                               "（2022〜24年の空振りが大きい）。低い数字のほうが信用でき、高い数字は割り引いて読む。"})
    if "now_now" in r:
        def lag_txt(x):
            if x is None:
                return "超えず"
            return "その月" if x == 0 else (f"{x}か月後" if x > 0 else f"始まる{-x}か月前")
        det = [[ym(x["start"]), lag_txt(x["lag"]), pct(x["max"])] for x in r["detect"]]
        e = r["ev_now"]
        note = f"見分ける力（AUC）{e['auc']:.2f}、平均と比べた誤差の改善 {e['skill'] * 100:+.0f}%。"
        if "ev_now_current" in r:
            note += f"改定後の数字で検証するとAUC {r['ev_now_current']['auc']:.2f}。"
        blocks.append({"t": "table", "title": "足元モデル: 景気後退が始まってから、何か月で50%を超えたか",
                       "cols": ["始まり", "50%を超えた時期", "最大"], "rows": det, "note": note})
    sens = "・".join(f"{rm.LABELS[c]}が{d:+g}{rm.UNITS[c]}動くと{x * 100:+.0f}pt" for c, d, x in ln["sens"])
    vals = "、".join(f"{rm.LABELS[c]} {_f(v, 2, rm.UNITS[c], sign=True)}" for c, v in ln["x"].items())
    blocks.append({"t": "p", "text": f"いまの値: {vals}。確率の動き方（いまの値の周り）: {sens}。"})
    how = ""
    if ln.get("band"):
        how += ("幅の読み方: 景気後退は1968年以降8〜9回しかない。景気循環を単位に選び直して推定をやり直すと、10回中8回がこの幅に入る。"
                "幅が平均（" + pct(r["rate"]) + "）をまたぐあいだは、「平均より低い／高い」とは言い切れない。")
    if lt:
        how += (f"今月ここまで: モデルは月平均の金利を使うので、月が終わるまで数字が動かない。日次の金利差（今月{lt['days']}営業日の平均を"
                f"月次の系列にそろえて{lt['spread']:+.2f}%）" + (f"と、発表済みの最新の社債の超過プレミアム（{ym(lt['ebp_t'])}、{lt['ebp']:+.2f}%pt）" if "ebp" in lt else "")
                + "で先に計算した。")
    if how:
        blocks.append({"t": "p", "text": how})
    blocks.append({"t": "p", "text": "作り方: 1985年以降の毎月、その時点で結果が分かっていたデータ（12か月前まで）だけで推定し直して確率を出した。"
                   "労働データは「当時発表された数字」（ALFREDの初回発表値・発表時点の伸び）を使う（"
                   + "、".join(f"{rm.LABELS.get(k, k)}: {v}" for k, v in r["info"].items()) + "）。"
                   "組み合わせは当てはまりで選ばず、先行研究（金利差＋社債の超過プレミアム、FRBのFavaraほか2016年）に合わせて先に決めた。"
                   "景気後退は1985年以降4回しかなく、数字の幅は大きい。NBERの判定の遅れ（約1年）は12か月で分かったとみなしており、やや甘い。"})
    sub = ("複数のサインを組み合わせた確率を、当時手に入ったデータだけで毎月出し直し、過去の景気後退の前に何%を出していたか、"
           "空振りはどれだけあったかを確かめる。")
    return sec("独自の確率モデルと過去の検証", sub, *blocks), r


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

    own_sec, own = own_model_section(con)
    if own:
        po = own["ps"]["lead"].copy()
        po.loc[own["lead_now"]["t"]] = own["lead_now"]["p"]
        probs.insert(0, ("独自モデル（金利差＋社債）", own["lead_now"]["p"] * 100, po * 100, f"{ym(own['lead_now']['t'])}から12か月"))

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
        own_sec,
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


# ---------- プライベートクレジット ----------
NON_TRADED = ["BCRED", "OCIC", "OTIC", "ADS", "HLEND", "ASIF", "KFIT", "GCRED", "OSCF", "NHPIF"]
LISTED = ["ARCC", "OBDC", "BXSL", "FSK", "MAIN", "GBDC", "HTGC", "PSEC", "OCSL", "TSLX", "GSBD", "NMFC",
          "MSDL", "BBDC", "CGBD", "MFIC", "PFLT", "TCPC", "SLRC", "CSWC", "TRIN", "OTF", "KBDC", "BCSF"]


def bdc(con, t, item) -> pd.Series:
    return load(con, "sec_bdc", f"{t}_{item}")


def _yoy(s: pd.Series, months=12):
    """直近値と、おおむね1年前（months か月前に一番近い値）の比。
    1年で半分以下・2倍以上は決算の単位違い（口数の分割など）の読み取りミスとみなして出さない。"""
    if len(s) < 2:
        return None
    t0 = s.index[-1] - pd.DateOffset(months=months)
    prev = s[s.index <= t0 + pd.DateOffset(days=45)]
    if not len(prev) or not prev.iloc[-1]:
        return None
    r = s.iloc[-1] / prev.iloc[-1] - 1
    return r if -0.5 < r < 1 else None


def private_credit(con, ids) -> dict | None:
    starts = rec_starts(con)
    # 非上場BDC：解約請求と応じた割合
    nt_rows, rounds = [], []
    for t in NON_TRADED:
        rq, fl = bdc(con, t, "tender_request_pct"), bdc(con, t, "tender_fill_pct")
        nav, de = bdc(con, t, "nav_ps"), bdc(con, t, "debt_to_equity")
        if rq.empty and nav.empty:
            continue
        for d, v in rq.items():
            rounds.append({"t": t, "q": d.to_period("Q"), "rq": v, "fl": fl.get(d)})
        last_rq = rq.iloc[-1] if len(rq) else None
        prev = rq.iloc[-2] if len(rq) > 1 else None
        y = rq[rq.index <= rq.index[-1] - pd.DateOffset(months=11)] if len(rq) else rq
        ny = _yoy(nav)
        de_ch = de.iloc[-1] - de[de.index <= de.index[-1] - pd.DateOffset(months=11)].iloc[-1] \
            if len(de) > 4 and len(de[de.index <= de.index[-1] - pd.DateOffset(months=11)]) else None
        nt_rows.append([t, ym(rq.index[-1]) if len(rq) else "―", _f(last_rq, 1, "%"), _f(fl.iloc[-1] if len(fl) else None, 0, "%"),
                        _f(prev, 1, "%"), _f(y.iloc[-1] if len(y) else None, 1, "%"),
                        _f(ny * 100 if ny is not None else None, 1, "%", sign=True),
                        _f(de.iloc[-1] if len(de) else None, 2, "倍") + (f"（1年で{de_ch:+.2f}）" if de_ch is not None else "")])
    rd = pd.DataFrame(rounds)
    trend, last_q = [], None
    if not rd.empty:
        g = rd.groupby("q")
        for q, x in list(g)[-8:]:
            trend.append([str(q) + ("（集計途中）" if len(x) < 3 else ""), f"{len(x)}本", _f(x["rq"].median(), 1, "%"), _f(x["rq"].max(), 1, "%"),
                          f"{(x['fl'].dropna() < 99.5).sum()}本 / {x['fl'].notna().sum()}本"])
        last_q = list(g)[-1][1]
        # 直近四半期で報告が少なすぎるときは前の四半期も使う
        if len(last_q) < 3 and len(g) > 1:
            last_q = pd.concat([list(g)[-2][1], last_q]).drop_duplicates("t", keep="last")

    # 上場BDC：評価損と借入
    li_rows, fvc_now, fvc_2020, nav_y = [], [], [], []
    for t in LISTED:
        fv, nav, de = bdc(con, t, "fv_to_cost"), bdc(con, t, "nav_ps"), bdc(con, t, "debt_to_equity")
        if fv.empty:
            continue
        fvc_now.append(fv.iloc[-1])
        x20 = fv[(fv.index.year == 2020)]
        if len(x20):
            fvc_2020.append(x20.min())
        ny = _yoy(nav)
        if ny is not None:
            nav_y.append(ny * 100)
        fy = fv.iloc[-1] - fv[fv.index <= fv.index[-1] - pd.DateOffset(months=11)].iloc[-1] \
            if len(fv[fv.index <= fv.index[-1] - pd.DateOffset(months=11)]) else None
        li_rows.append([t, _f(fv.iloc[-1], 3, "倍"), _f(fy, 3, sign=True), _f(ny * 100 if ny is not None else None, 1, "%", sign=True),
                        _f(de.iloc[-1] if len(de) else None, 2, "倍"), ym(fv.index[-1])])
    li_rows.sort(key=lambda r: r[1])

    # 信用全体（FRED・FRB）
    credit, sigs = [], []

    def crow(name, s, d=2, unit="%", higher_bad=True):
        if len(s) < 20:
            return
        pk08 = s[(s.index.year >= 2008) & (s.index.year <= 2009)]
        pk20 = s[(s.index.year == 2020)]
        f = max if higher_bad else min
        credit.append([name, _f(s.iloc[-1], d, unit), rank_txt(s), _f(f(pk08) if len(pk08) else None, d, unit),
                       _f(f(pk20) if len(pk20) else None, d, unit), ym(s.index[-1])])
    eb = monthly(load(con, "fed_ebp", "fed_ebp"))
    gz = monthly(load(con, "fed_ebp", "fed_gz_spread"))
    crow("社債スプレッド（GZ）", gz, 2, "%pt")
    crow("社債の超過プレミアム（EBP）", eb, 2, "%pt")
    dl = quarterly(load(con, "fred_themes", "DRBLACBS"))
    crow("銀行の企業向け融資の延滞率", dl)
    sl = quarterly(load(con, "fred_themes", "DRTSCILM"))
    crow("融資基準を厳しくした銀行の割合（超）", sl, 0, "%")
    lev = load(con, "fred_themes", "NFCILEVERAGE").resample("ME").mean().dropna()
    crow("金融環境のレバレッジ部分（NFCI）", lev, 2, "")
    nb = monthly(load(con, "fred_themes", "LNFACBW027SBOG"))
    nb_txt = None
    if len(nb) > 24:
        y = (nb.iloc[-1] / nb.iloc[-13] - 1) * 100
        y3 = ((nb.iloc[-1] / nb.iloc[-37]) ** (1 / 3) - 1) * 100 if len(nb) > 37 else None
        nb_txt = (f"銀行のノンバンク向け融資は{nb.iloc[-1] / 1000:,.0f}億ドル（{ym(nb.index[-1])}）で、1年で{y:+.0f}%"
                  + (f"、過去3年は年{y3:+.0f}%で増えてきた。" if y3 is not None else "。")
                  + "プライベートクレジットの資金の一部は銀行からの借入で、問題が銀行に跳ね返る経路になる。")
    if len(eb):
        sigs.append(sig_item("社債の超過プレミアム（EBP）", eb, eb >= 0.5, f"{eb.iloc[-1]:+.2f}%pt", "0.5%pt以上", starts, "景気後退"))
    if len(dl) > 8:
        ch = dl.diff(4)
        dlm = (ch >= 0.3).where(ch.notna()).resample("ME").ffill()
        sigs.append(sig_item("企業向け融資の延滞率（1年の変化）", dl, dlm, f"{dl.iloc[-1]:.2f}%（1年で{ch.iloc[-1]:+.2f}pt）",
                             "1年で+0.3pt以上", starts, "景気後退"))
    if len(sl):
        slm = sl.resample("ME").ffill()
        sigs.append(sig_item("銀行の融資基準（SLOOS）", slm, slm >= 20, f"厳格化超 {sl.iloc[-1]:+.0f}%", "20%以上", starts, "景気後退"))
    sigs = [x for x in sigs if x]
    q_lab = ""
    if last_q is not None and len(last_q):
        q0, q1 = last_q["q"].min(), last_q["q"].max()
        q_lab = str(q1) if q0 == q1 else f"{q0}〜{q1}の直近回"
    # BDC のサイン（歴史が短いので実績は出さない）
    if last_q is not None and len(last_q):
        med = last_q["rq"].median()
        sigs.insert(0, {"name": "非上場BDCの解約請求（直近の中央値）", "value": f"{med:.1f}%（{len(last_q)}本）",
                        "rule": "5%以上（多くのファンドが四半期に応じる上限）", "on": bool(med >= 5), "asof": q_lab, "track": "2022年以降のみで実績なし"})
        fl = last_q["fl"].dropna()
        if len(fl):
            sigs.insert(1, {"name": "請求の全額に応じられないファンド", "value": f"{(fl < 99.5).sum()}本 / {len(fl)}本",
                            "rule": "半分以上が一部しか応じない（解約の行列）", "on": bool((fl < 99.5).mean() >= 0.5), "asof": q_lab,
                            "track": "2022年以降のみで実績なし"})
    if fvc_now:
        m = float(np.median(fvc_now))
        sigs.append({"name": "上場BDCの投資の時価÷原価（中央値）", "value": f"{m:.3f}倍", "rule": "0.97未満（評価損の積み上がり）",
                     "on": bool(m < 0.97), "asof": "", "track": f"2020年の最悪は中央値{np.median(fvc_2020):.3f}倍" if fvc_2020 else ""})
    if nav_y:
        m = float(np.median(nav_y))
        sigs.append({"name": "上場BDCの1口NAV（1年の変化の中央値）", "value": f"{m:+.1f}%", "rule": "−3%以下（損失が純資産を削る）",
                     "on": bool(m <= -3), "asof": "", "track": ""})
    lit = sum(1 for x in sigs if x["on"])

    kp = []
    if last_q is not None and len(last_q):
        kp.append(["解約請求（非上場BDC・直近）", f"中央値{last_q['rq'].median():.1f}%", f"最大{last_q['rq'].max():.1f}%・{len(last_q)}本・{q_lab}"])
        fl = last_q["fl"].dropna()
        if len(fl):
            kp.append(["請求に応じた割合", f"中央値{fl.median():.0f}%", f"全額に応じられないのは{(fl < 99.5).sum()}本/{len(fl)}本"])
    if fvc_now:
        kp.append(["上場BDCの時価÷原価", f"{np.median(fvc_now):.3f}倍", f"{len(fvc_now)}社の中央値・1倍割れ{sum(v < 1 for v in fvc_now)}社"
                   + (f"・2020年の最悪{np.median(fvc_2020):.3f}倍" if fvc_2020 else "")])
    if len(eb):
        kp.append(["社債の超過プレミアム", f"{eb.iloc[-1]:+.2f}%pt", f"{rank_txt(eb)}・0.5超で信用収縮のサイン"])
    kp.append(["点灯しているサイン", f"{lit} / {len(sigs)}", "下の一覧"])

    sections = [
        sec("いまの位置", "解約（出口）と、中身の傷み（評価損・借入）と、信用市場全体の3つに分けて測る。", {"t": "kpis", "items": kp}),
        sec("非上場BDCの解約", "富裕層向けの融資ファンド（非上場BDC）は四半期ごとに解約を受け付け、多くは発行済口数の5%までしか応じない。"
            "請求が5%を超えると「全額は戻らない」状態になる。SECの公開買付け報告から自動で読み取り。",
            {"t": "table", "cols": ["ファンド", "直近の締切", "解約請求", "応じた割合", "前回の請求", "1年前の請求", "1口NAV 1年の変化", "借入÷純資産"],
             "rows": nt_rows} if nt_rows else None,
            {"t": "table", "title": "四半期ごとの推移（報告のあったファンド）", "cols": ["四半期", "報告", "請求の中央値", "請求の最大", "全額に応じられない"],
             "rows": trend, "hl": [len(trend) - 1]} if trend else None) if nt_rows else
        sec("非上場BDCの解約", "BDCのデータ（sec_bdc）がまだ取得されていません。収集に加わると自動で表示されます。"),
        sec("中身の傷み（上場BDC）", "上場BDCは決算で投資の時価と原価を出す。時価÷原価が1を下回るほど評価損が積み上がっている。値の小さい順。",
            {"t": "table", "cols": ["会社", "時価÷原価", "1年の変化", "1口NAV 1年の変化", "借入÷純資産", "時点"], "rows": li_rows}) if li_rows else None,
        sec("信用市場全体と、過去の信用不安との比較", "プライベートクレジットの問題が信用市場全体に広がっているか。2008〜09年（金融危機）と2020年（コロナ）の最悪値と並べる。",
            {"t": "table", "cols": ["", "いま", "過去の中で", "2008〜09年の最悪", "2020年の最悪", "時点"], "rows": credit},
            {"t": "p", "text": nb_txt} if nb_txt else None),
        sec("サイン一覧", f"{len(sigs)}個中{lit}個が点灯。BDCのデータは2022年以降しかないので、BDCのサインは過去の実績を出していない。",
            {"t": "signals", "items": strip(sigs)},
            link_block(ids, [(("sec_bdc", "BCRED_tender_request_pct"), "BCREDの解約請求"), (("fed_ebp", "fed_ebp"), "EBP"),
                             (("fred_themes", "DRBLACBS"), "企業向け融資延滞率"), (("fred_themes", "LNFACBW027SBOG"), "ノンバンク向け融資")])),
    ]
    if not nt_rows and not li_rows and not credit:
        return None
    return {"q": "プライベートクレジットの解約殺到は、金融危機の入口なのか", "lit": f"サイン{len(sigs)}個中{lit}個点灯",
            "sections": [x for x in sections if x],
            "note": DISCLAIMER + " BDCの数字は SEC の決算（XBRL）と公開買付け報告。Cliffwater（インターバル・ファンド）とノンアクルーアル比率は定型の報告がなく入っていない。",
            "summary": {"rq_med": round(float(last_q["rq"].median()), 1) if last_q is not None and len(last_q) else None,
                        "n_funds": int(len(last_q)) if last_q is not None else 0,
                        "partial": int((last_q["fl"].dropna() < 99.5).sum()) if last_q is not None and len(last_q) else None,
                        "fvc": round(float(np.median(fvc_now)), 3) if fvc_now else None, "lit": lit, "n": len(sigs)}}


# ---------- 人口 ----------
def wpp(con, ind, cc="JPN") -> pd.Series:
    s = load(con, "un_wpp", ind, cc)
    s.index = s.index.year
    return s


def population(con, ids) -> dict | None:
    pop = wpp(con, "TPopulation1July") * 1000
    if len(pop) < 100:
        return None
    this = pd.Timestamp.today().year
    births_un = wpp(con, "Births") * 1000
    tfr_un = wpp(con, "TFR")
    b = load(con, "estat", "0003411561:00110", "JPN")
    b.index = b.index.year
    tfr = load(con, "estat", "0003411561:00300", "JPN")
    tfr.index = tfr.index.year
    deaths = load(con, "estat", "0003411561:00150", "JPN")
    deaths.index = deaths.index.year

    # 出生数：国連の推計と実績
    brow, b_p = [], None
    if len(b) > 10:
        for y in range(b.index[-1] - 5, b.index[-1] + 1):
            if y in b.index and y in births_un.index:
                brow.append([str(y), f"{b[y] / 1e4:.1f}万人", f"{births_un[y] / 1e4:.1f}万人", _f((b[y] / births_un[y] - 1) * 100, 1, "%", sign=True),
                             _f(tfr.get(y), 2), _f(tfr_un.get(y), 2)])
        y1 = b.index[-1]
        cagr = (b.iloc[-1] / b[y1 - 5]) ** (1 / 5) - 1
        proj = [[str(y), f"{b.iloc[-1] * (1 + cagr) ** (y - y1) / 1e4:.1f}万人", f"{births_un.get(y, np.nan) / 1e4:.1f}万人"] for y in (2030, 2035, 2040, 2050)]
        b_p = (f"国連の推計（中位）は、日本の出生数がこの先{births_un[y1 + 1] / 1e4:.0f}万人前後で下げ止まり、2040年に{births_un[2040] / 1e4:.0f}万人へ戻ると仮定している。"
               f"実際の{y1}年は{b.iloc[-1] / 1e4:.1f}万人で、すでに{(1 - b.iloc[-1] / births_un[y1]) * 100:.0f}%下回る。"
               f"過去5年の減り方（年{cagr * 100:.1f}%）が続くと、下の表のとおり推計との差は広がっていく。")
    else:
        proj = []

    # 将来の人口
    milestones = []
    for th in (1.2e8, 1.1e8, 1e8, 9e7, 8e7, 7e7):
        x = pop[(pop.index > 2008) & (pop < th)]
        if len(x) and pop[pop.index <= this].iloc[-1] >= th:
            milestones.append([f"{th / 1e8:.1f}億人を割る" if th >= 1e8 else f"{th / 1e4:,.0f}万人を割る", f"{x.index[0]}年", f"あと{x.index[0] - this}年"])
    now_pop = pop[pop.index <= this].iloc[-1]
    fut = []
    for y in (2030, 2050, 2070, 2100):
        if y in pop.index:
            fut.append([f"{y}年", f"{pop[y] / 1e8:.2f}億人", _f((pop[y] / now_pop - 1) * 100, 0, "%", sign=True)])
    ssp = []
    for k, name in (("SSP1", "持続可能"), ("SSP2", "中道"), ("SSP3", "分断"), ("SSP4", "格差"), ("SSP5", "高成長")):
        s = load(con, "ipcc_ssp", f"{k}_pop", "JPN")
        o = load(con, "ipcc_ssp", f"{k}_odr", "JPN")
        if len(s):
            s.index = s.index.year
            o.index = o.index.year
            ssp.append([f"{k}（{name}）", _f(s.get(2050, np.nan) / 1e5, 2, "億人"), _f(s.get(2100, np.nan) / 1e5, 2, "億人"),
                        _f(o.get(2050), 2)])

    # 世界と比べる
    df = pd.read_sql("select country_code cc, date, value from observations where source='un_wpp' and indicator in ('TPopulation1July') "
                     "and date in (?, ?)", con, params=[str(this), "2050"])
    tf = pd.read_sql("select country_code cc, value from observations where source='un_wpp' and indicator='TFR' and date=?", con, params=[str(this)])
    names = dict(con.execute("select country_code, max(country_name) from observations where source='un_wpp' group by country_code").fetchall())
    import json as _json
    from pathlib import Path as _P
    ja = _json.loads((_P(__file__).resolve().parent / "countries_ja.json").read_text(encoding="utf-8"))
    world = []
    if not df.empty:
        w = df.dropna(subset=["cc"]).pivot_table(index="cc", columns="date", values="value", aggfunc="last").dropna()
        w = w[w.index.str.fullmatch(r"[A-Z]{3}") & w.index.isin(list(ja))]
        w = w[w[str(this)] >= 10000]  # 1,000万人以上
        w["chg"] = (w["2050"] / w[str(this)] - 1) * 100
        tfm = tf.set_index("cc")["value"]
        for cc, r in w.sort_values("chg").head(10).iterrows():
            world.append([ja.get(cc, names.get(cc, cc)), f"{r[str(this)] / 1e5:.2f}億人", _f(r['chg'], 0, "%", sign=True), _f(tfm.get(cc), 2)])
        jp_rank = int((w["chg"] < w.loc["JPN", "chg"]).sum()) + 1 if "JPN" in w.index else None
        world_p = (f"人口1,000万人以上の{len(w)}か国で、{this}〜2050年の減り方は日本が{jp_rank}番目に大きい。" if jp_rank else None)
    else:
        world_p = None
    peaks = []
    for cc in ("JPN", "KOR", "CHN", "ITA", "DEU", "THA", "USA", "IND", "WLD"):
        s = wpp(con, "TPopulation1July", "World" if cc == "WLD" else cc)
        if len(s) < 100:
            continue
        pk = int(s.idxmax())
        peaks.append([ja.get(cc, "世界" if cc == "WLD" else cc), f"{pk}年" + ("（過ぎた）" if pk <= this else ""), f"{s.max() / 1e5:.2f}億人",
                      _f((s.get(2100, np.nan) / s.max() - 1) * 100, 0, "%", sign=True)])

    # 地方：市区町村の将来推計（社人研 令和5年推計）
    muni = pd.read_sql("select country_code cc, country_name n, indicator i, date, value from observations "
                       "where source='jp_municipal_projection' and date in ('2020-10-01', '2050-10-01')", con)
    local, worst, local_p = [], [], None
    if not muni.empty:
        muni = muni[~muni["cc"].str.endswith("000") & ~muni["n"].str.contains(r"市.+区$")]
        pv = muni.pivot_table(index=["cc", "n"], columns=["i", "date"], values="value")
        p20, p50 = pv[("jp_pop_total", "2020-10-01")], pv[("jp_pop_total", "2050-10-01")]
        chg = (p50 / p20 - 1) * 100
        women = pv[("jp_women_20_39_chg_pct", "2050-10-01")]
        old = pv[("jp_pop_65plus_pct", "2050-10-01")]
        n = len(chg.dropna())
        local = [["市区町村の数（政令市は市全体で1つ）", f"{n}"],
                 ["2050年に人口が2020年より減る", f"{(chg < 0).sum()}（{(chg < 0).mean() * 100:.0f}%）"],
                 ["3割以上減る", f"{(chg <= -30).sum()}（{(chg <= -30).mean() * 100:.0f}%）"],
                 ["半分以下になる", f"{(chg <= -50).sum()}（{(chg <= -50).mean() * 100:.0f}%）"],
                 ["20〜39歳の女性が半分以下（消滅可能性の基準）", f"{(women <= -50).sum()}（{(women <= -50).mean() * 100:.0f}%）"],
                 ["65歳以上が人口の半分を超える", f"{(old >= 50).sum()}（{(old >= 50).mean() * 100:.0f}%）"]]
        for (cc, nm), v in chg.sort_values().head(10).items():
            worst.append([nm, f"{p20[(cc, nm)]:,.0f}人", f"{p50[(cc, nm)]:,.0f}人", _f(v, 0, "%", sign=True), _f(old.get((cc, nm)), 0, "%")])
        tot20, tot50 = p20.sum(), p50.sum()
        local_p = f"全国では2020→2050年に{(tot50 / tot20 - 1) * 100:+.0f}%。人口が増えるのは{(chg > 0).sum()}市区町村だけ。"

    # いまの位置
    kp = [["日本の人口（国連推計）", f"{now_pop / 1e8:.2f}億人", f"{this}年・ピークの{pop.idxmax()}年から{(now_pop / pop.max() - 1) * 100:+.1f}%"]]
    if len(b):
        kp.append(["出生数", f"{b.iloc[-1] / 1e4:.1f}万人", f"{b.index[-1]}年・前年比{(b.iloc[-1] / b.iloc[-2] - 1) * 100:+.1f}%・"
                   f"ピーク{b.max() / 1e4:.0f}万人（{b.idxmax()}年）"])
    if len(tfr):
        kp.append(["合計特殊出生率", _f(tfr.iloc[-1], 2), f"{tfr.index[-1]}年・人口が保たれる水準は約2.07"])
    if len(deaths) and len(b):
        y = min(deaths.index[-1], b.index[-1])
        kp.append(["自然減（死亡−出生）", f"{(deaths[y] - b[y]) / 1e4:.0f}万人", f"{y}年・政令市1つ分ほどの人口が1年で減る"])
    med = wpp(con, "MedianAgePop")
    if len(med):
        kp.append(["年齢の中央値", f"{med.get(this, np.nan):.1f}歳", f"2050年は{med.get(2050, np.nan):.1f}歳（国連推計）"])

    sections = [
        sec("いまの位置", "国連の世界人口推計（2024年版、中位）と、厚生労働省の人口動態統計（e-Stat）。", {"t": "kpis", "items": kp}),
        sec("出生数は推計より速く減っている", "将来の人口を決める出生数を、国連の推計と実績で比べる。",
            {"t": "table", "cols": ["年", "実績", "国連の推計", "推計との差", "出生率（実績）", "出生率（国連）"], "rows": brow},
            {"t": "p", "text": b_p} if b_p else None,
            {"t": "table", "title": "減り方が続いた場合と国連の推計", "cols": ["年", "過去5年のペースが続くと", "国連の推計"], "rows": proj} if proj else None) if brow else None,
        sec("この先の人口", "国連推計（中位）の節目と、IPCCの5つの社会シナリオ（SSP）。SSPの人口は移民や教育の前提が違う。",
            {"t": "table", "title": "節目の年（国連推計・中位）", "cols": ["節目", "年", ""], "rows": milestones} if milestones else None,
            {"t": "table", "cols": ["年", "人口（国連・中位）", f"{this}年から"], "rows": fut},
            {"t": "table", "title": "シナリオ別（IPCC SSP）", "cols": ["シナリオ", "2050年", "2100年", "2050年の高齢者÷現役（65歳以上÷15〜64歳）"], "rows": ssp} if ssp else None,
            {"t": "p", "text": "国連の推計は出生数の下げ止まりを前提にしているので、上の出生数の差がこのまま続けば、節目はここより早く来る。"} if b_p else None),
        sec("世界と比べる", f"{this}〜2050年に人口が最も減る国（人口1,000万人以上）と、主な国の人口のピーク。",
            {"t": "table", "cols": ["国", f"{this}年の人口", "2050年までの増減", "出生率"], "rows": world} if world else None,
            {"t": "p", "text": world_p} if world_p else None,
            {"t": "table", "title": "人口のピーク", "cols": ["", "ピークの年", "ピークの人口", "2100年はピークから"], "rows": peaks} if peaks else None),
        sec("地方はどうなるか", "国立社会保障・人口問題研究所の市区町村別推計（令和5年推計、2020→2050年）。",
            {"t": "table", "cols": ["", "数"], "rows": local} if local else None,
            {"t": "p", "text": local_p} if local_p else None,
            {"t": "table", "title": "減り方が大きい市区町村", "cols": ["市区町村", "2020年", "2050年", "増減", "2050年の65歳以上"], "rows": worst} if worst else None,
            link_block(ids, [(("jp_municipal_projection", "jp_pop_total"), "市区町村の将来人口"),
                             (("jp_municipal_projection", "jp_women_20_39_chg_pct"), "20〜39歳女性の増減")])) if local else None,
    ]
    return {"q": "日本の人口はこの先どうなるのか", "lit": "", "sections": [x for x in sections if x],
            "note": "国連の推計は2024年版（中位）。出生数・出生率の実績は人口動態統計（確定数）。推計は前提しだいで大きく変わる。",
            "summary": {"births": int(b.iloc[-1]) if len(b) else None, "births_year": int(b.index[-1]) if len(b) else None,
                        "births_un": int(births_un[b.index[-1]]) if len(b) and b.index[-1] in births_un.index else None,
                        "cagr": round(float(cagr * 100), 1) if len(b) > 10 else None,
                        "b2040": int(b.iloc[-1] * (1 + cagr) ** (2040 - b.index[-1])) if len(b) > 10 else None,
                        "un2040": int(births_un.get(2040, 0))}}


def build(con, ids, hyperscalers) -> dict:
    out = {}
    for key, f in (("recession", lambda: recession(con, ids)), ("sp500", lambda: sp500(con, ids)), ("ai", lambda: ai(con, ids, hyperscalers)),
                   ("private_credit", lambda: private_credit(con, ids)), ("population", lambda: population(con, ids))):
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
