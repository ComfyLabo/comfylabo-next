# 正式トップ対応のローカル実装・検証結果

2026-12-26。状態は**ローカル実装・隔離検証完了、本番未反映**。ユーザーの今回の承認はこの範囲に限る。本番Xserverへの書き込み、GitHub push／workflow実行、Cron／Webhook変更、Sanity Publish、旧Publisher変更は行っていない。

## 実装した動作

- `npm run articles:production:build -- --home` で、本番対象の公開記事だけからトップ対応候補を生成する。匿名published取得・記事選別・画像収集は既存経路を再利用する。
- 新形式はversion5 / `production-collection-home`。既定のversion4とnext用version2は維持。旧本番受信scopeはversion5を拒否する。
- `/` と `/readings/` に同じ新一覧を200で表示し、両方のcanonicalを `https://comfylabo.com/` にする。記事から一覧への戻り先は `/`。
- `/4484/`、`/posts/<slug>/` と、`/readings/`／`/4484/` 配下の既存素材URLを維持する。ロゴ・CSSのバイト列やデザインは変更しない。
- `sitemap-new.xml` を追加し、正式トップと本番対象記事の正規URLだけを含める。受信時にもmanifestのURL一覧と照合する。旧 `sitemap.xml` と `robots.txt` は変更しない。
- 本番用scope `new-articles-home` をGitHub workflowと受信CLIに追加。生成・ZIP・既存Release・既存Cron・公開設定の原子的置換・HTTPS照合・状態保存を再利用し、別の自動公開経路は増やさない。
- `build-home` は生成・検証専用のworkflow入力。GitHub上では今回実行していない。main pushでも本番Releaseを更新しない既存条件を維持する。
- 受信は現行version4からversion5へ移行でき、以後の更新でもトップを維持する。保存済みのversion3／4／5をその形式どおりに検証して復旧できる。
- 既存rollbackに保存版IDの任意指定を追加。直前版だけでなく、複数回更新した後も切り替え前の固定version4へ戻せる。復旧後は同じReleaseを再適用しない。

トップの旧ルール1件を除き、対象外のルーティングは保持する。旧トップの実ファイルは上書きしない。親設定を直接手直しする方式ではなく、保存パッケージのbefore／after／planとcurrent／previous／handledを整合させる。

## 今回だけの変更ファイル

作業前から変更されていた28ファイルは `.mvp/homepage-work/before/` と `baseline.json` に保存し、作業後に全件のSHA-256不変を確認した。今回のソース変更は、開始時に変更がなかった7ファイルだけに限定した。package.json、既存のStudio／バックアップ／文書の未コミット変更には追記していない。

| ファイル | 今回の変更 |
| --- | --- |
| `scripts/blog-export.mjs` | 明示home生成、トップcanonical、絶対素材URL、戻り先、新記事サイトマップ |
| `scripts/production-collection.mjs` | ローカル生成の `--home` 引数 |
| `scripts/production_collection.py` | version5、公開ルート、サイトマップ検証、既存記事保持 |
| `scripts/production_bundle.py` | 明示 `--home` のZIP生成・検証、旧scopeによる拒否 |
| `scripts/production_deploy.py` | 旧トップ1ルールの置換、保存版の形式別検証 |
| `scripts/production_pull.py` | 新scopeでの移行・更新・保存版指定復旧 |
| `.github/workflows/production.yml` | 新scopeと生成専用build-home、既存Releaseへの分岐 |
| `scripts/production-home.test.mjs`（新規） | canonical・戻り先・素材・サイトマップ・下書き拒否 |
| `scripts/production_home_test.py`（新規） | 移行・2回更新・復旧・競合・失敗・誤scope等の10試験 |
| 本文書（新規） | 結果・限界・配備／復旧手順 |

`.mvp/homepage-work/changes.patch` は今回の10ファイルだけのレビュー用差分。既存の未コミット変更を混ぜずに確認できる。`.mvp/ops/` の調査／隔離試験／表示用スクリプトと証跡はGit対象外。公開原稿のコピーもGitへ含めていない。

## 実施した検証

