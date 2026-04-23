#!/bin/bash
# TensorRT-LLM 本地推理部署脚本
# 用于 DGX Spark / NVIDIA GPU 环境
#
# 前置条件:
# - NVIDIA GPU (Ampere+, 推荐 A100/H100/DGX Spark)
# - CUDA 12.x
# - Docker with NVIDIA Container Toolkit
#
# 部署后暴露 OpenAI 兼容 API:
#   http://localhost:8080/v1/chat/completions
#
# 用法:
#   ./scripts/setup_trtllm.sh [model_name] [quantization]
#   ./scripts/setup_trtllm.sh llama-3-8b fp8
#   ./scripts/setup_trtllm.sh qwen2-7b nvfp4

set -e

MODEL_NAME=${1:-"llama-3.1-8b-instruct"}
QUANT=${2:-"fp8"}
TRT_LLM_IMAGE="nvcr.io/nvidia/tritonserver:24.12-trtllm-python-py3"
DEPLOY_DIR="$HOME/trt-llm-deploy"
PORT=8080

echo "============================================="
echo " TensorRT-LLM 本地推理部署"
echo " Model: $MODEL_NAME"
echo " Quantization: $QUANT"
echo "============================================="

# Step 1: 检查 GPU
echo ""
echo ">>> Step 1: 检查 GPU 环境..."
if ! command -v nvidia-smi &> /dev/null; then
    echo "ERROR: nvidia-smi not found. Please install NVIDIA drivers."
    exit 1
fi
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
echo ""

# Step 2: 创建部署目录
echo ">>> Step 2: 准备部署目录..."
mkdir -p "$DEPLOY_DIR/models" "$DEPLOY_DIR/engines" "$DEPLOY_DIR/configs"

# Step 3: 拉取 TRT-LLM 镜像
echo ">>> Step 3: 拉取 TRT-LLM 镜像..."
docker pull "$TRT_LLM_IMAGE" 2>/dev/null || echo "Using cached image."

# Step 4: 下载模型 (如果不存在)
MODEL_DIR="$DEPLOY_DIR/models/$MODEL_NAME"
if [ ! -d "$MODEL_DIR" ]; then
    echo ">>> Step 4: 下载模型 $MODEL_NAME..."
    echo "请手动下载模型到: $MODEL_DIR"
    echo "  例: huggingface-cli download meta-llama/Llama-3.1-8B-Instruct --local-dir $MODEL_DIR"
    echo ""
    echo "或使用 ModelScope (国内镜像):"
    echo "  modelscope download --model qwen/Qwen2-7B-Instruct --local_dir $MODEL_DIR"
    echo ""

    if [ ! -d "$MODEL_DIR" ]; then
        echo "模型目录不存在，跳过引擎构建。请下载模型后重新运行此脚本。"
        echo ""
        echo ">>> 生成 docker-compose 配置（使用占位路径）..."
    fi
else
    echo ">>> Step 4: 模型已存在: $MODEL_DIR"
fi

# Step 5: 生成 TRT-LLM engine 构建脚本
cat > "$DEPLOY_DIR/build_engine.sh" << 'BUILDEOF'
#!/bin/bash
# TRT-LLM Engine 构建脚本
# 在 TRT-LLM Docker 容器内运行

MODEL_DIR="/models/$1"
ENGINE_DIR="/engines/$1-$2"
QUANT="$2"

echo "Building TRT-LLM engine: $MODEL_DIR → $ENGINE_DIR (quant=$QUANT)"

if [ "$QUANT" = "nvfp4" ]; then
    python3 /app/tensorrt_llm/examples/quantization/quantize.py \
        --model_dir "$MODEL_DIR" \
        --output_dir "${ENGINE_DIR}_quantized" \
        --dtype float16 \
        --qformat fp4 \
        --kv_cache_dtype fp8

    trtllm-build \
        --checkpoint_dir "${ENGINE_DIR}_quantized" \
        --output_dir "$ENGINE_DIR" \
        --gemm_plugin float16 \
        --max_batch_size 8 \
        --max_input_len 4096 \
        --max_seq_len 8192

