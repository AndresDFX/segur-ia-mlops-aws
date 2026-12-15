"""Evidencia del prototipo final (Actividad 17). Deja todo en evidencia/final.json.

1. Comprueba la red: las tareas de la API no tienen IP pública y están en las subredes privadas.
2. Tráfico de negocio (production.csv + test, encabezado X-Origen: negocio) y prueba de carga (X-Origen: carga).
3. Lanza el reentrenamiento como lo haría EventBridge (FORZAR=1 para la demo) y mide /salud cada segundo hasta que
   responde la versión nueva: cuántas consultas fallaron durante el cambio.
"""
import json, statistics, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import boto3, pandas as pd

AQUI = Path(__file__).parent.parent
sys.path.insert(0, str(Path(__file__).parent))
D = json.loads((AQUI / "despliegue.json").read_text())
URL = D["URL"].rstrip("/")
S = boto3.Session(region_name="us-east-1")
ecs, ec2, logs = S.client("ecs"), S.client("ec2"), S.client("logs")
ev = {}


def limpiar(df):
    df = df.copy(); df["AnnualPremium"] = df["AnnualPremium"].astype(str).str.replace("£", "").str.replace(",", "").str.strip().astype(float)
    df["Gender"] = df["Gender"].fillna("Male"); df["Age"] = df["Age"].fillna(df["Age"].median()); df["HasDrivingLicense"] = df["HasDrivingLicense"].fillna(1)
    df["RegionID"] = df["RegionID"].fillna(28); df["Switch"] = df["Switch"].fillna(-1); df["PastAccident"] = df["PastAccident"].fillna("Unknown")
    return [{"Gender": r.Gender, "Age": int(r.Age), "HasDrivingLicense": int(r.HasDrivingLicense), "RegionID": float(r.RegionID),
             "Switch": int(r.Switch), "PastAccident": r.PastAccident, "AnnualPremium": float(r.AnnualPremium)} for r in df.itertuples()]


def pedir(c, origen="negocio"):
    t0 = time.perf_counter()
    try:
        r = urllib.request.urlopen(urllib.request.Request(URL + "/predecir", json.dumps(c).encode(),
                                   {"Content-Type": "application/json", "X-Origen": origen}), timeout=15)
        return r.status, (time.perf_counter() - t0) * 1000
    except Exception:
        return 0, (time.perf_counter() - t0) * 1000


def salud():
    try:
        return json.loads(urllib.request.urlopen(URL + "/salud", timeout=5).read())
    except Exception:
        return None


# 1. Red
tareas = ecs.describe_tasks(cluster="segur-ia", tasks=ecs.list_tasks(cluster="segur-ia", serviceName="segur-ia-api")["taskArns"])["tasks"]
red = []
for t in tareas:
    eni = next(d["value"] for a in t["attachments"] for d in a["details"] if d["name"] == "networkInterfaceId")
    i = ec2.describe_network_interfaces(NetworkInterfaceIds=[eni])["NetworkInterfaces"][0]
    red.append({"subred": i["SubnetId"], "ip_privada": i["PrivateIpAddress"], "ip_publica": i.get("Association", {}).get("PublicIp")})
ev["red"] = {"tareas": red, "subredes_privadas": D["SubredesPrivadas"].split(","), "salud": salud()}
print("red:", ev["red"], flush=True)

# 2. Tráfico de negocio y prueba de carga
d = AQUI / "entrenamiento/data"
clientes = limpiar(pd.read_csv(d / "production.csv")) + limpiar(pd.read_csv(d / "test.csv").sample(300, random_state=7))
with ThreadPoolExecutor(8) as ex:
    res = list(ex.map(pedir, clientes))
ev["negocio"] = {"predicciones": len(res), "ok": sum(s == 200 for s, _ in res)}
lote = clientes * 3; t0 = time.time()
with ThreadPoolExecutor(32) as ex:
    res = list(ex.map(lambda c: pedir(c, "carga"), lote))
lat = sorted(m for s, m in res if s == 200); dur = time.time() - t0
ev["carga"] = {"peticiones": len(res), "ok": sum(s == 200 for s, _ in res), "segundos": round(dur, 1), "rps": round(len(res) / dur, 1),
               "p50_ms": round(statistics.median(lat)), "p95_ms": round(lat[int(.95 * len(lat))])}
print("tráfico:", ev["negocio"], ev["carga"], flush=True)

# 3. Reentrenamiento (como EventBridge, forzado para la demo) y despliegue sin caída
v0 = salud()["modelo_version"]
tarea = ecs.run_task(cluster="segur-ia", taskDefinition=D["TareaReentrenar"], launchType="FARGATE",
                     networkConfiguration={"awsvpcConfiguration": {"subnets": D["SubredesPrivadas"].split(","),
                                           "securityGroups": [D["SgReentrenar"]], "assignPublicIp": "DISABLED"}},
                     overrides={"containerOverrides": [{"name": "reentrenar", "environment": [{"name": "FORZAR", "value": "1"}]}]})["tasks"][0]["taskArn"]
print("reentrenamiento lanzado", tarea, flush=True)
inicio, consultas, fallas, cambio = time.time(), 0, 0, None
while time.time() - inicio < 2400:
    s = salud(); consultas += 1
    if s is None:
        fallas += 1
    elif s["modelo_version"] != v0 and cambio is None:
        cambio = round(time.time() - inicio)
    estado = ecs.describe_tasks(cluster="segur-ia", tasks=[tarea])["tasks"][0]
    if cambio and estado["lastStatus"] == "STOPPED":
        # seguir midiendo hasta que todas las tareas sean de la versión nueva
        dep = ecs.describe_services(cluster="segur-ia", services=["segur-ia-api"])["services"][0]["deployments"]
        if len(dep) == 1:
            break
    if not cambio and estado["lastStatus"] == "STOPPED" and time.time() - inicio > 60 and len(
            ecs.describe_services(cluster="segur-ia", services=["segur-ia-api"])["services"][0]["deployments"]) == 1 and s and s["modelo_version"] == v0:
        # la tarea terminó sin desplegar (por ejemplo, el modelo empeoró)
        if time.time() - inicio > 600:
            break
    time.sleep(1)
salida = [m["message"] for m in logs.get_log_events(logGroupName="/ecs/segur-ia",
          logStreamName=f"reentrenar/reentrenar/{tarea.split('/')[-1]}", startFromHead=True)["events"]]
ev["reentrenamiento"] = {"version_antes": v0, "version_despues": (salud() or {}).get("modelo_version"), "segundos_hasta_version_nueva": cambio,
                         "consultas_salud": consultas, "fallidas": fallas, "codigo_salida": estado["containers"][0].get("exitCode"),
                         "registro": [json.loads(l) if l.startswith("{") else l for l in salida][-8:]}
print("reentrenamiento:", json.dumps(ev["reentrenamiento"], ensure_ascii=False, indent=1), flush=True)
(AQUI / "evidencia").mkdir(exist_ok=True)
(AQUI / "evidencia/final.json").write_text(json.dumps(ev, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