| 検証 | 結果 |
| --- | --- |
| `npm run test:mvp` | Node 29件成功 |
| `npm run test:pull` | Python 74件成功 |
| `npm run lint` | 成功 |
| `npm run build` | 成功。Sanity公開取得を含むローカル本番ビルド。警告・取得失敗なし |
| ビルド完了後の `npx --no-install tsc --noEmit` | 成功 |
| 変更PythonのPython3.6構文検査 | 成功。実行はMacのPython3.10であり、XserverのPython3.6実機実行ではない |
| workflow | YAML・各runのbash構文・5種の生成scope分岐・build-homeの公開対象外条件をローカルで確認 |
| 今回の変更の独立性 | HEADのソース＋今回の9ソース／試験ファイルだけの隔離コピーでも、Nodeの新規1件とPythonの新規10件が成功。node_modulesは手元の既存インストールを再利用 |
| 正式トップ等の実配信 | 作業後に正式トップ・本番一覧・旧1125記事・nextのHTMLハッシュが事前調査と同一であることをGETで確認 |

全体103件のうち、今回追加したのはNode1件とPython10件。既存試験に含まれる異常入力の意図的なハッシュ不一致・重複ZIP警告は、正常版保持を確かめる試験の出力であり、試験失敗ではない。

### 実Apacheでの移行・更新・復旧

`.mvp/ops/rehearse-homepage.py` はネットワーク上の本番へ接続せず、保存済みの実本番設定と公開成果物を隔離したディレクトリへ再現する。現行version4の設定を再構成し、取得済みサーバーの親設定ハッシュと一致することを起点にしている。

1. version4の旧トップと本番一覧を再現。
2. 実際の公開済み4記事から生成したversion5を既存の `pull.apply()` で取り込み、トップ・互換一覧・全記事／素材・新サイトマップをHTTPS照合。
3. 移行直後にrollbackして、version4の親設定へ完全一致で復旧。同じReleaseが再適用されないことを確認。
4. 隔離環境内だけで作ったB／Cの2更新を取り込み、最新から直前のversion5へ復旧。
5. その後、固定保存した切り替え前version4へ指定復旧。旧トップと全記事を戻し、再適用防止を確認。
6. 旧Publisherを模した設定差分があると上書き停止することを確認。単体試験では検証中の同時設定変更も保持することを確認。

この試験では旧トップ／旧記事本文はfixtureを使用するが、**旧ルーティング全体は実設定**を使用し、管理ブロックと旧トップの完全一致ルール以外のバイト列が不変であることを機械検証した。旧1125記事、Lifeカテゴリー、旧サイトマップ、robotsの配信維持もHTTPで確認した。全旧URLの本文を取得して再配信する試験ではない。

nextは実設定コピーと公開成果物で再現し、検索除外を維持。Studioは現在の配備候補と同じ静的成果物・専用ポリシーを使い、隔離fixtureの認証ファイルだけへ差し替えた。未認証HTML／JSは401、認証後のHTML／JSと深いURLは正常、HTTPは403、内部版URLは404。親CSPの影響を分離するIgnoreInheritも維持している。本番のBasic認証情報は使っていない。

Studio Draftプレビューのソースは無変更。参照先 `/readings/styles.css` と `/readings/comfylabo-logo.jpg` が新形式でも同じ内容で配信されることを確認した。Sanityログイン後の実Studio操作や実下書きの変更は、この試験に含めていない。

試験用HTTPS証明書は専用のCAとして明示して検証し、証明書検証を無効化していない。Apache試験サーバーは終了時に停止済み。

### PC・スマートフォンの実画面

ローカル確認URLは `http://127.0.0.1:4197/`。検証済み候補だけをループバックで配信し、`noindex, nofollow`／no-storeヘッダーを付けている。

- PCは実測1280px、スマートフォンは実測390px。両方で4記事の一覧と全ロゴ表示、横はみ出しなし。
- ロゴは既存1179×883画像。PC約288px／スマートフォン約256pxで、画像全体と縦横比を維持。
- `/readings/` からの表示とcanonicalの `/` への統一を確認。
- スマートフォンで一覧→Obsidian記事→一覧を実際に操作。ロゴと本文画像2枚の読み込み、表5行、横はみ出しなし、戻り先 `/` を確認。
- この確認はレスポンシブなブラウザー表示であり、物理iPhone／Android実機での操作試験ではない。

証跡は `.mvp/evidence/homepage-desktop.jpg`、`homepage-mobile.jpg`、`homepage-article-mobile.jpg`、`homepage-browser-check.json`。ユーザーが候補を見られるよう、ローカル表示サーバーだけを起動したままにしている。

## Webhookトークンの確認

2026-12-26 03:43 UTC、Sanityに保存されている既存Webhookの認証値をメモリ内だけで使い、専用GitHubリポジトリのメタデータをGETした。

- GitHub HTTP 200。
- 返された有効期限は **2027-01-16 22:31:27 UTC（日本時間2027-01-17 07:31:27）**。過去の12月24日期限記録とは異なり、既存Webhookに保存された認証の期限が更新されていることを確認できた。
- Webhookは有効。秘密値は表示・保存していない。
- repository_dispatchは送信しておらず、現在のdispatch権限や次のPublish通知の配送までは試験していない。GET成功と通知成功を同一視しない。

