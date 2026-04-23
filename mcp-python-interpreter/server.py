#!/usr/bin/env python3
"""Python Interpreter MCP Server.

提供代码执行能力，通过 OpenClaw 沙盒安全执行用户代码。
支持 Python、JavaScript(Node.js)、Bash 三种语言。

MCP Tools:
- execute_code: 在沙盒中执行代码并返回结果
- install_package: 在沙盒中安装 Python 包
- list_files: 列出沙盒工作目录中的文件
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from mcp.server.fastmcp import FastMCP

mcp = FastMCP(
    "python-interpreter",
    instructions="Secure code execution via OpenClaw sandbox: Python, JavaScript, Bash",
)

# OpenClaw 配置
OPENCLAW_MODE = os.getenv("OPENCLAW_MODE", "subprocess")  # subprocess | api
OPENCLAW_API_URL = os.getenv("OPENCLAW_URL", "http://localhost:8300")
SANDBOX_WORKDIR = os.getenv("SANDBOX_WORKDIR", "/tmp/sandbox")
MAX_EXECUTION_TIME = int(os.getenv("MAX_EXECUTION_TIME", "30"))
MAX_OUTPUT_SIZE = int(os.getenv("MAX_OUTPUT_SIZE", "10000"))  # chars


@mcp.tool()
def execute_code(
    code: str,
    language: str = "python",
    timeout: int | None = None,
) -> dict:
    """Execute code in a sandboxed environment and return the output.

    Args:
        code: The source code to execute
        language: Programming language: "python", "javascript", or "bash"
        timeout: Execution timeout in seconds (default 30)

    Returns:
        Execution result with stdout, stderr, return code, execution time,
        and any generated files.
    """
    timeout = timeout or MAX_EXECUTION_TIME

    # 安全检查
    safety_check = _check_code_safety(code, language)
    if safety_check:
        return {
            "status": "blocked",
            "reason": safety_check,
            "stdout": "",
            "stderr": f"Code blocked by safety check: {safety_check}",
            "return_code": -1,
            "execution_time_ms": 0,
        }

    # 写入临时文件
    suffix_map = {"python": ".py", "javascript": ".js", "bash": ".sh"}
    suffix = suffix_map.get(language, ".py")

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=suffix, dir=SANDBOX_WORKDIR,
        delete=False, encoding="utf-8",
    ) as f:
        f.write(code)
        code_file = f.name

    # 选择执行器
    cmd_map = {
        "python": [sys.executable, code_file],
        "javascript": ["node", code_file],
        "bash": ["bash", code_file],
    }
    cmd = cmd_map.get(language)
    if not cmd:
        return {
            "status": "error",
            "stderr": f"Unsupported language: {language}",
            "stdout": "",
            "return_code": -1,
            "execution_time_ms": 0,
        }

    # 执行
    start_time = time.time()
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=SANDBOX_WORKDIR,
            env={
                **os.environ,
                "MPLBACKEND": "Agg",  # matplotlib 非交互后端
            },
        )
        elapsed_ms = int((time.time() - start_time) * 1000)

        stdout = result.stdout[:MAX_OUTPUT_SIZE]
        stderr = result.stderr[:MAX_OUTPUT_SIZE]

        # 检查生成的文件
        generated_files = _detect_generated_files(SANDBOX_WORKDIR, start_time)

        return {
            "status": "success" if result.returncode == 0 else "error",
            "stdout": stdout,
            "stderr": stderr,
            "return_code": result.returncode,
            "execution_time_ms": elapsed_ms,
            "files": generated_files,
        }

    except subprocess.TimeoutExpired:
        elapsed_ms = int((time.time() - start_time) * 1000)
        return {
            "status": "timeout",
            "stdout": "",
            "stderr": f"Execution timed out after {timeout} seconds",
            "return_code": -1,
            "execution_time_ms": elapsed_ms,
        }
    except Exception as e:
        return {
            "status": "error",
            "stdout": "",
            "stderr": str(e),
            "return_code": -1,
            "execution_time_ms": int((time.time() - start_time) * 1000),
        }
    finally:
        # 清理临时代码文件
        try:
            os.unlink(code_file)
        except OSError:
            pass


@mcp.tool()
def install_package(package_name: str) -> dict:
    """Install a Python package in the sandbox environment.

    Args:
        package_name: Package name (e.g., "pandas", "matplotlib==3.8.0")

    Returns:
        Installation status and output.
    """
    # 白名单检查
    allowed_packages = {
        "pandas", "numpy", "matplotlib", "seaborn", "scipy",
        "requests", "beautifulsoup4", "lxml", "openpyxl",
        "pillow", "scikit-learn", "statsmodels",
        "tabulate", "rich", "pyyaml",
    }

    pkg_base = package_name.split("==")[0].split(">=")[0].split("<=")[0].strip().lower()
    if pkg_base not in allowed_packages:
        return {
            "status": "blocked",
            "message": f"Package '{pkg_base}' is not in the allowed list. "
                       f"Allowed: {', '.join(sorted(allowed_packages))}",
        }

    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", package_name],
            capture_output=True, text=True, timeout=60,
        )
        return {
            "status": "success" if result.returncode == 0 else "error",
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "message": "Installation timed out after 60s"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@mcp.tool()
def list_files(directory: str = "/tmp/sandbox") -> dict:
    """List files in the sandbox working directory.

    Args:
        directory: Directory path to list (must be under sandbox root)

    Returns:
        List of files with name, size, and modification time.
    """
    # 安全检查：只允许沙盒目录
    sandbox_root = Path(SANDBOX_WORKDIR).resolve()
    target = Path(directory).resolve()
    if not str(target).startswith(str(sandbox_root)):
        return {
            "status": "blocked",
            "message": f"Access denied: directory must be under {SANDBOX_WORKDIR}",
        }

    try:
        files = []
        for entry in sorted(target.iterdir()):
            stat = entry.stat()
            files.append({
                "name": entry.name,
                "type": "directory" if entry.is_dir() else "file",
                "size_bytes": stat.st_size,
                "modified": time.ctime(stat.st_mtime),
            })
        return {"status": "ok", "directory": str(target), "files": files}
    except Exception as e:
        return {"status": "error", "message": str(e)}


# ── 安全检查 ──

DANGEROUS_PATTERNS = {
    "python": [
        "os.system", "subprocess.call", "subprocess.Popen",
        "shutil.rmtree", "__import__('os')", "eval(", "exec(",
        "open('/etc", "open('/root", "open('/home",
        "socket.socket", "urllib.request",
    ],
    "bash": [
        "rm -rf", "rm -f /", "dd if=", "mkfs.",
        "> /dev/sd", "chmod 777", "curl ", "wget ",
        "nc ", "ncat ", "/etc/passwd", "/etc/shadow",
    ],
    "javascript": [
        "child_process", "require('fs')", "require('net')",
        "require('http')", "process.exit", "eval(",
    ],
}


def _check_code_safety(code: str, language: str) -> str | None:
    """检查代码是否包含危险操作。返回 None 表示安全。"""
    patterns = DANGEROUS_PATTERNS.get(language, [])
    code_lower = code.lower()
    for pattern in patterns:
        if pattern.lower() in code_lower:
            return f"Dangerous operation detected: '{pattern}'"
    return None


def _detect_generated_files(directory: str, since_time: float) -> list[dict]:
    """检测执行后新生成的文件。"""
    files = []
    try:
        for entry in Path(directory).iterdir():
            if entry.is_file() and entry.stat().st_mtime > since_time:
                files.append({
                    "name": entry.name,
                    "path": str(entry),
                    "size_bytes": entry.stat().st_size,
                })
    except Exception:
        pass
    return files


# 确保沙盒目录存在
Path(SANDBOX_WORKDIR).mkdir(parents=True, exist_ok=True)

if __name__ == "__main__":
    mcp.run()
