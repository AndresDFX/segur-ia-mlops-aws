"""Entrena y compara tres modelos con MLflow, registra el mejor (ROC AUC) y lo deja listo para subir a S3."""
import json, os, joblib, yaml, mlflow, mlflow.sklearn
from datetime import datetime
from sklearn.metrics import classification_report, roc_auc_score, accuracy_score
from steps.ingest import Ingestion
from steps.clean import Cleaner
from steps.train import Trainer

cfg = yaml.safe_load(open(os.environ.get("CONFIG", "config.yml")))
mlflow.set_tracking_uri("sqlite:///mlruns/mlflow.db"); mlflow.set_experiment("segur-ia-venta-cruzada")
train, test = Ingestion().load_data()
tr, te = Cleaner().clean_data(train), Cleaner().clean_data(test)
resultados = []
for m in cfg["modelos"]:
    t = Trainer(); t.model_name, t.model_params = m["name"], m["params"]; t.pipeline = t.create_pipeline()
    Xtr, ytr = t.feature_target_separator(tr); Xte, yte = t.feature_target_separator(te)
    with mlflow.start_run(run_name=m["name"]) as run:
        t.train_model(Xtr, ytr)
        proba = t.pipeline.predict_proba(Xte)[:, 1]; pred = (proba >= 0.5).astype(int)
        rep = classification_report(yte.astype(int).astype(str), pred.astype(str), output_dict=True)
        met = {"accuracy": accuracy_score(yte, pred), "roc_auc": roc_auc_score(yte, proba),
               "recall_compra": rep["1"]["recall"], "precision_compra": rep["1"]["precision"], "f1_compra": rep["1"]["f1-score"]}
        mlflow.log_params(m["params"]); mlflow.log_metrics(met); mlflow.set_tag("modelo", m["name"])
        mlflow.sklearn.log_model(t.pipeline, "model")
        resultados.append({"modelo": m["name"], "run_id": run.info.run_id, **{k: round(v, 4) for k, v in met.items()}, "pipeline": t.pipeline})
        print(m["name"], {k: round(v, 4) for k, v in met.items()}, flush=True)
mejor = max(resultados, key=lambda r: r["roc_auc"])
mv = mlflow.register_model(f"runs:/{mejor['run_id']}/model", "segur-ia")
os.makedirs("salida", exist_ok=True); joblib.dump(mejor["pipeline"], "salida/model.pkl")
meta = {"version": int(mv.version), "modelo": mejor["modelo"], "run_id": mejor["run_id"], "fecha": datetime.now().isoformat(timespec="seconds"),
        "metricas": {k: mejor[k] for k in ("accuracy", "roc_auc", "recall_compra", "precision_compra", "f1_compra")},
        "comparacion": [{k: v for k, v in r.items() if k != "pipeline"} for r in resultados]}
json.dump(meta, open("salida/metadata.json", "w"), indent=2); print("MEJOR:", json.dumps(meta, indent=1))