秘密値を除いた証跡：`.mvp/evidence/homepage-webhook-status.json`。古い運用文書の期限記録は今回変更せず、この結果を最新の確認として扱う。

## SEOの最小方式

正式トップと互換一覧のcanonicalは `/`、個別記事は従来の正規URLのまま。nextのnoindexは維持する。既存 `sitemap.xml` を新しい4記事だけで置き換えることはしない。

新形式では `/sitemap-new.xml` を記事生成と同じトランザクションで更新する。トップと本番対象記事のURLを列挙し、下書き・welcome・next URL・内部版パスは入れない。記事追加後の生成でも自動で増える。

最小の発見方法は、本番切り替えとURL照合後に、既存Search Consoleの正式ドメインプロパティへこの新サイトマップを追加送信すること。別案はrobotsへSitemap行を1行追加することだが、親設定／robotsへの追加変更を避けるため今回の実装には含めない。Search Console送信も今回は行っていない。トップ切り替えとは別の新しいドメインへの移転ではなく、旧記事の一括転送やアドレス変更申請は今回の手順に含めない。

## 本番切り替え前に残る事項

1. **本番反映の明示承認。** 今回はここで停止する。承認時には正式トップへの配備だけでなく、以後のPublishでトップも更新するscope変更と、専用Cronの一時停止／再開を具体的に含める。
2. 実行直前のサーバーcurrent／親設定／対象記事／Release／容量と、GitHub Variablesの現在値を読み取り再確認する。今回の保存版IDやハッシュをそのまま強制しない。
3. 今回差分だけを専用リポジトリへ反映した後のCI成功。手元では依存を追加していないが、GitHubのclean installでの確認は未実行。
4. XserverのPython3.6での実取り込みと、実配信の親設定継承・HTTPS検証。本番未配備なのでローカル成功を実サーバー成功とは報告しない。
5. 実通知の配送と、切り替え後の次回更新。新しいPublishを試験する場合は、対象と内容を示して記事操作の個別承認を得る。本文の破壊・無断再Publishで試験しない。
6. 旧Publisherは同じ親設定を扱い、新システムと相互ロックを共有していない。同時配備は運用上避ける。読み取り一致検査とrenameの間を含む競合を、単体試験だけで完全に排除したとは扱わない。旧Publisher自体は変更禁止のため改修していない。
7. 新トップから旧カテゴリー等への追加導線は未追加。旧URLは保持するが、新トップの一覧は本番対象4記事のみであり、旧全記事一覧にはならない。必要なら切り替え前にリンク追加を別の小変更として確認する。

## 承認後の本番切り替え手順（今回は実行しない）

以下は対象・成果物を再照合してから実施する。旧初回installer、preview用deploy、`article:production:deploy` をトップ配備に流用しない。

1. **直前版を固定して退避**する。専用領域のcurrent IDを `pre-cutover-version` として非公開に記録し、その保存パッケージ・公開全ファイル・親設定・bin4ファイル・automatic-state・crontabを退避してハッシュを検証する。退避先は実行時に新規作成し、他の世代や旧記事を削除しない。
2. 旧Publisherの本番配備と記事Publishを重ねない時間帯を確保し、**本番用 `production_pull.py` のCron1行だけ**を停止する。既存実行の終了／専用ロックを確認する。nextと残りのCronバイト列は維持する。
3. 今回のレビュー差分だけを `ComfyLabo/comfylabo-next` へ反映してCIを確認する。この段階は既存scope `new-articles` を維持する。pushのpreview生成は既存挙動、本番はbuild-onlyであることを確認する。
4. 検証済み `production_deploy.py`、`production_bundle.py`、`production_collection.py`、`production_pull.py` の4ファイルを、専用領域の新規ステージングへ保存しハッシュ照合する。本番Cron停止・ロック確保下でbinへ設置する。新コードはversion4を読めるため、この設置だけで公開設定を変えない。旧binは退避したまま保持する。
5. GitHubの `COMFYLABO_PRODUCTION_AUTO_DEPLOY` を承認範囲の `new-articles-home` へ変更し、`publish-production` を1回実行する。既存 `comfylabo-production-collection` ReleaseのZIP／SHA-256を取得・検証し、承認候補と全対象記事が一致することを確認する。`build-home` は未配備候補確認用であり公開操作の代わりにはならない。
6. Xserverの専用受信処理を新scopeで1回実行する。実行時のコマンドは下記。可変Releaseのdigestを適用直前に照合し、途中で変わったら停止する。受信は現行設定一致、全素材保存、v4→v5の設定・状態記録、HTTPS検証を行う。失敗時は正常版を維持／復旧する。

   ```sh
   COMFYLABO_PRODUCTION_AUTO_DEPLOY=new-articles-home \
     /usr/bin/python3 -B /home/comfylabo/comfylabo-next-production/bin/production_pull.py
   ```

