#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""ALAS one-click fix (Windows).

给「上游原版 ALAS 安装」打两层补丁：
  1) OCR: cnocr/mxnet -> onnxruntime（5 个 ONNX 模型 + 移植版 al_ocr.py）
  2) 环境: numpy 升到 1.21.6 / onnxruntime 1.14.1（clean pip 安装到 toolkit），
     并在 toolkit site-packages 放 sitecustomize.py：
       - 移除 PIP_REQUIRE_VIRTUALENV 对本 toolkit 的限制，让 ALAS 自带的 pip 步骤顺利执行
       - 把 OpenBLAS/OpenMP 线程限到 2（多核机器上可省下大量提交内存）
  3) 自动重打: 在 .git/hooks 安装 reference-transaction / post-checkout hook，
     ALAS 启动器 AutoUpdate 执行 `git reset --hard origin/master` 后自动把
     补丁重新打上（补丁存 .git/ocr-patch/ocr.patch，原文件备份在 orig/）。

用法:
  fix-alas.bat <把 ALAS 安装文件夹拖到它上面>     一键修复（唯一会打补丁的入口）
  python fix_alas.py --alas <ALAS目录>              命令行等价
  python fix_alas.py --alas <ALAS目录> --check      只体检，不改动
  python fix_alas.py --alas <ALAS目录> --force      即使 ALAS 正在运行也继续（不推荐）

传入 ALAS 安装文件夹即可开始。
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
PAYLOAD = HERE / "payload"
MODEL_NAMES = ["azur_lane", "azur_lane_jp", "cnocr", "jp", "tw"]
OCR_REL = Path("module/ocr/al_ocr.py")
REQ_REL = Path("requirements.txt")
REQIN_REL = Path("requirements-in.txt")
SITE_REL = Path("toolkit/Lib/site-packages/sitecustomize.py")
PATCHDIR_REL = Path(".git/ocr-patch")
NUMPY_VER = "1.21.6"
ORT_VER = "1.14.1"
ORT_LOCK_LINE = "onnxruntime==1.14.1       # via -r requirements-in.txt"
SITE_MARK = "OPENBLAS_NUM_THREADS"


def info(msg: str = "") -> None:
    print(msg, flush=True)


# ----------------------------------------------------------------------------
# discovery / validation
# ----------------------------------------------------------------------------
def is_alas(p: Path) -> bool:
    return (
        (p / OCR_REL).is_file()
        and (p / "toolkit" / "python.exe").is_file()
        and (p / ".git").is_dir()
    )


def running_alas(root: Path) -> list[tuple[int, str]]:
    """Return [(pid, cmdline)] of toolkit python processes under this ALAS."""
    esc = str(root).replace("'", "''")
    ps = (
        "$ErrorActionPreference='SilentlyContinue'; "
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe' OR Name='pythonw.exe'\" | "
        "Where-Object { $_.ExecutablePath -like '" + esc + "\\*' } | "
        "ForEach-Object { \"$($_.ProcessId)|$($_.CommandLine)\" }"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=30,
        )
    except Exception:
        return []
    res: list[tuple[int, str]] = []
    for line in out.stdout.splitlines():
        line = line.strip()
        if "|" in line:
            pid, _, cmd = line.partition("|")
            try:
                res.append((int(pid), cmd))
            except ValueError:
                pass
    return res


# ----------------------------------------------------------------------------
# I/O helpers
# ----------------------------------------------------------------------------
def read_text(p: Path) -> str:
    with open(p, "r", encoding="utf-8", newline="") as f:
        return f.read()


def write_text(p: Path, s: str) -> None:
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(s)


def tk_env() -> dict:
    env = os.environ.copy()
    env.pop("PIP_REQUIRE_VIRTUALENV", None)
    env.pop("PYTHONPATH", None)
    return env


def tk_python(root: Path) -> str:
    return str(root / "toolkit" / "python.exe")


def git_exe(root: Path) -> str:
    p = root / "toolkit" / "Git" / "mingw64" / "bin" / "git.exe"
    return str(p) if p.exists() else "git"


