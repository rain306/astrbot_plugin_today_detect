FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt service.py ./
RUN python -m pip install --no-cache-dir -r requirements.txt
CMD ["python","service.py"]
