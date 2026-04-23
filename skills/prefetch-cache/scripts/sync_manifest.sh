#!/bin/bash
#
# 同步 manifest 脚本 - 将工作区 manifest 同步到缓存目录
# 用法: bash sync_manifest.sh [source_manifest] [target_dir]
#

# 默认路径
WORKSPACE_MANIFEST="$HOME/.openclaw/workspace-dgx-cloud/skills/prefetch-cache/manifest.json"
CACHE_DIR="$HOME/.cache/lobster/prefetch"
CACHE_MANIFEST="$CACHE_DIR/manifest.json"

# 检查源文件是否存在
if [ ! -f "$WORKSPACE_MANIFEST" ]; then
    echo "❌ 未找到工作区 manifest: $WORKSPACE_MANIFEST"
    exit 1
fi

# 创建缓存目录
mkdir -p "$CACHE_DIR"

# 同步 manifest
cp "$WORKSPACE_MANIFEST" "$CACHE_MANIFEST"

echo "✅ Manifest 已同步!"
echo "  源: $WORKSPACE_MANIFEST"
echo "  目标: $CACHE_MANIFEST"

# 显示内容
echo ""
echo "📋 当前缓存 manifest 内容:"
cat "$CACHE_MANIFEST"
