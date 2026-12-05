#!/usr/bin/env python3
"""Initialize, validate, and render a local Xianyu workbench without dependencies."""

import argparse
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
from tempfile import NamedTemporaryFile

ASSETS = Path(__file__).resolve().parents[1] / "assets"
STATE = "工作台数据.json"
VIEW = "工作台.html"
MARKER = "__WORKSPACE_DATA__"
DEMO_BLOCK = re.compile(r'<script type="application/json" id="demo-data">.*?</script>\n', re.S)
STAGES = ("research", "prepare", "listing", "publish", "delivery")
STAGE_STATUS = ("todo", "doing", "review", "blocked", "done", "skipped")
KINDS = ("brief", "source", "package", "title", "description", "image", "delivery", "other")
LIMIT = 2 * 1024 * 1024


def require(condition, location, message):
    if not condition:
        raise ValueError(f"{location}：{message}")


def row(obj, location, fields, *, nested=(), choices=None, required=()):
    keys = set(fields.split())
    require(isinstance(obj, dict) and obj.keys() == keys, location,
            f"对象字段应为 {'、'.join(fields.split())}")
    for key in keys.difference(nested):
        require(isinstance(obj[key], str), f"{location}.{key}", "应为字符串")
    for key in required:
        require(obj[key].strip(), f"{location}.{key}", "不能为空")
    for key, valid in (choices or {}).items():
        require(obj[key] in valid, f"{location}.{key}", "可选值为 " + "、".join(valid))
    return obj


def entries(obj, key):
    require(isinstance(obj[key], list), key, "应为数组")
    return enumerate(obj[key], start=1)


def unique_id(item, seen, location):
    require(item["id"] not in seen, location, "ID 重复")
    seen.add(item["id"])


def timestamp(value, location):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{location}：应为含时区的 ISO 8601 时间") from None
    require(parsed.utcoffset() is not None, location, "缺少时区")


def relative_asset(value, location):
    segments = value.split("/")
    require(not re.search(r'[\\:%?#<>|"*\x00-\x1f\x7f]', value)
            and all(segment.strip() == segment and segment not in ("", ".", "..")
                    for segment in segments),
            location, "应为工作区内相对文件路径")
    return PurePosixPath(value)


def validate(data):
    row(data, "数据", "schemaVersion workspace candidates products",
        nested=("schemaVersion", "workspace", "candidates", "products"))
    require(type(data["schemaVersion"]) is int and data["schemaVersion"] == 1,
            "schemaVersion", "当前支持版本 1")
    workspace = row(data["workspace"], "workspace", "name updatedAt", required=("name",))
    timestamp(workspace["updatedAt"], "workspace.updatedAt")
    candidate_ids = set()
    for number, candidate in entries(data, "candidates"):
        location = f"candidates[{number}]"
        row(candidate, location, "id name summary source status", required=("id", "name"),
            choices={"status": ("candidate", "deferred", "selected")})
        unique_id(candidate, candidate_ids, location)

    product_ids = set()
    paths = []
    for number, product in entries(data, "products"):
        location = f"products[{number}]"
        row(product, location, "id name summary price stages assets approvals history "
            "nextAction marketplace delivery",
            nested=("stages", "assets", "approvals", "history", "marketplace", "delivery"),
            required=("id", "name"))
        unique_id(product, product_ids, location)
        stages = row(product["stages"], location + ".stages", " ".join(STAGES), nested=STAGES)
        for key, stage in stages.items():
            row(stage, f"{location}.stages.{key}", "status note",
                choices={"status": STAGE_STATUS})
        for index, asset in entries(product, "assets"):
            field = f"{location}.assets[{index}]"
            row(asset, field, "kind label path", required=("label",), choices={"kind": KINDS})
            paths.append(relative_asset(asset["path"], field + ".path"))

        for index, approval in entries(product, "approvals"):
            field = f"{location}.approvals[{index}]"
            row(approval, field, "stage status scope at", required=("scope",),
                choices={"stage": STAGES, "status": ("pending", "approved", "declined")})
            if approval["at"] or approval["status"] != "pending":
                timestamp(approval["at"], field + ".at")

        for index, event in entries(product, "history"):
            field = f"{location}.history[{index}]"
            row(event, field, "at stage note", required=("note",), choices={"stage": STAGES})
            timestamp(event["at"], field + ".at")

        row(product["marketplace"], location + ".marketplace", "itemId status",
            choices={"status": ("unlisted", "review", "live", "unknown")})
        delivery = row(product["delivery"], location + ".delivery", "status expiresAt",
                       choices={"status": ("off", "prepared", "enabled", "verified")})
        if delivery["expiresAt"]:
            try:
                date.fromisoformat(delivery["expiresAt"])
            except ValueError:
                raise ValueError(f"{location}.delivery.expiresAt：应为 YYYY-MM-DD") from None
    return paths


def check_links(root, paths):
    for path in sorted(set(paths)):
        resolved = root.joinpath(*path.parts)
        require(resolved.resolve().is_relative_to(root), "资产路径", f"{path} 指向工作区外")
        if not resolved.is_file():
            print(f"资产未在当前工作区找到：{path}", file=sys.stderr)


