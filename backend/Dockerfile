# build context 為 repo 根目錄（需一併複製 common/ 與 analysis/）
FROM python:3.12-slim

WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY common/ common/
COPY analysis/ analysis/
COPY backend/app/ app/

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
