FROM python:3.10-slim
RUN pip install --no-cache-dir evidently==0.4.33 pandas==2.0.3 numpy==1.24.4 boto3==1.35.36
WORKDIR /m
COPY drift.py .
CMD ["python", "drift.py"]
