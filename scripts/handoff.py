#!/usr/bin/env python3
"""Preview and apply one product handoff without replacing the whole workspace."""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

sys.dont_write_bytecode = True

from workbench import LIMIT, STATE, check_links, refresh, require, row, validate


PACKET_LIMIT = 2 * LIMIT + 4096
LOCK = ".xianyu-handoff.lock"
BACKUPS = "工作台备份"
SHANGHAI = timezone(timedelta(hours=8))
LABELS = {
    "name": "商品名称",
    "summary": "商品摘要",
    "price": "展示价格",
    "stages": "阶段状态",
    "assets": "资产索引",
    "approvals": "确认记录",
    "history": "进度记录",
    "nextAction": "下一步",
    "marketplace": "货架回执",
    "delivery": "发货记录",
}


def read_bytes(path, limit=LIMIT):
    require(path.is_file() and not path.is_symlink(), str(path), "请使用普通文件")
    with path.open("rb") as file:
        content = file.read(limit + 1)
    require(len(content) <= limit, path.name, "文件超过大小限制")
    return content


def decode(content):
    return json.loads(content.decode("utf-8-sig"))


def encode(data, *, pretty=False):
    formatting = {"indent": 2} if pretty else {"separators": (",", ":")}
    return (json.dumps(data, ensure_ascii=False, allow_nan=False, **formatting) + "\n").encode("utf-8")


def load_state(path):
    content = read_bytes(path)
    data = decode(content)
    validate(data)
    return content, data


def product_index(state, product_id):
    return next((index for index, entry in enumerate(state["products"]) if entry["id"] == product_id), None)


def product_at(state, index):
    return state["products"][index] if index is not None else None


def validate_packet(packet):
    row(packet, "交接包", "handoffVersion workspaceName productId baseProduct product",
        nested=("handoffVersion", "baseProduct", "product"), required=("workspaceName", "productId"))
    require(type(packet["handoffVersion"]) is int and packet["handoffVersion"] == 1,
            "交接包版本", "当前支持版本 1")
    before = packet["baseProduct"]
    after = packet["product"]
    workspace = {"name": packet["workspaceName"], "updatedAt": datetime.now(SHANGHAI).isoformat()}
    for entry in [after] if before is None else [before, after]:
        validate({"schemaVersion": 1, "workspace": workspace, "candidates": [], "products": [entry]})
        require(entry["id"] == packet["productId"], "商品 ID", "交接包和商品记录中的 ID 应一致")
    require(before != after, "交接包", "商品没有改动")
    if before is not None:
        old = before["history"]
        require(after["history"][:len(old)] == old, "进度记录", "保留原有记录并在末尾追加")
    return packet


def make_packet(args):
    _, before = load_state(args.base)
    _, after = load_state(args.updated)
    name = before["workspace"]["name"]
    require(name == after["workspace"]["name"], "工作区", "前后两份台账名称应一致")
    updated = product_at(after, product_index(after, args.product))
    require(updated is not None, "商品 ID", "在工作后的台账中找不到该商品")
    packet = validate_packet({
        "handoffVersion": 1,
        "workspaceName": name,
        "productId": args.product,
        "baseProduct": product_at(before, product_index(before, args.product)),
        "product": updated,
    })
    content = encode(packet, pretty=True)
    require(len(content) <= PACKET_LIMIT, "交接包", "文件超过大小限制")
    if args.output:
        with args.output.open("xb") as file:
            file.write(content)
        print(f"已生成交接包 {args.output}")
    else:
        sys.stdout.write(content.decode("utf-8"))


def merge(root, data, packet):
    require(data["workspace"]["name"] == packet["workspaceName"],
            "工作区", "名称不匹配，请确认选中的本机目录")
    index = product_index(data, packet["productId"])
    previous = product_at(data, index)
    replacement = packet["product"]
    require(previous != replacement, "交接包", "该商品已处于交接后的状态")
    require(previous == packet["baseProduct"], "商品版本冲突",
            "本机商品已变动，请以最新记录为基准重新准备交接包")
    if index is None:
        data["products"].append(replacement)
    else:
        data["products"][index] = replacement
    data["workspace"]["updatedAt"] = datetime.now(SHANGHAI).isoformat(timespec="seconds")
    check_links(root, validate(data))
    content = encode(data, pretty=True)
    if len(content) > LIMIT:
        content = encode(data)
    require(len(content) <= LIMIT, STATE, "合并后的台账超过 2 MiB，需先归档已完成的商品")
    if previous is None:
        print(f"将新增商品 {replacement['name']!r}（{packet['productId']}）")
    else:
        changes = [label for field, label in LABELS.items() if previous[field] != replacement[field]]
        print(f"将更新商品 {replacement['name']!r}（{packet['productId']}）的{'、'.join(changes)}")
    return content


def snapshot(directory, content, prefix, suffix):
    with NamedTemporaryFile(mode="wb", dir=directory, prefix=prefix, suffix=suffix,
                            delete=False) as file:
        path = Path(file.name)
        try:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            file.close()
            path.unlink(missing_ok=True)
            raise
    return path


def apply(root, state_path, packet):
    lock = root / LOCK
    try:
        lock.touch(exist_ok=False)
    except FileExistsError:
        raise ValueError("已有交接在进行，请稍后复查。若上次意外退出，先确认没有交接进程运行。") from None
    try:
        original, data = load_state(state_path)
        content = merge(root, data, packet)

        backups = root / BACKUPS
        require(not backups.is_symlink(), BACKUPS, "请使用工作区内的普通目录")
        backups.mkdir(exist_ok=True)
        prefix = datetime.now(SHANGHAI).strftime("工作台数据-%Y%m%d-%H%M%S-")
        backup = snapshot(backups, original, prefix, ".json")
        updated = snapshot(root, content, ".handoff-", ".tmp")
        try:
            require(read_bytes(state_path) == original, STATE,
                    "交接期间台账被改动，请核对最新数据后重新检查")
            os.replace(updated, state_path)
        finally:
            updated.unlink(missing_ok=True)
        print(f"已合并台账。原文件备份为 {backup}")
        try:
            refresh(root)
        except (OSError, ValueError, RuntimeError) as error:
            print(f"台账合并成功，HTML 更新失败。修复后只需运行 workbench.py refresh。{error}",
                  file=sys.stderr)
            return 2
    finally:
        lock.unlink(missing_ok=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    make = commands.add_parser("make", help="从前后两份台账提取一件商品的交接包")
    make.add_argument("base", type=Path, help="交接前的工作台数据 JSON")
    make.add_argument("updated", type=Path, help="完成任务后的工作台数据 JSON")
    make.add_argument("--product", required=True, help="稳定的商品 ID")
    make.add_argument("--output", type=Path, help="交接包路径，已有文件会保留")
    for action, help_text in (("check", "只预览交接"), ("apply", "备份并合并交接")):
        command = commands.add_parser(action, help=help_text)
        command.add_argument("workspace", type=Path, help="目标经营工作区")
        command.add_argument("packet", type=Path, help="单商品交接包 JSON")
    args = parser.parse_args()
    try:
        if args.action == "make":
            make_packet(args)
        else:
            root = args.workspace.expanduser().resolve()
            state_path = root / STATE
            packet = validate_packet(decode(read_bytes(args.packet, PACKET_LIMIT)))
            if args.action == "apply":
                return apply(root, state_path, packet)
            _, data = load_state(state_path)
            merge(root, data, packet)
            print("检查通过，尚未修改台账。")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"交接失败。{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
