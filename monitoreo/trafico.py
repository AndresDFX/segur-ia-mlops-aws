"""Simula tráfico real contra la API: 100 clientes de production.csv (datos nuevos del Taller 3) + 300 de test, y una prueba de carga."""
import json, statistics, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pandas as pd
AQUI = Path(__file__).parent.parent
URL = json.loads((AQUI / "despliegue.json").read_text())["URL"].rstrip("/")
def limpiar(df):
    df = df.copy(); df["AnnualPremium"] = df["AnnualPremium"].astype(str).str.replace("£", "").str.replace(",", "").str.strip().astype(float)
    df["Gender"] = df["Gender"].fillna("Male"); df["Age"] = df["Age"].fillna(df["Age"].median()); df["HasDrivingLicense"] = df["HasDrivingLicense"].fillna(1)
    df["RegionID"] = df["RegionID"].fillna(28); df["Switch"] = df["Switch"].fillna(-1); df["PastAccident"] = df["PastAccident"].fillna("Unknown")
    return [{"Gender": r.Gender, "Age": int(r.Age), "HasDrivingLicense": int(r.HasDrivingLicense), "RegionID": float(r.RegionID), "Switch": int(r.Switch),
             "PastAccident": r.PastAccident, "AnnualPremium": float(r.AnnualPremium)} for r in df.itertuples()]
def pedir(c):
    for intento in range(3):
        t0 = time.perf_counter()
        try:
            r = urllib.request.urlopen(urllib.request.Request(URL + "/predecir", json.dumps(c).encode(), {"Content-Type": "application/json"}), timeout=15)
            return r.status, (time.perf_counter() - t0) * 1000
        except Exception:
            time.sleep(1)
    return 0, (time.perf_counter() - t0) * 1000
d = AQUI / "entrenamiento/data"
clientes = limpiar(pd.read_csv(d / "production.csv")) + limpiar(pd.read_csv(d / "test.csv").sample(300, random_state=7))
with ThreadPoolExecutor(8) as ex: res = list(ex.map(pedir, clientes))
print(f"Tráfico: {len(res)} predicciones, {sum(s == 200 for s, _ in res)} OK")
if "--carga" in sys.argv:
    lote = clientes * 6; t0 = time.time()
    with ThreadPoolExecutor(32) as ex: res = list(ex.map(pedir, lote))
    lat = sorted(m for s, m in res if s == 200); dur = time.time() - t0
    out = {"peticiones": len(res), "ok": sum(s == 200 for s, _ in res), "segundos": round(dur, 1), "rps": round(len(res) / dur, 1),
           "p50_ms": round(statistics.median(lat)), "p95_ms": round(lat[int(.95 * len(lat))]), "max_ms": round(lat[-1])}
    print(out); (AQUI / "evidencia/prueba_carga.json").write_text(json.dumps(out, indent=1))
