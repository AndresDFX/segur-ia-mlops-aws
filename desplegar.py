"""Despliega SegurIA: pila base -> modelo a S3 -> imagen a ECR -> pila de servicio. python desplegar.py [--solo-modelo]"""
import base64, json, subprocess, sys, time
from pathlib import Path
import boto3
AQUI = Path(__file__).parent
S = boto3.Session(region_name="us-east-1")
cfn, s3, ecr, ec2 = (S.client(x) for x in ("cloudformation", "s3", "ecr", "ec2"))
def pila(nombre, plantilla, params=None):
    kw = dict(StackName=nombre, TemplateBody=(AQUI / "infra" / plantilla).read_text(), Capabilities=["CAPABILITY_IAM"],
              Parameters=[{"ParameterKey": k, "ParameterValue": v} for k, v in (params or {}).items()])
    try: cfn.create_stack(**kw); w = "stack_create_complete"
    except cfn.exceptions.AlreadyExistsException:
        try: cfn.update_stack(**kw); w = "stack_update_complete"
        except cfn.exceptions.ClientError as x:
            if "No updates" not in str(x): raise
            w = None
    if w: print(f"{nombre}: {w}…", flush=True); cfn.get_waiter(w).wait(StackName=nombre, WaiterConfig={"Delay": 15, "MaxAttempts": 120})
    return {o["OutputKey"]: o["OutputValue"] for o in cfn.describe_stacks(StackName=nombre)["Stacks"][0].get("Outputs", [])}
base = pila("segur-ia-base", "base.yaml"); print(base)
meta = json.loads((AQUI / "entrenamiento/salida/metadata.json").read_text()); v = meta["version"]
for destino in (f"modelos/v{v}/", "modelos/actual/"):
    for f in ("model.pkl", "metadata.json"): s3.upload_file(str(AQUI / "entrenamiento/salida" / f), base["Bucket"], destino + f)
print(f"Modelo v{v} ({meta['modelo']}) en s3://{base['Bucket']}/modelos/")
for f in ("train.csv", "test.csv"): s3.upload_file(str(AQUI / "entrenamiento/data" / f), base["Bucket"], "datos/" + f)
print("Datos etiquetados en s3://…/datos/ (los usa el reentrenamiento)")
if "--solo-modelo" in sys.argv:
    S.client("ecs").update_service(cluster="segur-ia", service="segur-ia-api", forceNewDeployment=True); print("Redespliegue forzado"); sys.exit()
tok = ecr.get_authorization_token()["authorizationData"][0]; usuario, clave = base64.b64decode(tok["authorizationToken"]).decode().split(":")
registro = tok["proxyEndpoint"].replace("https://", "")
subprocess.run(["docker", "login", "-u", usuario, "--password-stdin", registro], input=clave.encode(), check=True, capture_output=True)
sello = time.strftime('%Y%m%d%H%M')
etiqueta, etiqueta_r = f"{base['Repositorio']}:api-{sello}", f"{base['Repositorio']}:reentrenar-{sello}"
for carpeta, et in (("api", etiqueta), ("reentrenamiento", etiqueta_r)):
    subprocess.run(["docker", "build", "--platform", "linux/amd64", "-q", "-t", et, str(AQUI / carpeta)], check=True)
    subprocess.run(["docker", "push", "-q", et], check=True); print("Imagen publicada:", et, flush=True)
vpc = ec2.describe_vpcs(Filters=[{"Name": "isDefault", "Values": ["true"]}])["Vpcs"][0]["VpcId"]
subs = [s["SubnetId"] for s in ec2.describe_subnets(Filters=[{"Name": "vpc-id", "Values": [vpc]}, {"Name": "default-for-az", "Values": ["true"]}])["Subnets"]
        if s["AvailabilityZone"] in ("us-east-1a", "us-east-1b", "us-east-1c")]
srv = pila("segur-ia-servicio", "servicio.yaml", {"Imagen": etiqueta, "ImagenReentrenar": etiqueta_r, "Bucket": base["Bucket"], "Tabla": base["Tabla"], "Vpc": vpc, "Subredes": ",".join(subs)})
(AQUI / "despliegue.json").write_text(json.dumps({**base, **srv, "imagen": etiqueta}, indent=1)); print(srv)
