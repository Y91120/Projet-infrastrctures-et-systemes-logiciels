FROM python:3.12-slim-bookworm

WORKDIR /app
ENV HOME=/tmp

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && mkdir -p data/horaires \
    && chown 1000:1000 data/horaires

COPY . .

USER 1000:1000
EXPOSE 8501
CMD ["python", "-m", "streamlit", "run", "interface/app.py", "--server.address=0.0.0.0", "--server.headless=true", "--browser.gatherUsageStats=false"]
