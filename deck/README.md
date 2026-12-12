# 動画用スライドを作る

`decks/<名前>/deck.json` に「どのページに何を載せるか」を書き、次のコマンドで .pptx を作ります。
グラフは毎回最新のデータから描き直され、出典と話すときのメモ（ノート欄）は自動で入ります。

```
pip install -r deck/requirements.txt
python deck/kit.py decks/recession-5-signals/deck.json
```

- できたファイル: `out/<名前>.pptx`（リポジトリには入れない）
- データ: 何も指定しなければ公開の Release「data-latest」から取ってくる。`--db` で手元の SQLite を指定できる
- 引用のみのデータ（Yahoo株価・予測市場など）を使うときは、非公開リポジトリの data-full の SQLite を `--db` で渡す
- ページの種類と書き方は `deck/kit.py` の先頭の説明を参照

## Claude との進め方

1. Claude のプロジェクトで問いを投げる（例:「AIバブルは2000年と比べてどのくらい？」）
2. Claude が `ontology/` から関係する指標を選び、実データでグラフと論点（似ている点・違う点・反対の見方）を出す
3. 流れが決まったら、Claude が `decks/<名前>/deck.json` を書いて .pptx を作る
4. 結論のページ（blank）は自分で書く
