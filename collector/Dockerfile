# build context 為 repo 根目錄（需一併複製 common/ 與 analysis/）
FROM python:3.12-slim

WORKDIR /app
COPY collector/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY common/ common/
COPY analysis/ analysis/
COPY collector/ collector/

CMD ["python", "-m", "collector.main"]
