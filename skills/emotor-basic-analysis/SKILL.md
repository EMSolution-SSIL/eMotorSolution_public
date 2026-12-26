---
name: emotor-basic-analysis
description: Use when preparing a PMSM from CAD or dimensions, running eMotorSolution Back EMF, dq Analysis or Current vs Torque, or exporting induced voltage, cogging torque, Ld/Lq and current/advance-angle torque curves.
---

# eMotorSolutionの基本特性解析

## CSVによる既存IPM8P12SのBack EMF

1. `get_capabilities` で実行キューが有効か確認する。計算には登録済みIPM8P12Sと、製品Python・Gmshを使う独立ワーカーが必要。既存結果を確認する場合は `inspect_project` から結果IDを取得する。
2. [条件CSVの例](../../mcp_servers/emotorsolution/examples/back_emf_conditions.csv) に、機械回転数 [rpm]、回転子初期機械角 [deg]、電気1周期当たりの点数を1行で記録する。
3. `plan_study` にプロジェクトとCSVのパスを渡す。計画の周波数、時間刻み、点数とソルバ計算ステップ数を確認して `submit_job` を呼ぶ。返されたジョブIDを保持する。
4. `get_job` でメッシュ、Static初期化、Transient、結果検証の進行を追う。接続が切れたときは同じジョブIDで照会する。入力が変わった場合は計画を作り直す。取消後や失敗後の `resume_job` は別の作業フォルダで最初から計算する。
5. 成功したジョブIDで `summarize_result` と `export_plot` を呼ぶ。回転数、周波数、保存点数、各相と線間の基波・波形全体の実効値を区別して報告し、PNGとCSVの参照先を添える。

ローカルのセットアップ、対応するCSV列とワーカー手順は [MCPガイド](../../mcp_servers/emotorsolution/README.md) に従う。


## CAD・寸法から基本3解析

[モータ仕様例](../../mcp_servers/emotorsolution/examples/d1_motor_spec.json) と [基本3解析の条件例](../../mcp_servers/emotorsolution/examples/p3_basic_conditions.json) を使う。元CADの出典・単位と、全スロット／全極の領域割当を確認する。巻線の相数・巻数・結線、材料、磁化極性は仕様から明示する。Line/Arc入力では局所+Xに整列済みの数値形状と領域割当を使う。

`prepare_motor` が返す `model_id`、極／スロット数、形状検証レポート、SVGを確認してから `plan_motor_study`、`submit_job`、`get_job` を使用する。完了後、`BackEMF`、`dq_Analysis`、`Torque_vs_Current` を結果IDとして一つずつ要約・出力する。波形の基波と実効値、dqの見かけインダクタンスと参照方向、平均トルクの電流・進角および平均窓を明記する。

## 電気学会Dモデルの基本特性レポート

1. Dモデルを指定されたら、4極24スロットの `Dmodel_CAD.dxf` を読み取りルートに置き、[Dモデルの仕様例](../../mcp_servers/emotorsolution/examples/dmodel_motor_spec.json) と [条件例](../../mcp_servers/emotorsolution/examples/dmodel_basic_conditions.json) を使う。CADの出典と原本照合、積厚、単層分布巻のコイルピッチ・巻数・結線、材料、磁化を確認する。
2. `plan_motor_study` の計画で、無負荷の回転数・電気周期点数、負荷側の相電流実効値と電流進角βを確認する。コギングの幾何学的な基本次数は機械角基準で極数とスロット数の最小公倍数。波形がその周期を十分に分解できる点数か確認する。負荷側はメッシュが許容する整数間引きを使い、平均窓を記録する。
3. `BackEMF` では `back_emf_waveforms` と `cogging_torque` を出力する。コギングの要約は無負荷の保存ロータトルクに基づく。電気角と機械角の次数、ピーク間差、実効値を区別する。ロータトルク系列のない保存結果では再計算を案内する。
4. `dq_inductance` で正負のIdに対する見かけのLdとLqを確認する。`Torque_vs_Current` の `torque_vs_current` で進角一定の電流–トルク、`torque_vs_beta` で電流一定の進角–トルクを出す。最大平均トルクは計算した離散条件の中で選ぶ。
5. モデル出典、採用した条件、2Dセクターと全機換算、ジョブID、数値、PNGとCSVを同じレポートにまとめる。形状変換時に補完した境界、試算の範囲、実測照合の状況を添える。

定格3 Armsの最大トルクの付近を調べるときは、[進角5°刻みの条件例](../../mcp_servers/emotorsolution/examples/dmodel_rated_angle_conditions.json)を使う。公開値との比較やメッシュの影響は [Dモデル検証レポート](../../docs/dmodel/README.md) を参照する。コギングの振幅はメッシュ依存が残るため、このサンプルの値には分割条件を併記する。
