"""独自のリセッション確率（複数サインのプロビット）と、当時のデータだけで予測し直す過去検証。

問い: 「今後12か月以内に米国の景気後退が始まる確率は？」それは過去にどれだけ当たったか？

2つのモデル（どちらもプロビット。numpyのニュートン法で、依存を増やさない）
  先行モデル「今後12か月以内に始まる確率」
    目的変数: 月 t の翌月〜12か月後のどこかで景気後退（NBER、FREDのUSREC）が始まれば1。景気後退中の月は除く。
    説明変数: spread 長短金利差 10年−3か月（GS10−TB3MS、月平均）、ebp 社債の超過プレミアム（FRB、1か月前）。
    組み合わせは先行研究（Favara, Gilchrist, Lewis, Zakrajšek 2016）に合わせて事前に決めた（当てはまりで選ぶと過去に甘くなる）。
  足元モデル「もう始まっている確率」
    目的変数: 月 t が景気後退中なら1。
    説明変数: claims 失業保険申請（月平均）の1年の最低からの上昇率、
              payroll 雇用者数の3か月の伸び（年率、初回発表値、1か月前）。コロナ期の極端な値に引っ張られないよう上下を切る。
  どちらも「月 t の月末に手に入るもの」だけを使う。

過去検証（疑似リアルタイム）
  1985年以降の各月 t で、そのとき結果が分かっていたデータ（t−12か月までの観測）だけで推定し直し、t の確率を出す。
  労働データは「初回発表値」（extras/alfred_first）があればそれを使う。無ければ現在の値（改定後）で代用し、その旨を出す。
  比べる相手: 同じ方法で推定し直した「長短金利差だけ」のモデル（NY連銀型）と、単純な平均（その時点までの平均確率を毎月出す）。
  注意: NBERの景気後退の判定は1年ほど遅れて発表されるが、ここでは12か月で分かったとみなす（やや甘い）。
        EBPは後から再推計されるため、厳密な「当時の値」ではない。

見直し（2026-12-24）で足したもの
  幅: 景気循環（景気後退の終わりから次の終わりまで）を単位に選び直して推定をやり直し、いまの確率の80%幅を出す。
      景気後退は8〜9回しかないので、1点の数字（例 9%）だけを出すと確かさを過大に見せる。
  今月ここまで: モデルの確率は月平均の金利が出そろう翌月まで動かない。日次の金利差（T10Y3M）の今月平均で先に計算する。
  確率帯ごとの実績: 過去検証で「○%台」と出した月のうち、実際に12か月以内に始まった割合。高い確率ほど出しすぎる癖を見る。

python collector/recession_model.py --db data/future_data.sqlite で結果をそのまま表示できる。
"""
from __future__ import annotations

import argparse
import math
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from insights import load, monthly  # noqa: E402

H = 12            # 何か月先までに始まるか
START_OOS = "1985-01-31"
LEAD = ["spread", "ebp"]
NOW = ["claims", "payroll"]
CLIP = {"payroll": (-10, 10), "claims": (0, 100), "sahm": (-1, 3)}
LABELS = {"spread": "長短金利差（10年−3か月）", "ebp": "社債の超過プレミアム（EBP）", "sahm": "サーム・ルール",
          "claims": "失業保険申請（1年の最低からの上昇率）", "payroll": "雇用者数の伸び（3か月・年率）"}
UNITS = {"spread": "%", "ebp": "%pt", "sahm": "", "claims": "%", "payroll": "%"}
# 「この値が1単位動くと」の説明に使う、分かりやすい幅
STEP = {"spread": 1.0, "ebp": 0.5, "sahm": 0.3, "claims": 10.0, "payroll": 1.0}
# 景気後退が12か月以内に来なかったのに確率が上がりやすかった時期（2006年は来たが早すぎた）
BANDS = [0, 0.05, 0.10, 0.20, 0.50, 1.0001]   # 確率帯ごとの実績を数える区切り
N_BOOT = 500
FALSE_ALARMS = [("1998年（LTCM危機）", "1998-06", "1999-06"), ("2006年（早すぎた逆イールド）", "2006-06", "2006-12"),
                ("2022〜24年（長い逆イールド）", "2022-07", "2024-12")]


