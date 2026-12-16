"""一時: 社人研 地域別将来推計人口のダウンロードリンク調査（調査後に削除）。"""
import re
import requests
SOURCE = "zz_probe_tmp"
PAGES = ["https://www.ipss.go.jp/pp-shicyoson/j/shicyoson23/3kekka/Municipalities.asp",
         "https://www.ipss.go.jp/pp-shicyoson/j/shicyoson23/t-page.asp"]


def fetch(raw_dir):
    for u in PAGES:
        try:
            r = requests.get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
            r.encoding = r.apparent_encoding
            print(f"### {u} {r.status_code} {len(r.text)}")
            for m in re.finditer(r'href="([^"]+)"[^>]*>([^<]{0,60})', r.text):
                if re.search(r"\.(xlsx?|zip|csv)$", m.group(1), re.I) or "asp" in m.group(1):
                    print(f"  LINK {m.group(1)} | {m.group(2).strip()}")
        except Exception as e:  # noqa: BLE001
            print(f"!! {u}: {e}")
    raise RuntimeError("調査用")
