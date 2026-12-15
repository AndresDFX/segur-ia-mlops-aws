"""Reentrenamiento automático de SegurIA (tarea de Fargate que lanza EventBridge).

1. Detecta drift con Evidently: predicciones de negocio guardadas en DynamoDB (sin la prueba de carga) frente a una
   muestra de train.csv. Publica el reporte en S3 (reportes/).
2. Si hay drift (o FORZAR=1, para la demostración), reentrena el Random Forest con la configuración de la v2 y los
   datos etiquetados de S3 (datos/train.csv más datos/nuevos/*.csv) y lo evalúa con datos/test.csv.
3. Publica modelos/vN y modelos/actual solo si el ROC AUC no baja frente al modelo en producción.
4. Pide a ECS un despliegue nuevo: las tareas se reemplazan sin caída y cargan el modelo nuevo.
"""
import io, json, os
from datetime import datetime, timezone
import boto3, joblib, pandas as pd
from evidently.report import Report
from evidently.metric_preset import DataDriftPreset
from sklearn.metrics import roc_auc_score
from steps.clean import Cleaner
from steps.train import Trainer

BUCKET, TABLA = os.environ["BUCKET"], os.environ["TABLA"]
CLUSTER, SERVICIO = os.environ.get("CLUSTER", "segur-ia"), os.environ.get("SERVICIO", "segur-ia-api")
FORZAR = os.environ.get("FORZAR") == "1"
COLS = ["Gender", "Age", "HasDrivingLicense", "RegionID", "Switch", "PastAccident", "AnnualPremium"]
s3 = boto3.client("s3")
ahora = datetime.now(timezone.utc)


def csv_s3(clave):
    return pd.read_csv(io.BytesIO(s3.get_object(Bucket=BUCKET, Key=clave)["Body"].read()))


def log(**kw):
    print(json.dumps(kw, ensure_ascii=False, default=str), flush=True)


# 1. Drift
train, test = csv_s3("datos/train.csv"), csv_s3("datos/test.csv")
ref = train.sample(5000, random_state=1).copy()
ref["AnnualPremium"] = ref["AnnualPremium"].astype(str).str.replace("£", "").str.replace(",", "").astype(float)
ref = ref[COLS].fillna({"Gender": "Male", "PastAccident": "Unknown", "Switch": -1})
items, kw = [], {}
tabla = boto3.resource("dynamodb").Table(TABLA)
while True:
    r = tabla.scan(**kw); items += r["Items"]
    if "LastEvaluatedKey" not in r: break
    kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]
act = pd.DataFrame(items)
if not act.empty and "origen" in act:
    act = act[act["origen"].fillna("negocio") != "carga"]
hay_drift, resumen = False, {"predicciones": len(act)}
if len(act) >= 30:
    for c in ["Age", "HasDrivingLicense", "RegionID", "Switch", "AnnualPremium"]:
        act[c] = act[c].astype(float); ref[c] = ref[c].astype(float)
    rep = Report(metrics=[DataDriftPreset()]); rep.run(reference_data=ref, current_data=act[COLS])
    d = rep.as_dict()["metrics"][1]["result"]
    hay_drift = bool(d["dataset_drift"])
    resumen.update(columnas_con_drift=d["number_of_drifted_columns"], total_columnas=d["number_of_columns"], drift=hay_drift)
    clave = f"reportes/drift-{ahora:%Y%m%d-%H%M}.html"
    rep.save_html("/tmp/drift.html"); s3.upload_file("/tmp/drift.html", BUCKET, clave, ExtraArgs={"ContentType": "text/html"})
    resumen["reporte"] = clave
log(paso="drift", **resumen)
if not (hay_drift or FORZAR):
    log(paso="fin", decision="sin drift: no se reentrena"); raise SystemExit(0)

# 2. Reentrenar con los datos etiquetados de S3
nuevos = [o["Key"] for o in s3.list_objects_v2(Bucket=BUCKET, Prefix="datos/nuevos/").get("Contents", []) if o["Key"].endswith(".csv")]
datos = pd.concat([train] + [csv_s3(k) for k in nuevos], ignore_index=True)
t = Trainer()
t.model_name = "RandomForestClassifier"
t.model_params = {"n_estimators": 150, "max_depth": 12, "min_samples_leaf": 5, "random_state": 42, "n_jobs": -1}
t.pipeline = t.create_pipeline()
Xtr, ytr = t.feature_target_separator(Cleaner().clean_data(datos))
Xte, yte = t.feature_target_separator(Cleaner().clean_data(test))
t.train_model(Xtr, ytr)
auc = roc_auc_score(yte, t.pipeline.predict_proba(Xte)[:, 1])
actual = json.loads(s3.get_object(Bucket=BUCKET, Key="modelos/actual/metadata.json")["Body"].read())
auc_actual = actual["metricas"]["roc_auc"]
log(paso="entrenamiento", filas=len(datos), archivos_nuevos=nuevos, roc_auc_nuevo=round(auc, 4), roc_auc_actual=auc_actual)

# 3. Publicar solo si no empeora
if auc + 1e-4 < auc_actual:
    log(paso="fin", decision="el modelo nuevo empeora: se conserva la versión actual"); raise SystemExit(0)
version = int(actual["version"]) + 1
meta = {"version": version, "modelo": "RandomForestClassifier", "fecha": ahora.isoformat(timespec="seconds"),
        "origen": "reentrenamiento automático (EventBridge)" if not FORZAR else "reentrenamiento manual (demostración)",
        "drift": resumen, "filas_entrenamiento": len(datos), "metricas": {"roc_auc": round(auc, 4)}, "version_anterior": actual["version"]}
buf = io.BytesIO(); joblib.dump(t.pipeline, buf)
for destino in (f"modelos/v{version}/", "modelos/actual/"):
    s3.put_object(Bucket=BUCKET, Key=destino + "model.pkl", Body=buf.getvalue())
    s3.put_object(Bucket=BUCKET, Key=destino + "metadata.json", Body=json.dumps(meta, indent=1).encode())

# 4. Desplegar sin caída
boto3.client("ecs").update_service(cluster=CLUSTER, service=SERVICIO, forceNewDeployment=True)
log(paso="fin", decision=f"publicada la v{version} y desplegada", roc_auc=round(auc, 4))
