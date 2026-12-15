FROM python:3.10-slim
RUN pip install --no-cache-dir evidently==0.4.33 scikit-learn==1.3.2 imbalanced-learn==0.12.3 pandas==2.0.3 numpy==1.24.4 joblib==1.4.2 boto3==1.35.36 PyYAML==6.0.1
WORKDIR /r
COPY steps ./steps
COPY reentrenar.py config.yml ./
RUN useradd -m job
USER job
CMD ["python", "reentrenar.py"]
