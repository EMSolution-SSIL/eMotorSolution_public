---
name: emotor-loss-efficiency
description: Use for eMotorSolution iron loss, permanent-magnet eddy-current loss and NT efficiency maps from a completed PMSM basic motor study.
---

# 損失・効率マップ

- 新規計算は、同じMCPキューで成功した基本3解析の `job_id` を使う。`get_capabilities` の `efficiency_map_execution_enabled` を確認し、dq EM2BM、メッシュ、相電流と進角の範囲を引き継ぐ。保存済み結果だけを読む場合は、`inspect_project` で `Efficiency_Map` を探す。
- [D1の条件JSON](../../mcp_servers/emotorsolution/examples/d1-efficiency-map.json) を基に、鉄損係数と導電率、PM導電率と各値の由来、DC電圧、回転数・要求トルク点を明示する。P3のD1は損失定数が未設定なので、例では従来の損失検証用定数を仮入力している。実機の材料値がある場合は入力元を記録し、条件JSONを更新する。
- `plan_efficiency_map` → `submit_job` → `get_job` の順に呼ぶ。直接FEM点数と、方式ごとのNTマップ点数を確認する。途中で切断した場合は同じIDを照会する。取消・失敗時は `resume_job` の新しいIDを保存し、同じネイティブ作業フォルダを使うワーカーで再開する。
- 完了後は `summarize_result(result_id="Efficiency_Map", job_id=...)` を呼ぶ。直接FEMの内訳は `get_direct_loss_point`、対象回転数・要求トルクのNT結果は `get_efficiency_point` で確認する。後者では要求トルクと計算トルク、BM参照電流と端子電流を区別する。
- `export_plot` の `efficiency_map`、`direct_loss_breakdown`、`loss_maps` から必要なPNG・CSVを取得する。状態付きのマスクを保ち、独立検証の判定、実験用途、材料値の由来を報告する。draftの推定効率を設計保証値として扱わない。

[計算条件、APIとローカル接続](../../mcp_servers/emotorsolution/README.md#鉄損pm渦電流損と効率マップ)。
