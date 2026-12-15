FROM python:3.10-slim
WORKDIR /w
RUN pip install --no-cache-dir mlflow==2.14.3 scikit-learn==1.3.2 imbalanced-learn==0.12.3 pandas==2.0.3 numpy==1.24.4 PyYAML==6.0.1 joblib==1.4.2 setuptools==70.3.0
CMD ["python", "entrenar.py"]
