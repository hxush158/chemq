#!/bin/sh
# 容器入口（W4 部署形态 A：一个容器两个进程）。
# FastAPI 只监听本机，外面访问不到；对外只开放 Streamlit 的 8501 端口。
# 已知的取舍：uvicorn 挂了不会自动重启，界面会提示"服务不可用"。生产环境拆成两个容器。
set -e
uvicorn chemq.api:app --host 127.0.0.1 --port 8000 &
exec streamlit run /app/ai/src/chemq/ui.py \
  --server.port 8501 --server.address 0.0.0.0 \
  --server.headless true --browser.gatherUsageStats false
