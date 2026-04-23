#!/bin/bash
#
# 智能下载单个仓库脚本
# 用法: bash smart_download_single.sh <repo_name>
# 例如: bash smart_download_single.sh pytorch
#

set -e

CACHE_DIR="$HOME/.cache/lobster/prefetch"
MANIFEST="$CACHE_DIR/manifest.json"
DOWNLOADED="$CACHE_DIR/downloaded.json"
GIT_DIR="$HOME/.cache/git"
WORK_DIR="$HOME/tmp"

# 镀金源
PIPY_MIRROR="https://pypi.tuna.tsinghua.edu.cn/simple"
HF_MIRROR="https://hf-mirror.com"

REPO_NAME="$1"

if [ -z "$REPO_NAME" ]; then
    echo "用法: bash smart_download_single.sh <repo_name>"
    echo "例如: bash smart_download_single.sh pytorch"
    exit 1
fi

echo "=========================================="
echo "⚡ 智能下载: $REPO_NAME"
echo "=========================================="

# 提取指定的 git 仓库
repo_info=$(python3 -c "
import json
with open('$MANIFEST', 'r') as f:
    data = json.load(f)
    for repo in data.get('git', []):
        repo_url = repo.get('url', '')
        repo_n = repo_url.split('/')[-1].replace('.git', '')
        if repo_n == '$REPO_NAME':
            print(repo_url + '|' + repo.get('branch', 'main'))
            break
")

if [ -z "$repo_info" ]; then
    echo "❌ 未在 manifest 中找到仓库: $REPO_NAME"
    exit 1
fi

url=$(echo "$repo_info" | cut -d'|' -f1)
branch=$(echo "$repo_info" | cut -d'|' -f2)

echo ""
echo "仓库信息:"
echo "  URL: $url"
echo "  分支: $branch"

cache_path="$GIT_DIR/$REPO_NAME"
work_path="$WORK_DIR/$REPO_NAME"

# 检查缓存目录是否存在
if [ -d "$cache_path" ]; then
    echo ""
    echo "✅ 找到缓存目录: $cache_path"
    
    # 检查缓存是否更新（24小时内）
    cache_age=$(find "$cache_path/.git" -mtime -1 2>/dev/null | wc -l)
    
    if [ "$cache_age" -gt 0 ]; then
        echo "  ✅ 缓存更新 (24小时内)"
        
        # 检查工作目录是否已存在
        if [ -d "$work_path" ]; then
            echo "  ⚠️  工作目录已存在，跳过"
        else
            echo "  📦 拷贝到工作目录: $work_path"
            cp -r "$cache_path" "$work_path"
            echo "  ✅ 拷贝完成"
        fi
    else
        echo "  ⚠️  缓存过期 (>24小时)，重新下载"
        if [ -d "$work_path" ]; then
            echo "  ⚠️  工作目录已存在，跳过"
        else
            echo "  📥 克隆到工作目录: $work_path"
            git clone --depth 1 "$url" "$work_path" -b "$branch" 2>/dev/null || \
                git clone "$url" "$work_path" -b "$branch" 2>/dev/null || \
                echo "  ❌ 下载失败"
        fi
    fi
else
    # 缓存不存在，下载到工作目录
    echo ""
    echo "  ℹ️  缓存不存在"
    if [ -d "$work_path" ]; then
        echo "  ⚠️  工作目录已存在，跳过"
    else
        echo "  📥 克隆到工作目录: $work_path"
        git clone --depth 1 "$url" "$work_path" -b "$branch" 2>/dev/null || \
            git clone "$url" "$work_path" -b "$branch" 2>/dev/null || \
            echo "  ❌ 下载失败"
    fi
fi

echo ""
echo "=========================================="
echo "✅ 完成!"
echo "=========================================="
