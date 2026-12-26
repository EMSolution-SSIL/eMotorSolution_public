# 電気学会Dモデルのセットアップ

4極24スロットの単層分布巻Dモデルを、DXFからGUI操作なしで作成し、Back EMF、dq Analysis、Current vs Torqueを実行します。製品Python、Gmsh、ソルバー環境、MCP側の固定依存とインストール手順は共通です。[インストール手順](SETUP_D1.md#依存環境)

## 入力を配置する

電気学会が配布する `Dmodel_CAD.dxf` を用意します。製品チェックアウトに `Tests/fixtures/ieej_motors/Dmodel_CAD.dxf` があれば同じ原本を使えます。アダプターはファイルをm単位で読み取り、SHA-256 `6510797d992a520b0ccac3af590d5a8d96e203715c1961575f910d0ce2184de1` を照合します。[電気学会 Dモデルの配布ページ](http://www2.iee.or.jp/~drm/PublicUseMotors/actualMotors/PMSM/Dmodel/detail.html)

```powershell
# 公開リポジトリのルートで実行
$DInput = New-Item -ItemType Directory -Force -Path .\.local\d\inputs
Copy-Item -LiteralPath 'C:/work/ieej/Dmodel_CAD.dxf' -Destination $DInput.FullName
Copy-Item -Path .\mcp_servers\emotorsolution\examples\dmodel_*.json -Destination $DInput.FullName
```

| 入力 | 内容 |
|---|---|
| [モータ仕様](mcp_servers/emotorsolution/examples/dmodel_motor_spec.json) | 4極24スロット、35ターン/コイル、相抵抗0.814 Ω、空隙の周方向60分割 |
| [基本3解析の条件](mcp_servers/emotorsolution/examples/dmodel_basic_conditions.json) | 1,500 rpm、0〜3 Arms。トルクの進角は0〜90°を15°刻み |
| [定格進角の条件](mcp_servers/emotorsolution/examples/dmodel_rated_angle_conditions.json) | 1,500 rpm、0 Arms基準と定格3 Arms。進角0°と10〜45°を5°刻み |

## MCPとワーカーを起動する

`.local/d/study.toml` に製品環境のパスを記入します。`template_project` は共通ワーカーの設定項目です。Dモデルの計算には `prepare_motor` で生成した新規プロジェクトを使います。

```toml
product_root = 'C:/work/eMotorSolution'
solver_python = 'C:/work/eMotorSolution/.venv/Scripts/python.exe'
gmsh = 'C:/tools/gmsh/gmsh.exe'
template_project = 'C:/work/eMotorSolution/Examples/IPM8P12S/IPM8P12S.json'
job_root = 'jobs'
```

クライアントのstdioサーバー設定で、MCPのvenvのPythonをコマンドにし、引数に `-m emotorsolution_mcp.server --read-root <公開リポジトリ>/.local/d/inputs --output-root <公開リポジトリ>/.local/d/exports --back-emf-config <公開リポジトリ>/.local/d/study.toml` を指定します。各パスは絶対パスを使います。[各クライアントの設定とSkillの配置](SETUP_D1.md#クライアントで読み込む)・[MCP接続の設定例](mcp_servers/emotorsolution/README.md#mcpの接続)

別のターミナルでワーカーを起動します。

```powershell
$McpPython = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $McpPython -m emotorsolution_mcp.worker --back-emf-config .\.local\d\study.toml
```

## エージェントで計算・再照会する

> emotor-basic-analysisを使い、dmodel_motor_spec.jsonをprepare_motorに渡してください。モデルが4極24スロットであることを確認し、model_idとdmodel_basic_conditions.jsonでplan_motor_studyを呼んでください。submit_jobで実行し、get_jobで完了まで確認してjob_idを返してください。

> 同じjob_idでBackEMF、dq_Analysis、Torque_vs_Currentをsummarize_resultで要約してください。export_plotでback_emf_waveforms、cogging_torque、dq_inductance、torque_vs_current、torque_vs_betaのPNGとCSVを取得してください。

定格進角を調べる場合は、同じ `model_id` に `dmodel_rated_angle_conditions.json` を指定して新しい計画を作成します。MCPでは基本3解析を実行します。検証レポートの5°刻みのトルク値は、同じメッシュと負荷条件を使って製品APIで得た結果です。[検証レポートと公開値との比較](docs/dmodel/README.md)
