# ALAS 一键修复补丁包

给上游原版 ALAS（Windows，自带 Python 3.7.6 toolkit）用的 OCR / 内存优化补丁；ALAS 自动更新后仍保持生效。

## 使用

1. 完全退出 ALAS。
2. 把 ALAS 安装文件夹拖到 `fix-alas.bat` 上。
3. 看到“完成”后启动 `Alas.exe`。

命令行：`python fix_alas.py --alas <ALAS目录>`；只体检加 `--check`。

## 改动与效果

| 层 | 改动 | 效果（实测，因机器而异） |
|---|---|---|
| OCR | `al_ocr.py` 改为 ONNX Runtime 版；5 个 ONNX 模型；`numpy 1.16.6 → 1.21.6`，`onnxruntime==1.14.1` 替换 `cnocr/mxnet/gluoncv` | OCR 栈提交约 2.4 GB → 0.8 GB；单次 OCR 约 20–30 ms → 约 5 ms |
| 线程 | toolkit `sitecustomize.py`：默认把 OpenBLAS/OpenMP 线程限到 2（`setdefault`，可用环境变量覆盖）；移除本 toolkit 的 `PIP_REQUIRE_VIRTUALENV` 限制 | 任务进程提交约 1.6 GB → 0.2 GB、线程 65 → 18；整机提交水位明显降低 |
| 自动更新 | `.git/hooks/reference-transaction` + `post-checkout` + `.git/ocr-patch/ocr.patch`；`git reset --hard` 后自动 `git apply` | 每次更新后补丁持续生效 |

## 文件

- `fix-alas.bat` — 拖入入口
- `fix_alas.py` — 脚本（Python 3.10+，仅标准库）
- `payload/` — `al_ocr.py`、`sitecustomize.py`、2 个 hook、5 个 ONNX 模型（约 30.7 MB）

## 说明

- 适用于上游原版 Windows 安装（自带 Python 3.7.6 toolkit）。
- 自动重打记录在 `.git/ocr-patch/apply.log`；回滚用 `.git/ocr-patch/orig/` 的原始备份。
