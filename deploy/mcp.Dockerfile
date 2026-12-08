FROM python:3.11-slim

RUN pip install --no-cache-dir "mcp>=1.12,<2"
WORKDIR /app
COPY src/product_mcp_server.py /app/src/product_mcp_server.py
COPY data/mcp_catalog.json /app/data/mcp_catalog.json
ENV MCP_HOST=0.0.0.0 MCP_PORT=8000
USER 65532:65532
CMD ["python", "/app/src/product_mcp_server.py"]
