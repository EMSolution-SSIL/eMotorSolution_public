# D1共通サンプルのセットアップ

Windows x64のローカル実行手順です。Codex、Claude Code、GitHub Copilotはそれぞれ同じMCPサーバー、計算ワーカー、条件JSONを利用します。各クライアントでのプロンプト実行には、クライアント側の利用権限とサインインが必要です。

## 依存環境

| 環境 | 受入用の固定版 |
| --- | --- |
| MCP側 | CPython 3.11.15、emotorsolution-mcp 0.4.2、MCP SDK 1.30.0、NumPy 2.4.6、Matplotlib 3.11.2。[推移依存も含む固定リスト](constraints-win-py311.txt) |
| 製品側 | CPython 3.11.15、pyemsol 2026.9.3+ssil.post1d.openmp.20261224.r2、Gmsh 4.15.2、ezdxf 1.4.3、NumPy 2.4.4、SciPy 1.17.1。P4の効率マップは ems_motor_nt 0.7.1 と h5py 3.16.0 も使用。 |
| プロジェクト側 | 製品のソースチェックアウト、解析用SDKと有効なライセンス、D1 DXF。P2との共通設定で製品同梱のIPM8P12SのProject JSON・Scripts/main.pyを参照。 |

v0.4.3は効率マップのSkillと文書の更新です。依存条件は上表と同じです。

製品Pythonは、製品提供元が用意したソルバ環境を指定します。MCPパッケージの導入先は別のvenvです。公開用フォルダのコピーを、独立したチェックアウトとして開きます。

```powershell
# 公開用フォルダで実行。3.11のPython本体を適宜指定する
py -3.11 -m venv .venv
$McpPython = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $McpPython -m pip install -c .\constraints-win-py311.txt .\mcp_servers\emotorsolution
& $McpPython -m pip check
```

Windowsのパス長制限でvenvの作成・インストールが失敗する場合は、短いディレクトリにvenvを作り、`$McpPython` にそのPythonの絶対パスを設定します。オフラインの場合は、固定リストのホイールを用意して同じインストールに `--no-index --find-links <wheelhouse>` を加えます。

## D1を配置する

