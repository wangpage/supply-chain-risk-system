#!/bin/bash
# Supply Chain Risk Prediction System - Enhanced Demo Script
# 包含运营智能三大模块：港口滞留时间、EU ETS 碳税、巴拿马运河吃水限制
#
# Usage: ./scripts/demo.sh [local|docker]

set -e

MODE=${1:-local}
BASE_URL="http://localhost:8200"
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

echo "============================================="
echo " 供应链风险预测系统 — 增强版 Demo"
echo " Supply Chain Risk Prediction System v2.0"
echo " Mode: $MODE"
echo "============================================="

if [ "$MODE" = "docker" ]; then
    echo "Starting with Docker Compose..."
    cd "$PROJECT_DIR/.."
    docker compose up -d
    echo "Waiting for services to be ready..."
    sleep 8
elif [ "$MODE" = "local" ]; then
    echo "确保 orchestrator 已运行:"
    echo "  cd $PROJECT_DIR && python -m uvicorn orchestrator.main:app --port 8200"
    echo ""
    echo "按 Enter 继续..."
    read -r
fi

echo ""
echo "===== 健康检查 ====="
curl -s "$BASE_URL/api/v1/health" | python3 -m json.tool
echo ""

echo "============================================="
echo " Demo 1: 航线风险分析（上海 → 鹿特丹）"
echo " 含: 滞留时间 + 碳税成本 + 运河状态"
echo "============================================="
echo ""
curl -s -X POST "$BASE_URL/api/v1/risk/route" \
  -H "Content-Type: application/json" \
  -d '{"origin": "CNSHA", "destination": "NLRTM"}' | python3 -m json.tool
echo ""

echo "============================================="
echo " Demo 2: 船舶监控 (COSCO SHIPPING UNIVERSE)"
echo " 含: ETA + 目的港滞留预测 + 行动建议"
echo "============================================="
echo ""
curl -s -X POST "$BASE_URL/api/v1/risk/vessel" \
  -H "Content-Type: application/json" \
  -d '{"vessel_id": "COSCO SHIPPING UNIVERSE"}' | python3 -m json.tool
echo ""

echo "============================================="
echo " Demo 3: 全局风险扫描"
echo " 含: 运河状态 + 碳市场 + 滞留热点"
echo "============================================="
echo ""
curl -s "$BASE_URL/api/v1/risk/global" | python3 -m json.tool
echo ""

echo "============================================="
echo " Demo 4: 港口滞留时间预测（汉堡港罢工场景）"
echo " 72小时罢工 × 68%概率 × 21000 TEU 大船"
echo "============================================="
echo ""
curl -s -X POST "$BASE_URL/api/v1/ops/dwell-time" \
  -H "Content-Type: application/json" \
  -d '{
    "port_code": "DEHAM",
    "vessel_teu": 21237,
    "event_type": "strike_72h",
    "event_probability": 0.68
  }' | python3 -m json.tool
echo ""

echo "============================================="
echo " Demo 5: EU ETS 碳税成本计算"
echo " 上海→鹿特丹: 苏伊士 vs 好望角绕行"
echo "============================================="
echo ""
curl -s -X POST "$BASE_URL/api/v1/ops/carbon-cost" \
  -H "Content-Type: application/json" \
  -d '{
    "origin": "CNSHA",
    "destination": "NLRTM",
    "vessel_teu": 21237,
    "vessel_type": "container",
    "route_standard": "suez",
    "route_diversion": "cape",
    "speed_knots": 14.0
  }' | python3 -m json.tool
echo ""

echo "============================================="
echo " Demo 6: 巴拿马运河吃水限制检查"
echo " 加通湖水位 + 吃水限制 + 气候预测"
echo "============================================="
echo ""
curl -s -X POST "$BASE_URL/api/v1/ops/canal-check" \
  -H "Content-Type: application/json" \
  -d '{
    "canal": "panama",
    "vessel_draft_ft": 48.5,
    "vessel_type": "neopanamax_container"
  }' | python3 -m json.tool
echo ""

echo "============================================="
echo " Demo 7: 苏伊士运河安全状态"
echo "============================================="
echo ""
curl -s -X POST "$BASE_URL/api/v1/ops/canal-check" \
  -H "Content-Type: application/json" \
  -d '{"canal": "suez"}' | python3 -m json.tool
echo ""

echo "============================================="
echo " Demo 8: 物流供应商查询（汉堡港替代方案）"
echo "============================================="
echo ""
curl -s "$BASE_URL/api/v1/ops/logistics-actions/port_diversion?origin_port=DEHAM&region=eu" | python3 -m json.tool
echo ""

echo "============================================="
echo " Demo 9: 自然语言查询"
echo " 红海危机对亚欧航线的影响（含碳税分析）"
echo "============================================="
echo ""
curl -s -X POST "$BASE_URL/api/v1/risk/query" \
  -H "Content-Type: application/json" \
  -d '{"query": "红海危机导致绕行好望角，除了多花运费，碳排放和碳税成本增加了多少？汉堡港罢工又会导致多少天的额外滞留？"}' | python3 -m json.tool
echo ""

echo "============================================="
echo " 所有 Demo 完成！"
echo " All Demos Complete!"
echo "============================================="

if [ "$MODE" = "docker" ]; then
    echo ""
    echo "停止服务: docker compose down"
fi
