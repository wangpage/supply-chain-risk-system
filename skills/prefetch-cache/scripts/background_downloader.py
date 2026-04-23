#!/usr/bin/env python3
"""
后台下载服务 - 监控系统状态并在合适时启动预下载
用法: python background_downloader.py [--interval 60]

功能特性：
1. 检查硬盘空间（>80%不下载）
2. 限制下载时间（3:00-8:00 AM）
3. 监测网速（慢速时重试）
4. 统计网速记录
"""

import json
import subprocess
import time
import argparse
import os
import sys
from pathlib import Path
from datetime import datetime, timedelta, timezone

# 缓存目录
CACHE_DIR = Path.home() / ".cache" / "lobster" / "prefetch"
MANIFEST = CACHE_DIR / "manifest.json"
DOWNLOADED = CACHE_DIR / "downloaded.json"
LOG_DIR = CACHE_DIR / "logs"
LOG_FILE = LOG_DIR / "download.log"
SPEED_LOG_FILE = LOG_DIR / "speed_log.json"

# 配置 - 使用北京时间
BEIJING_TZ = timezone(timedelta(hours=8))
CHECK_INTERVAL = 60  # 秒
MAX_IDLE_TIME = 1800  # 30 分钟无人操作视为空闲
MAX_DISK_USAGE = 80  # 最大磁盘使用率（%）
DOWNLOAD_START_HOUR = 3  # 3:00 AM (北京时间)
DOWNLOAD_END_HOUR = 8  # 8:00 AM (北京时间)
NETWORK_RETRY_COUNT = 3  # 网络失败重试次数
NETWORK_RETRY_DELAY = 300  # 重试间隔（秒）
MIN_DOWNLOAD_SPEED = 100  # 最小下载速度（KB/s）

def get_beijing_time():
    """获取北京时间"""
    return datetime.now(BEIJING_TZ)

def log(message, level="INFO"):
    """记录日志"""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = get_beijing_time().strftime('%Y-%m-%d %H:%M:%S')
    log_line = f"[{timestamp}] [{level}] {message}\n"
    
    with open(LOG_FILE, 'a') as f:
        f.write(log_line)
    
    print(log_line.strip())

def log_speed(speed_kbps, timestamp=None):
    """记录网速"""
    if timestamp is None:
        timestamp = get_beijing_time().isoformat()
    
    try:
        if SPEED_LOG_FILE.exists():
            with open(SPEED_LOG_FILE, 'r') as f:
                speed_data = json.load(f)
        else:
            speed_data = {
                "version": "1.0",
                "speed_records": []
            }
        
        speed_data["speed_records"].append({
            "timestamp": timestamp,
            "speed_kbps": speed_kbps,
            "mbps": round(speed_kbps / 125, 2)  # 转换为 Mbps
        })
        
        # 只保留最近100条记录
        if len(speed_data["speed_records"]) > 100:
            speed_data["speed_records"] = speed_data["speed_records"][-100:]
        
        with open(SPEED_LOG_FILE, 'w') as f:
            json.dump(speed_data, f, indent=2, ensure_ascii=False)
    except Exception as e:
        log(f"记录网速失败: {e}", "WARN")

def check_disk_space():
    """检查磁盘空间，返回 (是否可用, 使用率, 消息)"""
    try:
        # 检查主目录
        result = subprocess.run(['df', '-h', str(Path.home())], capture_output=True, text=True)
        if result.returncode == 0:
            lines = result.stdout.strip().split('\n')
            if len(lines) > 1:
                parts = lines[1].split()
                if len(parts) >= 5:
                    used = parts[4]
                    # 解析使用率
                    if used.endswith('%'):
                        usage = int(used[:-1])
                        if usage > MAX_DISK_USAGE:
                            return False, usage, f"⚠️ 磁盘使用率 {usage}% (超过 {MAX_DISK_USAGE}%)"
                        return True, usage, f"✅ 磁盘使用率 {usage}%"
        return True, 0, "磁盘检查失败"
    except Exception as e:
        return True, 0, f"检查失败: {e}"

def check_time_window():
    """检查是否在下载时间窗口内 (3:00-8:00 AM 北京时间)"""
    now = get_beijing_time()
    hour = now.hour
    
    # 检查是否在 3:00-8:00 之间
    if DOWNLOAD_START_HOUR <= hour < DOWNLOAD_END_HOUR:
        return True, f"✅ 在下载时间窗口内 ({hour}:00 北京时间)"
    
    return False, f"❌ 不在下载时间窗口 ({hour}:00 北京时间), 应为 {DOWNLOAD_START_HOUR}-{DOWNLOAD_END_HOUR}点)"

def check_network():
    """检查网络状况，返回 (是否可用, 速度KB/s, 消息)"""
    try:
        # 测试网络速度 - 下载小文件
        start_time = time.time()
        result = subprocess.run(
            ['curl', '-o', '/dev/null', '-w', '%{speed_download}', '-s', '--connect-timeout', '5',
             'https://github.com'],
            capture_output=True,
            text=True
        )
        
        if result.returncode == 0:
            try:
                speed_kbps = float(result.stdout.strip()) / 1024  # 转换为 KB/s
                log_speed(speed_kbps)
                
                if speed_kbps < MIN_DOWNLOAD_SPEED:
                    return False, speed_kbps, f"⚠️ 网速太慢: {round(speed_kbps, 2)} KB/s (< {MIN_DOWNLOAD_SPEED} KB/s)"
                
                return True, speed_kbps, f"✅ 网速正常: {round(speed_kbps, 2)} KB/s"
            except:
                return True, 0, "网速检测成功但无法解析结果"
        else:
            return False, 0, "网络连接失败"
            
    except Exception as e:
        return False, 0, f"网络检查失败: {e}"

