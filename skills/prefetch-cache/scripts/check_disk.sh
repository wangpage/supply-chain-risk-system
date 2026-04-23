#!/bin/bash
#
# 检查硬盘空间脚本
# 用法: bash check_disk.sh [--threshold 80]
#

THRESHOLD=${1:-80}

echo "=========================================="
echo "📊 磁盘空间检查 (阈值: ${THRESHOLD}%)"
echo "=========================================="
echo ""

# 检查根目录
echo "根目录 (/):"
df -h / | tail -1 | awk -v threshold="$THRESHOLD" '{
    usage = $5
    gsub(/%/, "", usage)
    if (usage > threshold) {
        print "  ⚠️  使用率 " usage "% (超过 " threshold "%)"
        exit 1
    } else {
        print "  ✅ 使用率 " usage "%"
        exit 0
    }
}'
ROOT_RESULT=$?

echo ""

# 检查缓存目录
CACHE_DIR="$HOME/.cache/lobster/prefetch"
if [ -d "$CACHE_DIR" ]; then
    echo "缓存目录 ($CACHE_DIR):"
    df -h "$CACHE_DIR" | tail -1 | awk -v threshold="$THRESHOLD" '{
        usage = $5
        gsub(/%/, "", usage)
        if (usage > threshold) {
            print "  ⚠️  使用率 " usage "% (超过 " threshold "%)"
            exit 1
        } else {
            print "  ✅ 使用率 " usage "%"
            exit 0
        }
    }'
    CACHE_RESULT=$?
    echo ""
fi

# 总结
if [ $ROOT_RESULT -eq 0 ]; then
    echo "✅ 磁盘空间充足"
    exit 0
else
    echo "❌ 磁盘空间不足，建议清理"
    exit 1
fi
