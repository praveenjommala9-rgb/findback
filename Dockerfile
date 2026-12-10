FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py store.py workflow.py matching.py visual_review.py index.html ./
RUN useradd --create-home appuser
USER appuser
ENV HOST=0.0.0.0 PORT=8080
CMD ["python", "app.py"]
