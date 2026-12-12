# shikadoko-backend — シカの検出を受け取る API（FastAPI / Render）

## 一言で

エッジAIカメラ（[p2hacks2026/pre-21](https://github.com/p2hacks2026/pre-21) の `hardware/`）がシカを検出したときに送ってくる画像と検知データを受け取り、保存する API。
Render にデプロイし、データは Render の Postgres に入れる（画像も含めて）。

## 中身

| ファイル | 役割 |
| --- | --- |
| `app/main.py` | API の本体（受信・一覧・1件・画像） |
| `app/models.py` | テーブル `detections` の定義 |
| `app/db.py` | データベースの接続。`DATABASE_URL` がなければ手元の SQLite（`shikadoko.db`） |
| `tests/test_api.py` | API のテスト（メモリ上の SQLite で動く） |
| `render.yaml` | Render の Blueprint（Web サービス＋Postgres） |
| `requirements.txt` / `requirements-dev.txt` | 本番用 / テスト用の依存パッケージ |

## API

`/healthz` と `/api/public/sightings` 以外は、すべて API キーが要る（環境変数 `API_KEY` と同じ値）。`X-API-Key: <キー>` か `Authorization: Bearer <キー>` のどちらかで渡す（カメラの Wi-Fi モジュール GS2200M は独自のヘッダーを付けられないので、カメラは `Authorization` を使う）。

| メソッドとパス | 内容 |
| --- | --- |
| `POST /api/detections` | 検出を1件受け取る。本文は JPEG、検知データはクエリパラメータ |
| `POST /api/up` | 同じものを、パラメータの名前を短くしたもの（カメラ用。下記） |
| `GET /api/detections?limit=50&device_id=cam-01` | 新しい順の一覧（JSON）。`limit` は 1〜200 |
| `GET /api/detections/{id}` | 1件（JSON） |
| `GET /api/detections/{id}/image` | 画像（JPEG） |
| `GET /api/public/sightings?days=90` | **公開用（API キー不要）**。カメラで見つけたシカを約1kmのマスごとに数えたもの（下記） |
| `GET /healthz` | 動いているか（Render のヘルスチェック用） |

`/docs` で Swagger UI（ブラウザで API を試せる画面）が開く。

### POST /api/detections

マイコンで multipart を組み立てなくて済むように、**本文に JPEG をそのまま入れ**（`Content-Type: image/jpeg`）、検知データはクエリパラメータで送る。
パラメータの名前と形は、カメラの `detections.csv` の列と同じ。

| パラメータ | 必須 | 意味 |
| --- | --- | --- |
| `device_id` | ○ | カメラの ID（1〜64文字） |
| `count` | ○ | FOMO が見つけたシカの数（0以上） |
| `score` | ○ | いちばん確からしいシカの確からしさ（0〜1） |
| `timestamp_utc` | | 撮影時刻（ISO 8601 の UTC、例 `2026-12-05T01:23:45Z`）。空なら記録しない（GNSS の時刻が取れる前） |
| `lat`, `lon` | | 緯度・経度（度）。測位できないときは送らない |
| `fix` | | 測位できたか（0 / 1、既定 0） |
| `satellites` | | 捕捉している衛星の数（既定 0） |

```sh
curl -X POST "https://<サービス名>.onrender.com/api/detections?device_id=cam-01&count=1&score=0.91&timestamp_utc=2026-12-05T01:23:45Z&lat=43.33&lon=145.58&fix=1&satellites=8" \
  -H "X-API-Key: $API_KEY" -H "Content-Type: image/jpeg" --data-binary @IMG_000001.jpg
```

応答（201）：

```json
{"id":1,"device_id":"cam-01","captured_at":"2026-12-05T01:23:45Z","received_at":"2026-12-12T05:30:33.251786Z",
 "count":1,"score":0.91,"lat":43.33,"lon":145.58,"fix":true,"satellites":8,"image_size":48213,
 "image_url":"/api/detections/1/image"}
```

### POST /api/up（カメラ用）

`/api/detections` と同じだが、パラメータの名前が短い。カメラの Wi-Fi モジュール GS2200M は AT コマンドを 120 バイトまでしか組み立てられないので、URL を短くするため。

| 短い名前 | 意味 |
| --- | --- |
| `d` | device_id |
| `c` | count |
| `s` | score |
| `t` | timestamp_utc（短い形 `20261205T012345Z` も可） |
| `la`, `lo` | lat, lon |
| `f` | fix |
| `n` | satellites |

```sh
curl -X POST "https://<サービス名>.onrender.com/api/up?d=cam01&c=2&s=0.912&t=20261205T012345Z&la=43.33333&lo=145.58333&f=1&n=12" \
  -H "Authorization: Bearer $API_KEY" -H "Content-Type: image/jpeg" --data-binary @IMG_000001.jpg
```

本文は `Content-Length` でも chunked（GS2200M はこちら）でも受け取れる。

### GET /api/public/sightings（公開用）

アプリの地図のヒートマップ用。API キーなしで読める。直近 `days` 日（1〜365、既定 90）に受け取った検出を、JIS 3次メッシュ（約1km四方、アプリの危険区域と同じマス）ごとにまとめて返す。

```json
{"days":90,"since":"2026-09-13T08:00:00Z","cellSize":"JIS 3次メッシュ（約1km）","total":6,
 "cells":[{"lat":44.10417,"lon":142.30625,"count":3,"detections":2}, ...]}
```

| 項目 | 意味 |
| --- | --- |
| `lat`, `lon` | マスの中心（元の座標ではない） |
| `count` | そのマスで見つかったシカの数の合計 |
| `detections` | そのマスでの検出の回数 |

- **個人が特定されないようにしている**：カメラの ID・画像・正確な時刻と位置は返さない。カメラの位置は車の位置なので、そのまま出すと走った道や自宅がわかる。位置はマスの中心に丸める
- 測位できていない検出と、シカの数が0の検出は数えない
- 5分間キャッシュしてよい（`Cache-Control: public, max-age=300`）。アプリの Web 版から読めるよう、GET だけ CORS を許可している
- カメラが1台しかない間は、マスにまとめても、そのカメラがどの辺りを走ったかはわかる（約1km単位）

### 失敗したとき

| 失敗 | ステータス |
| --- | --- |
| API キーがない・違う | 401 |
| 本文が JPEG でない（先頭が `FF D8` でない） | 400 |
| `Content-Type` が `image/jpeg` でない | 415 |
| 画像が `MAX_IMAGE_BYTES`（既定 2MB）より大きい | 413 |
| パラメータの範囲・形が違う | 422 |
| サーバーに `API_KEY` が設定されていない | 503 |

## 手元で動かす

```sh
cd shikadoko-backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest                                   # テスト
API_KEY=dev uvicorn app.main:app --reload  # http://127.0.0.1:8000/docs
```

## Render にデプロイする

**Blueprint で作る（おすすめ）**：Render の画面で **New → Blueprint** を選び、このリポジトリをつなぐ。`render.yaml` のとおりに Web サービスと Postgres が作られ、`API_KEY` も Render が乱数で作る（Web サービスの Environment で見られる）。以降は main に push するたびに自動でデプロイされる。

**手で作る**：

1. Render で PostgreSQL を作る
2. Web Service を作り、このリポジトリを選ぶ
   - Runtime：Python
   - Build Command：`pip install -r requirements.txt`
   - Start Command：`uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Health Check Path：`/healthz`
3. 環境変数を入れる

| 環境変数 | 値 |
| --- | --- |
| `DATABASE_URL` | 1 の Postgres の Internal Database URL（`postgres://` のままでよい。アプリが psycopg 用に読み替える） |
| `API_KEY` | 推測されにくい長い文字列（カメラの都合で **90 文字以内**）。カメラの `secrets.h` にも同じものを入れる |
| `PYTHON_VERSION` | `3.12.8` など |
| `MAX_IMAGE_BYTES` | （任意）受け取る画像の上限。既定 2097152（2MB） |

テーブルは起動時になければ作る（試作なのでマイグレーションは使っていない。列を変えたら作り直しが要る）。

## 気をつけること

- **Web サービスのディスクには保存しない**：Render の Web サービスのファイルは再デプロイや再起動で消えるので、画像もデータベースに入れている。VGA の JPEG は1枚数十KB なので、試作の量なら問題ない。数が増えたら画像だけオブジェクトストレージ（S3 など）に移す
- **無料プラン**：Web サービスはしばらくアクセスがないと止まり、次のアクセスで起動するまで数十秒かかる（カメラ側はタイムアウトを長めにして、失敗したら再送する）。無料の Postgres には使える期間の制限がある（Render の料金ページで確認）
- **HTTPS**：Render は HTTPS で受ける。カメラ側は TLS（HTTPS）に対応した通信モジュールが要る
- **API キーは1つ**：端末も閲覧者も同じキーを使う。漏れたら `API_KEY` を変えて、カメラにも入れ直す

## 状態

| 項目 | 状態 |
| --- | --- |
| 受信・一覧・1件・画像の API | 実装済み・テスト済み（手元の SQLite） |
| Render へのデプロイ | 未確認 |
| カメラからの送信（ファームウェア側、Wi-Fi） | 実装済み（pre-21 の `hardware/shika_camera/WifiUpload.h`）。実機では未確認 |
