# eMotorSolution MCP

ローカルstdioで、eMotorSolutionの基本解析結果と損失・効率マップを確認し、PNG・CSVを出力します。製品環境を接続すると、PMSMのモデル準備と計算をジョブとして実行できます。Python API、CLI、MCPで同じ集計・出力処理を使います。

## インストール

Python 3.11以上が必要です。このファイルの2階層上にある `eMotorSolution_public` で実行します。

```powershell
py -3.11 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install .\mcp_servers\emotorsolution
```

## MCPの接続

読み取り元にはプロジェクトJSONと各解析フォルダーが置かれたディレクトリを、出力先にはPNG・CSVを保存するディレクトリを指定します。プロジェクトを書き込まず、出力先に毎回新しいサブフォルダーを作ります。次はCodexの設定例です。パスをローカルの実体に置き換えます。

```toml
[mcp_servers.emotorsolution]
command = "C:/work/eMotorSolution_public/.venv/Scripts/python.exe"
args = [
  "-m", "emotorsolution_mcp.server",
  "--read-root", "C:/work/saved-projects",
  "--output-root", "C:/work/emotor-exports"
]
```

Claude Codeの `.mcp.json` では同じ `command`、`args` を `mcpServers.emotorsolution` に設定します。VS Codeの `.vscode/mcp.json` では `servers.emotorsolution` に設定し、`type` に `stdio` を指定します。

| ツール | 入力と結果 |
| --- | --- |
| `get_capabilities` | 読み取り元、出力先、対応結果とプロットを返します。 |
| `inspect_project` | `project_path` にプロジェクトJSONを指定します。読み取り元からの相対パスを使えます。極数、スロット数、相数、巻数、プロジェクトのSHA-256、登録済み解析と結果の有無を返します。 |
| `summarize_result` | 同じ `project_path` と一覧の `result_id`（例 `BackEMF`）を渡します。点数、周波数、相・線間電圧の実効値、基波、ピーク、位相差を返します。 |
| `export_plot` | 同じ `project_path` と `result_id` を渡すとPNGとCSVを保存し、各パスと入力結果のSHA-256を返します。`include_image=true` で小さいPNGをインラインでも返します。 |

`inspect_project` の `present` は結果ファイルの存在を表します。`summarize_result`／`export_plot` は系列の単位、点数、有限値と軸を検証します。基波・高調波は等間隔の整数電気周期から算出し、周期端点が重複する場合は周波数解析から最後の点を除きます。保存波形とCSVには全点を残します。整数周期に満たない等の条件ではスペクトル指標は `null` で、診断が返ります。THDは2次から応答に示す次数（最大10次）までです。保存された解析入力から回転数を得られない場合は `null` です。モデル項目に式が保存されている場合は評価せず、該当する数値項目を `null` とします。

## CLIとPython

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m emotorsolution_mcp.cli --read-root C:/work/saved-projects --output-root C:/work/emotor-exports inspect-project IPM8P12S.json
& $py -m emotorsolution_mcp.cli --read-root C:/work/saved-projects --output-root C:/work/emotor-exports summarize-result IPM8P12S.json BackEMF
& $py -m emotorsolution_mcp.cli --read-root C:/work/saved-projects --output-root C:/work/emotor-exports export-plot IPM8P12S.json BackEMF
```

```python
from emotorsolution_mcp.service import ProjectResults

