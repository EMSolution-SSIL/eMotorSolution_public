# eMotorSolution public support

eMotorSolutionのAIエージェント連携用パッケージです。ローカルの保存済みプロジェクトを調べ、Back EMFの数値要約と波形を取得できます。

- [MCP・CLIのインストールと接続](mcp_servers/emotorsolution/README.md)

製品本体、ソルバ、プロジェクトデータは各利用環境で用意します。保存済みBack EMFの読込と描画にはソルバ環境が不要です。開発中のローカル検証出力は `.local/` に保存します。

CSVからのBack EMF実行は [MCPガイドの実行手順](mcp_servers/emotorsolution/README.md#csvからback-emfを実行) と [Back EMF Skill](skills/emotor-basic-analysis/SKILL.md) を参照してください。

電気学会D・D1モデルのDXFまたは明示したLine/Arc寸法データからモデルを作成し、同じジョブでBack EMF、dq Analysis、Current vs Torqueを実行できます。無負荷誘起電圧、コギングトルク、Ld/Lq、電流・進角に対するトルクをPNG・CSVで出力します。[基本3解析の手順](mcp_servers/emotorsolution/README.md#dxf寸法データから基本3解析を実行)

4極24スロットのDモデルの再現手順と、公開測定・解析値との比較を掲載しています。[Dモデルのセットアップ](SETUP_D.md)・[検証レポートとPNG・CSV](docs/dmodel/README.md)・[変更一覧](docs/dmodel/CHANGES.md)

P3のD1を使った鉄損・永久磁石の渦電流損とNT効率マップの実験計算に対応しています。[MCPガイド](mcp_servers/emotorsolution/README.md#鉄損pm渦電流損と効率マップ) と [損失・効率マップSkill](skills/emotor-loss-efficiency/SKILL.md)。

[公開用セットアップとD1共通サンプル](SETUP_D1.md) に、固定依存、3クライアントの設定、計算と再照会の手順を掲載しています。

[リリースノートとクライアントの検証状況](RELEASE_NOTES.md)。

## ライセンス

eMotorSolutionの利用・評価・学習・サポート向けに、文書・SkillとMCP・サンプルコードをソース公開しています。用途と再配布の条件は [公開リポジトリのライセンス](LICENSE.md) に記載しています。製品本体、ソルバーSDK、第三者のD・D1原本には、それぞれの提供条件が適用されます。[配布物と第三者素材の注記](NOTICE.md)