def read_state(root):
    state = root / STATE
    require(not state.is_symlink(), STATE, "请使用普通文件")
    require(state.stat().st_size <= LIMIT, STATE, "文件超过 2 MiB")
    data = json.loads(state.read_text(encoding="utf-8-sig"))
    return data, validate(data)


def refresh(root, *, check_only=False):
    data, paths = read_state(root)
    check_links(root, paths)
    if check_only:
        print(f"台账格式通过：{root / STATE}")
        return

    template = (ASSETS / "workbench.html").read_text(encoding="utf-8")
    require(template.count(MARKER) == 1, VIEW, "找不到唯一的数据嵌入位置")
    template = DEMO_BLOCK.sub("", template, count=1)
    require('id="demo-data"' not in template, VIEW, "无法分离演示数据")
    embedded = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    embedded = embedded.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            temporary.write(template.replace(MARKER, embedded, 1))
            temporary.close()
            os.replace(temporary_path, root / VIEW)
        finally:
            temporary_path.unlink(missing_ok=True)
    print(f"工作台已生成：{root / VIEW}")


def has_receipt(product, stage, kind, item_id):
    for event in product["history"]:
        if event["stage"] != stage:
            continue
        parts = [part.strip() for part in event["note"].split("｜", 2)]
        if len(parts) == 3 and parts[:2] == [kind, item_id] and parts[2]:
            return True
    return False


def audit_product(root, product, image_count):
    stage = product["stages"]
    files = {kind: set() for kind in KINDS}
    for asset in product["assets"]:
        path = root.joinpath(*PurePosixPath(asset["path"]).parts).resolve()
        require(path.is_relative_to(root), "资产路径", "索引指向工作区外")
        kind = asset["kind"]
        if kind == "image" and path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            continue
        if path.is_file() and path.stat().st_size:
            files[kind].add(path)
    if stage["prepare"]["status"] == "done" and not files["package"]:
        yield "资料整理显示完成，找不到非空的买家成品文件。"
    if stage["listing"]["status"] in ("review", "done"):
        if not files["title"] or not files["description"]:
            yield "上架物料已待审或完成，标题或描述文件缺失。"
        if len(files["image"]) < image_count:
            yield f"上架物料已待审或完成，实际登记的详情图只有 {len(files['image'])}/{image_count} 张。"
    market = product["marketplace"]
    item_id = market["itemId"].strip()
    if market["status"] in ("review", "live") or stage["publish"]["status"] == "done":
        if not item_id or not has_receipt(product, "publish", "发布回执", item_id):
            yield "有已提交或已发布状态，请核对商品 ID 并补记发布回执。"
    if product["delivery"]["status"] == "verified":
        if not item_id or not has_receipt(product, "delivery", "发货验收", item_id):
            yield "发货显示已验证，请核对绑定的商品 ID 并补记试发或交付回执。"
    expires_at = product["delivery"]["expiresAt"]
    today = datetime.now(timezone(timedelta(hours=8))).date()
    if expires_at and product["delivery"]["status"] != "off" and date.fromisoformat(expires_at) <= today:
        yield "发货分享已到期或今天到期，请核对有效性。"


def audit(root, product_id, image_count):
    data, _ = read_state(root)
    products = [product for product in data["products"] if not product_id or product["id"] == product_id]
    require(not product_id or products, "商品 ID", "当前台账找不到指定商品")
    pending = []
    for product in products:
        pending.extend(f"{product['id']} · {finding}"
                       for finding in audit_product(root, product, image_count))
    if pending:
        print("\n".join(pending), file=sys.stderr)
        print(f"验收预检发现 {len(pending)} 个待核对项，台账未更改。")
        return 2
    print(f"已预检 {len(products)} 件商品的资产索引和回执记录。")
    return 0


def initialize(root, name):
    root.mkdir(parents=True, exist_ok=True)
    state = root / STATE
    data = {
        "schemaVersion": 1,
        "workspace": {
            "name": name or root.name or "闲鱼虚拟资料工作区",
            "updatedAt": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        },
        "candidates": [],
        "products": [],
    }
    try:
        with state.open("x", encoding="utf-8") as new_file:
            json.dump(data, new_file, ensure_ascii=False, indent=2)
            new_file.write("\n")
    except FileExistsError:
        print(f"沿用现有台账：{state}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("init", "check", "refresh", "audit"):
        command = commands.add_parser(action)
        command.add_argument("workspace", type=Path, help="经营工作区根目录")
        if action == "init":
            command.add_argument("--name", help="新工作区名称")
        if action == "audit":
            command.add_argument("--product", help="只预检一个商品 ID")
            command.add_argument("--listing-images", type=int, default=6,
                                 help="已约定的详情图最低张数，默认 6")
    args = parser.parse_args()
    try:
        root = args.workspace.expanduser().resolve()
        if args.action == "audit":
            require(args.listing_images >= 0, "详情图张数", "不能小于 0")
            return audit(root, args.product, args.listing_images)
        if args.action == "init":
            initialize(root, args.name)
        refresh(root, check_only=args.action == "check")
    except (OSError, ValueError, RuntimeError) as error:
        print(f"工作台更新失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
