#!/bin/bash
#
# vLLM 编译脚本
# 从源码编译 vLLM
#

set -e

VLLM_DIR="$HOME/.cache/git/vllm"

echo "=========================================="
echo "⚡ 开始编译 vLLM"
echo "=========================================="

# 检查 vLLM 目录
if [ ! -d "$VLLM_DIR" ]; then
    echo "❌ 未找到 vLLM 源码目录: $VLLM_DIR"
    exit 1
fi

# 检查 Python 和 pip
echo "📋 检查 Python 环境..."
python3 --version
pip3 --version

# 安装依赖
echo "📦 安装 vLLM 构建依赖..."
pip install numpy setuptools-scm build wheel jinja2 regex packaging 2>&1 | tail -10

# 检查 PyTorch
echo "📋 检查 PyTorch..."
python3 -c "import torch; print(f'PyTorch: {torch.__version__}')"

# 检查 CUDA
if [ -n "$CUDA_HOME" ]; then
    echo "📋 检查 CUDA..."
    nvcc --version 2>/dev/null || echo "CUDA 编译器未安装"
fi

# 创建编译日志
LOG_DIR="$HOME/.cache/lobster/prefetch/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/vllm_build.log"

# 清理旧的构建文件
echo "🗑️  清理旧的构建文件..."
cd "$VLLM_DIR"
rm -rf build dist *.egg-info

# 编译 vLLM
echo "🔧 开始编译..."
echo "📅 $(date)" > "$LOG_FILE"

# 方法 1: 使用 pip install . (推荐)
echo "📦 方法 1: pip install ."
pip install -e . --no-build-isolation 2>&1 | tee -a "$LOG_FILE" || {
    echo "❌ pip install . 失败"
    # 方法 2: 使用 python setup.py build_ext
    echo "📦 方法 2: python setup.py build_ext"
    python setup.py build_ext --inplace 2>&1 | tee -a "$LOG_FILE" || {
        echo "❌ 编译失败"
        exit 1
    }
}

# 验证安装
echo "✅ 编译完成！"
echo "🧪 验证安装..."
python3 -c "
import sys
sys.path.insert(0, '$VLLM_DIR')
try:
    import vllm
    print(f'vLLM version: {vllm.__version__}')
    print('✅ vLLM 导入成功！')
except Exception as e:
    print(f'❌ 导入失败: {e}')
    exit(1)
"

# 创建编译标记
touch "$VLLM_DIR/.compiled"
echo "✅ 编译标记已创建"

echo ""
echo "=========================================="
echo "✅ vLLM 编译完成!"
echo "=========================================="