7. `/`・`/readings/`・全記事／素材・新サイトマップのHTTPSハッシュ、canonical、検索設定、HTTP／www転送、内部404、旧記事／カテゴリー／旧サイトマップ、nextのnoindex、Studioの認証を照合する。PC・スマートフォン幅の実表示も確認する。
8. 合格後、既存の本番専用Cron1行を次へ更新して再開する。**crontab全体をこの1行で置換しない。** 他のジョブのバイト列を照合して保持する。

   ```cron
   */2 * * * * COMFYLABO_PRODUCTION_AUTO_DEPLOY=new-articles-home /usr/bin/python3 -B /home/comfylabo/comfylabo-next-production/bin/production_pull.py >/dev/null 2>&1
   ```

9. 自然Cronで正常終了し同じ版を維持することを確認し、必要なら承認した実記事の次回Publishを追跡する。新サイトマップ送信はURL検証後に対象を明示して行う。

停止中にPublish通知が入るとReleaseの内容が変わり得るため、候補digestの照合を省略しない。GitHub側だけ止めても既存ZIPの受信は止まらない。

## 承認後の復旧手順（今回は実行しない）

**直前のversion5へ戻す場合**は本番専用Cronを止め、current／previousと公開ファイルを照合してから、互換受信コードで下記を1回実行する。

```sh
COMFYLABO_PRODUCTION_APPROVED=new-articles-home \
  /usr/bin/python3 -B /home/comfylabo/comfylabo-next-production/bin/production_pull.py rollback
```

**正式トップを切り替え前へ戻す場合**は、移行前に記録した実際のversion4 IDを指定する。下記の `PRE_CUTOVER_VERSION` は必ず直前退避記録から取得して設定し、古い調査IDを決め打ちしない。未設定ならコマンドは実行されない。

```sh
COMFYLABO_PRODUCTION_APPROVED=new-articles-home \
  /usr/bin/python3 -B /home/comfylabo/comfylabo-next-production/bin/production_pull.py rollback "${PRE_CUTOVER_VERSION:?退避記録の64桁のIDを設定してください}"
```

この処理は現在の親設定一致・保存版の全ファイル・before／after／planを検証してから復旧する。状態のcurrentを復旧版へ更新し、handledを維持して同一Releaseの再適用を防ぐ。設定競合時には上書きせず停止する。

復旧後は旧トップだけでなく、切り替え前の記事・素材・canonical・旧ルート・next・Studioを照合する。継続運用をversion4へ戻す場合は、GitHubと本番Cronを `new-articles` へ合わせ、必要なversion4 Releaseを生成・照合してから再開する。互換受信コードは保存版を検証できるので維持してよく、bin／stateを手で古いものへ上書きする必要はない。旧binに戻す場合はstateと保存版の互換性も含めて別途確認する。

Sanityの記事削除・下書き復元・旧本文書き換えは不要。rollbackを繰り返して表示を探さず、復旧対象を固定する。

## 証跡と再実行

- `.mvp/evidence/homepage-apache-check.json`：実Apache、移行・更新・復旧・互換性。
- `.mvp/evidence/homepage-browser-check.json` と `homepage-*.jpg`：実画面。
- `.mvp/evidence/homepage-webhook-status.json`：認証の読み取りと期限、秘密値なし。
- `.mvp/evidence/homepage-workflow-check.json`：workflowのローカル検証。
- `.mvp/evidence/homepage-live-unchanged.json`：実サイトを変更していないことのHTML照合。
- `.mvp/homepage-work/`：既存変更の退避、今回差分、試験・ビルドログ、HEAD＋今回差分の隔離コピー。

実記事候補の場所とmanifest IDは `homepage-apache-check.json` のhomeCandidate／homeVersionを参照。候補は未配備で、再生成するたびに公開記事のrevisionと対象範囲を確認する。

Apache再検証は `python3 -B .mvp/ops/rehearse-homepage.py <homeCandidate>`。MacのApache／OpenSSLを使用し、127.0.0.1:4193／4194だけで動く。Xserverへ接続しない。物理端末と実サーバーでの最終確認は、本番承認後の工程として残す。
