# SUP 字幕 HDR 调色工具（SUP-HDR-Tool）

一款专为蓝光 **PGS（`.sup`）图形字幕** 设计的无损 HDR / SDR 调色桌面工具。  
无需重新渲染字幕、不损失特效与透明度、不丢帧——直接按国际标准色度学公式改写 `.sup` 内部的 PDS 调色板，**0.5 秒左右即可完成 140 MB 电影字幕转换**。

![界面预览](assets/preview.png)

## 核心特性

- **100% 无损极速转换**：只修改 PDS 调色板 `(Y, Cr, Cb)`，所有 ODS 位图、位置、时间轴、动效与 `Alpha` 透明度逐字节原样保留，绝不覆盖原文件。
- **像素面积加权白点探测**：抽样最多 120 帧真实位图统计中性色像素面积，自动识别「标准满白 SDR」「护眼压灰 SDR」「偏暗 HDR」，一键推荐最合适的峰值亮度或提亮倍率。
- **Oklab 保色相色域映射（HDR → SDR）**：超亮高光或 BT.2020 广色域彩色字幕转回 BT.709 SDR 时，在 Oklab 空间严格保持色相不偏色。
- **实时双画面对比预览**：自动抽样片头特效 + 正片对话共 10 帧，左侧显示原字幕，右侧按 `203 nits` 桌面参考白模拟转换后效果，并实时显示主亮度 / 最高亮度与评级。
- **清爽默认界面 + 可折叠「高级调色」（v1.3.1 新增）**：日常使用默认只显示「模式 + 亮度滑块 + 基础开关 + 一键转换」，简洁直观；`HDR10 / DV 双出`、`OPPO 203 预设`、`饱和度 / 中间调`、`色域 / 伽马` 与 `四色 PQ/Y 对照条` 均整齐收进右下角 **「高级调色 ▼」** 折叠面板，按需展开。
- **三种调色模式**
  - **SDR → HDR（推荐）**：灰阶最平滑，默认推荐 `203 nits`（ITU-R BT.2408）；展开「高级调色」后支持 **HDR10 + Dolby Vision（DV）一键双出**（×2 批量同时生成两份），内置 `智能推荐 (203 nits)`、`OPPO 203 HDR10 (180 · 1.05 · 0.96)`、`OPPO 203 DV (110 · 1.15 · 0.92)`、`暗室柔和 (150 nits)` 等标定预设，支持**饱和度补偿**与**中间调微调**，并配有 **`白 / 黄 / 蓝 / 灰` 四色实时标定对照条**与 `PQ / Y` 数值读数。
  - **HDR 亮度微调**：直接按倍率（`0.30× ~ 4.00×`）或目标正文 `nits` 无损拉亮 / 压暗已有 HDR `.sup`。
  - **HDR → SDR 还原**：将 PQ / BT.2020 HDR `.sup` 精确转换回标准 BT.709 SDR `.sup`。
- **可选「近灰锁定纯白」**：一键去除部分压制稿灰白字上的轻微偏绿/偏色。
- **智能防 MKV 1ms 跳帧检测与帧网格修复（v1.2 新增）**：自动检测因近似帧率（如 `23.976` vs 精确 `24000/1001`）导致的 PGS 时间码漂移与 MKV 1ms 取整跳帧风险；勾选后无损吸附回精确视频帧网格（留 `-1ms` 安全垫），一键根治逐帧特效卡顿跳帧。
- **拖放批量处理**：支持直接拖入多个 `.sup` 文件或整个文件夹。

## 色彩流水线

```text
SDR → HDR：Y'CbCr(709/601) → R'G'B' → γ(2.4/2.2) → ×Peak nits → BT.709→BT.2020 → PQ(ST.2084) → Y'CbCr(2020)
HDR → SDR：Y'CbCr(2020)    → PQ⁻¹  → ÷Ref nits  → BT.2020→BT.709 → Oklab保色相收域 → γ⁻¹ → Y'CbCr(709)
HDR 微调  ：Y'CbCr(2020)    → PQ⁻¹  → ×Gain(nits) → PQ(ST.2084) → Y'CbCr(2020)
```

- 默认目标正文亮度为 **`203 nits`**（ITU-R BT.2408 参考白）；柔和护眼档为 **`150 nits`**。
- 对于护眼压灰的 SDR 字幕（例如正文仅 `Y=157`），直接套用固定 `200 nits` 会导致 HDR 正文发暗（仅 ~68 nits）；本工具会根据实际探测到的正文白自动反算所需峰值亮度（例如 `584 nits`），让正文准确落在 `203 nits`。

## 下载与使用（Windows）

1. 前往 [**Releases**](https://github.com/sisuiixingkong/SUP-HDR-Tool/releases) 下载 `SUP-HDR-Tool-v1.3.1-Windows-x64.zip`。
2. 解压到任意文件夹，双击运行 `SUP字幕HDR调色工具.exe`（无需安装 Python）。
3. 拖入 `.sup` 字幕 → 点击 **「一键应用智能推荐参数」** → 查看右侧实时预览 → 点击 **「开始批量转换」**。

> **播放器播放提示**：蓝光 `.sup`（PGS）格式本身不含 HDR/SDR 元数据标签。如果使用 `mpv` 等支持图形字幕色彩管理的播放器**直接外挂**转换好的 HDR `.sup`，请确保将图形字幕色彩模式切为 **`随视频（HDR 原生）`**；若使用 `MKVToolNix` 将其**内封**进 UHD HDR MKV，播放器通常会自动走 HDR 渲染链并正确点亮。

## 从源码运行与打包

```bash
pip install -r requirements.txt
python main.py
```

使用 PyInstaller 打包免安装绿色版：

```powershell
pyinstaller --onedir --windowed --noconfirm `
  --name "SUP字幕HDR调色工具" `
  --icon "assets/app.ico" `
  --add-data "assets/app.ico;assets" `
  main.py
```

## 致谢

- 色彩标准：ITU-R BT.709 / BT.2020 / BT.2087 / BT.2408 / SMPTE ST.2084
- 感知色彩空间：[Oklab](https://bottosson.github.io/posts/oklab/)（Björn Ottosson）
- 像素面积加权白点探测与 Oklab 保色相色域映射思路参考自开源项目 [SubVox](https://github.com/cgyihai/SubVox)

## 开源许可

本项目基于 [GPL-3.0](LICENSE) 许可证开源。
