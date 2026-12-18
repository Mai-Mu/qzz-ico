# QzzIco 网页图标下载器

QzzIco 是一款 Windows 桌面工具。输入网站地址或域名即可获取、预览网页图标，并保存原图或导出 ICO。

## 使用方法

1. 双击 `QzzIco.exe`，在「网址或域名」中输入目标地址，例如 `github.com` 或 `https://github.com/explore`。
2. 点击「获取图标」，查看预览、图标来源、原图尺寸和导出尺寸。
3. 点击「保存原图」可原样保存本次获取的图标，例如 `github.com-original.svg`。点击「保存 ICO」可按选定尺寸导出，例如 `github.com.ico`。文件都保存在 `QzzIco.exe` 所在目录，有同名文件时会询问是否覆盖。

## 图标来源与尺寸

- 程序先通过 Google S2 查找 256 × 256 图标。Google 无结果或返回的图标偏小时，程序会继续查找目标网页及其站点首页声明的图标、Web App Manifest 图标和常用图标路径，并从可用结果中选择分辨率更高的图标。
- 找到 SVG 或分辨率足够的位图时，默认导出 256 × 256 的 ICO。导出保留图标比例和透明度，必要时以透明像素补齐画布。
- 只找到低分辨率位图时，默认使用「原始尺寸」，并将导出图标的长边限制在 256 像素以内。可以手动选择「256 × 256」以填充固定尺寸的画布，原图能够提供的细节取决于它的分辨率。

## 本地构建

在 Windows x64 上安装 64 位 Python 3.12 和 Python Launcher，然后在项目根目录用 PowerShell 执行以下命令。

```powershell
.\build.ps1
```

脚本会按需创建 `.venv`、安装 `requirements.txt` 中的依赖，并使用 PyInstaller 生成单文件程序 `dist\QzzIco.exe`。运行构建后的 EXE 需要联网获取网站图标，目标目录也需要有写入权限。

构建后可以使用同一虚拟环境直接运行源码。此时图标保存到 `app.py` 所在目录。

```powershell
.\.venv\Scripts\python.exe .\app.py
```

## 项目结构

| 文件 | 用途 |
| --- | --- |
| `app.py` | Tkinter 界面、图标预览和保存流程 |
| `favicon_fetch.py` | 网址解析、Google S2 查询和站点图标提取 |
| `images.py` | 使用 Pillow 和 resvg-py 解码、调整尺寸并导出 ICO |
| `windows_shell.py` | Windows DPI 设置和窗口图标集成 |
| `build.ps1` | 安装构建依赖并打包单文件 EXE |
