"""Consulta /salud cada segundo durante el despliegue de la v2 y registra versión, contenedor y errores."""
import json, threading, time, urllib.request, subprocess, sys
from collections import Counter
from pathlib import Path
AQUI = Path(__file__).parent.parent; URL = json.loads((AQUI / "despliegue.json").read_text())["URL"] + "salud"
reg, fin = [], threading.Event()
def sondear():
    while not fin.is_set():
        t = time.strftime("%H:%M:%S")
        try: d = json.load(urllib.request.urlopen(URL, timeout=5)); reg.append((t, d["modelo_version"], d["contenedor"]))
        except Exception as x: reg.append((t, "ERROR", str(x)[:60]))
        time.sleep(1)
h = threading.Thread(target=sondear); h.start()
subprocess.run([sys.executable, str(AQUI / "desplegar.py"), "--solo-modelo"], check=True)
import boto3
ecs = boto3.Session(region_name="us-east-1").client("ecs")
ecs.get_waiter("services_stable").wait(cluster="segur-ia", services=["segur-ia-api"])
while not reg or reg[-1][1] != 2: time.sleep(2)
time.sleep(20); fin.set(); h.join()
tran = [r for i, r in enumerate(reg) if i == 0 or r[1:] != reg[i - 1][1:]]
res = {"sondeos": len(reg), "errores": sum(r[1] == "ERROR" for r in reg), "por_version": dict(Counter(str(r[1]) for r in reg)), "transiciones": tran}
(AQUI / "evidencia/despliegue_v2.json").write_text(json.dumps(res, indent=1)); print(json.dumps(res, indent=1))
