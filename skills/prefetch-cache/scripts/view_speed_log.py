#!/usr/bin/env python3
"""
网速统计查看工具
用法: python view_speed_log.py [--hours 24]
"""

import json
import argparse
import sys
from pathlib import Path
from datetime import datetime, timedelta

LOG_DIR = Path.home() / ".openclaw" / "workspace-dgx-cloud" / "skills" / "prefetch-cache" / "logs"
SPEED_LOG_FILE = LOG_DIR / "speed_log.json"

def view_speed_log(hours=24):
    """查看网速记录"""
    if not SPEED_LOG_FILE.exists():
        print(f"❌ 未找到网速日志: {SPEED_LOG_FILE}")
        return
    
    with open(SPEED_LOG_FILE, 'r') as f:
        data = json.load(f)
    
    records = data.get("speed_records", [])
    
    if not records:
        print("📝 无网速记录")
        return
    
    # 筛选最近 hours 小时的记录
    cutoff_time = datetime.now() - timedelta(hours=hours)
    recent_records = [
        r for r in records
        if datetime.fromisoformat(r['timestamp']) > cutoff_time
    ]
    
    if not recent_records:
        print(f"📝 近 {hours} 小时无网速记录")
        return
    
    # 统计
    speeds = [r['speed_kbps'] for r in recent_records]
    avg_speed = sum(speeds) / len(speeds)
    min_speed = min(speeds)
    max_speed = max(speeds)
    
    print("=" * 60)
    print(f"📊 网速统计 (最近 {hours} 小时)")
    print("=" * 60)
    print(f"记录数量: {len(recent_records)}")
    print(f"平均网速: {round(avg_speed, 2)} KB/s ({round(avg_speed / 125, 2)} Mbps)")
    print(f"最小网速: {round(min_speed, 2)} KB/s ({round(min_speed / 125, 2)} Mbps)")
    print(f"最大网速: {round(max_speed, 2)} KB/s ({round(max_speed / 125, 2)} Mbps)")
    print("=" * 60)
    
    # 显示最新记录
    print("\n📝 最近10条记录:")
    for r in recent_records[-10:]:
        ts = datetime.fromisoformat(r['timestamp']).strftime('%H:%M:%S')
        mbps = round(r['speed_kbps'] / 125, 2)
        status = "✅" if r['speed_kbps'] >= 100 else "⚠️"
        print(f"  {status} {ts} - {mbps} Mbps")
    
    print("\n✅ 完成")

def main():
    parser = argparse.ArgumentParser(description='查看网速统计')
    parser.add_argument('--hours', type=int, default=24, help='查看最近多少小时')
    args = parser.parse_args()
    
    view_speed_log(args.hours)

if __name__ == "__main__":
    main()
