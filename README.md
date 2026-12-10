# document-parser

一个可分享的 **Agent 技能**（`SKILL.md` 约定）：把各种文档转成 Markdown，支持单文件与整目录批量、已转换自动跳过、页眉页脚与重复行清洗，并逐个记录解析引擎与处理结果。

转换本身由微软的 [MarkItDown](https://github.com/microsoft/markitdown) 完成；本仓库只提供「怎么调用、怎么清洗、怎么记账」这一层，所以换引擎或升级引擎都不需要动业务逻辑。

## 特性

- **格式广**：PDF、Word、PowerPoint、Excel、EPUB、HTML、CSV/JSON/XML、Outlook `.msg`、ZIP（遍历内容）
- **批量友好**：`batch_convert.py` 扫 `input/`，已转换的自动跳过，`--json` 给机器可读汇总
- **不丢旧产物**：先写临时文件、校验通过才原子替换；失败不会覆盖已有的好文件
- **清洗可选**：去页眉页脚/页码、去行首乱码、合并紧邻重复行；规则可扩展
- **可核查**：每个文件一份 `.json` 明细，外加 `index.jsonl` 汇总（失败也记）
- **代码与数据分离**：技能目录只放代码，`input/`、`output/` 在独立的数据目录

## 安装

### 1. 安装转换引擎

需要 Python 3.10+。

```powershell
python -m pip install "markitdown[all]"
```

`[all]` 会带上 PDF、Word、PPT、Excel、Outlook、音频等全部转换器；只要文本类可以只装 `markitdown`。

如果 `markitdown` 不在 PATH（例如装在虚拟环境里），用环境变量指过去：

```powershell
$env:MARKITDOWN_BIN = "$env:USERPROFILE\venvs\markitdown\Scripts\markitdown.exe"
```
```bash
export MARKITDOWN_BIN="$HOME/venvs/markitdown/bin/markitdown"
```

### 2. 安装技能

```powershell
# DSH：所有工作区可用
git clone <本仓库地址> "$env:USERPROFILE\.dsh\skills\document-parser"

# DSH：只给某个项目用
git clone <本仓库地址> "<项目>\.dsh\skills\document-parser"
```

放好后新开会话即可，DSH 会自动发现技能（技能名取自 `SKILL.md` 的 `name`，与文件夹名无关）。

其他按 `SKILL.md` 约定扫描技能的框架，把本目录放到对方的 skills 目录即可；也可以直接把目录交给 agent，让它按 `SKILL.md` 执行。

### 3. 验证

```powershell
$SKILL = "$env:USERPROFILE\.dsh\skills\document-parser"
python "$SKILL\scripts\convert_document.py" --help
```

## 快速开始

```powershell
$SKILL = "$env:USERPROFILE\.dsh\skills\document-parser"

# 单个文件
python "$SKILL\scripts\convert_document.py" "报告.pdf" --clean --json

# 整目录批量（默认跳过已转换、默认清洗）
python "$SKILL\scripts\batch_convert.py"
```

## 目录结构

```
document-parser/            ← 本仓库（技能目录）
├── SKILL.md                ← 给 agent 的操作说明
├── README.md               ← 给人看的说明
├── requirements.txt
├── LICENSE
└── scripts/
    ├── convert_document.py ← 单文件转换 + 引擎定位 + 清洗 + 记录
    └── batch_convert.py    ← 批量（复用上面的 convert()/record()）
```

运行数据不在本仓库，默认落在独立的数据目录：

```
<数据目录>/
├── input/          ← 原始文档
└── output/
    ├── <名>.md      ← 转换结果
    ├── <名>.json    ← 本次明细
    └── index.jsonl  ← 所有运行的汇总
```

数据目录按顺序确定：环境变量 `DOCUMENT_PARSER_HOME` → 技能装在 `<工作区>/.dsh/skills/` 下时的 `<工作区>/document-parser` → 兜底 `<当前工作目录>/document-parser`。不存在会自动创建；想固定位置就设 `DOCUMENT_PARSER_HOME`。

## 常用参数

`convert_document.py`

| 参数 | 说明 |
|---|---|
| `--clean` | 清洗：去页眉页脚/页码、去行首乱码、合并紧邻重复行 |
| `--clean-pattern REGEX` | 追加页面装饰正则（如某本书的书眉），可重复 |
| `--no-clean-dedupe` | 只去装饰行，不合并重复行（表格类文档） |
| `--on-exists {rename,overwrite,skip}` | 同名输出已存在时怎么办，默认 `rename` |
| `--out-dir` | 改输出目录 |
| `--min-chars` / `--timeout` | 内容下限 / 超时秒数 |
| `--json` | 单行 JSON 结果，便于程序解析 |

`batch_convert.py` 额外支持 `--force`（覆盖已存在）、`--no-clean`、`--input-dir`。

退出码：`0` 成功或跳过，`1` 有文件失败，`2` 环境或参数问题。

## 输出记录

```json
{"source":"…","format":"PDF","engine":"markitdown","engine_version":"0.1.10",
 "status":"success","chars":493585,"chars_raw":562425,"duration_ms":150695,
 "md_path":"…","clean":{"decoration":1014,"duplicate":2676,"garbage":388},"error":null}
```

`chars_raw` 是清洗前字符数，`chars` 是最终字符数。失败时 `status=failed`、`error` 有值、不产生 `.md`。

## 清洗规则

1. 整行页眉页脚（`第 N 页 共 M 页`、`Page N of M`、`N / M`、分隔线）
2. 行内含 `第 X 页 共 Y 页` 的整行（页码夹在书名/书店名中间的情况）
3. 行首 `U+FFFD`（源 PDF 符号字体没有字符映射）
4. 紧邻重复行（源 PDF 描边/阴影导致的重复绘制；遇空行重置）
5. 连续空行压缩

`第 X 页` 单独出现**不会删**，因为讲稿里"大家看第 13 页"属于正文。表格多的文档建议加 `--no-clean-dedupe`。

## 已知限制

- 扫描版/图片型 PDF 无文字可提取（需要 OCR，本工具不含）
- 加密 PDF 失败
- 复杂表格会被拉平成文本
- 音频转写需要系统里有 `ffmpeg`

## 许可

MIT，见 [LICENSE](LICENSE)。