# ----------------------------------------------------------------------------
# payload edits
# ----------------------------------------------------------------------------
def patch_req_in(text: str) -> str:
    eol = "\r\n" if "\r\n" in text else "\n"
    out: list[str] = []
    have_ort = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("numpy=="):
            out.append(re.sub(r"^numpy==[0-9.]+", "numpy==" + NUMPY_VER, line))
        elif s.startswith("cnocr==") or s.startswith("gluoncv==") or s.startswith("mxnet=="):
            # mxnet line -> onnxruntime line (keeps the # Ocr section position)
            if s.startswith("mxnet==") and not have_ort:
                out.append("onnxruntime==" + ORT_VER)
                have_ort = True
            continue
        else:
            if s.startswith("onnxruntime=="):
                have_ort = True
            out.append(line)
    if not have_ort:
        out.append("onnxruntime==" + ORT_VER)
    return eol.join(out) + eol


def patch_req_lock(text: str) -> str:
    eol = "\r\n" if "\r\n" in text else "\n"
    out: list[str] = []
    have_ort = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("numpy=="):
            out.append(re.sub(r"^numpy==[0-9.]+", "numpy==" + NUMPY_VER, line))
            continue
        if s.startswith(("cnocr==", "gluoncv==", "graphviz==", "mxnet==")):
            continue
        if s.startswith("onnxruntime=="):
            have_ort = True
        out.append(line)
    if not have_ort:
        placed = False
        for i, line in enumerate(out):
            if line.strip().startswith("numpy=="):
                out.insert(i + 1, ORT_LOCK_LINE)
                placed = True
                break
        if not placed:
            out.append(ORT_LOCK_LINE)
    return eol.join(out) + eol


def install_sitecustomize(root: Path, orig_dir: Path) -> None:
    site = root / SITE_REL
    payload = read_text(PAYLOAD / "sitecustomize.py")
    existing = read_text(site) if site.exists() else ""
    if SITE_MARK in existing and "PIP_REQUIRE_VIRTUALENV" in existing:
        new = payload  # ours, refresh
    elif existing.strip():
        # foreign sitecustomize: back it up and append our block
        bak = orig_dir / "sitecustomize.py.foreign"
        if not bak.exists():
            shutil.copyfile(site, bak)
        new = existing.rstrip() + "\n\n" + payload
    else:
        new = payload
    site.parent.mkdir(parents=True, exist_ok=True)
    write_text(site, new)


def pip_install(root: Path) -> None:
    cmd = [
        tk_python(root), "-m", "pip", "install", "--disable-pip-version-check",
        "numpy==" + NUMPY_VER, "onnxruntime==" + ORT_VER,
    ]
    info("  $ " + " ".join(cmd))
    r = subprocess.run(
        cmd, cwd=str(root), env=tk_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", timeout=900,
    )
    lines = r.stdout.strip().splitlines()
    for line in lines[-5:]:
        info("    " + line)
    if r.returncode != 0:
        raise RuntimeError("pip install failed (exit %s)" % r.returncode)


def write_hooks(root: Path) -> None:
    hooks = root / ".git" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    for name in ("reference-transaction", "post-checkout"):
        data = (PAYLOAD / (name + ".hook")).read_bytes()
        (hooks / name).write_bytes(data)


def refresh_patch(root: Path, patchdir: Path) -> bool:
    """Write git diff of the 3 tracked files into patchdir/ocr.patch."""
    r = subprocess.run(
        [git_exe(root), "diff", "--", OCR_REL.as_posix(), REQ_REL.as_posix(), REQIN_REL.as_posix()],
        cwd=str(root), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
    )
    if r.returncode != 0:
        raise RuntimeError("git diff failed: " + r.stderr.decode("utf-8", "replace")[:300])
    if not r.stdout.strip():
        return False
    (patchdir / "ocr.patch").write_bytes(r.stdout)
    return True


