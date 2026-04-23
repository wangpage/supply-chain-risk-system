#!/bin/bash
#
# 进度检查脚本 - 每分钟检查下载进度
# 用法: bash check_progress.sh
#

CACHE_DIR="$HOME/.cache/lobster/prefetch"
MANIFEST="$CACHE_DIR/manifest.json"
GIT_DIR="$HOME/.cache/git"

echo "=========================================="
echo "📅 $(date '+%Y-%m-%d %H:%M:%S') - 预下载进度"
echo "=========================================="

# 检查 manifest
if [ ! -f "$MANIFEST" ]; then
    echo "❌ 未找到 manifest.json"
    exit 1
fi

# 读取 manifest 统计
pip_count=$(python3 -c "import json; print(len(json.load(open('$MANIFEST')).get('pip', [])))")
apt_count=$(python3 -c "import json; print(len(json.load(open('$MANIFEST')).get('apt', [])))")
git_count=$(python3 -c "import json; print(len(json.load(open('$MANIFEST')).get('git', [])))")

echo ""
echo "📋 Manifest 统计:"
echo "   PIP 包:  $pip_count"
echo "   APT 包:  $apt_count"
echo "   Git 仓库: $git_count"

# Git 仓库状态
echo ""
echo "📂 Git 仓库状态:"
if [ -d "$GIT_DIR" ]; then
    for dir in "$GIT_DIR"/*/; do
        if [ -d "$dir" ]; then
            repo_name=$(basename "$dir")
            size=$(du -sh "$dir" 2>/dev/null | cut -f1)
            commit=$(cd "$dir" && git rev-parse HEAD 2>/dev/null | cut -c1-8 || echo "N/A")
            branch=$(cd "$dir" && git branch --show-current 2>/dev/null || echo "unknown")
            echo "   - $repo_name: $commit [$branch] ($size)"
        fi
    done
else
    echo "   (无 Git 仓库目录)"
fi

# 总体统计
if [ -d "$GIT_DIR" ]; then
    total_size=$(du -sh "$GIT_DIR" 2>/dev/null | cut -f1)
    echo ""
    echo "📊 总计: $total_size"
fi

echo ""
echo "=========================================="
