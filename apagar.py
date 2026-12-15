"""Exporta los datos del prototipo y apaga SegurIA.

1. Guarda las predicciones de DynamoDB en artefactos/predicciones_dynamodb.csv y descarga el bucket (modelos v1, v2 y
   reportes) en artefactos/s3/.
2. Borra la pila de servicio (ECS, ALB, roles, logs), vacía el bucket versionado y borra la pila base (S3, DynamoDB, ECR).
3. Verifica que no quede ningún recurso de SegurIA.

Para volver a levantarlo: python desplegar.py (unos 10 minutos).
"""
import csv
import json
import sys
from pathlib import Path

import boto3

S = boto3.Session(region_name="us-east-1")
CUENTA = S.client("sts").get_caller_identity()["Account"]

AQUI = Path(__file__).parent
ART = AQUI / "artefactos"
BUCKET = f"segur-ia-{CUENTA}"


def exportar():
    tabla = S.resource("dynamodb").Table("segur-ia-predicciones")
    items, kw = [], {}
    while True:
        r = tabla.scan(**kw)
        items += r["Items"]
        if "LastEvaluatedKey" not in r:
            break
        kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]
    ART.mkdir(exist_ok=True)
    columnas = sorted({k for i in items for k in i})
    with open(ART / "predicciones_dynamodb.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columnas)
        w.writeheader()
        for i in sorted(items, key=lambda x: x.get("fecha", "")):
            w.writerow({k: str(v) for k, v in i.items()})
    print(f"{len(items)} predicciones exportadas", flush=True)
    s3 = S.client("s3")
    for o in s3.list_objects_v2(Bucket=BUCKET).get("Contents", []):
        destino = ART / "s3" / o["Key"]
        destino.parent.mkdir(parents=True, exist_ok=True)
        s3.download_file(BUCKET, o["Key"], str(destino))
        print("descargado", o["Key"], flush=True)


def apagar():
    cfn = S.client("cloudformation")
    espera = {"Delay": 15, "MaxAttempts": 160}
    cfn.delete_stack(StackName="segur-ia-servicio")
    print("Borrando segur-ia-servicio…", flush=True)
    cfn.get_waiter("stack_delete_complete").wait(StackName="segur-ia-servicio", WaiterConfig=espera)
    S.resource("s3").Bucket(BUCKET).object_versions.delete()
    print("Bucket vaciado (todas las versiones)", flush=True)
    cfn.delete_stack(StackName="segur-ia-base")
    print("Borrando segur-ia-base…", flush=True)
    cfn.get_waiter("stack_delete_complete").wait(StackName="segur-ia-base", WaiterConfig=espera)


def verificar():
    quedan = {
        "pilas": [s["StackName"] for s in S.client("cloudformation").list_stacks()["StackSummaries"]
                  if s["StackName"].startswith("segur-ia") and s["StackStatus"] != "DELETE_COMPLETE"],
        "alb": [l["LoadBalancerName"] for l in S.client("elbv2").describe_load_balancers()["LoadBalancers"] if "segur-ia" in l["LoadBalancerName"]],
        "ecs": [c for c in S.client("ecs").list_clusters()["clusterArns"] if "segur-ia" in c],
        "ecr": [r["repositoryName"] for r in S.client("ecr").describe_repositories()["repositories"] if "segur-ia" in r["repositoryName"]],
        "dynamodb": [t for t in S.client("dynamodb").list_tables()["TableNames"] if "segur-ia" in t],
        "s3": [b["Name"] for b in S.client("s3").list_buckets()["Buckets"] if b["Name"].startswith("segur-ia")],
        "logs": [g["logGroupName"] for g in S.client("logs").describe_log_groups(logGroupNamePrefix="/ecs/segur-ia")["logGroups"]],
    }
    print(json.dumps(quedan, indent=1), flush=True)
    return not any(quedan.values())


if __name__ == "__main__":
    exportar()
    apagar()
    print("SIN RESTOS" if verificar() else "QUEDAN RECURSOS", flush=True)