def check_network_with_retry(retry_count=NETWORK_RETRY_COUNT):
    """带重试的网络检查"""
    for i in range(retry_count):
        success, speed, message = check_network()
        if success:
            return True, speed, message
        log(f"网络检查失败 ({i+1}/{retry_count}): {message}")
        if i < retry_count - 1:
            time.sleep(NETWORK_RETRY_DELAY)
    
    return False, 0, f"网络检查失败 (重试 {retry_count} 次)"

def check_idle_time():
    """检查系统是否空闲"""
    try:
        # 检查当前登录用户
        result = subprocess.run(['who'], capture_output=True, text=True)
        if result.returncode == 0 and result.stdout.strip():
            return False, "❌ 有用户在线"
        
        return True, "✅ 系统空闲"
    except Exception as e:
        log(f"检查空闲状态失败: {e}", "WARN")
        return True, "检查失败，默认视为空闲"

def check_pending_downloads():
    """检查是否有待下载的项"""
    if not MANIFEST.exists():
        return False
    
    with open(MANIFEST, 'r') as f:
        manifest = json.load(f)
    
    # 检查各类待下载项
    if manifest.get('pip'):
        return True
    if manifest.get('apt'):
        return True
    if manifest.get('git'):
        return True
    
    return False

def run_downloader():
    """运行下载脚本"""
    log("🚀 开始下载...")
    
    try:
        # 运行下载脚本
        result = subprocess.run(
            [str(Path.home() / ".openclaw" / "workspace-dgx-cloud" / "skills" / "prefetch-cache" / "scripts" / "download_all.sh")],
            capture_output=True,
            text=True,
            timeout=3600  # 1小时超时
        )
        
        if result.returncode == 0:
            log("✅ 下载完成")
        else:
            log(f"❌ 下载失败: {result.stderr}", "ERROR")
    
    except Exception as e:
        log(f"❌ 运行失败: {str(e)}", "ERROR")

def run_periodic_tasks():
    """执行周期性任务"""
    now = datetime.now()
    hour = now.hour
    
    # 每天 3:00 执行完整检查
    if hour == 3 and now.minute < 5:
        # 重置每日统计
        log("=" * 60)
        log("📊 每日检查任务启动")
        log("=" * 60)
        
        disk_ok, disk_usage, disk_msg = check_disk_space()
        time_ok, time_msg = check_time_window()
        network_ok, speed, network_msg = check_network_with_retry()
        
        log(disk_msg)
        log(time_msg)
        log(network_msg)
        
        return True
    return False

def main(interval):
    """主函数"""
    log("=" * 60)
    log("📊 启动后台下载服务")
    log(f"   检查间隔: {interval}秒")
    log(f"   下载时间窗口: {DOWNLOAD_START_HOUR}:00 - {DOWNLOAD_END_HOUR}:00")
    log(f"   最大磁盘使用率: {MAX_DISK_USAGE}%")
    log(f"   最小网速: {MIN_DOWNLOAD_SPEED} KB/s")
    log("=" * 60)
    
    while True:
        try:
            # 执行周期性任务
            run_periodic_tasks()
            
            # 检查条件
            idle, idle_msg = check_idle_time()
            time_ok, time_msg = check_time_window()
            disk_ok, disk_usage, disk_msg = check_disk_space()
            network_ok, speed, network_msg = check_network_with_retry()
            pending = check_pending_downloads()
            
            log(f"\n{time_msg}")
            log(disk_msg)
            log(network_msg)
            log(idle_msg)
            log(f"待下载: {'有' if pending else '无'}")
            
            # 检查是否可以下载
            can_download = time_ok and disk_ok and network_ok and idle and pending
            
            if can_download:
                log("\n✅ 条件满足，开始下载...")
                run_downloader()
            elif not time_ok:
                log(f"\n⏳ 等待下载时间窗口 ({DOWNLOAD_START_HOUR}:{DOWNLOAD_END_HOUR})")
            elif not disk_ok:
                log(f"\n⚠️ 磁盘空间不足，暂停下载")
            elif not network_ok:
                log(f"\n⚠️ 网速不佳，等待网络改善")
            elif not idle:
                log("\n⚠️ 有用户在线，暂停下载")
            elif not pending:
                log("\n✅ 所有依赖已下载完成")
            
            # 等待下次检查
            time.sleep(interval)
            
        except KeyboardInterrupt:
            log("\n🛑 停止服务")
            break
        except Exception as e:
            log(f"❌ 错误: {str(e)}", "ERROR")
            time.sleep(60)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='后台下载服务')
    parser.add_argument('--interval', type=int, default=60, help='检查间隔（秒）')
    args = parser.parse_args()
    
    main(args.interval)
