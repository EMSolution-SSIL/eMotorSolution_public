# Dモデル対応で変更したSkill・MCP

| 対象 | 追加・変更内容 |
|---|---|
| [`emotor-basic-analysis` Skill](../../skills/emotor-basic-analysis/SKILL.md) | 4極24スロットDモデルのDXF照合、単層分布巻の設定、無負荷・負荷で異なる点数の設定、5種類のPNG・CSV、結果の判断と報告手順を追記。 |
| [`prepare_motor`](../../mcp_servers/emotorsolution/emotorsolution_mcp/model_bridge.py) | [`dmodel_dxf` アダプター](../../mcp_servers/emotorsolution/emotorsolution_mcp/dmodel_geometry.py) を追加。配布DXFのSHA-256照合、全スロット・全極の切り出し、空気領域・磁石・穴の対応付け、単層全節巻、相抵抗と材料の設定に対応。 |
| [`plan_motor_study`](../../mcp_servers/emotorsolution/emotorsolution_mcp/motor_studies.py) | Back EMFの電気1周期点数を保持しながら、負荷スイープの整数間引き `sweep_samples_per_electrical_cycle` を任意指定できるように変更。 |
| [`summarize_result` / `export_plot`](../../mcp_servers/emotorsolution/emotorsolution_mcp/service.py) | 無負荷の保存ロータトルクからコギングの要約と `cogging_torque` のPNG・CSVを追加。トルクの電流進角別表示 `torque_vs_beta` を追加。 |
| [仕様JSON](../../mcp_servers/emotorsolution/examples/dmodel_motor_spec.json) と [解析条件JSON](../../mcp_servers/emotorsolution/examples/dmodel_basic_conditions.json) | Dモデル仕様、1,500 rpm、120点/60点、0〜3 Arms、β = 0〜90°の再現用入力を追加。 |
| [利用ガイド](../../mcp_servers/emotorsolution/README.md#電気学会-dモデルと追加のプロット) と [NOTICE](../../NOTICE.md) | Dモデルの準備、プリセット、電圧・トルクの出力仕様、DXF提供元と入手方法を追記。 |

既存の基本解析Skillに手順を集約した。`get_capabilities` で追加プリセットを確認できる。定格3 Armsのピーク付近には [進角5°刻みの条件例](../../mcp_servers/emotorsolution/examples/dmodel_rated_angle_conditions.json) を用意した。

[解析レポートと成果物](README.md)・[セットアップ](../../SETUP_D.md)・[検証データ](verification.json)
