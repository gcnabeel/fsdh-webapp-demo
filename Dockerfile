FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
COPY static ./static

# 80 is the usual port; 3838 is the port the FSDH App Service is created with
# (WEBSITES_PORT=3838), so the app works without changing that setting.
EXPOSE 80 3838
CMD ["gunicorn", "--bind", "0.0.0.0:80", "--bind", "0.0.0.0:3838", "--workers", "2", "--access-logfile", "-", "app:app"]
