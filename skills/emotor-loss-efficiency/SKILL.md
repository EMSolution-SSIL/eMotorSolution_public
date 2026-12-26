---
name: emotor-loss-efficiency
description: Use to calculate or verify eMotorSolution iron loss, permanent-magnet eddy-current loss and PMSM NT efficiency maps, including field-weakening operating limits.
---

# 損失・効率マップ

- 新規計算は、同じMCPキューで成功した基本3解析の `job_id` を使う。`get_capabilities` の `efficiency_map_execution_enabled` を確認し、dq EM2BM、メッシュ、相電流と進角の範囲を引き継ぐ。保存済み結果だけを読む場合は、`inspect_project` で `Efficiency_Map` を探す。
- [D1の条件JSON](../../mcp_servers/emotorsolution/examples/d1-efficiency-map.json) を基に、鉄損係数と導電率、PM導電率と各値の由来、DC電圧、回転数・要求トルク点を明示する。P3のD1は損失定数が未設定なので、例では従来の損失検証用定数を仮入力している。実機の材料値がある場合は入力元を記録し、条件JSONを更新する。
- `plan_efficiency_map` → `submit_job` → `get_job` の順に呼ぶ。直接FEM点数と、方式ごとのNTマップ点数を確認する。途中で切断した場合は同じIDを照会する。取消・失敗時は `resume_job` の新しいIDを保存し、同じネイティブ作業フォルダを使うワーカーで再開する。
- 完了後は `summarize_result(result_id="Efficiency_Map", job_id=...)` を呼ぶ。直接FEMの内訳は `get_direct_loss_point`、対象回転数・要求トルクのNT結果は `get_efficiency_point` で確認する。後者では要求トルクと計算トルク、BM参照電流と端子電流を区別する。
- `export_plot` の `efficiency_map`、`direct_loss_breakdown`、`loss_maps` から必要なPNG・CSVを取得する。状態付きのマスクを保ち、独立検証の判定、実験用途、材料値の由来を報告する。draftの推定効率を設計保証値として扱わない。

## 運転範囲を広げるとき

- 電流上限や進角範囲を広げる場合は、磁束・トルクのEM2BMと鉄損・PM損のFEM格子の両方を補う。メッシュ、材料、周波数、角度基準、全機換算が一致する既存点は再利用できる。端子電流制限とEM2BMの励磁電流範囲を別々に確認する。
- 弱め界磁域で標準の最小電流探索が `NO_SOLUTION` を返す場合は、近傍の進角を細かく探索する。補間域内の候補を製品Pythonの `MotorROM.evaluate_excitation` で再評価し、要求トルク、端子相電流、DC換算電圧、出力上限を照合して採否を決める。比較対象にも同じ探索を適用し、標準探索での上限、追加で確認した運転点、探索刻みを記録する。
- 周波数補正や電流・進角の補間を使う場合は、高速の直接FEM点と格子の中間点で照合する。時間刻みを細かくした点では、鉄損とPM渦電流損の合計に加え、PM損単体の差も報告する。損失モデルに適用範囲がある場合は、その範囲で評価する。
- 参考資料との効率比較では、分母に含む損失項をそろえる。特定損失の寄与を求めるときは、同一運転点の出力と他の損失を固定して効率を比較し、探索や運転境界の比較と区別する。

[計算条件、APIとローカル接続](../../mcp_servers/emotorsolution/README.md#鉄損pm渦電流損と効率マップ)
