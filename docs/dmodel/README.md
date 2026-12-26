# 電気学会Dモデルの基本特性解析と公開ベンチマーク比較

公開DXFから4極24スロットのDモデルを作成し、GUI操作なしで基本特性を計算した。本版では公開表と条件をそろえて比較し、空隙メッシュと定格3 Armsの進角を追加計算した。

## メッシュと空隙分割

![90°セクターのメッシュと空隙の拡大](results/mesh_airgap.png)

Gmshが保存したメッシュを表示した。左は90°の反周期セクター、右は空隙を機械角方向に展開したもの。空隙は0.50 mm、回転子表面の半径は27.50 mm、固定子内径の半径は28.00 mm。破線の滑り境界は半径27.75 mmにある。製品の分割メッシュ設定 `radial_divisions = 3` は両ケースに共通で、生成メッシュでは回転子側・固定子側に各3層、空隙全体で6層（半径方向の公称間隔0.0833 mm）になる。周方向は90°あたり60から120分割へ増やした。滑り境界上の弧長は約0.7265から0.3632 mmへ変わる。

| 周方向分割 / 90° | 機械角刻み | 1電気周期の保存点 | 固定子 / 回転子の要素数 |
|---:|---:|---:|---:|
| 60 | 1.50° | 120 | 2,064 / 2,214 |
| 120 | 0.75° | 240 | 2,340 / 2,664 |

径方向を6に変更する試行は分割メッシュの製品検証で停止した。この方式では設定値3を使うため、今回の感度比較では径方向を固定した。周方向の設定が空隙とその隣接要素および回転角刻みに反映される。[メッシュ図PNG](results/mesh_airgap.png)

## モデルと計算条件

