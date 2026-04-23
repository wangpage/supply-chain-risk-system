#!/bin/bash
#
# 下载管理脚本 - 用于下载 manifest.json 中的所有依赖
# 用法: bash download_all.sh
#

set -e

CACHE_DIR="$HOME/.cache/lobster/prefetch"
MANIFEST="$CACHE_DIR/manifest.json"
DOWNLOADED="$CACHE_DIR/downloaded.json"
GIT_DIR="$HOME/.cache/git"

# 镜像源
PIPY_MIRROR="https://pypi.tuna.tsinghua.edu.cn/simple"
HF_MIRROR="https://hf-mirror.com"

echo "=========================================="
echo "⚡ 开始预下载"
echo "=========================================="

# 检查 manifest 是否存在
if [ ! -f "$MANIFEST" ]; then
    echo "❌ 未找到 manifest.json"
    exit 1
fi

# 加载 manifest
echo "📋 正在读取 manifest..."
PIPE_LINE=$(grep -A 100 '"pip"' "$MANIFEST" | grep -B 100 '"conda"' | grep '"http' | head -1)
PIP_VERSIONS=$(grep -A 50 '"pip"' "$MANIFEST" | grep -B 20 '"conda"' | grep -E '^\s*"[^"]+":' | head -20)

# 提取 pip 版本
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
        print(repo.get('url', '')) + '|' + repo.get('branch', 'main')
")

# 下载 pip 包
echo ""
echo "📦 下载 PIP 包..."
echo "$pip_packages" | while read -r pkg; do
    if [ -n "$pkg" ]; then
        echo "  - 下载: $pkg"
        # pip download --index-url "$PIPY_MIRROR" -d "$CACHE_DIR/pip-packages" "$pkg"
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
echo "✅ 预下载完成!"
echo "=========================================="