elif [ "$QUANT" = "fp8" ]; then
    python3 /app/tensorrt_llm/examples/quantization/quantize.py \
        --model_dir "$MODEL_DIR" \
        --output_dir "${ENGINE_DIR}_quantized" \
        --dtype float16 \
        --qformat fp8 \
        --kv_cache_dtype fp8

    trtllm-build \
        --checkpoint_dir "${ENGINE_DIR}_quantized" \
        --output_dir "$ENGINE_DIR" \
        --gemm_plugin float16 \
        --max_batch_size 8 \
        --max_input_len 4096 \
        --max_seq_len 8192

else
    echo "Unsupported quantization: $QUANT (use fp8 or nvfp4)"
    exit 1
fi

echo "Engine built successfully: $ENGINE_DIR"
BUILDEOF
chmod +x "$DEPLOY_DIR/build_engine.sh"

# Step 6: 生成 OpenAI 兼容 API 服务启动脚本
cat > "$DEPLOY_DIR/start_server.sh" << SERVEREOF
#!/bin/bash
# 启动 TRT-LLM OpenAI 兼容 API 服务
ENGINE_DIR="/engines/${MODEL_NAME}-${QUANT}"

python3 -m tensorrt_llm.serve \\
    --engine_dir "\$ENGINE_DIR" \\
    --host 0.0.0.0 \\
    --port 8080 \\
    --max_beam_width 1 \\
    --api_type openai \\
    --tokenizer_dir "/models/${MODEL_NAME}"
SERVEREOF
chmod +x "$DEPLOY_DIR/start_server.sh"

# Step 7: 生成 docker-compose 片段
cat > "$DEPLOY_DIR/docker-compose.trtllm.yml" << COMPOSEEOF
# TensorRT-LLM 推理服务
# 用法: docker compose -f docker-compose.trtllm.yml up -d

version: "3.8"
services:
  trt-llm:
    image: ${TRT_LLM_IMAGE}
    runtime: nvidia
    ports:
      - "${PORT}:8080"
    environment:
      - NVIDIA_VISIBLE_DEVICES=all
    volumes:
      - ${DEPLOY_DIR}/models:/models:ro
      - ${DEPLOY_DIR}/engines:/engines:ro
      - ${DEPLOY_DIR}/start_server.sh:/app/start_server.sh:ro
    command: ["bash", "/app/start_server.sh"]
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: all
              capabilities: [gpu]
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8080/v1/models"]
      interval: 30s
      timeout: 10s
      retries: 5
COMPOSEEOF

echo ""
echo "============================================="
echo " 部署文件已生成"
echo "============================================="
echo ""
echo "部署目录: $DEPLOY_DIR"
echo ""
echo "后续步骤:"
echo "  1. 下载模型:"
echo "     huggingface-cli download meta-llama/Llama-3.1-8B-Instruct --local-dir $DEPLOY_DIR/models/$MODEL_NAME"
echo ""
echo "  2. 构建 TRT-LLM 引擎 (在 Docker 内):"
echo "     docker run --gpus all -v $DEPLOY_DIR/models:/models -v $DEPLOY_DIR/engines:/engines \\"
echo "       $TRT_LLM_IMAGE bash /models/../build_engine.sh $MODEL_NAME $QUANT"
echo ""
echo "  3. 启动 OpenAI 兼容 API:"
echo "     cd $DEPLOY_DIR && docker compose -f docker-compose.trtllm.yml up -d"
echo ""
echo "  4. 验证:"
echo "     curl http://localhost:$PORT/v1/models"
echo "     curl http://localhost:$PORT/v1/chat/completions \\"
echo "       -H 'Content-Type: application/json' \\"
echo "       -d '{\"model\": \"$MODEL_NAME\", \"messages\": [{\"role\": \"user\", \"content\": \"hello\"}]}'"
echo ""
echo "  5. 更新项目 .env:"
echo "     LLM_BASE_URL=http://localhost:$PORT/v1"
echo "     LLM_MODEL=$MODEL_NAME"
echo ""