results = ProjectResults("saved-projects", "emotor-exports")
print(results.summarize_result("IPM8P12S.json", "BackEMF"))
```

## テスト

インストール後、`mcp_servers/emotorsolution` の `tests` を `python -m unittest discover -s tests -v` で実行します。合成波形を使い、stdioクライアントから起動して各ツールを呼び出します。

## CSVからBack EMFを実行

P2の実行対象は、運用者が指定した既存の8極12スロットIPM8P12Sです。MCPサーバーは計画と実行状態をSQLiteに保存し、別プロセスのワーカーが製品Pythonを使って計算します。保存結果だけを扱う場合は、本節の設定とワーカーを省略できます。

### ローカル設定

公開用パッケージを既にインストールしている場合は、`eMotorSolution_public` で再度 `& .\.venv\Scripts\python.exe -m pip install .\mcp_servers\emotorsolution` を実行します。運用者が、たとえば `.local/back_emf.toml` に次のように設定します。相対パスはこの設定ファイルのディレクトリを基準に解決します。

```toml
product_root = 'C:/work/eMotorSolution'
solver_python = 'C:/work/eMotorSolution/.venv/Scripts/python.exe'
gmsh = 'C:/tools/gmsh.exe'
template_project = 'C:/work/eMotorSolution/Examples/IPM8P12S/IPM8P12S.json'
job_root = 'back_emf_jobs'
```

`template_project` の隣に `Scripts/main.py` が必要です。ワーカーはそれを作業コピーに保存し、入力条件の計算にプロジェクトスクリプトを起動しません。`solver_python` には製品APIと利用可能なpyemsolが入ったPythonを指定し、`gmsh` には普段使っているGmshを指定します。WindowsでPython版GmshのBATを指定した場合は、製品Pythonを先にPATHへ追加して実行します。

MCP設定の `args` に `"--back-emf-config", "C:/work/eMotorSolution_public/.local/back_emf.toml"` を加えます。`--read-root` には登録プロジェクトとCSVを含むディレクトリを指定します。これとは独立したターミナルで、同じ設定を使ってワーカーを起動します。

```powershell
& .\.venv\Scripts\python.exe -m emotorsolution_mcp.worker --back-emf-config .\.local\back_emf.toml
```

`--once` を追加すると、キューの1ジョブを処理した後に終了します。ワーカーはキュー当たり一度に1件を実行します。成果物を保持するため、`job_root` はMCP接続をまたいで同じローカルディレクトリを使います。

### 条件CSVと操作順

[CSVテンプレート](examples/back_emf_conditions.csv) は、回転数 `rotor_speed_rpm`、回転子初期機械角 `rotor_position_mech_deg`、電気1周期当たりの点数 `samples_per_electrical_cycle` を記載したUTF-8の1データ行です。サンプルの滑り面メッシュでは90点を指定します。計画には電気周波数、時間刻み、CSVとモデルのSHA-256、メッシュ条件、ソルバ計算ステップ数を記録します。径方向分割3はセグメント分割有効の作業コピーに適用します。

1. `plan_study(project_path, conditions_csv)` で条件と算出された時間刻みを確認する。
2. `submit_job(plan_id)` で投入し、返された `job_id` を保存する。同じ計画の再投入は同じ初回ジョブを返す。
3. `get_job(job_id)` で待機・実行状態、メッシュ、Static、Transient、後処理の段階と完了した計算ステップ数を照会する。MCPを再接続しても同じIDで照会できる。
4. `succeeded` を確認し、`summarize_result(job_id=...)` と `export_plot(job_id=..., include_image=true)` を呼ぶ。ログ、入力、結果はジョブごとのフォルダーに保存される。

`cancel_job` は待機中なら即時、実行中ならメッシュ・入力作成・ネイティブ計算の区切りで適用します。ネイティブ計算の途中で取消を依頼した場合、戻るまで `running` と `cancel_requested=true` が表示されます。失敗または取消を受けた後の `resume_job` は、同じ確定条件を新しいジョブIDで最初から実行します。ワーカープロセスを強制終了した場合の自動回復は今回の対象外です。

CLIも同じ設定を使います。たとえば `--back-emf-config .\.local\back_emf.toml` をサブコマンドの前に加え、`plan-study PROJECT CSV`、`submit-job PLAN_ID`、`get-job JOB_ID`、`summarize-result --job-id JOB_ID`、`export-plot --job-id JOB_ID` の順に実行できます。


## DXF・寸法データから基本3解析を実行

公開用フォルダに製品や形状原本を同梱せず、上記と同じ製品環境・MCP設定・独立ワーカーを使います。P3の受入モデルは、既存のD1 DXFを使った4極6スロットの試算モデルです。

1. [D1モータ仕様JSON](examples/d1_motor_spec.json) を `prepare_motor(motor_spec=...)` に渡します。仕様の入力元は、`--read-root` からの相対パス、またはその許可範囲内の絶対パスです。D1 DXFの既存レシピが、元CADの照合と全スロット・全極の切り出しを行います。仕様に指定した極数・スロット数、半径、積厚、集中巻、巻数、材料と磁化方向を使って新しいProjectを作ります。
2. 応答の `model_id`、形状検証JSON、スロット・ロータのSVGを確認します。DXFの代わりに寸法データを使う場合は、同じ仕様の `geometry` を `{"kind":"line_arc","slot_path":"…","rotor_path":"…"}` に差し替えます。2ファイルは、単位付きの点、直線・円弧、閉領域、基準点・材料領域の対応を持つ数値JSONです。DXF経路の出力 `slot_dimensions`／`rotor_dimensions` は、再構成時にそのまま利用できる具体例です。巻線、材質、磁化は仕様で明示します。
3. [基本3解析の条件JSON](examples/p3_basic_conditions.json) と `model_id` を `plan_motor_study` に渡します。回転数とBack EMFの初期機械角、電気1周期点数、dqの電流値、Current vs Torqueの電流値・電流進角を指定します。dq／トルクの電流リストには0 Armsを含め、トルクの電流進角には0°を含む3点以上を指定します。
4. `submit_job` と `get_job` で実行します。3解析を同じメッシュから実行し、Back EMFは電気1周期、dqとCurrent vs Torqueは既存ソフトの1/3電気周期の評価窓を使います。dq参照は既存の巻線参照APIで求めます。
5. 成功後、`summarize_result`／`export_plot` に同じ `job_id` と `result_id` を渡します。`result_id` は `BackEMF`、`dq_Analysis`、`Torque_vs_Current` です。既定のPNG／CSVは、それぞれ相・線間波形、dq磁束・見かけインダクタンス、電流と進角に対する平均トルクです。トルクCSVのピーク間差は、保存した評価窓内の値です。

CLIでは同じ設定で `prepare-motor MOTOR_SPEC`、`plan-motor-study MODEL_ID CONDITIONS_JSON` を使用できます。ジョブの結果をCLIで選ぶ場合は、たとえば `summarize-result --job-id JOB_ID --result-id dq_Analysis` を使います。保存済みのdq・トルク結果も、Projectに登録されたEM2BM出力から読み取れます。

### 電気学会 Dモデルと追加のプロット

[電気学会 Dモデル配布ページ](http://www2.iee.or.jp/~drm/PublicUseMotors/actualMotors/PMSM/Dmodel/detail.html) の `Dmodel_CAD.dxf` を読み取りルートに配置します。[仕様JSON](examples/dmodel_motor_spec.json) の `geometry.kind` は `dmodel_dxf` です。CADはアダプターで原本のSHA-256を照合し、m単位で読み取ります。4極24スロット、単層分布巻と、必要に応じて指定する設定相抵抗 `phase_resistance_ohm` に対応します。DXF本体は利用者側で用意します。

[Dモデルのセットアップ](../../SETUP_D.md) には、入力の配置とプロンプト例があります。[検証レポート](../../docs/dmodel/README.md) で計算条件、公開値との差、PNGとCSVを確認できます。

[Dモデルの条件JSON](examples/dmodel_basic_conditions.json) では、Back EMFの電気周期点数120に対して、負荷スイープに60点相当を使用します。任意項目 `sweep_samples_per_electrical_cycle` は省略時にBack EMFと同じ値です。指定値は6以上で3の倍数、かつBack EMFの電気周期点数を割り切る必要があります。負荷スイープの窓は1/3電気周期です。

| 結果ID | プリセット | PNG・CSV |
|---|---|---|
| `BackEMF` | `back_emf_waveforms` | 相・線間の無負荷誘起電圧 |
| `BackEMF` | `cogging_torque` | 無負荷のロータトルク。要約にも実効値、ピーク間差、電気角基準の主次数を追加 |
| `dq_Analysis` | `dq_inductance` | 相電流ごとの見かけLd（正負のId）・Lq、磁束と動作点 |
| `Torque_vs_Current` | `torque_vs_current` | 進角別の相電流–平均トルク |
| `Torque_vs_Current` | `torque_vs_beta` | 相電流別の電流進角–平均トルク |

コギングは保存済みの `Torque.Rotor` を使用し、製品側で全機換算された値を出力します。この系列のない旧結果では電圧の要約と出力を引き続き使用できます。


## 鉄損・PM渦電流損と効率マップ

P4は、同じキューで完了した基本3解析の `job_id` を使用します。保存したdq入力・EM2BMと回転子／固定子メッシュのSHA-256を確認し、製品ワーカー側に作業コピーを作ります。条件例は [D1の損失・マップ条件JSON](examples/d1-efficiency-map.json) です。P3のD1に鉄損係数と導電率が設定されていなかったため、条件例では旧D1検証の係数と導電率を試験値として明記しています。50A350のB–H特性、NdFeBの磁化とP3の巻線を引き継ぎます。

1. `plan_efficiency_map(source_job_id=..., conditions_json=...)` で電気周波数の適用範囲、直接FEMの点数、NT運転点の点数を確認します。`conditions_json` はMCPの `--read-root` 内のパスです。
2. `submit_job` と `get_job` を使います。`progress_unit=operating_points` のときは、直接FEM点数と各方式のNT運転点数の合計で進捗を返します。直接FEM、周波数モデル作成、NTマップ、検証の段階を表示します。
3. `summarize_result(job_id=..., result_id="Efficiency_Map")` で独立検証結果、材料入力、代表直接点、方式別の成立点数と最大効率を確認します。
4. `get_direct_loss_point(job_id=..., frequency_hz=50, current_rms_a=1, beta_deg=0)` は直接計算した全機Wを返します。`get_efficiency_point(job_id=..., application="combined_conductance", speed_rpm=1500, torque_nm=0.25)` は保存した指定点のトルク、電流、電圧、損失、効率、状態を返します。指定点照会は保存済みの座標を使用します。
5. `export_plot(job_id=..., result_id="Efficiency_Map", preset=...)` でPNG・CSVを作ります。 `efficiency_map` は方式別の効率、`loss_maps` は銅損・鉄損・PM損失、`direct_loss_breakdown` は直接点の部位・成分別内訳です。欠損や不成立の効率・損失欄はCSVでは空欄、PNGでは灰色です。

計算側はpyemsolの周期Transient、円筒座標での波形法鉄損、`imposed_a_no_reaction` の磁石渦電流損と `ems_motor_nt==0.7.1` のMotorROMを使います。製品Python、ライセンスとネイティブSDK一式が必要です。方式比較は同じ要求回転数・トルク、`MIN_CURRENT`、`FULL_AVERAGE` のBMから行い、P3 EM2BMの相抵抗を銅損に使います。出力には保存したNT点のWと効率を使用し、風損・機械損などの追加成分は計算条件に含めていません。MCPとCSVでは、NTが返す `input_power_w`、dq入力電力 `dq_input_power_w`、機械出力＋総損失 `input_power_from_losses_w` を区別します。マップの `efficiency_percent` は機械出力を機械出力＋総損失で割ったNT値です。合算Gのネイティブ入力電力はdq入力電力と一致し、両定義の差は `power_balance_residual_w` に出力します。

ワーカーは既定でOSの一時ディレクトリを使います。製品のネイティブ処理用に、必要に応じてワーカー環境変数 `EMOTOR_LOSS_WORK_ROOT` で正規化後もASCIIの書き込み可能なディレクトリを指定します。要約・出力用のJSON、検証報告、EM2BM、メッシュは `job_root/runs/<job_id>/` に保存します。直接バッチの詳細と再開データは一時作業ディレクトリに保持します。取消や失敗後の `resume_job` は新しいジョブIDを返し、同じ環境で既存の直接バッチと検証済み成果物を再利用します。

NT 0.7.1の周波数レビューモデルは実験指定で使用します。補間域外の入力と本利用指定は受け付けません。係数モデルの独立検証結果と `production_use_allowed` はMCP、CSVに保持します。CLIから計画する場合は `plan-efficiency-map SOURCE_JOB_ID CONDITIONS_JSON` を使います。
