#!/usr/bin/env python3
"""Inspect the local runtime and workspace without reading account or data files."""

import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import sys


OPTIONAL_CLI = ("uv", "bdpan", "goofish", "magpie")
WORKSPACE_FILES = ("工作台数据.json", "工作台.html")
HOST_CHECKS = (
    "execution_location",
    "actual_workspace_write",
    "browser_access",
    "image_generation",
    "cli_versions",
    "account_authorization",
    "delivery_channel",
)
STATUS_LABELS = {
    "directory": "目录存在",
    "file": "文件存在",
    "other": "类型不符",
    "missing": "未找到",
    "unverified": "待核对",
}


def path_kind(path):
    try:
        mode = path.stat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return "missing"
    except OSError:
        return "unverified"
    if stat.S_ISDIR(mode):
        return "directory"
    if stat.S_ISREG(mode):
        return "file"
    return "other"


def inspect_workspace(path):
    kind = path_kind(path)
    result = {"kind": kind, "access": "unverified", "readable": None, "writable": None,
              "files": dict.fromkeys(WORKSPACE_FILES, "unverified")}
    if kind != "directory":
        return result

    directory_access = 0 if os.name == "nt" else os.X_OK
    result.update(
        access="apparent_only",
        readable=os.access(path, os.R_OK | directory_access),
        writable=os.access(path, os.W_OK | directory_access),
        files={name: path_kind(path / name) for name in WORKSPACE_FILES},
    )
    return result


def inspect(workspace):
    template = Path(__file__).resolve().parents[1] / "assets" / "workbench.html"
    return {
        "runtime": {
            "os": platform.system(),
            "release": platform.release(),
            "architecture": platform.machine(),
            "python_version": platform.python_version(),
            "python_executable_name": Path(sys.executable).name,
            "python_supported": sys.version_info[:2] >= (3, 9),
        },
        "workspace": inspect_workspace(workspace),
        "workbench_template": path_kind(template),
        "optional_cli": {
            name: "found" if shutil.which(name) else "missing" for name in OPTIONAL_CLI
        },
        "requires_verification": list(HOST_CHECKS),
    }


def render(report):
    runtime = report["runtime"]
    workspace = report["workspace"]
    print("闲鱼资料工作台环境检查")
    print(f"• 运行环境 {runtime['os']} {runtime['release']} / {runtime['architecture']}")
    python_status = "满足 3.9+" if runtime["python_supported"] else "请选用 3.9 或以上版本"
    print(f"• Python {runtime['python_version']}（{runtime['python_executable_name']}）{python_status}")

    directory_hints = {
        "directory": "目录存在。",
        "file": "目标是一个文件，请传入经营目录。",
        "other": "请传入经营目录。",
        "missing": "目标目录尚未找到，请核对路径。新工作区可在确定位置后初始化。",
        "unverified": "目录状态待核对，请检查当前会话的文件权限。",
    }
    print(f"• 经营目录 {directory_hints[workspace['kind']]}")
    if workspace["access"] == "apparent_only":
        read = "表面可读" if workspace["readable"] else "读权限待解决"
        write = "表面可写" if workspace["writable"] else "写权限待解决"
        print(f"  {read}，{write}。此检查只查权限，实际写入能力以当前宿主为准。")
        for name, kind in workspace["files"].items():
            label = "类型不符" if kind == "directory" else STATUS_LABELS[kind]
            print(f"  {name} · {label}")

    template = report["workbench_template"]
    label = "类型不符" if template == "directory" else STATUS_LABELS[template]
    print(f"• Skill 工作台模板 · {label}")
    if template != "file":
        print("  请确认已完整解压 Skill 包。")

    tools = "，".join(f"{name} {'已找到' if status == 'found' else '未找到'}"
                      for name, status in report["optional_cli"].items())
    print(f"• 可选命令的 PATH 检查 · {tools}")
    print("  命令版本、运行状态和账号授权在用到时验证。")
    print("• 还需在当前宿主核对实际运行位置、浏览器、生图和可用发货渠道。")


def main():
    parser = argparse.ArgumentParser(description="只读检查闲鱼资料工作台的运行环境。")
    parser.add_argument("--workspace", default=Path("."), type=Path, help="经营目录，默认当前目录")
    parser.add_argument("--json", action="store_true", help="输出可交接的结构化报告")
    args = parser.parse_args()
    try:
        workspace = args.workspace.expanduser()
    except RuntimeError:
        parser.error("无法解析用户目录，请传入实际经营目录。")
    report = inspect(workspace)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        render(report)


if __name__ == "__main__":
    main()
