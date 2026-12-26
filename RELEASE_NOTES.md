# eMotorSolution Public v0.4.3

## 効率マップの検証手順

- `emotor-loss-efficiency` Skillに、電流・進角範囲を拡張するときのFEM格子の補い方、弱め界磁域の運転点の確認、時間分割の感度とPM損の寄与の調べ方を追加しました。
- 電気学会Dモデルでは、DCバス200 V、Full Average、鉄損と反磁界なしのPM渦電流損を含む条件で、3 Armsから5 Armsへの拡張を検証しました。同じ細分探索で到達した最高回転数は5,100 rpmと7,600 rpmでした。
- 文書とSkillの更新です。追加の進角探索では製品PythonのMotorROM APIを使い、保存済みの結果をMCPで再照会しました。

---

# eMotorSolution Public v0.4.2

## 電気学会Dモデルに対応

- `emotor-basic-analysis` Skillに、4極24スロットのDモデルを公開DXFから作成し、基本3解析と結果出力を行う手順を追加しました。
- MCPは `dmodel_dxf` による形状取り込み、単層全節巻、相抵抗の設定に対応しました。無負荷解析と負荷解析で異なる角度刻みを指定できます。`cogging_torque` と `torque_vs_beta` でPNG・CSVを出力できます。
- 1,500 rpmでの基本3解析と、3 Armsでの5°刻みの進角評価に使える条件ファイルを追加しました。検証レポートにメッシュ図、誘起電圧のFFT、d軸磁石磁束、Ld/Lq、電流・進角に対するトルクの比較を掲載しました。

## 検証結果

Windowsの製品環境で、公開DXFからのモデル作成、メッシュ生成、基本3解析の921ステップ、MCPからの再照会と5種類のPNG・CSV出力を確認しました。相誘起電圧の基波は40.797 Vpeak、d軸磁石磁束は159.12 mWbでした。3 Armsの追加解析では、公開測定と同じ進角25°で計算点の最大値1.8284 N·mを得ました。定格仕様1.8 N·mとの差は+1.58%です。

Dモデルの通し検証はローカルのstdio MCPクライアントで実施しました。Claude Codeでは初回リリース時にSkillの認識とMCP接続を確認済みで、Dモデルの計算・再照会・出力の通し検証は未実施です。

インストール済みのMCP 0.4.2で自動テスト13件、D・D1のモデル準備と計画、Dモデルの保存結果の再照会とPNG・CSVの再出力を確認しました。

## 未解決事項

Dモデルのコギングトルクのピーク間差は、径方向3分割の設定で周方向60分割が0.1594 N·m、120分割が0.2314 N·mでした。公開の2D参考値約0.079 N·mとの差が残っており、振幅のメッシュ収束は未確認です。磁石とロータコアのクリアランスのモデル化の違いも、寄与を確認できていない要因の一つです。

[Dモデルのセットアップ](https://github.com/EMSolution-SSIL/eMotorSolution_public/blob/v0.4.2/SETUP_D.md)・[検証レポートとPNG・CSV](https://github.com/EMSolution-SSIL/eMotorSolution_public/blob/v0.4.2/docs/dmodel/README.md)・[Skill・MCP・サンプルの変更一覧](https://github.com/EMSolution-SSIL/eMotorSolution_public/blob/v0.4.2/docs/dmodel/CHANGES.md)

---

# eMotorSolution Public v0.4.1

GitHubのソースアーカイブ（ZIP・tar.gz）に、公開用ライセンス文書を同梱したリリースです。MCPパッケージのバージョンも `0.4.1` に更新しました。

- [公開リポジトリのライセンス](https://github.com/EMSolution-SSIL/eMotorSolution_public/blob/v0.4.1/LICENSE.md)
- [文書・Skillのライセンス](https://github.com/EMSolution-SSIL/eMotorSolution_public/blob/v0.4.1/LICENSE-DOCUMENTATION.md)
- [MCP・サンプルコードのライセンス](https://github.com/EMSolution-SSIL/eMotorSolution_public/blob/v0.4.1/LICENSE-SAMPLE-CODE.md)
- [配布物と第三者素材の注記](https://github.com/EMSolution-SSIL/eMotorSolution_public/blob/v0.4.1/NOTICE.md)
- [商標とブランド資産の扱い](https://github.com/EMSolution-SSIL/eMotorSolution_public/blob/v0.4.1/TRADEMARKS.md)

[セットアップとD1共通サンプル](https://github.com/EMSolution-SSIL/eMotorSolution_public/blob/v0.4.1/SETUP_D1.md)・[初回リリースの検証結果](https://github.com/EMSolution-SSIL/eMotorSolution_public/releases/tag/v0.4.0)

Claude CodeはSkillの認識とMCP接続を確認済みです。計算実行、ジョブIDによる再照会、PNG・CSV出力の通し検証は今後実施予定です。

---

# eMotorSolution Public v0.4.0

eMotorSolutionをローカルのAIエージェントから利用するための初回リリースです。MCPサーバー、CLI、Agent Skills、D1の条件例、Windows向けの固定依存とセットアップ手順を収録しています。

## 利用できる機能

- 保存済みの解析結果を照会し、数値要約とPNG・CSVを取得できます。
- 製品環境を接続すると、PMSMのモデル作成からBack EMF、dq Analysis、Current vs Torqueの実行、進捗照会、ジョブIDでの再照会まで行えます。
- 直接FEMによる鉄損・永久磁石渦電流損の計算と、NTの後処理・合算Gによる効率マップに対応しています。収録したD1の損失条件と係数モデルは、実験用途の検証例です。

## クライアントの検証状況

| クライアント | 確認した範囲 |
| --- | --- |
| Codex CLI 0.180.0-alpha.5.1 | Skillの認識とMCP接続、D1の基本3解析、別セッションからのジョブIDでの再照会、PNG・CSV出力まで確認済み。 |
| GitHub Copilot CLI 1.0.129 | 同じD1サンプルでSkillの認識とMCP接続、基本3解析、再照会、PNG・CSV出力まで確認済み。 |
| Claude Code 2.1.358 | 2つのSkillの認識とMCP接続を確認済み。計算実行、ジョブIDによる再照会、PNG・CSV出力の通し検証はリリース後に実施予定です。 |

D1の基本3解析は、Windows x64の新規インストール環境で再現しました。Back EMFは50 Hz・30点、dq AnalysisとCurrent vs Torqueは各9運転点です。配布対象の自動テストは10件通過しています。

## セットアップ

製品本体、ソルバーSDKとライセンス、電気学会のD1 DXF原本は利用環境で用意してください。保存済み結果を読み取り、描画する場合はソルバー環境は不要です。

[セットアップとD1共通サンプル](https://github.com/EMSolution-SSIL/eMotorSolution_public/blob/v0.4.0/SETUP_D1.md) · [MCP・CLIガイド](https://github.com/EMSolution-SSIL/eMotorSolution_public/blob/v0.4.0/mcp_servers/emotorsolution/README.md)

## 公開用ライセンス

文書・SkillとMCP・サンプルコードの利用条件は、[公開リポジトリのライセンス](https://github.com/EMSolution-SSIL/eMotorSolution_public/blob/main/LICENSE.md) に記載しています。
