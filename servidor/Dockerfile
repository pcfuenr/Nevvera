FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY nevvera nevvera
ENV TZ=America/Santiago
EXPOSE 8000
# Un solo proceso: la bitácora encadenada y el vigilante asumen un único escritor.
# Sin registro de accesos: guardaría la IP de cada petición sin plazo (brecha B9). Los accesos los registra Caddy,
# que los rota y los borra a los 30 días (Caddyfile.produccion).
CMD ["uvicorn", "nevvera.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
