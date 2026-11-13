FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY nevvera nevvera
ENV TZ=America/Santiago
EXPOSE 8000
# Un solo proceso: la bitácora encadenada y el vigilante asumen un único escritor
CMD ["uvicorn", "nevvera.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
