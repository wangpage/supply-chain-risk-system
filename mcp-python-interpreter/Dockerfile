FROM python:3.13-slim

WORKDIR /app

# 安装常用数据分析包
RUN pip install --no-cache-dir \
    mcp>=1.0.0 \
    pandas \
    numpy \
    matplotlib \
    seaborn \
    openpyxl \
    pyyaml \
    requests \
    tabulate

# 创建沙盒工作目录
RUN mkdir -p /tmp/sandbox /tmp/output

COPY server.py /app/server.py
COPY pyproject.toml /app/pyproject.toml

EXPOSE 8102

CMD ["python", "server.py"]
