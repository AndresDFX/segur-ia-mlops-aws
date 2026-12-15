"""SegurIA: API de predicción de venta cruzada de seguros. Carga el modelo desde S3 y registra cada predicción en DynamoDB."""
import io, json, os, time, uuid
from datetime import datetime, timezone
from decimal import Decimal
import boto3, joblib, pandas as pd
from fastapi import FastAPI, Header
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

BUCKET, PREFIJO, TABLA = os.environ["BUCKET"], os.environ.get("MODELO_PREFIJO", "modelos/actual/"), os.environ["TABLA"]
s3 = boto3.client("s3"); tabla = boto3.resource("dynamodb").Table(TABLA)
modelo = joblib.load(io.BytesIO(s3.get_object(Bucket=BUCKET, Key=PREFIJO + "model.pkl")["Body"].read()))
meta = json.loads(s3.get_object(Bucket=BUCKET, Key=PREFIJO + "metadata.json")["Body"].read())
app = FastAPI(title="SegurIA", description="Predicción de venta cruzada de seguros (prototipo CDF, Univalle)")

class Cliente(BaseModel):
    Gender: str = Field(examples=["Male"]); Age: int = Field(ge=18, le=100, examples=[44])
    HasDrivingLicense: int = Field(ge=0, le=1, examples=[1]); RegionID: float = Field(examples=[28])
    Switch: int = Field(ge=-1, le=1, examples=[0]); PastAccident: str = Field(examples=["Yes"])
    AnnualPremium: float = Field(gt=0, examples=[2630.0])

@app.get("/salud")
def salud(): return {"estado": "ok", "modelo_version": meta["version"], "modelo": meta["modelo"], "contenedor": os.environ.get("HOSTNAME")}

@app.get("/modelo")
def modelo_info(): return meta

@app.post("/predecir")
def predecir(c: Cliente, x_origen: str = Header("negocio")):
    t0 = time.perf_counter()
    p = float(modelo.predict_proba(pd.DataFrame([c.model_dump()]))[0, 1])
    ms = round((time.perf_counter() - t0) * 1000, 2)
    r = {"id": str(uuid.uuid4()), "probabilidad_compra": round(p, 4), "ofrecer_seguro": p >= 0.5,
         "segmento": "alto" if p >= 0.7 else "medio" if p >= 0.5 else "bajo", "modelo_version": meta["version"], "latencia_ms": ms}
    tabla.put_item(Item=json.loads(json.dumps({**r, **c.model_dump(), "origen": x_origen, "fecha": datetime.now(timezone.utc).isoformat(), "dia": datetime.now(timezone.utc).strftime("%Y-%m-%d")}), parse_float=Decimal))
    return r

@app.get("/", response_class=HTMLResponse)
def inicio(): return open(os.path.join(os.path.dirname(__file__), "index.html"), encoding="utf-8").read()