- [電気学会のDモデル配布ページ](http://www2.iee.or.jp/~drm/PublicUseMotors/actualMotors/PMSM/Dmodel/detail.html) に対応する保管済みの `Dmodel_CAD.dxf` を使った。DXFの単位をmと指定し、登録済みSHA-256と原本の一致を確認した。巻線、磁石磁化、材料の根拠は [貝森・赤津、電学誌135巻2号（2015）、表1](https://www.jstage.jst.go.jp/article/ieejjournal/135/2/135_75/_pdf/-char/ja) と [EMSolutionのDモデル解析例](https://www.ssil.co.jp/product/EMSolution/case/region_factor/)。
- 固定子外径112.2 mm、固定子内径56.0 mm、回転子外径55.0 mm、軸穴径16.0 mm、片側空隙0.50 mm、積厚60 mm。CADの円弧・直線から全スロットと全極を切り出し、ロータの磁石・フラックスバリア・3つのボルト穴を領域に割り当てた。DXF読込時の最大形状補正上限は0.061 µm。スロット開口の端点を呼び半径へ最大0.0026 µm補正し、開口部の狭い端を空気領域とコイル領域の境界にした。[Dモデルの仕様と原本の入手方法](../../SETUP_D.md#入力を配置する)
- 三相Y結線、単層全節分布巻、6スロットピッチ、35ターン/コイル、4直列・1並列/相（140ターン/相）、設定相抵抗0.814 Ω。鉄心は固定子・回転子とも50A350（B–H非線形、積層率0.95）。磁石はNdFeB（Br 1.25 T、比透磁率1.05）で、基準極を外向き、隣接極を反転。材料曲線と積層率には製品Dモデルの設定を採用した。[モータ仕様JSON](../../mcp_servers/emotorsolution/examples/dmodel_motor_spec.json)
- 2D解析、機械角90°の1極6スロットの反周期セクター。固定子2,064、回転子2,214要素をソルバーが記録した。元の空隙分割は図と表に示す。三解析で同一メッシュを使用し、全機換算は製品側の `REGION_FACTOR = 4` を使用した。
- 1,500 rpm、50 Hz。Back EMFは機械角0°から無負荷で電気1周期を解析し、ステップ幅0.166667 ms、120点を保存。dq・トルクは相電流0、1、2、3 Armsと、既存の巻線参照APIが決めた初期角15°（機械角）を使用した。負荷側はステップ幅0.333333 msで1/3電気周期を20点で評価。dqのβは−90°、0°、+90°の12条件、トルクのβは0°から90°まで15°刻みの28条件を選んだ。[基本3解析の条件JSON](../../mcp_servers/emotorsolution/examples/dmodel_basic_conditions.json)・[定格進角の条件JSON](../../mcp_servers/emotorsolution/examples/dmodel_rated_angle_conditions.json)

## 相誘起電圧の次数比較

1,500 rpm、50 Hz、無負荷の相誘起電圧に、電気1周期の矩形窓でFFTを適用した。表は相1の片振幅（V peak）。電気学会の表7とは、掲載値と同ページの磁石磁束換算式に合わせて片振幅で比較した。三相それぞれの計算FFT値と実効値換算はCSVに収録した。[電気学会 相誘起電圧FFT結果 表7](http://www2.iee.or.jp/~drm/PublicUseMotors/actualMotors/PMSM/Dmodel/results.html#id34)

| 電気次数 | 公開測定 [V peak] | 今回 60分割 [V peak] | 今回 120分割 [V peak] | 60分割の測定比差 |
|---:|---:|---:|---:|---:|
| 1 | 41.133 | 40.797 | 40.881 | -0.82% |
| 3 | 8.398 | 8.422 | 8.552 | +0.29% |
| 5 | 1.411 | 1.238 | 1.264 | -12.27% |
| 7 | 0.514 | 0.278 | 0.310 | -45.99% |
| 9 | 4.845 | 1.054 | 1.010 | -78.24% |

基波と3次は測定値に近い。5次と7次は小さめで、9次は測定4.845 Vに対して1.054 V。周方向120分割でも1.010 Vであり、今回の分割変更でこの差は縮まらなかった。比較表にない11次・13次は60分割で5.810 V・1.685 Vだった。線間1–2の基波は49.966 Vrms、全波形は50.574 Vrms。

![相誘起電圧の高調波と周方向分割](results/phase_emf_fft.png)

[PNG](results/phase_emf_fft.png)・[CSV](results/phase_emf_fft.csv)・[元の誘起電圧波形PNG](results/back_emf_waveforms.png)・[元の波形CSV](results/back_emf_waveforms.csv)

## d軸磁石磁束

開放時の三相コイル鎖交磁束を、回転子d軸に整列させた電力不変Park変換に掛け、電気1周期のd軸平均を求めた。Back EMFの保存角0°と製品の巻線基準との機械角差が15°だったため、電気角を-30°補正して変換した。補正前のd軸平均は137.80 mWb、補正後のq軸平均は-0.000000 mWb。d軸結果は独立したdq Analysisの0 Armsの値とも一致した。[電気学会 d軸磁石磁束 表8](http://www2.iee.or.jp/~drm/PublicUseMotors/actualMotors/PMSM/Dmodel/results.html#id35)・[モータ仕様 表1](http://www2.iee.or.jp/~drm/PublicUseMotors/actualMotors/PMSM/Dmodel/detail.html#id2)

| 指標 | 磁石鎖交磁束 [mWb] |
|---|---:|
| 今回、三相コイル鎖交磁束のd軸平均 | **159.12** |
| 今回、相誘起電圧基波からの換算 | 159.05 |
| 今回、dq Analysis 0 Arms | 159.12 |
| 公開モータ仕様 | 156.8 |
| 公開測定、電圧基波から | 160.4 |
| 公開解析、電圧基波から | 160.6 |
| 公開解析、コイル鎖交磁束のd軸成分 | 161.6 |

今回のd軸平均はモータ仕様に対して+1.48%、公開測定の換算値に対して-0.80%。

![無負荷コイル鎖交磁束のdq波形](results/no_load_dq_flux.png)

[PNG](results/no_load_dq_flux.png)・[CSV](results/no_load_dq_flux.csv)

## コギングトルクの空隙メッシュ感度

公開図18の2D曲線はおよそ±0.04 N·mで、本文のピーク間差0.079 N·mと整合する。表9は本文・図に対して2Dと3Dの値が逆に並ぶため、図・本文に沿って2D比較値を0.0792 N·mとした。3D参考値は0.0721 N·m。比較する量は全機のロータトルクのピーク間差。[電気学会 コギングトルク 図18・表9](http://www2.iee.or.jp/~drm/PublicUseMotors/actualMotors/PMSM/Dmodel/results.html#id18)

| 周方向分割 | 機械角刻み | 保存点 | 固定子 / 回転子の要素数 | ピーク間 [N·m] | RMS [N·m] | 電気12次の片振幅 [N·m] | 公開2D比 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 60 | 1.50° | 120 | 2,064 / 2,214 | 0.1594 | 0.0494 | 0.0578 | 2.01倍 |
| 120 | 0.75° | 240 | 2,340 / 2,664 | 0.2314 | 0.0626 | 0.0668 | 2.92倍 |

60分割で2.01倍、120分割で2.92倍となった。120分割の波形から1点おきに抜き出し、60分割と同じ機械角1.50°刻みに戻しても、偶数点列0.2252 N·m、奇数点列0.2314 N·mだった。保存角度の粗さだけでは差を説明できない。この比較では周方向の空隙・隣接要素とソルバーの時間刻みが同時に変わるため、それぞれの寄与は未分離。ロータと固定子のトルクのピーク間差は各ケースでほぼ一致し、全機換算係数4の適用も元のソルバーデータで確認した。機械角24次（15°周期）は公開波形と一致するが、振幅のメッシュ収束と公開値の再現は未確認。

磁石とロータコアのクリアランスのモデル化の違いも、コギングトルク差の候補に挙がる。公開の詳細2Dメッシュ図では磁石周囲に隙間が見える。今回の保存メッシュを確認したところ、周方向60・120分割の両方で、磁石中央を通る径方向断面に約0.055 mmずつの空気層が磁石の両側にあり、ソルバーではフラックスバリアの空気領域（`hole_0`、材料 `Air`）に含まれていた。公開モデルとはクリアランスの厚さや形状、材料設定が一致しているかを確認できておらず、これらの違いが局所の磁束分布とコギングトルクに影響した可能性がある。寄与は未検証とした。[公開の詳細2Dメッシュ図（図12）](http://www2.iee.or.jp/~drm/PublicUseMotors/actualMotors/PMSM/Dmodel/results.html#dmodel2d)

![コギングトルクの空隙メッシュ感度](results/cogging_mesh_comparison.png)

[メッシュ感度比較のPNG](results/cogging_mesh_comparison.png)・[比較CSV](results/cogging_mesh_comparison.csv)・[60分割のMCP波形PNG](results/cogging_torque.png)・[波形CSV](results/cogging_torque.csv)・[120分割のMCP波形PNG](results/cogging_torque_refined.png)・[波形CSV](results/cogging_torque_refined.csv)

## Ld・Lqの仕様、測定値との比較

無負荷のd軸磁束を引いた後、軸ごとに磁束差を電流で割った見かけインダクタンス。公開仕様のLd = 10.7 mHにはIdの符号が明示されていないため、計算の両方向を示す。定格3 Armsで、仕様値との差はLdが負Idで-4.67%、正Idで-10.11%、Lqが-4.90%だった。公開測定曲線では3 Armsの負Id側Ldが12.68 mH、Lqが27.31 mH。1〜3 ArmsでのLq低下の傾向は再現した。[公開モータ仕様 表1](http://www2.iee.or.jp/~drm/PublicUseMotors/actualMotors/PMSM/Dmodel/detail.html#id2)・[公開測定値 図19](http://www2.iee.or.jp/~drm/PublicUseMotors/actualMotors/PMSM/Dmodel/results.html#id19)・[公開CSV](http://www2.iee.or.jp/~drm/PublicUseMotors/_downloads/41f7cd999ca9d1674d9e43e8f631b235/Dmodel_inductances.csv)

| 相電流 [Arms] | 今回 Ld− [mH] | 今回 Ld+ [mH] | 今回 Lq [mH] | 公開測定 Ld− [mH] | 公開測定 Ld+ [mH] | 公開測定 Lq [mH] |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 10.17 | 10.11 | 28.24 | 12.81 | 9.04 | 31.23 |
| 2 | 10.19 | 9.98 | 26.86 | 12.28 | 11.35 | 29.88 |
| 3 | 10.20 | 9.62 | 25.01 | 12.68 | 10.98 | 27.31 |

[比較CSV](results/inductance_benchmark.csv)・[PNG](results/dq_inductance.png)・[CSV](results/dq_inductance.csv)

## 電流–トルク・進角–トルク

定格3 Arms、1,500 rpmで、進角0°と10〜45°の5°刻みを、元の60分割メッシュのまま製品APIで計算した。トルクは各点の平均電磁トルク。電気学会CSVに測定点がある角度だけを表で直接比較した。[電気学会 トルク特性 図20・21](http://www2.iee.or.jp/~drm/PublicUseMotors/actualMotors/PMSM/Dmodel/results.html#id21)・[公開の進角比較CSV](http://www2.iee.or.jp/~drm/PublicUseMotors/_downloads/6a2fa64303bd7207ae0c7fc21b05ed6e/Dmodel_T-beta.csv)・[公開の電流比較CSV](http://www2.iee.or.jp/~drm/PublicUseMotors/_downloads/ce6c02fccb407fa66b95b8728c9152f4/Dmodel_T-I.csv)

| 進角β [deg] | 今回 [N·m] | 公開測定 [N·m] | 公開FEA [N·m] |
|---:|---:|---:|---:|
| 0 | 1.6532 | 1.526 | 1.674 |
| 10 | 1.7723 | — | — |
| 15 | 1.8089 | 1.707 | 1.832 |
| 20 | 1.8281 | 1.736 | 1.852 |
| 25 | 1.8284 | 1.746 | 1.852 |
| 30 | 1.8084 | 1.738 | 1.831 |
| 35 | 1.7672 | — | — |
| 40 | 1.7039 | 1.659 | 1.723 |
| 45 | 1.6182 | — | — |

- 計算点の最大は **β = 25°、1.8284 N·m**。公開測定CSVでも25°が最大で、同点の測定1.746 N·mに対し+4.72%、公開FEA 1.852 N·mに対し-1.27%だった。定格仕様1.8 N·mに対しては+1.58%。20°と25°の計算差は0.00025 N·mで、頂部は平坦だった。
- 進角0°の電流–トルクでは、3 Armsで1.6532 N·m。図21の電流特性CSVでは測定1.487 N·m（計算との差+11.17%）、公開FEA 1.6575 N·m（同-0.26%）。図20の進角特性CSVの0°測定点は1.526 N·mなので、両データセットを各図に対応させて比較した。定格トルク1.8 N·mとの比較は上の進角結果に示す。[電気学会 図21](http://www2.iee.or.jp/~drm/PublicUseMotors/actualMotors/PMSM/Dmodel/results.html#dmodel-torque-current)

![定格進角と電流に対するトルクの比較](results/torque_angle_benchmark.png)

[比較図PNG](results/torque_angle_benchmark.png)・[進角比較CSV](results/torque_angle_benchmark.csv)・[電流比較CSV](results/torque_current_benchmark.csv)・[再計算のMCP出力PNG](results/torque_vs_beta_refined.png)・[MCPのCSV](results/torque_vs_beta_refined.csv)・[元の進角別PNG](results/torque_vs_beta.png)・[元のCSV](results/torque_vs_beta.csv)・[PNG](results/torque_vs_current.png)・[CSV](results/torque_vs_current.csv)

## 公開値の再現範囲

定格点では最大トルクの進角を再現し、トルクの仕様差は約1.6%だった。磁石磁束、基波誘起電圧、Ld/Lqには表の差があり、相誘起電圧9次とコギング振幅には大きな差が残る。使用した製品テンプレートの鉄心占積率は95%、公開材料仕様は98%。固定子外径はDXF由来の112.2 mmを使用し、公開寸法は112 mm。2Dモデルの有効積厚60 mmに対し、公開仕様では固定子60 mm、回転子67.5 mm。これらが差に占める寄与は今回切り分けていない。[公開モータ仕様・材料表](http://www2.iee.or.jp/~drm/PublicUseMotors/actualMotors/PMSM/Dmodel/detail.html#id2)

## 追加解析の再現情報

- 空隙120分割のBack EMFは製品APIの241計算ステップを収束確認し、240点を保存した。[検証データ](verification.json)
- 進角の追加解析は製品の `PMSM_Torque_Current.run` をヘッドレスで呼び、実行に必要な作業ディレクトリと製品の分割ヘルパーを設定した。0 Armsの参照条件を含め、3 Armsの各点で指定の20サンプルを確認し、元解析と同一の固定子・回転子メッシュをSHA-256で照合した。[検証データ](verification.json)
- 追加2ケースは別のstdio MCP接続から `inspect_project`、`summarize_result`、`export_plot` で再照会した。[MCP出力の照合記録](verification.json)

## 再現情報

使用時のプロンプト例

> 電気学会の `Dmodel_CAD.dxf` から4極24スロットのDモデルを作成してください。1,500 rpmで無負荷の誘起電圧とコギング、1・2・3 ArmsでLd/Lq、0〜3 Armsかつ進角0〜90°の15°刻みで平均トルクを求め、MCPのジョブID、数値要約、PNGとCSVをまとめてください。

- MCPで `prepare_motor → plan_motor_study → submit_job` を実行。別のstdio接続から `get_job` で進捗を追い、成功後に `inspect_project`、`summarize_result`、`export_plot` で3結果を再照会した。5組のPNG・CSVを検証し、波形CSVは各120行、dqは12条件、トルク2種は各28条件を確認した。
- 解析の再現手順と公開成果物のチェックサムを掲載した。[Dモデルのセットアップ](../../SETUP_D.md)・[検証データ](verification.json)
- DXF SHA-256 `6510797d992a520b0ccac3af590d5a8d96e203715c1961575f910d0ce2184de1`。実行環境はWindows、Python 3.11.15、Gmsh 4.15.2、ezdxf 1.4.3、pyemsol `2026.9.3+ssil.post1d.openmp.20261224.r2`、MCP SDK 1.30.0、Matplotlib 3.11.2。
- 試算範囲は2Dの基本特性。端部漏れ、温度、スキュー、機械損はモデル化していない。メッシュ収束試験とコギングトルクの実測照合は今回の範囲外。

[追加・変更したSkillとツール](CHANGES.md)

掲載の図は、この検証で生成したメッシュ・計算出力と、出典を明示した比較データから作成した。[電気学会の利用条件](http://www2.iee.or.jp/~drm/PublicUseMotors/terms-of-service.html)