# ---------------------------------------------------------------- 数学
def _cdf(x):
    return 0.5 * (1 + np.vectorize(math.erf)(np.asarray(x, float) / math.sqrt(2)))


def _pdf(x):
    return np.exp(-0.5 * np.asarray(x, float) ** 2) / math.sqrt(2 * math.pi)


def probit(X: np.ndarray, y: np.ndarray, iters: int = 50) -> np.ndarray:
    """最尤推定（ニュートン法）。X は定数項込み。完全分離に近いときに発散しないよう弱いリッジを入れる。"""
    b = np.zeros(X.shape[1])
    lam = 1e-3
    for _ in range(iters):
        xb = X @ b
        p = np.clip(_cdf(xb), 1e-10, 1 - 1e-10)
        f = _pdf(xb)
        w = f / (p * (1 - p))
        g = X.T @ (w * (y - p)) - lam * b
        Hm = -(X.T * (f * w)) @ X - lam * np.eye(len(b))
        step = np.linalg.solve(Hm, g)
        b = b - step
        if np.max(np.abs(step)) < 1e-8:
            break
    return b


def auc(y, p) -> float:
    y, p = np.asarray(y), np.asarray(p)
    pos, neg = p[y == 1], p[y == 0]
    if not len(pos) or not len(neg):
        return float("nan")
    r = pd.Series(np.r_[pos, neg]).rank().to_numpy()
    return float((r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


# ---------------------------------------------------------------- データ
def _m(s: pd.Series) -> pd.Series:
    return monthly(s) if len(s) else s


def features(con, vintage: str = "first") -> tuple[pd.DataFrame, dict]:
    """vintage="first": 労働データは発表時点の数字（あれば）。"current": 改定後の現在の値（比較用）。"""
    info = {}
    gs, tb = _m(load(con, "fred_themes", "GS10")), _m(load(con, "fred_themes", "TB3MS"))
    spread = gs - tb
    ebp = _m(load(con, "fed_ebp", "fed_ebp")).shift(1, freq="ME")  # 翌月に使う（索引も1か月先へ伸ばす）
    sahm = _m(load(con, "fred_themes", "SAHMREALTIME")).shift(1, freq="ME")

    ic_cur = load(con, "fred_themes", "ICSA")
    ic_first = load(con, "alfred_first", "ICSA")
    if vintage == "first" and len(ic_first):
        ic = ic_first.combine_first(ic_cur)  # 初回発表値が無い古い時期だけ現在の値
        info["claims"] = f"初回発表値（{ic_first.index[0].year}年以降。それより前は現在の値）"
    else:
        ic, info["claims"] = ic_cur, "現在の値（改定後）"
    icm = ic.resample("ME").mean().dropna()
    claims = (icm / icm.rolling(12).min() - 1) * 100

    cur = _m(load(con, "fred_themes", "PAYEMS"))
    g_cur = ((cur / cur.shift(3)) ** 4 - 1) * 100
    rt = _m(load(con, "alfred_first", "PAYEMS_rt_g3"))
    if vintage == "first" and len(rt):
        payroll = rt.combine_first(g_cur)  # 発表時点の数字が無い古い時期だけ現在の値
        info["payroll"] = f"発表時点の数字（{rt.index[0].year}年以降。それより前は現在の値）"
    else:
        payroll = g_cur
        info["payroll"] = "現在の値（改定後）"
    payroll = payroll.shift(1, freq="ME")
    payroll, claims, sahm = (x.clip(*CLIP[k]) for k, x in (("payroll", payroll), ("claims", claims), ("sahm", sahm)))

    rec = _m(load(con, "fred", "USREC"))
    df = pd.DataFrame({"spread": spread, "ebp": ebp, "sahm": sahm, "claims": claims, "payroll": payroll, "rec": rec})
    r = df["rec"]
    start = (r.diff() == 1).astype(float).where(r.notna())
    # y_t: t+1〜t+H のどこかで景気後退が始まる。H か月先の結果がまだ分からない月は NaN
    fut = np.column_stack([start.shift(-k).to_numpy() for k in range(1, H + 1)])
    known = ~np.isnan(fut).any(axis=1)
    df["y"] = np.where(known, np.nan_to_num(fut).max(axis=1), np.nan)
    df["start"] = start.fillna(0).astype(bool)
    df["now"] = df["rec"]
    df = df[df.index >= "1968-01-31"]  # 失業保険申請の始まり（1967年）以降
    return df, info


# ---------------------------------------------------------------- 推定と検証
def _train(df, cols, target, t_end):
    tr = df[df.index <= t_end]
    if target == "y":
        tr = tr[tr.rec == 0]
    return tr.dropna(subset=cols + [target])


def fit_predict(df: pd.DataFrame, cols: list[str], t_end, t_pred, target: str = "y") -> tuple[np.ndarray, float]:
    tr = _train(df, cols, target, t_end)
    b = probit(np.c_[np.ones(len(tr)), tr[cols].to_numpy()], tr[target].to_numpy())
    x = df.loc[t_pred, cols]
    if x.isna().any():
        return b, float("nan")
    return b, float(_cdf(b[0] + x.to_numpy() @ b[1:]))


def backtest(df: pd.DataFrame, cols: list[str], target: str = "y") -> pd.Series:
    """各月 t で、t−12か月までに結果が分かっていた観測だけで推定し直して t の確率を出す。"""
    out = {}
    for t in df.index[df.index >= pd.Timestamp(START_OOS)]:
        if (target == "y" and df.at[t, "rec"] == 1) or df.loc[t, cols].isna().any():
            continue
        out[t] = fit_predict(df, cols, t - pd.DateOffset(months=H), t, target)[1]
    return pd.Series(out, dtype=float)


def evaluate(df: pd.DataFrame, p: pd.Series, target: str = "y", until=None) -> dict:
    d = pd.DataFrame({"p": p, "y": df[target]}).dropna()
    if until is not None:
        d = d[d.index <= pd.Timestamp(until)]
    hist = df[target].where(df.rec == 0) if target == "y" else df[target]
    # 単純な平均: その時点で結果が分かっていた月の平均確率
    base = hist.expanding().mean().shift(H).reindex(d.index).bfill()
    brier = float(((d.p - d.y) ** 2).mean())
    brier0 = float(((base - d.y) ** 2).mean())
    return {"auc": auc(d.y, d.p), "brier": brier, "brier0": brier0, "skill": 1 - brier / brier0, "n": len(d)}


def lead_before(df: pd.DataFrame, ps: dict[str, pd.Series]) -> list[dict]:
    """先行モデル: 各景気後退の12・6・3か月前の確率と、直前12か月の最大。"""
    rows = []
    for e in df.index[df["start"]]:
        if e < pd.Timestamp(START_OOS) + pd.DateOffset(months=H):
            continue
        r = {"start": e}
        for name, p in ps.items():
            for k in (12, 6, 3):
                t = e - pd.DateOffset(months=k) + pd.offsets.MonthEnd(0)
                r[(name, k)] = p.get(t, np.nan)
            w = p[(p.index > e - pd.DateOffset(months=H + 1)) & (p.index < e)]
            r[(name, "max")] = w.max() if len(w) else np.nan
        rows.append(r)
    return rows


def false_alarms(ps: dict[str, pd.Series]) -> list[dict]:
    rows = []
    for name, a, b in FALSE_ALARMS:
        r = {"name": name, "span": f"{a[:4]}年{int(a[5:])}月〜{b[:4]}年{int(b[5:])}月"}
        for k, p in ps.items():
            w = p[(p.index >= pd.Timestamp(a)) & (p.index <= pd.Timestamp(b) + pd.offsets.MonthEnd(0))]
            r[k] = w.max() if len(w) else np.nan
            r[(k, "n50")] = int((w >= 0.5).sum())
        rows.append(r)
    return rows


def now_detect(df: pd.DataFrame, p: pd.Series, thr: float = 0.5) -> tuple[list[dict], dict]:
    """足元モデル: 景気後退の始まりから何か月で確率が50%を超えたか。景気後退でない月に50%を超えた月数。"""
    rows = []
    for e in df.index[df["start"]]:
        if e < pd.Timestamp(START_OOS) + pd.DateOffset(months=6):
            continue
        w = p[(p.index >= e - pd.DateOffset(months=6)) & (p.index <= e + pd.DateOffset(months=18))]
        hit = w[w >= thr]
        lag = (hit.index[0].to_period("M") - e.to_period("M")).n if len(hit) else None
        rows.append({"start": e, "lag": lag, "max": w.max() if len(w) else np.nan})
    rec = df["rec"].reindex(p.index)
    off = p[rec == 0]
    # 景気後退が終わった直後（6か月以内）は「終わったのに気づくのが遅れた」もので、性質が違うので分けて数える
    ended = df["rec"].diff().eq(-1)
    near_end = pd.Series(False, index=off.index)
    for t in df.index[ended]:
        near_end |= (off.index >= t) & (off.index <= t + pd.DateOffset(months=6))
    fa = off[(off >= thr) & ~near_end]
    return rows, {"false_months": int(len(fa)), "false_years": sorted(set(fa.index.year)),
                  "late_end_months": int(((off >= thr) & near_end).sum())}


def interval(df: pd.DataFrame, cols: list[str], xs: list[np.ndarray], t_end, n: int = N_BOOT) -> list[tuple[float, float]]:
    """いまの確率の80%幅。景気循環を単位に、同じ数だけ重複ありで選び直して推定し直す（月単位で選ぶと幅を狭く見せてしまう）。"""
    tr = _train(df, cols, "y", t_end)
    cyc = (df["rec"].diff() == -1).cumsum().reindex(tr.index)
    groups = [g for _, g in tr.groupby(cyc)]
    rng = np.random.default_rng(0)   # 毎日同じ幅が出るように固定
    res = []
    for _ in range(n):
        s = pd.concat([groups[i] for i in rng.integers(0, len(groups), len(groups))])
        if s["y"].sum() == 0:
            continue
        try:
            b = probit(np.c_[np.ones(len(s)), s[cols].to_numpy()], s["y"].to_numpy())
        except np.linalg.LinAlgError:
            continue
        res.append([float(_cdf(b[0] + x @ b[1:])) for x in xs])
    if len(res) < n // 2:
        return [(float("nan"), float("nan"))] * len(xs)
    q = np.nanpercentile(np.array(res), [10, 90], axis=0)
    return [(float(q[0, i]), float(q[1, i])) for i in range(len(xs))]


def latest_inputs(con, df: pd.DataFrame, t_last) -> dict | None:
    """t_last（月平均が出そろった最後の月）より後の、今月ここまでの値。
    金利差は日次の T10Y3M（3か月物が債券換算）の今月平均に、モデルが使う GS10−TB3MS との差（直近12か月の平均）を足してそろえる。
    社債の超過プレミアムは、発表済みの最新の月の値。"""
    d = load(con, "fred_themes", "T10Y3M")
    if not len(d):
        return None
    cur = d[d.index > t_last]
    if not len(cur):
        return None
    cur = cur[cur.index.to_period("M") == cur.index[-1].to_period("M")]
    gap = (df["spread"] - d.resample("ME").mean()).dropna()
    gap = gap[gap.index <= t_last].tail(12)
    if len(gap) < 6:
        return None
    out = {"t": cur.index[-1], "days": int(len(cur)), "spread": float(cur.mean() + gap.mean())}
    ebp = _m(load(con, "fed_ebp", "fed_ebp"))
    if len(ebp):
        out["ebp"], out["ebp_t"] = float(ebp.iloc[-1]), ebp.index[-1]
    return out


def calibration(df: pd.DataFrame, p: pd.Series, until=None) -> list[dict]:
    """過去検証で出した確率を帯に分け、その月から12か月以内に実際に始まった割合を数える。"""
    d = pd.DataFrame({"p": p, "y": df["y"]}).dropna()
    if until is not None:
        d = d[d.index <= pd.Timestamp(until)]
    rows = []
    for a, b in zip(BANDS[:-1], BANDS[1:]):
        w = d[(d.p >= a) & (d.p < b)]
        rows.append({"lo": a, "hi": min(b, 1.0), "n": int(len(w)), "freq": float(w.y.mean()) if len(w) else float("nan"),
                     "mean": float(w.p.mean()) if len(w) else float("nan")})
    return rows


def sensitivity(b, cols, x_now, p_now) -> list[tuple[str, float, float]]:
    out = []
    for i, c in enumerate(cols):
        x2 = x_now.copy()
        d = STEP[c] * (1 if b[i + 1] > 0 else -1)
        x2[i] += d
        out.append((c, d, float(_cdf(b[0] + x2 @ b[1:])) - p_now))
    return out


def run(con) -> dict | None:
    df, info = features(con)
    if df["spread"].notna().sum() < 240 or df["y"].notna().sum() < 240:
        return None
    lead_cols = [c for c in LEAD if df[c].notna().sum() > 120]
    now_cols = [c for c in NOW if df[c].notna().sum() > 120]
    t_y, t_now_end = df["y"].dropna().index[-1], df["now"].dropna().index[-1]
    out = {"df": df, "info": info, "lead_cols": lead_cols, "now_cols": now_cols}

    ps = {"lead": backtest(df, lead_cols), "spread": backtest(df, ["spread"])}
    out["ps"] = ps
    out["ev"] = {k: evaluate(df, p) for k, p in ps.items()}
    out["ev_pre22"] = {k: evaluate(df, p, until="2021-12-31") for k, p in ps.items()}
    out["before"] = lead_before(df, ps)
    out["false"] = false_alarms(ps)
    t1 = df[lead_cols].dropna().index[-1]
    b, p = fit_predict(df, lead_cols, t_y, t1)
    out["lead_now"] = {"t": t1, "p": p, "b": b, "sens": sensitivity(b, lead_cols, df.loc[t1, lead_cols].to_numpy(float), p),
                       "x": df.loc[t1, lead_cols].to_dict()}
    t2 = df["spread"].dropna().index[-1]
    out["spread_now"] = {"t": t2, "p": fit_predict(df, ["spread"], t_y, t2)[1]}
    out["rate"] = float(df.loc[df.rec == 0, "y"].mean())

    # 幅・今月ここまで・確率帯ごとの実績（どれかが落ちても本体の数字は出す）
    try:
        x1 = df.loc[t1, lead_cols].to_numpy(float)
        xs_lead, xs_sp = [x1], [df.loc[[t2], ["spread"]].to_numpy(float)[0]]
        lt = latest_inputs(con, df, max(t1, t2))
        if lt:
            xl = np.array([lt["spread"] if c == "spread" else lt.get("ebp", df.at[t1, c]) for c in lead_cols], float)
            lt["p"] = float(_cdf(b[0] + xl @ b[1:]))
            bs = fit_predict(df, ["spread"], t_y, t2)[0]
            lt["p_spread"] = float(_cdf(bs[0] + lt["spread"] * bs[1]))
            xs_lead.append(xl)
            xs_sp.append(np.array([lt["spread"]]))
            out["latest"] = lt
        il, isp = interval(df, lead_cols, xs_lead, t_y), interval(df, ["spread"], xs_sp, t_y)
        out["lead_now"]["band"], out["spread_now"]["band"] = il[0], isp[0]
        if lt:
            lt["band"], lt["band_spread"] = il[1], isp[1]
        out["calib"] = {k: calibration(df, p) for k, p in ps.items()}
    except Exception as e:  # noqa: BLE001
        print(f"   !! 幅・今月ここまでの計算: {e}")

    if now_cols:
        pn = backtest(df, now_cols, "now")
        out["pn"] = pn
        out["ev_now"] = evaluate(df, pn, "now")
        out["detect"], out["detect_fa"] = now_detect(df, pn)
        if "初回" in info["claims"] or "発表時点" in info["payroll"]:
            dc, _ = features(con, "current")
            pc = backtest(dc, now_cols, "now")
            out["ev_now_current"] = evaluate(dc, pc, "now")
            out["detect_current"], _ = now_detect(dc, pc)
        t3 = df[now_cols].dropna().index[-1]
        b3, p3 = fit_predict(df, now_cols, t_now_end, t3, "now")
        out["now_now"] = {"t": t3, "p": p3, "b": b3, "x": df.loc[t3, now_cols].to_dict(),
                          "sens": sensitivity(b3, now_cols, df.loc[t3, now_cols].to_numpy(float), p3)}
    return out


def report(r: dict) -> str:
    L = []
    ln = r["lead_now"]
    L.append(f"[先行] {ln['t']:%Y-%m}時点 今後12か月に始まる確率 {ln['p']*100:.1f}%（金利差だけ {r['spread_now']['p']*100:.1f}%、平均 {r['rate']*100:.1f}%）")
    L.append("  係数: " + ", ".join(f"{c}={v:+.3f}" for c, v in zip(["const"] + r["lead_cols"], ln["b"])) + "  値: " + str({k: round(v, 2) for k, v in ln["x"].items()}))
    if "band" in ln:
        L.append(f"  80%幅: 金利差＋社債 {ln['band'][0]*100:.0f}〜{ln['band'][1]*100:.0f}%、金利差だけ {r['spread_now']['band'][0]*100:.0f}〜{r['spread_now']['band'][1]*100:.0f}%")
    if "latest" in r:
        lt = r["latest"]
        L.append(f"  今月ここまで（{lt['t']:%Y-%m-%d}、{lt['days']}営業日）: 金利差 {lt['spread']:+.2f}%、社債 {lt.get('ebp', float('nan')):+.2f} → "
                 f"{lt['p']*100:.1f}%（幅 {lt['band'][0]*100:.0f}〜{lt['band'][1]*100:.0f}%）、金利差だけ {lt['p_spread']*100:.1f}%"
                 f"（幅 {lt['band_spread'][0]*100:.0f}〜{lt['band_spread'][1]*100:.0f}%）")
    for k, rows in r.get("calib", {}).items():
        L.append(f"  確率帯ごとの実績[{k}] " + " | ".join(f"{x['lo']*100:.0f}〜{x['hi']*100:.0f}%: {x['n']}か月中 {x['freq']*100:.0f}%" for x in rows if x["n"]))
    L.append("  感応度: " + ", ".join(f"{c} {d:+g}→{x*100:+.1f}pt" for c, d, x in ln["sens"]))
    for tag, ev in (("全期間", r["ev"]), ("2021年まで", r["ev_pre22"])):
        for k, e in ev.items():
            L.append(f"  検証{tag}[{k}] AUC={e['auc']:.3f} Brier={e['brier']:.4f}（平均 {e['brier0']:.4f}、改善 {e['skill']*100:+.0f}%） n={e['n']}")
    for row in r["before"]:
        L.append(f"  {row['start']:%Y-%m}: " + " | ".join(f"{k} " + " ".join(f"{row[(k, m)]*100:.0f}" for m in (12, 6, 3, "max")) for k in r["ps"]))
    for row in r["false"]:
        L.append(f"  空振り {row['name']}: " + " ".join(f"{k}={row[k]*100:.0f}%（50%超{row[(k, 'n50')]}か月）" for k in r["ps"]))
    if "now_now" in r:
        nn = r["now_now"]
        L.append(f"[足元] {nn['t']:%Y-%m}時点 もう始まっている確率 {nn['p']*100:.1f}%  値: " + str({k: round(v, 2) for k, v in nn["x"].items()}))
        L.append("  係数: " + ", ".join(f"{c}={v:+.3f}" for c, v in zip(["const"] + r["now_cols"], nn["b"])))
        e = r["ev_now"]
        L.append(f"  検証 AUC={e['auc']:.3f} Brier={e['brier']:.4f}（平均 {e['brier0']:.4f}、改善 {e['skill']*100:+.0f}%）")
        for row in r["detect"]:
            L.append(f"  {row['start']:%Y-%m}: 50%超えまで {row['lag']}か月 最大 {row['max']*100:.0f}%")
        L.append(f"  空振り: {r['detect_fa']}")
        if "ev_now_current" in r:
            e = r["ev_now_current"]
            L.append(f"  改定後の数字で検証すると AUC={e['auc']:.3f} Brier={e['brier']:.4f} 50%超えまで " + ", ".join(f"{x['start']:%Y-%m}:{x['lag']}" for x in r["detect_current"]))
        L.append("  感応度: " + ", ".join(f"{c} {d:+g}→{x*100:+.1f}pt" for c, d, x in nn["sens"]))
    L.append("データ: " + ", ".join(f"{k}={v}" for k, v in r["info"].items()))
    return "\n".join(L)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(Path(__file__).resolve().parent.parent / "data" / "future_data.sqlite"))
    a = ap.parse_args()
    res = run(sqlite3.connect(a.db))
    print(report(res) if res else "データ不足")