def verify(root: Path) -> str:
    code = (
        "import sys, ctypes\n"
        "sys.path.insert(0, r'.')\n"
        "import numpy, onnxruntime\n"
        "from module.ocr.al_ocr import AlOcr\n"
        "print('IMPORT_OK', numpy.__version__, onnxruntime.__version__, ('mxnet' in sys.modules))\n"
    )
    r = subprocess.run(
        [tk_python(root), "-c", code], cwd=str(root), env=tk_env(),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    out = r.stdout.strip().splitlines()
    for line in out:
        if line.startswith("IMPORT_OK"):
            return line
    raise RuntimeError("verify failed:\n" + "\n".join(out[-12:]))


# ----------------------------------------------------------------------------
# status
# ----------------------------------------------------------------------------
def probe(root: Path) -> dict:
    st: dict = {}
    ocr_text = read_text(root / OCR_REL) if (root / OCR_REL).exists() else ""
    st["ocr_code"] = ("import onnxruntime" in ocr_text
                      and not re.search(r"(?m)^\s*from\s+cnocr\s+import|^\s*import\s+mxnet", ocr_text))
    st["models"] = sum(1 for n in MODEL_NAMES if (root / "bin" / "cnocr_models" / n / (n + ".onnx")).is_file())
    req = read_text(root / REQ_REL) if (root / REQ_REL).exists() else ""
    st["req_patched"] = ("onnxruntime==" in req and ("mxnet==" not in req) and ("cnocr==" not in req)
                         and ("numpy==" + NUMPY_VER) in req)
    site = root / SITE_REL
    st["site_env"] = site.exists() and "PIP_REQUIRE_VIRTUALENV" in read_text(site) and SITE_MARK in read_text(site)
    st["hook_ref"] = (root / ".git" / "hooks" / "reference-transaction").is_file()
    st["patch_file"] = (root / PATCHDIR_REL / "ocr.patch").is_file()
    st["orig_backup"] = (root / PATCHDIR_REL / "orig" / "al_ocr.py").is_file()
    code = (
        "import json\n"
        "try:\n"
        "    import numpy; n=numpy.__version__\n"
        "except Exception:\n"
        "    n=None\n"
        "try:\n"
        "    import onnxruntime as o; r=o.__version__\n"
        "except Exception:\n"
        "    r=None\n"
        "print('VER=' + json.dumps([n, r]))\n"
    )
    try:
        r = subprocess.run(
            [tk_python(root), "-c", code], cwd=str(root), env=tk_env(),
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=120,
        )
        line = [x for x in r.stdout.splitlines() if x.startswith("VER=")]
        if line:
            import json
            nv, ov = json.loads(line[-1][4:])
            st["numpy_installed"] = nv
            st["ort_installed"] = ov
    except Exception:
        st["numpy_installed"] = None
        st["ort_installed"] = None
    return st


def print_status(root: Path) -> None:
    st = probe(root)
    pids = running_alas(root)
    info("ALAS: " + str(root))
    info("正在运行: " + ("是 (%d 个 toolkit python 进程)" % len(pids) if pids else "否"))
    info("  [%s] module/ocr/al_ocr.py = ONNX 版" % ("OK" if st["ocr_code"] else "--"))
    info("  [%s] ONNX 模型 %d/5" % ("OK" if st["models"] == 5 else "--", st["models"]))
    info("  [%s] requirements.txt 已换栈 (numpy %s / ort)" % ("OK" if st["req_patched"] else "--", NUMPY_VER))
    info("  [%s] 已安装 numpy=%s  onnxruntime=%s" % (
        "OK" if st.get("numpy_installed") == NUMPY_VER and st.get("ort_installed") == ORT_VER else "--",
        st.get("numpy_installed"), st.get("ort_installed")))
    info("  [%s] sitecustomize: 线程上限 + 去 PIP_REQUIRE_VIRTUALENV" % ("OK" if st["site_env"] else "--"))
    info("  [%s] 自动重打 hook (reference-transaction)" % ("OK" if st["hook_ref"] else "--"))
    info("  [%s] .git/ocr-patch/ocr.patch + orig 备份" % ("OK" if st["patch_file"] and st["orig_backup"] else "--"))


# ----------------------------------------------------------------------------
# apply
# ----------------------------------------------------------------------------
def apply_fix(root: Path, skip_pip: bool = False) -> None:
    for f in ("al_ocr.py", "sitecustomize.py", "reference-transaction.hook", "post-checkout.hook"):
        if not (PAYLOAD / f).is_file():
            raise RuntimeError("payload 缺少 " + f)
    for n in MODEL_NAMES:
        if not (PAYLOAD / "models" / (n + ".onnx")).is_file():
            raise RuntimeError("payload 缺少模型 " + n)

    patchdir = root / PATCHDIR_REL
    orig = patchdir / "orig"
    orig.mkdir(parents=True, exist_ok=True)

    # backup pristine tracked files (only if the install is still unpatched)
    cur_ocr = read_text(root / OCR_REL)
    if "import onnxruntime" not in cur_ocr:
        for rel in (OCR_REL, REQ_REL, REQIN_REL):
            dst = orig / rel.name
            if not dst.exists():
                shutil.copyfile(root / rel, dst)
        info("  [1/6] 已备份原文件 -> .git/ocr-patch/orig/")
    else:
        info("  [1/6] OCR 已是 ONNX 版，备份目录保持不变")

    # 2) code + models
    shutil.copyfile(PAYLOAD / "al_ocr.py", root / OCR_REL)
    for n in MODEL_NAMES:
        d = root / "bin" / "cnocr_models" / n
        d.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PAYLOAD / "models" / (n + ".onnx"), d / (n + ".onnx"))
    info("  [2/6] al_ocr.py + 5 个 ONNX 模型 已写入")

    # 3) requirements
    ri = read_text(root / REQIN_REL)
    rt = read_text(root / REQ_REL)
    new_ri = patch_req_in(ri)
    new_rt = patch_req_lock(rt)
    if new_ri != ri:
        write_text(root / REQIN_REL, new_ri)
    if new_rt != rt:
        write_text(root / REQ_REL, new_rt)
    info("  [3/6] requirements 已改: numpy %s, onnxruntime %s, 去除 mxnet/cnocr/gluoncv" % (NUMPY_VER, ORT_VER))

    # 4) sitecustomize (must be in place before pip so PIP_REQUIRE_VIRTUALENV is dropped)
    install_sitecustomize(root, orig)
    info("  [4/6] sitecustomize.py: 线程上限=2, PIP_REQUIRE_VIRTUALENV 已摘除")

    # 5) deps
    if skip_pip:
        info("  [5/6] (skip pip: --skip-pip)")
    else:
        pip_install(root)
        info("  [5/6] numpy + onnxruntime 已安装到 toolkit")

    # 6) hooks + patch
    write_hooks(root)
    if not refresh_patch(root, patchdir):
        raise RuntimeError("git diff 为空：似乎没有可保存的补丁（当前文件已与 HEAD 一致？）")
    readme = patchdir / "README.txt"
    if not readme.exists():
        write_text(readme,
                   "ALAS one-click patch payload\r\n"
                   "  ocr.patch : git diff of module/ocr/al_ocr.py + requirements*.txt\r\n"
                   "  orig/     : pre-patch copies\r\n"
                   "  hooks     : .git/hooks/reference-transaction + post-checkout\r\n")
    info("  [6/6] hook 与 .git/ocr-patch/ocr.patch 已就绪")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="ALAS 一键修复：OCR 换 ONNX Runtime + 内存/线程优化 + 自动重打补丁")
    ap.add_argument("path", nargs="?", help="ALAS 安装目录（把 ALAS 文件夹拖到 fix-alas.bat 上即可）")
    ap.add_argument("--alas", dest="alas", help="ALAS 安装目录（等价于位置参数）")
    ap.add_argument("--check", action="store_true", help="只体检，不修改")
    ap.add_argument("--force", action="store_true", help="ALAS 正在运行时也继续（不推荐）")
    ap.add_argument("--skip-pip", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    target = args.alas or args.path
    if not target:
        info("请把 ALAS 安装文件夹拖到 fix-alas.bat 上，或运行: python fix_alas.py --alas <ALAS目录>")
        return 1
    root = Path(target).expanduser().resolve()
    if not is_alas(root):
        info("请拖入包含 module/ocr/al_ocr.py、toolkit/python.exe 和 .git 的 ALAS 安装目录：" + str(root))
        return 1

    if args.check:
        print_status(root)
        return 0

    pids = running_alas(root)
    if pids and not args.force:
        info("检测到 ALAS 正在运行（%d 个 toolkit python 进程）：" % len(pids))
        for pid, cmd in pids[:5]:
            info("  PID %d  %s" % (pid, (cmd or "")[:110]))
        info("请先在托盘/窗口完全退出 ALAS（或任务管理器结束 Alas.exe + toolkit python）后再运行本工具。")
        info("（如确需继续可加 --force。）")
        return 2

    info("ALAS: " + str(root))
    info("开始修复 ...")
    try:
        apply_fix(root, skip_pip=args.skip_pip)
        line = verify(root)
        info("验证: " + line)
    except Exception as exc:
        info("未完成: " + str(exc))
        return 1

    info("")
    info("完成。请启动（或重启）Alas.exe。以后每次自动更新后 reference-transaction hook 会重新打上补丁。")
    info("体检可随时运行: python fix_alas.py --alas <ALAS目录> --check")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
