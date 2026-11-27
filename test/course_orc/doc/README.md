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
| `05_最终结论.md` | 最终结论、已知边界与建议。 |

## 复现命令

```powershell
./.venv/Scripts/python.exe test/course_orc/doc/test_course_ocr_accuracy.py test/course_orc/doc/results_final.json
```

退出码 `0` 表示全部通过。

## 测试说明

- 不调用真实视觉模型，使用稳定表格/JSON 样板验证清洗、归一化、校验和提示词契约。
- 兼容旧架构：若 `tool/course_ocr` 不存在，脚本自动使用 `tool/image_understand` 生成基线。
- 所有逐项结果均写入 JSON 文件，可追溯。
