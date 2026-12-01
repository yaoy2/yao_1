# 本地文档查找

用一句话描述要找的材料，结果会给出原文件路径、命中位置和正文片段。查询使用已建好的全文和语义索引。首次建库和增量更新时读取原件，查询和文字识别都在本机运行。

在工具箱的 M36 展示页可以查看本地使用方式。[M36 工具箱入口](https://whatsup.streamlit.app/36_drive_finder)

## 首次使用

在 Windows x64 上安装标准版 Python 3.14，从仓库根目录打开 PowerShell。以下命令建立独立环境，安装固定版本的依赖，并下载约 153 MiB 的模型和分词器。

```powershell
python -m venv outputs/drive-finder/.venv
.\outputs\drive-finder\.venv\Scripts\Activate.ps1
python -m pip install --only-binary=:all: -r integrations/drive_finder/requirements.txt
python integrations/drive_finder/prepare_runtime.py
```

把下例的文件夹换成要检索的本机目录。首次更新会提取正文、识别图片并生成索引，耗时随资料数量和扫描页数增加。

```powershell
python integrations/drive_finder/drive_finder.py refresh --root "D:\我的资料"
```

## 查找和更新

在上面的环境中执行查询。可以描述用途、场景或正文里大概提过的内容，例如下面这句话。

```powershell
python integrations/drive_finder/drive_finder.py search "找那份讲怎样让新同事接手项目的材料" --limit 5
```

图形界面支持打开原文件和所在目录。双击本模块中的“查找文件.cmd”即可打开，也可以在已激活的环境中运行下列命令。

```powershell
python integrations/drive_finder/drive_finder_ui.py
```

添加、改动、移动文件后，双击“更新索引.cmd”或运行下列命令。程序沿用首次绑定的目录，复用未变文件的结果。

```powershell
python integrations/drive_finder/drive_finder.py refresh
python integrations/drive_finder/drive_finder.py status
```

默认数据目录为仓库中的 `outputs/drive-finder/`。其中包括正文数据库、向量索引、模型和 `覆盖明细.csv`。CSV 列出仅读到一部分、未识别出文字或读取失败的项目。更换数据位置时，在准备模型前设置环境变量 `DRIVE_FINDER_DATA_DIR`，后续命令沿用同一设置。离线核验已下载的模型及核心 Python 依赖可运行 `python integrations/drive_finder/prepare_runtime.py --check`。

## 不同格式的本机组件

| 格式 | 使用的组件 |
| --- | --- |
| Word、Excel、PowerPoint 的现代格式，PDF 文字、邮件及 EPUB | 上述 Python 环境 |
| 图片、扫描页 | Windows 中文 OCR 语言组件。首次编译识别程序需要 Windows 10/11 SDK 元数据和 .NET Framework 4.x 编译器 |
| 旧版 Office | Windows IFilter 和对应格式的筛选器 |
| RAR、7z | 安装 7-Zip，或将 `7z.exe` 加入 PATH |
| MOBI、AZW | Calibre 的 `ebook-convert` |
| HEIC | `heif-convert` 或可用的 Windows HEIF 解码器 |

## 模型来源

准备工具从指定版本下载四个文件，逐个核对大小与 SHA-256。索引使用 BGE 中文向量编码器检索近义内容，再用 mMARCO 多语言交叉编码器调整候选顺序。

- BGE 原始模型标注 MIT，使用 Xenova 提供的 ONNX 量化版本。[原始模型](https://huggingface.co/BAAI/bge-small-zh-v1.5) · [固定量化版本](https://huggingface.co/Xenova/bge-small-zh-v1.5/tree/75c43b069aac4d136ba6bc1122f995fedcfd2781)
- mMARCO 模型卡标注 Apache-2.0，使用 AVX2 量化权重。[固定模型版本](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1/tree/1427fd652930e4ba29e8149678df786c240d8825)
