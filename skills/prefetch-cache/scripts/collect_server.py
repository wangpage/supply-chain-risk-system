#!/usr/bin/env python3
"""Prefetch-cache HTTP 入口 — 契约 A 实现。

被 astrbot-plugin-coding-agent 在 /code 或 /run 提交沙盒前非阻塞调用,
将本次代码中的 pip/apt/git 依赖追加到项目 manifest.json 的 dynamic_entries,
并按策略触发 smart_download_single.sh (小包/高网速时立即下载)。

启动:
    uvicorn collect_server:app --host 0.0.0.0 --port 9100
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI
from pydantic import BaseModel

# 复用同目录下已有的解析逻辑(避免重复实现正则白名单等)
sys.path.insert(0, str(Path(__file__).parent))
from collect_dependencies import (  # type: ignore
    collect_apt_dependencies,
    collect_pip_dependencies,
    collect_git_repos,
)

SKILL_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = Path(os.getenv("PREFETCH_MANIFEST", SKILL_ROOT / "manifest.json"))
SMART_DL = SKILL_ROOT / "scripts" / "smart_download_single.sh"
ENABLE_INLINE_DL = os.getenv("PREFETCH_INLINE_DOWNLOAD", "false").lower() == "true"

app = FastAPI(title="prefetch-cache collector", version="1.0.0")


class CollectRequest(BaseModel):
    code: str
    session_id: str | None = None
    trigger: str = "feishu-coding-agent"


def _load_manifest() -> dict:
    if not MANIFEST_PATH.exists():
        return {"version": "2.0", "dynamic_entries": []}
    with MANIFEST_PATH.open() as f:
        data = json.load(f)
    data.setdefault("dynamic_entries", [])
    data.setdefault("collection_log", {})
    return data


def _save_manifest(data: dict) -> None:
    tmp = MANIFEST_PATH.with_suffix(".json.tmp")
    with tmp.open("w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(MANIFEST_PATH)


def _already_present(manifest: dict, pkg: str) -> bool:
    for section in ("pip_project", "pip_coding_assistant", "pip_supply_chain"):
        if pkg in manifest.get(section, []):
            return True
    for entry in manifest.get("dynamic_entries", []):
        if entry.get("package") == pkg:
            return True
    return False


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "manifest": str(MANIFEST_PATH), "exists": MANIFEST_PATH.exists()}


@app.post("/collect")
async def collect(req: CollectRequest) -> dict:
    pip = collect_pip_dependencies(req.code)
    apt = collect_apt_dependencies(req.code)
    git = collect_git_repos(req.code)

    manifest = _load_manifest()
    now = datetime.now(timezone.utc).isoformat()

    new_pip = [p for p in pip if not _already_present(manifest, p)]
    new_apt = [a for a in apt if a not in manifest.get("apt", [])]
    new_git = [g for g in git if g["url"] not in {e["url"] for e in manifest.get("git", []) if isinstance(e, dict)}]

    for pkg in new_pip:
        manifest["dynamic_entries"].append({
            "kind": "pip",
            "package": pkg,
            "session_id": req.session_id,
            "trigger": req.trigger,
            "added_at": now,
        })
    for pkg in new_apt:
        manifest["dynamic_entries"].append({
            "kind": "apt",
            "package": pkg,
            "session_id": req.session_id,
            "trigger": req.trigger,
            "added_at": now,
        })
    for repo in new_git:
        manifest["dynamic_entries"].append({
            "kind": "git",
            "url": repo["url"],
            "branch": repo.get("branch", "main"),
            "session_id": req.session_id,
            "trigger": req.trigger,
            "added_at": now,
        })

    manifest["collection_log"] = {
        "last_collected_at": now,
        "triggered_by": req.trigger,
        "last_session_id": req.session_id,
    }
    _save_manifest(manifest)

    if ENABLE_INLINE_DL and SMART_DL.exists() and new_pip:
        for pkg in new_pip:
            subprocess.Popen(
                ["bash", str(SMART_DL), "pip", pkg],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )

    return {
        "accepted": True,
        "added": {"pip": new_pip, "apt": new_apt, "git": [g["url"] for g in new_git]},
        "session_id": req.session_id,
    }
