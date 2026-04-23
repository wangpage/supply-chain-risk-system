FROM python:3.13-slim

WORKDIR /app

# Install dependencies
RUN pip install --no-cache-dir \
    mcp>=1.0.0 \
    openai>=1.0.0 \
    fastapi>=0.100.0 \
    uvicorn>=0.20.0 \
    pydantic>=2.0.0 \
    httpx>=0.27.0 \
    python-dotenv>=1.0.0 \
    feedparser>=6.0.0 \
    pyyaml>=6.0

# Copy application code
COPY orchestrator/ /app/orchestrator/
COPY mcp-shipping/ /app/mcp-shipping/
COPY mcp-news/ /app/mcp-news/
COPY mcp-operational/ /app/mcp-operational/

EXPOSE 8200

CMD ["python", "-m", "uvicorn", "orchestrator.main:app", "--host", "0.0.0.0", "--port", "8200"]
