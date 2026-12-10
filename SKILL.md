---
name: document-parser
description: 把 PDF/Word/PPT/Excel/EPUB/HTML 等文档转成 Markdown（基于 MarkItDown），支持单文件与整目录批量、已转换自动跳过、页眉页脚与重复行清洗，并逐个记录解析引擎与处理结果。当用户要把文档转成 md、批量解析资料、提取 PDF 正文、或把文档喂给后续分析/检索流程时使用。
metadata:
  version: 1.0.0
  author: qin
  license: MIT
  requires: python>=3.10, markitdown
作者姓名: chen cheng
---

# 文档 → Markdown

把 `input/` 里的文档转成 Markdown，落到 `output/`，并对每一步留下可核查的记录。

下文用 `<技能目录>` 指本技能所在的目录（加载技能时报告的那个路径）。

## 0. 前置：安装并确认 MarkItDown

本技能只负责「调用、清洗、记账」，真正的转换由 [MarkItDown](https://github.com/microsoft/markitdown) 完成，需要单独安装。

```powershell
# 安装（含 PDF/Word/PPT/Excel/Outlook 等全部转换器；只要文本类可用 pip install markitdown）
python -m pip install "markitdown[all]"

# 确认可用
python -c "import markitdown, sys; print('markitdown', markitdown.__version__, '| python', sys.version.split()[0])"
```

- 报 `ModuleNotFoundError` → 上一步没装成功，先解决再继续。
- 报 `No module named 'markitdown'` 但你已经装过 → 装的可能是另一个 Python，用 `python -m pip` 而不是裸 `pip`。
- 可执行文件不在 PATH 时，用环境变量指定：

```powershell
# Windows（虚拟环境里通常在 Scripts\）
$env:MARKITDOWN_BIN = "$env:USERPROFILE\venvs\markitdown\Scripts\markitdown.exe"
```
```bash
# macOS / Linux（通常在 bin/）
export MARKITDOWN_BIN="$HOME/venvs/markitdown/bin/markitdown"
```

脚本查找引擎的顺序：`MARKITDOWN_BIN` → `<技能目录>/.venv-markitdown` → `<技能目录>/.venv` → `<数据目录>/.venv-markitdown` → PATH。
都找不到时会打印尝试过的路径并以退出码 2 结束。

## 1. 路径

**代码**在本技能目录里（`scripts/`），**数据**在独立的数据目录，两者分开，便于升级和发布。

数据目录按下面顺序确定（都不存在会自动创建）：

| 顺序 | 来源 | 结果 |
|---|---|---|
| 1 | 环境变量 | `DOCUMENT_PARSER_HOME` |
| 2 | 技能安装位置 | 装在 `<工作区>/.dsh/skills/` 下 → `<工作区>/document-parser` |
| 3 | 兜底 | `<当前工作目录>/document-parser` |

`input/` 放原件，`output/` 放产物。想固定在某个位置（比如放到 D 盘数据盘），设 `DOCUMENT_PARSER_HOME` 即可，代码不用改。

## 2. 单个文件

```powershell
$SKILL = "$env:USERPROFILE\.dsh\skills\document-parser"   # 按实际安装位置改
python "$SKILL\scripts\convert_document.py" "报告.pdf" --clean --json
```

```bash
# macOS / Linux
python "$HOME/.dsh/skills/document-parser/scripts/convert_document.py" ~/docs/report.pdf --clean --json
```

路径用相对或绝对都可以；相对路径按当前工作目录解析。

## 3. 整目录批量

用户说"把 input 里的都转了"时用批量入口：

```powershell
python "$SKILL\scripts\batch_convert.py" --json
```

首次运行时如果 `input/` 不存在，脚本会自动创建并提示把文件放进去（退出码 0）；此时应转告用户目标目录位置。

默认行为：PDF 走清洗、已存在的输出跳过、单个文件超时 600 秒。
要重新转换已存在的文件加 `--force`。

## 4. 参数

`convert_document.py`

| 参数 | 说明 |
|---|---|
| `file` | 原始文件路径（必填） |
| `--clean` | 转换后清洗：去页眉页脚/页码、去行首乱码、合并紧邻重复行 |
| `--clean-pattern REGEX` | 追加页面装饰正则，可重复；用于识别某本书特有的书眉 |
| `--no-clean-dedupe` | 配合 `--clean`：只去装饰行，不合并重复行（表格类文档用） |
| `--on-exists {rename,overwrite,skip}` | 同名输出已存在时怎么办，默认 `rename` |
| `--out-dir` | 改输出目录（该目录下的 `index.jsonl` 也会跟着走） |
| `--min-chars N` | 输出少于 N 字符判失败，默认 1 |
| `--timeout N` | 单次超时秒数，默认 300 |
| `--json` | stdout 输出单行 JSON（agent 解析用） |
| `--quiet` | 成功时不打印过程 |

`batch_convert.py`

| 参数 | 说明 |
|---|---|
| `--force` | 已存在的也重新转换（覆盖） |
| `--no-clean` | 不做清洗 |
| `--clean-pattern` / `--min-chars` / `--timeout` / `--json` | 同上 |
| `--input-dir` / `--out-dir` | 改输入/输出目录 |

退出码：`0` 成功或跳过，`1` 有文件失败，`2` 环境或参数问题。

## 5. 命名与覆盖

- 默认 `rename`：`报告.md` → `报告-pdf.md` → `报告-pdf-2.md`，不会静默覆盖。
- `skip`：目标已存在就不转（批量默认），返回 `status=skipped`。
- `overwrite`：先写临时文件，校验通过才原子替换；**转换失败不会破坏已有旧产物**。

## 6. 输出记录

每个成功的转换在输出目录生成：

- `<名>.md` —— 正文
- `<名>.json` —— 本次明细
- `index.jsonl` —— 追加一行（成功、失败都记；跳过不记）

明细字段：

```json
{"source":"…","format":"PDF","engine":"markitdown","engine_version":"0.1.10",
 "status":"success|skipped|failed","chars":493585,"chars_raw":562425,
 "duration_ms":150695,"md_path":"…","md_bytes":1427335,
 "clean":{"enabled":true,"decoration":1014,"duplicate":2676,"garbage":388,"blank":1014},
 "warnings":[],"error":null}
```

`chars_raw` 是清洗前字符数，`chars` 是最终字符数；`error` 只在失败时有值。

## 7. 清洗（`--clean`）

按顺序处理五类噪声：

1. 整行页眉页脚：`第 N 页 共 M 页`、`第 N 页`、`Page N of M`、`N / M`
2. **行内含** `第 X 页 共 Y 页` 的整行——页码夹在书名、书店名中间也能删
3. 行首 `U+FFFD`（源 PDF 符号字体没有字符映射留下的乱码前缀）
4. 紧邻重复行（源 PDF 常有描边/阴影导致同一句画 2–4 遍；遇空行就重置，避免误删表格里合法的相同行）
5. 连续空行压缩成一个

注意：`第 X 页` 单独出现**不删**——讲稿里"大家看第 13 页"属于正文内容。只有带"共 N 页"的页脚特征、或整行只有页码时才删。

什么时候用：PDF 先看 `clean` 统计。若 `decoration`、`duplicate`、`garbage` 都是 0，说明这本没有水印类噪声，清不清洗结果一样。
表格密集的文档加 `--no-clean-dedupe`；书眉文字各不相同，用 `--clean-pattern '^书眉文字'` 指定。

## 8. 向用户汇报

- 批量时给表格：文件名、状态、字符数、耗时、清洗掉了什么；最后给一行合计（个数 / 总字符 / 总大小）。
- **失败项原样引用 `error`**，不要自己改写或猜测原因。
- 若 `chars` 很小、或 `warnings` 里有"疑似扫描版"：明确说明这是扫描件、需要 OCR 才能取到文字，不要宣称已成功提取。
- 耗时预期：3–4 MB 的 PDF 约 40–150 秒，7 本一批约 5 分钟。不要因为长时间无输出就判定卡死而中断。

## 9. 验收清单

- [ ] 每个输入文件都有明确状态（成功/跳过/失败），没有"没提到"的文件
- [ ] 失败项都带 `error`
- [ ] 抽查输出首行 + 页眉残留（搜 `第 .* 页`，确认剩下的都是正文引用）
- [ ] 汇报里给出总字符数与文件位置

## 10. 不要做

- 不修改 `input/` 里的原始文件
- 不删除 `output/` 里已有的结果（除非用户明确要求）
- 不在用户没要求时用 `--on-exists overwrite` 覆盖已有产物
- 不为了"看起来成功"而忽略 `error` 或把失败说成成功

## 11. 已知限制

- 扫描版/图片型 PDF 提不出文字（需要 OCR，本工具不含）
- 加密 PDF 会转换失败
- 复杂表格会被拉平成文本，结构会丢
- 音频转写需要系统里有 `ffmpeg`
