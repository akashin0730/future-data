"""AIバブルの見極め用: 主要AI関連企業の四半期財務（米SEC EDGAR、パブリックドメイン）。

四半期フロー: 設備投資(capex)・営業CF・売上・営業利益・純利益・減価償却・研究開発費
期末残高: 長期債務・現金・未開始リース（"NotYetCommenced"を含むタグを自動検出。会社独自タグも拾う）
派生: capex÷営業CF（1を超えると投資を借入や手元資金で賄っている）、capex÷売上
キャッシュフローは年初来累計で報告されるため、差分を取って四半期値にしています。
SECの方針で User-Agent に連絡先が必要: 環境変数 SEC_USER_AGENT に「名前 メールアドレス」。
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from ._common import save, sec_companyfacts

SOURCE = "sec_ai_capex"
COMPANIES = {  # ticker: (CIK, 名前)
    "MSFT": (789019, "Microsoft"), "GOOGL": (1652044, "Alphabet"), "AMZN": (1018724, "Amazon"),
    "META": (1326801, "Meta"), "ORCL": (1341439, "Oracle"), "NVDA": (1045810, "NVIDIA"),
    "AVGO": (1730168, "Broadcom"), "AMD": (2488, "AMD"), "AAPL": (320193, "Apple"),
    "TSLA": (1318605, "Tesla"), "PLTR": (1321655, "Palantir"), "MU": (723125, "Micron"),
    "INTC": (50863, "Intel"), "QCOM": (804328, "Qualcomm"), "CRM": (1108524, "Salesforce"),
    "CRWV": (1769628, "CoreWeave"), "SMCI": (1375365, "Super Micro"), "ANET": (1596532, "Arista"),
    "DELL": (1571996, "Dell"), "VRT": (1674101, "Vertiv"),
}
FLOWS = {
    "capex": (["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
               "PaymentsForProceedsFromProductiveAssets"], "設備投資"),
    "ocf": (["NetCashProvidedByUsedInOperatingActivities",
             "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"], "営業キャッシュフロー"),
    "revenue": (["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"], "売上高"),
    "op_income": (["OperatingIncomeLoss"], "営業利益"),
    "net_income": (["NetIncomeLoss"], "純利益"),
    "dep": (["DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
             "DepreciationAndAmortization"], "減価償却費"),
    "rnd": (["ResearchAndDevelopmentExpense"], "研究開発費"),
}
STOCKS = {
    "lt_debt": (["LongTermDebt", "LongTermDebtNoncurrent"], "長期債務(期末)"),
    "cash": (["CashAndCashEquivalentsAtCarryingValue"], "現金同等物(期末)"),
}


def _quarterly(items: list[dict]) -> pd.DataFrame:
    d = pd.DataFrame(items)
    if d.empty or "start" not in d:
        return pd.DataFrame(columns=["end", "value"])
    d = d[d["form"].astype(str).str.match(r"10-[QK]")].dropna(subset=["start"])
    if d.empty:
        return pd.DataFrame(columns=["end", "value"])
    d["start"], d["end"] = pd.to_datetime(d["start"]), pd.to_datetime(d["end"])
    d = d.sort_values("filed").drop_duplicates(["start", "end"], keep="last")
    out = []
    for _, g in d.groupby("start"):
        g = g.sort_values("end")
        prev_end, prev_val = g["start"].iloc[0] - pd.Timedelta(days=1), 0.0
        for _, r in g.iterrows():
            if 80 <= (r["end"] - prev_end).days <= 100:
                out.append({"end": r["end"], "value": r["val"] - prev_val})
            prev_end, prev_val = r["end"], r["val"]
    q = pd.DataFrame(out)
    return q.drop_duplicates("end") if not q.empty else pd.DataFrame(columns=["end", "value"])


def _instant(items: list[dict]) -> pd.DataFrame:
    d = pd.DataFrame(items)
    if d.empty:
        return pd.DataFrame(columns=["end", "value"])
    d = d[d["form"].astype(str).str.match(r"10-[QK]")]
    if "start" in d:
        d = d[d["start"].isna()]
    d = d.sort_values("filed").drop_duplicates("end", keep="last")
    return pd.DataFrame({"end": pd.to_datetime(d["end"]), "value": d["val"].astype(float)})


def _pick(facts: dict, tags: list[str], fn) -> pd.DataFrame:
    qs = [fn(facts[t]["units"].get("USD", [])) for t in tags if t in facts]
    qs = [q for q in qs if not q.empty]
    return pd.concat(qs).drop_duplicates("end").sort_values("end") if qs else pd.DataFrame(columns=["end", "value"])


def fetch(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    frames, meta = [], []

    def add(tic, name, cik, key, ja, q):
        if q.empty:
            return
        ind = f"{tic}_{key}"
        frames.append(pd.DataFrame({"indicator": ind, "country_code": "USA", "country_name": name,
                                    "date": pd.to_datetime(q["end"]).dt.strftime("%Y-%m-%d"), "value": q["value"].values}))
        meta.append({"indicator": ind, "theme": "AI・テック投資", "name": f"{name} {ja}",
                     "url": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}",
                     "license": "米SEC EDGAR（パブリックドメイン）"})

    for tic, (cik, name) in COMPANIES.items():
        try:
            j = sec_companyfacts(cik)
        except Exception as e:  # noqa: BLE001
            print(f"   !! {tic}: {e}")
            continue
        save(raw_dir, f"{tic}.json", json.dumps(j).encode())
        facts = j.get("facts", {}).get("us-gaap", {})
        got = {}
        for key, (tags, ja) in FLOWS.items():
            got[key] = _pick(facts, tags, _quarterly)
            add(tic, name, cik, f"{key}_q", f"{ja}(四半期、USD)", got[key])
        for key, (tags, ja) in STOCKS.items():
            add(tic, name, cik, key, f"{ja}、USD", _pick(facts, tags, _instant))
        # 未開始リース（会社独自タグも含めて検索）
        lease_tags = [(tx, t) for tx, fs in j.get("facts", {}).items() for t in fs
                      if "NotYetCommenced" in t or "NotCommenced" in t]
        lq = [_instant(j["facts"][tx][t]["units"].get("USD", [])) for tx, t in lease_tags]
        lq = [x for x in lq if not x.empty]
        if lq:  # 複数タグ（オペレーティング/ファイナンス）は同じ期末で合計
            add(tic, name, cik, "leases_not_commenced", "まだ始まっていないリース契約額(期末、USD)",
                pd.concat(lq).groupby("end", as_index=False)["value"].sum())
        # 派生比率
        for num, den, key, ja in (("capex", "ocf", "capex_to_ocf", "設備投資÷営業CF"),
                                  ("capex", "revenue", "capex_to_revenue", "設備投資÷売上高")):
            a, b = got[num].set_index("end")["value"], got[den].set_index("end")["value"]
            r = (a.abs() / b).replace([float("inf"), -float("inf")], pd.NA).dropna()
            r = r[b.reindex(r.index) > 0]
            add(tic, name, cik, key, f"{ja}(四半期)", r.reset_index().rename(columns={0: "value", "index": "end"})
                .set_axis(["end", "value"], axis=1))
    obs = pd.concat(frames, ignore_index=True).sort_values(["indicator", "date"])
    obs["source"] = SOURCE
    m = pd.DataFrame(meta)
    m["source"] = SOURCE
    return obs, m
