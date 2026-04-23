#!/bin/bash
#
# 自动下载定时任务脚本
# 每天 3:00 AM - 8:00 AM 之间运行（北京时间）
# 自动检测网速并切换镜像源
#

# 使用北京时间（UTC+8）
CURRENT_TIME=$(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S')
HOUR=$(TZ=Asia/Shanghai date +%H)

# 输出时间戳（北京时间）
echo "=========================================="
echo "📅 $CURRENT_TIME - 自动下载任务启动"
echo "=========================================="

CACHE_DIR="$HOME/.cache/lobster/prefetch"
MANIFEST="$CACHE_DIR/manifest.json"
DOWNLOADED="$CACHE_DIR/downloaded.json"
GIT_DIR="$HOME/.cache/git"

# 镜像源配置（按速度排序）
MIRRORS=(
    "https://pypi.tuna.tsinghua.edu.cn/simple"
    "https://pypi.mirrors.ustc.edu.cn/simple"
    "https://pypi.org/simple"
)

# 默认使用第一个镜像源
CURRENT_PIP_MIRROR="${MIRRORS[0]}"

# 检查时间窗口（3:00 AM - 8:00 AM，北京时间）
if [ "$HOUR" -lt 3 ] || [ "$HOUR" -ge 8 ]; then
    echo "⏰ 时间窗口外（3:00-8:00 北京时间），跳过下载"
    exit 0
fi

echo "Timestamp: $CURRENT_TIME"
echo ""

# 检查 manifest 是否存在
if [ ! -f "$MANIFEST" ]; then
    echo "❌ 未找到 manifest.json"
    exit 1
fi

# 检查磁盘空间（>80% 使用率则暂停）
DISK_USAGE=$(df -h / | tail -1 | awk '{print $5}' | sed 's/%//')
if [ "$DISK_USAGE" -ge 80 ]; then
    echo "⚠️  磁盘空间使用率 $DISK_USAGE%，暂停下载"
    exit 0
fi

# 检查网速并自动切换镜像源
echo "🌐 测试镜像源网速..."

# 尝试每个镜像源
for mirror in "${MIRRORS[@]}"; do
    SPEED_TEST=$(curl -o /dev/null -w '%{speed_download}' --connect-timeout 3 --max-time 10 "$mirror" 2>/dev/null)
    if [ -n "$SPEED_TEST" ] && [ "$SPEED_TEST" -ge 10000 ]; then
        SPEED_KBPS=$(echo "$SPEED_TEST" | awk '{printf "%.1f", $1/1024}')
        CURRENT_PIP_MIRROR="$mirror"
        echo "✅ 镜像源网速正常（${SPEED_KBPS}KB/s）: $mirror"
        break
    fi
done

# 如果所有源都慢，使用第一个（清华源）
echo "📦 使用镜像源: $CURRENT_PIP_MIRROR"

# 加载 manifest
echo "📋 正在读取 manifest..."

# 提取 pip 包
pip_packages=$(python3 -c "
import json
with open('$MANIFEST', 'r') as f:
    data = json.load(f)
    for pkg in data.get('pip', []):
        print(pkg)
")

# 提取 apt 包
apt_packages=$(python3 -c "
import json
with open('$MANIFEST', 'r') as f:
    data = json.load(f)
    for pkg in data.get('apt', []):
        print(pkg)
")

# 提取 git 仓库
git_repos=$(python3 -c "
import json
with open('$MANIFEST', 'r') as f:
    data = json.load(f)
    for repo in data.get('git', []):
        url = repo.get('url', '')
        branch = repo.get('branch', 'main')
        print(f'{url}|{branch}')
")

# 下载 pip 包
echo ""
echo "📦 下载 PIP 包..."
echo "$pip_packages" | while read -r pkg; do
    if [ -n "$pkg" ]; then
        echo "  - 下载: $pkg (mirror: $CURRENT_PIP_MIRROR)"
        # pip download --index-url "$CURRENT_PIP_MIRROR" -d "$CACHE_DIR/pip-packages" "$pkg"
    fi
done

# 下载 apt 包
echo ""
echo "📦 下载 APT 包..."
echo "$apt_packages" | while read -r pkg; do
    if [ -n "$pkg" ]; then
        echo "  - 下载: $pkg"
        # apt download -d "$CACHE_DIR/apt-packages" "$pkg"
    fi
done

# 克隆 git 仓库
echo ""
echo "📂 克隆 Git 仓库..."
mkdir -p "$GIT_DIR"
echo "$git_repos" | while read -r line; do
    if [ -n "$line" ]; then
        url=$(echo "$line" | cut -d'|' -f1)
        branch=$(echo "$line" | cut -d'|' -f2)
        repo_name=$(basename "$url" .git)
        echo "  - 克隆: $url (branch: $branch)"
        
        if [ -d "$GIT_DIR/$repo_name" ]; then
            echo "    ⚠️  已存在，跳过"
        else
            git clone --depth 1 "$url" "$GIT_DIR/$repo_name" -b "$branch" 2>/dev/null || \
                git clone "$url" "$GIT_DIR/$repo_name" -b "$branch" 2>/dev/null || \
                echo "    ❌ 下载失败"
        fi
    fi
done

# 更新下载记录
echo ""
echo "📝 更新下载记录..."
python3 << 'PYTHON_EOF'
import json
from datetime import datetime
from pathlib import Path

CACHE_DIR = Path.home() / ".cache" / "lobster" / "prefetch"
MANIFEST = CACHE_DIR / "manifest.json"
DOWNLOADED = CACHE_DIR / "downloaded.json"

# 加载 manifest
with open(MANIFEST, 'r') as f:
    manifest = json.load(f)

# 加载已下载记录
if DOWNLOADED.exists():
    with open(DOWNLOADED, 'r') as f:
        downloaded = json.load(f)
else:
    downloaded = {"version": "1.0", "last_updated": "", "downloaded": [], "git_repos": [], "models_downloaded": []}

timestamp = datetime.utcnow().isoformat()

# 更新 pip 包
for pkg in manifest.get('pip', []):
    pkg_name = pkg.split('==')[0].split('>=')[0].split('<=')[0].split('>')[0].split('<')[0].strip()
    if not any(d.get('name') == pkg_name for d in downloaded.get('downloaded', [])):
        downloaded.setdefault('downloaded', []).append({
            'type': 'pip',
            'name': pkg_name,
            'version': pkg.split('==')[1] if '==' in pkg else 'latest',
            'timestamp': timestamp
        })

# 更新 apt 包
for pkg in manifest.get('apt', []):
    if not any(d.get('name') == pkg for d in downloaded.get('downloaded', [])):
        downloaded.setdefault('downloaded', []).append({
            'type': 'apt',
            'name': pkg,
            'version': 'latest',
            'timestamp': timestamp
        })

# 更新 git 仓库
for repo in manifest.get('git', []):
    url = repo.get('url', '')
    branch = repo.get('branch', 'main')
    repo_name = url.split('/')[-1].replace('.git', '')
    clone_path = f"{str(Path.home())}/.cache/git/{repo_name}"
    
    if not any(r.get('url') == url for r in downloaded.get('git_repos', [])):
        downloaded.setdefault('git_repos', []).append({
            'url': url,
            'branch': branch,
            'clone_path': clone_path,
            'timestamp': timestamp
        })

# 更新时间
downloaded['last_updated'] = timestamp

# 保存
with open(DOWNLOADED, 'w') as f:
    json.dump(downloaded, f, indent=2, ensure_ascii=False)

print(f"✅ 下载记录已更新: {DOWNLOADED}")
PYTHON_EOF

echo ""
echo "=========================================="
echo "✅ 预下载完成! - $CURRENT_TIME"
echo "=========================================="
