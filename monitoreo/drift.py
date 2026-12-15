"""Monitoreo (Evidently): compara los datos de entrenamiento con las predicciones guardadas en DynamoDB y publica el reporte en S3."""
import json, os
from datetime import datetime
import boto3, pandas as pd
from evidently.report import Report
from evidently.metric_preset import DataDriftPreset, DataQualityPreset
BUCKET, TABLA = os.environ["BUCKET"], os.environ["TABLA"]
COLS = ["Gender", "Age", "HasDrivingLicense", "RegionID", "Switch", "PastAccident", "AnnualPremium"]
ref = pd.read_csv("/datos/train.csv").sample(5000, random_state=1)
ref["AnnualPremium"] = ref["AnnualPremium"].str.replace("£", "").str.replace(",", "").astype(float)
ref = ref[COLS].fillna({"Gender": "Male", "PastAccident": "Unknown", "Switch": -1})
items, kw = [], {}
t = boto3.resource("dynamodb").Table(TABLA)
while True:
    r = t.scan(**kw); items += r["Items"]
    if "LastEvaluatedKey" not in r: break
    kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]
act = pd.DataFrame(items)
for c in ["Age", "HasDrivingLicense", "RegionID", "Switch", "AnnualPremium", "probabilidad_compra"]: act[c] = act[c].astype(float)
for c in ["Age", "HasDrivingLicense", "RegionID", "Switch", "AnnualPremium"]: ref[c] = ref[c].astype(float)
rep = Report(metrics=[DataDriftPreset(), DataQualityPreset()]); rep.run(reference_data=ref, current_data=act[COLS])
os.makedirs("/salida", exist_ok=True); rep.save_html("/salida/drift.html")
d = rep.as_dict()["metrics"][1]["result"]
res = {"fecha": datetime.now().isoformat(timespec="seconds"), "referencia": len(ref), "produccion": len(act),
       "columnas_con_drift": d["number_of_drifted_columns"], "total_columnas": d["number_of_columns"], "drift_del_dataset": d["dataset_drift"],
       "por_columna": {k: {"drift": v["drift_detected"], "test": v["stattest_name"], "p_o_distancia": round(v["drift_score"], 4)} for k, v in d["drift_by_columns"].items()},
       "tasa_ofrecer": round(float((act["probabilidad_compra"] >= .5).mean()), 3), "prob_media": round(float(act["probabilidad_compra"].mean()), 3)}
json.dump(res, open("/salida/drift.json", "w"), indent=1)
s3 = boto3.client("s3"); clave = f"reportes/drift-{datetime.now():%Y%m%d-%H%M}.html"
s3.upload_file("/salida/drift.html", BUCKET, clave, ExtraArgs={"ContentType": "text/html"})
s3.upload_file("/salida/drift.json", BUCKET, clave.replace(".html", ".json"))
print(json.dumps(res, indent=1)); print("Reporte:", s3.generate_presigned_url("get_object", Params={"Bucket": BUCKET, "Key": clave}, ExpiresIn=7 * 24 * 3600))