電気学会 産業応用部門 回転機技術委員会「電磁界解析用 公開モータ情報」のD1modelを使います。元DXFの単位はmm、SHA-256は `51a8df3b9dd5318be3199f7137c662b9973739ee73dedd7a2d68072dab7c1a89` です。製品チェックアウトの `Tests/fixtures/ieej_motors/D1model_CAD.dxf` を既定として使用し、別の場所に原本がある場合は `--cad-dxf` を指定します。 [D1原本と出典](http://www2.iee.or.jp/~drm/PublicUseMotors/actualMotors/PMSM/D1model/detail.html)・[配布元の利用条件](http://www2.iee.or.jp/~drm/PublicUseMotors/terms-of-service.html)

```powershell
& $McpPython .\scripts\configure_d1.py `
  --product-root 'C:/work/eMotorSolution' `
  --solver-python 'C:/work/eMotorSolution/.venv/Scripts/python.exe' `
  --gmsh 'C:/tools/gmsh/gmsh.exe'
```

設定スクリプトはD1の原本をローカル入力用フォルダへ写し、4極6スロット・積厚60 mm・35ターンの仕様と、1,500 rpmの[基本3解析の条件](mcp_servers/emotorsolution/examples/p3_basic_conditions.json)を配置します。MCPの読み取り範囲は `.local/d1/inputs`、出力先は `.local/d1/exports`、キューは `.local/d1/jobs` です。MCP設定とSkillをプロジェクト用の場所に生成します。既存の異なる設定ファイルがある場合は、生成を止めるので既存設定へ当該項目を追加してください。

別のターミナルで同じ `$McpPython` を使ってワーカーを起動します。

```powershell
& $McpPython -m emotorsolution_mcp.worker --back-emf-config .\.local\d1\study.toml
```

## クライアントで読み込む

受入に使用したCLIは Codex 0.180.0-alpha.5.1、Claude Code 2.1.358、GitHub Copilot CLI 1.0.129 です。VS Codeの場合は、GitHub CopilotとAgentモードを利用できる環境を用意します。 [Codex CLI](https://developers.openai.com/codex/cli)・[Claude Codeのセットアップ](https://code.claude.com/docs/en/setup)・[Copilot CLIのインストール](https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/install-copilot-cli)

| クライアント | Skillの配置 | MCP設定と確認 |
| --- | --- | --- |
| Codex | `.agents/skills/` | `.codex/config.toml`。生成した設定を有効にしたプロジェクトを開き、Skill一覧と `emotorsolution` のツールを確認します。 [CodexのSkill](https://learn.chatgpt.com/docs/build-skills)・[CodexのMCP設定](https://learn.chatgpt.com/docs/extend/mcp?surface=cli) |
| Claude Code | `.claude/skills/` | `.mcp.json`。生成したローカルMCPサーバーを許可し、`/mcp` と `/emotor-basic-analysis` を確認します。 [Claude CodeのSkill](https://code.claude.com/docs/en/skills)・[Claude CodeのMCP設定](https://code.claude.com/docs/en/mcp) |
| GitHub Copilot（VS Code） | `.github/skills/` | `.vscode/mcp.json`。フォルダを開き、サーバーを起動してAgentモードのツール選択で `emotorsolution` を確認します。 [VS CodeのSkill](https://code.visualstudio.com/docs/agent-customization/agent-skills)・[VS CodeのMCP設定](https://code.visualstudio.com/docs/agent-customization/mcp-servers) |
| GitHub Copilot CLI | `.github/skills/` | 検証用に `--additional-mcp-config=@.local/d1/copilot-mcp.json` を指定できます。Skill一覧とMCPの状態を確認します。 [Copilot CLIのSkill](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills)・[Copilot CLIのMCP設定](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers) |

クライアントで必要な信頼・権限を設定する対象は、セットアップしたローカルのチェックアウトと `emotorsolution` サーバーです。Skillの正本は [基本解析](skills/emotor-basic-analysis/SKILL.md) と [損失・効率マップ](skills/emotor-loss-efficiency/SKILL.md) です。公開用フォルダを別の場所に移すときは、新しい場所でセットアップを実行してください。

## 全クライアント共通のプロンプト

最初のセッションで、検出された `emotor-basic-analysis` を選んで実行します。

> emotor-basic-analysis を使ってD1の基本3解析を実行してください。emotorsolution MCPの prepare_motor へ d1_motor_spec.json を渡し、返された model_id と p3_basic_conditions.json で plan_motor_study を呼んでください。submit_job で実行し、get_job で状態を照会して、job_id を返してください。

完了後に新しいセッションを開き、同じジョブを照会します。

> job_id を使って inspect_project と get_job を呼び、D1が4極6スロットで成功済みか確認してください。BackEMF、dq_Analysis、Torque_vs_Current をそれぞれ summarize_result と export_plot で取得し、数値の要約とPNG・CSVのパスを返してください。

Back EMFは50 Hz、電気1周期30点、dqとトルクは各9運転点です。固定版の基準値はPhase 1基波12.0059 Vrms、磁石d軸鎖交磁束0.0669951 Wb、2 Arms・β=0°の平均トルク0.465300 N·mです。検証スクリプトはこの3値を相対許容差0.1%で照合します。必要に応じて `include_image=true` を指定します。出力と再接続を機械的に照合するときは、ワーカーを起動して次を使います。`--job-id` を指定すると既存ジョブの再照会だけを行います。

```powershell
& $McpPython .\scripts\verify_d1.py
& $McpPython .\scripts\verify_d1.py --job-id '取得したジョブID'
& $McpPython -m unittest discover -s .\mcp_servers\emotorsolution\tests -v
```

P4まで実行する場合は、完了した基本3解析IDと `d1-efficiency-map.json` を `plan_efficiency_map` に渡します。P4条件は材料の試験値を用いる実験条件で、初回のD1接続確認より時間がかかります。 [損失・効率マップの手順](mcp_servers/emotorsolution/README.md#鉄損pm渦電流損と効率マップ)

GitHubへ含めるのは設定生成コード、依存リスト、Skill、入力仕様・試験条件、テストと手順です。生成したローカル設定、D1 DXFの作業コピー、ライセンス、認証、ジョブDB・計算出力は各利用環境に置きます。
