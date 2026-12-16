"""一時: 社人研 suikei_kekka.xlsx の構造調査（調査後に削除）。"""
import io
import pandas as pd
import requests
SOURCE = "zz_probe_tmp"


def fetch(raw_dir):
    c = requests.get("https://www.ipss.go.jp/pp-shicyoson/j/shicyoson23/3kekka/suikei_kekka.xlsx",
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=300).content
    print("SIZE", len(c))
    xs = pd.read_excel(io.BytesIO(c), sheet_name=None, header=None, nrows=14)
    for n, d in xs.items():
        print(f"### SHEET {n} shape={d.shape}")
        for i in range(len(d)):
            print("  ROW", i, " | ".join(str(x) for x in d.iloc[i].tolist()[:16])[:300])
    raise RuntimeError("調査用")
