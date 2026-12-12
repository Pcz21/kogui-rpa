FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 CHROME_BINARY=/usr/bin/chromium CHROMEDRIVER=/usr/bin/chromedriver
RUN apt-get update && apt-get install -y --no-install-recommends chromium chromium-driver \
 && rm -rf /var/lib/apt/lists/* && useradd --create-home runner
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=runner:runner rpa ./rpa
RUN mkdir data && chown runner:runner data
USER runner
CMD ["python","-m","uvicorn","rpa.api:app","--host","0.0.0.0","--port","8000","--workers","1"]
