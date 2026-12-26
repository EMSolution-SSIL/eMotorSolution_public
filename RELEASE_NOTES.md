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
