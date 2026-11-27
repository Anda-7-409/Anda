# 安答课表 OCR 测试与优化归档

本目录记录课表识别准确度测试、架构优化、提示词优化及最终结果。

## 目录内容

| 文件 | 说明 |
| --- | --- |
| `test_course_ocr_accuracy.py` | 自动化测试脚本；优化前自动回退到旧 `image_understand`，优化后使用新 `tool/course_ocr`。 |
| `results_initial.json` | 优化前基线：29 项，14 通过，15 失败。 |
| `results_final.json` | 优化后结果：29 项，29 通过，0 失败。 |
| `01_测试方案.md` | 测试目标、范围、方法与判定标准。 |
| `02_测试用例与结果.md` | 用例分类、优化前后对比与关键结果。 |
| `03_架构优化说明.md` | 从 `image_understand` 抽取 `course_ocr` 的原因与效果。 |
| `04_提示词优化方案.md` | OCR/VLM 提示词的优化点。 |
| `05_最终结论.md` | 确定性测试的最终结论、已知边界与建议。 |
| `06_真实模型测试结果.md` | DeepSeek-OCR 与 PaddleOCR-VL-1.5 真实调用结果。 |
| `generate_sample.py` | 生成固定课表样图与标准答案。 |
| `sample_course_table.png` | 真实模型测试用课表样图。 |
| `sample_course_table_expected.json` | 样图标准答案。 |
| `run_live_test.py` | SiliconFlow 真实模型调用脚本。 |
| `rescore_live.py` | 基于原始输出重新评分脚本。 |
| `live_results.json` | 真实模型结构化评分结果。 |
| `live_raw_outputs.json` | 两款 OCR 模型原始文本输出（不含密钥）。 |
| `qwen_results.json` | Qwen3.5-4B 四种提示词评分结果。 |
| `qwen_raw_outputs.json` | Qwen3.5-4B 三种提示词原始输出。 |
| `qwen_html_results.json` | Qwen3.5-4B 严格 HTML 提示词补充结果。 |
| `qwen_html_raw_outputs.json` | Qwen3.5-4B 严格 HTML 提示词原始输出。 |

## 复现命令

```powershell
./.venv/Scripts/python.exe test/course_orc/doc/test_course_ocr_accuracy.py test/course_orc/doc/results_final.json
```

退出码 `0` 表示全部通过。

真实模型复测命令（会调用 SiliconFlow API）：

```powershell
./.venv/Scripts/python.exe test/course_orc/doc/run_live_test.py
```

仅测试 Qwen3.5-4B：

```powershell
./.venv/Scripts/python.exe test/course_orc/doc/run_live_test.py --models "Qwen/Qwen3.5-4B" --prompts vlm_schedule ocr_markdown ocr_simple --prefix qwen
```

仅重新评分、不调用 API：

```powershell
./.venv/Scripts/python.exe test/course_orc/doc/rescore_live.py
```

## 测试说明

- 不调用真实视觉模型，使用稳定表格/JSON 样板验证清洗、归一化、校验和提示词契约。
- 兼容旧架构：若 `tool/course_ocr` 不存在，脚本自动使用 `tool/image_understand` 生成基线。
- 所有逐项结果均写入 JSON 文件，可追溯。
