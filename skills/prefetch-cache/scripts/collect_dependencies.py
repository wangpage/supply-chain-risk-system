#!/usr/bin/env python3
"""
依赖收集脚本 - 用于在用户编程时自动收集 apt/pip/git 依赖
用法: python collect_dependencies.py --code "<代码>" [--output manifest.json]
"""

import re
import json
import argparse
import os
from pathlib import Path

# 缓存目录
CACHE_DIR = Path.home() / ".cache" / "lobster" / "prefetch"
MANIFEST_PATH = CACHE_DIR / "manifest.json"

# pip 包名白名单（排除常见误匹配）
PIP_WHITELIST = {
    'torch', 'numpy', 'pandas', 'transformers', 'datasets', 'accelerate',
    'peft', 'trl', 'vllm', 'flash-attn', 'diffusers', 'sentence-transformers',
    'langchain', 'openai', 'anthropic', 'google-generativeai', 'flask', 'django',
    'fastapi', 'uvicorn', 'gunicorn', 'celery', 'redis', 'sqlalchemy',
    'tensorflow', 'jax', 'torchvision', 'torchaudio',
    'huggingface-hub', 'sentencepiece', 'tokenizers', 'bitsandbytes',
    'gptq', 'exllama', 'llama', 'llama-cpp', 'transformers-streamer',
    'pydantic', 'starlette', 'jinja2', 'werkzeug', 'click',
    'sglang', 'turboquant'
}

# pip 包名黑名单（排除常见误匹配）
PIP_BLACKLIST = {
    'git', 'pip', 'import', 'apt-get', 'apt', 'bash', 'python',
    'install', 'from', 'as', 'with', 'for', 'in', 'break', 'continue'
}

def collect_apt_dependencies(code: str) -> list:
    """从代码中提取 apt 依赖"""
    apt_deps = []
    
    # 匹配 apt-get install 命令
    apt_pattern = r'apt-get\s+install\s+(-y\s+)?([^\s\n]+)'
    matches = re.findall(apt_pattern, code)
    
    for match in matches:
        pkg = match[1].strip()
        # 排除常见无用包
        if pkg and not pkg.startswith('-') and not pkg.startswith('--'):
            apt_deps.append(pkg)
    
    # 去重
    return list(set(apt_deps))

def collect_pip_dependencies(code: str) -> list:
    """从代码中提取 pip 依赖"""
    pip_deps = []
    
    # 匹配 pip install 命令（更精确）
    pip_pattern = r'pip\s+install\s+([a-zA-Z0-9_-]+(?:\[[^\]]+\])?(?:\s*[<>=!]+\s*[^\s]+)?)'
    matches = re.findall(pip_pattern, code)
    
    for pkg in matches:
        pkg = pkg.strip()
        # 只保留白名单中的包或有效的包名
        pkg_name = re.split(r'[<>=!]', pkg)[0].strip()
        if pkg_name and pkg_name in PIP_WHITELIST and pkg_name not in PIP_BLACKLIST:
            pip_deps.append(pkg)
    
    # 去重
    return list(set(pip_deps))

def collect_git_repos(code: str) -> list:
    """从代码中提取 git 仓库"""
    git_repos = []
    
    # 匹配 git clone 命令
    git_pattern = r'git\s+clone\s+(?:--depth\s+\d+\s+)?([^\s\n]+)'
    matches = re.findall(git_pattern, code)
    
    for match in matches:
        url = match.strip()
        if url and url.startswith('http'):
            git_repos.append({
                "url": url,
                "branch": "main"
            })
    
    # 匹配 GitHub 地址（精确匹配）
    github_pattern = r'https?://github\.com/([^/]+)/([^/\s\'\)\\]\[]+)'
    matches = re.findall(github_pattern, code)
    
    for match in matches:
        owner, repo = match
        # 移除可能的后缀
        repo = re.sub(r'[^a-zA-Z0-9_-]', '', repo)
        if not repo or len(repo) < 2:
            continue  # 无效仓库名
        url = f"https://github.com/{owner}/{repo}.git"
        if not any(r["url"] == url for r in git_repos):
            git_repos.append({
                "url": url,
                "branch": "main"
            })
    
    # 去重
    unique_repos = []
    seen_urls = set()
    for repo in git_repos:
        if repo["url"] not in seen_urls:
            seen_urls.add(repo["url"])
            unique_repos.append(repo)
    
    return unique_repos

def load_manifest():
    """加载现有 manifest"""
    if MANIFEST_PATH.exists():
        try:
            with open(MANIFEST_PATH, 'r') as f:
                return json.load(f)
        except:
            pass
    return {
        "version": "1.0",
        "pip": [],
        "apt": [],
        "git": []
    }

def save_manifest(manifest):
    """保存 manifest"""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with open(MANIFEST_PATH, 'w') as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)

def collect_dependencies(code: str):
    """收集依赖并更新 manifest"""
    # 加载现有 manifest
    manifest = load_manifest()
    
    # 收集各类依赖
    apt_deps = collect_apt_dependencies(code)
    pip_deps = collect_pip_dependencies(code)
    git_repos = collect_git_repos(code)
    
    # 合并依赖（不覆盖，添加新项）
    if "apt" not in manifest:
        manifest["apt"] = []
    manifest["apt"].extend([pkg for pkg in apt_deps if pkg not in manifest["apt"]])
    
    if "pip" not in manifest:
        manifest["pip"] = []
    manifest["pip"].extend([pkg for pkg in pip_deps if pkg not in manifest["pip"]])
    
    if "git" not in manifest:
        manifest["git"] = []
    for repo in git_repos:
        if not any(r["url"] == repo["url"] for r in manifest["git"]):
            manifest["git"].append(repo)
    
    # 保存更新后的 manifest
    save_manifest(manifest)
    
    # 打印结果
    print("=" * 60)
    print("📦 依赖收集完成")
    print("=" * 60)
    
    if apt_deps:
        print(f"\nAPT 包 ({len(apt_deps)}):")
        for pkg in apt_deps:
            print(f"  - {pkg}")
    
    if pip_deps:
        print(f"\nPIP 包 ({len(pip_deps)}):")
        for pkg in pip_deps:
            print(f"  - {pkg}")
    
    if git_repos:
        print(f"\nGit 仓库 ({len(git_repos)}):")
        for repo in git_repos:
            print(f"  - {repo['url']}")
    
    print(f"\n✅ Manifest 已保存到: {MANIFEST_PATH}")
    print("=" * 60)

def main():
    parser = argparse.ArgumentParser(description='Collect dependencies from code')
    parser.add_argument('--code', required=True, help='The code to analyze')
    args = parser.parse_args()
    
    collect_dependencies(args.code)

if __name__ == "__main__":
    main()
