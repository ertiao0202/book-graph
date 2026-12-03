#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把本地 book-graph 仓库发布到 GitHub（不需要 git，只用标准库 + REST API）。

用法：
    # 1) 先干跑，看清会改哪些文件（不发任何写请求，不需要 token）
    python3 tools/publish_github.py

    # 2) 确认无误后真发：token 只从环境变量读，不写盘、不打印
    GITHUB_TOKEN=ghp_xxx python3 tools/publish_github.py --yes \
        --branch main --tag v1.11.1 --release-notes docs/RELEASE-v1.11.1.md

安全约定：
- 默认干跑，必须显式 --yes 才会写入；
- token 从 GITHUB_TOKEN 读取（PowerShell: $env:GITHUB_TOKEN="..."），不落盘；
- 只用「创建 blob / 树 / 提交 / 更新分支」四步，失败不会破坏已有提交（先建树再动 ref）。
"""
import argparse
import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.github.com"
SKIP_DIRS = {".git", ".local", "__pycache__", "node_modules"}
SKIP_SUFFIX = (".pyc", ".pyo")


def repo_root() -> Path:
    """脚本放在 tools/ 下，仓库根目录是它的父目录。"""
    return Path(__file__).resolve().parent.parent


def collect_files(root: Path):
    """收集要发布的文件：跳过缓存/本地配置/字节码。"""
    out = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts) or rel.suffix in SKIP_SUFFIX:
            continue
        out[rel.as_posix()] = p
    return out


def git_blob_sha(path: Path) -> str:
    """本地算 git blob sha，用来和远端比对（不下载远端内容）。"""
    data = path.read_bytes()
    h = hashlib.sha1()
    h.update(f"blob {len(data)}\0".encode())
    h.update(data)
    return h.hexdigest()


class ApiError(Exception):
    pass


def api(method: str, url: str, token: str | None, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "book-graph-publish/1.0",
        "Content-Type": "application/json",
        **({"Authorization": f"Bearer {token}"} if token else {}),
    })
    import time
    last = None
    for attempt in range(1, 5):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "ignore")[:400]
            if e.code in (500, 502, 503, 504) and attempt < 4:
                last = f"HTTP {e.code}"; time.sleep(2 * attempt); continue
            raise ApiError(f"GitHub API {method} {url} → HTTP {e.code}\n{detail}")
        except Exception as e:                      # SSL/超时这类网络抖动，重试
            last = f"{type(e).__name__}: {e}"
            if attempt < 4:
                time.sleep(2 * attempt); continue
            raise ApiError(f"GitHub API {method} {url} → {last}")
    raise ApiError(f"GitHub API {method} {url} → {last}")


def die(msg):
    print(f"[错误] {msg}", file=sys.stderr)
    sys.exit(1)


def main():
    ap = argparse.ArgumentParser(description="发布 book-graph 到 GitHub（无需 git）")
    ap.add_argument("--owner", default="ertiao0202")
    ap.add_argument("--repo", default="book-graph")
    ap.add_argument("--remote-branch", default="main", help="提交到哪个远端分支")
    ap.add_argument("--branch", default=None,
                    help="新建分支发布（推荐），比如 release/v1.11.1；不给则直接推 --remote-branch")
    ap.add_argument("--message", default=None, help="提交信息（默认读 docs/RELEASE 里的标题）")
    ap.add_argument("--message-file", default=None, help="从文件读提交信息")
    ap.add_argument("--tag", default=None, help="给新提交打标签，如 v1.11.1")
    ap.add_argument("--release-notes", default=None, help="创建 GitHub Release，正文读这个文件")
    ap.add_argument("--yes", action="store_true", help="真的写入（不加只干跑）")
    ap.add_argument("--offline", action="store_true",
                    help="只列本地文件清单，不访问 GitHub（没 token/被限流时用）")
    args = ap.parse_args()

    root = repo_root()
    files = collect_files(root)
    if not files:
        die(f"在 {root} 下没找到要发布的文件")
    print(f"仓库目录：{root}")
    print(f"待发布文件：{len(files)} 个")

    if args.offline:
        for path in sorted(files):
            print(f"  {path}  ({files[path].stat().st_size} 字节)")
        print("\n（离线模式：未比对远端。去掉 --offline 并设置 GITHUB_TOKEN 可看具体差异）")
        return

    token = os.environ.get("GITHUB_TOKEN")
    token_file = root / ".local" / "gh_token.txt"      # 也可以把 token 放这里（已在 .gitignore 里）
    if not token and token_file.exists():
        token = token_file.read_text(encoding="utf-8").strip()
    if not token and args.yes:
        die("缺少 GITHUB_TOKEN 环境变量（PowerShell: $env:GITHUB_TOKEN=\"ghp_...\"）")

    base_url = f"{API}/repos/{args.owner}/{args.repo}"
    try:
        ref = api("GET", f"{base_url}/git/ref/heads/{args.remote_branch}", token)
    except ApiError:
        if args.yes:
            raise
        print("\n[提示] 读取远端失败（未认证请求容易被限流，60 次/小时/出口 IP）。\n"
              "      设一个 GITHUB_TOKEN 再跑即可正常比对；或者用 --offline 只看本地清单。\n"
              "      本地文件清单：")
        for path in sorted(files):
            print(f"  {path}")
        return
    base_sha = ref["object"]["sha"]
    commit = api("GET", f"{base_url}/git/commits/{base_sha}", token)
    base_tree = commit["tree"]["sha"]
    tree = api("GET", f"{base_url}/git/trees/{base_tree}?recursive=1", token)
    remote = {item["path"]: item["sha"] for item in tree.get("tree", [])
              if item["type"] == "blob"}

    changed, added, removed = [], [], []
    for path, p in files.items():
        sha = git_blob_sha(p)
        if path not in remote:
            added.append(path)
        elif remote[path] != sha:
            changed.append(path)
    for path in remote:
        if path not in files:
            removed.append(path)

    print(f"\n基线提交：{base_sha[:10]}（{args.remote_branch}）")
    print(f"新增 {len(added)} · 修改 {len(changed)} · 删除 {len(removed)} · 未变 {len(files) - len(added) - len(changed)}")
    for tag, items in (("新增", added), ("修改", changed), ("删除", removed)):
        for it in items:
            print(f"  [{tag}] {it}")

    if not (added or changed or removed):
        print("\n远端已经是最新，无需发布。")
        return
    if not args.yes:
        print("\n（干跑模式，未写入。确认后加 --yes 再跑一次）")
        return

    # 1) 上传变更文件的 blob
    new_entries = []
    for path in sorted(added + changed):
        data = files[path].read_bytes()
        blob = api("POST", f"{base_url}/git/blobs", token, {
            "content": base64.b64encode(data).decode(),
            "encoding": "base64",
        })
        new_entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        print(f"  已上传 {path}")
    for path in removed:
        new_entries.append({"path": path, "mode": "100644", "type": "blob", "sha": None})

    # 2) 建树（基于已有树，只覆盖变更项）
    new_tree = api("POST", f"{base_url}/git/trees", token, {
        "base_tree": base_tree, "tree": new_entries})
    print(f"  已建树 {new_tree['sha'][:10]}")

    # 3) 提交
    message = args.message or ""
    if args.message_file:
        message = Path(args.message_file).read_text(encoding="utf-8")
    if not message:
        die("缺少提交信息：用 --message 或 --message-file 指定")
    new_commit = api("POST", f"{base_url}/git/commits", token, {
        "message": message, "tree": new_tree["sha"], "parents": [base_sha]})
    print(f"  已建提交 {new_commit['sha'][:10]}")

    # 4) 更新分支
    if args.branch:
        api("POST", f"{base_url}/git/refs", token, {
            "ref": f"refs/heads/{args.branch}", "sha": new_commit["sha"]})
        print(f"  已创建分支 {args.branch}")
        print(f"  下一步：去 GitHub 开 PR {args.branch} → {args.remote_branch}")
    else:
        api("PATCH", f"{base_url}/git/refs/heads/{args.remote_branch}", token, {
            "sha": new_commit["sha"], "force": False})
        print(f"  已更新 {args.remote_branch}")

    if args.tag:
        ref_name = f"refs/tags/{args.tag}"
        try:
            api("POST", f"{base_url}/git/refs", token,
                {"ref": ref_name, "sha": new_commit["sha"]})
            print(f"  已打标签 {args.tag}")
        except SystemExit:
            print(f"  [跳过] 标签 {args.tag} 已存在")

    if args.release_notes:
        body = Path(args.release_notes).read_text(encoding="utf-8")
        rel = api("POST", f"{base_url}/releases", token, {
            "tag_name": args.tag or args.release_notes,
            "name": args.tag or "release",
            "body": body,
        })
        print(f"  已创建 Release：{rel.get('html_url', '')}")

    print("\n完成。")


if __name__ == "__main__":
    main()
