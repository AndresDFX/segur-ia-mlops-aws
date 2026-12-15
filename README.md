# SegurIA — MLOps de riesgo de fraude en AWS

Prototipo del curso *Computación Distribuida y Frameworks* (Maestría en Computación para el Desarrollo de Aplicaciones Inteligentes, Universidad del Valle, 2026-II). Autor: Julián Castaño.

Un modelo de clasificación (Random Forest) se entrena y versiona con MLflow, se sirve con FastAPI en ECS Fargate detrás de un ALB y se monitorea con Evidently. Un reentrenamiento semanal (EventBridge) detecta *drift* en las predicciones reales y publica una nueva versión solo si mejora el ROC AUC.

## Estructura

| Carpeta | Contenido |
|---|---|
| `entrenamiento/` | Pipeline de entrenamiento (`steps/`), configuraciones v1 y v2, datos y metadatos del modelo |
| `api/` | Servicio FastAPI: `/salud`, `/predecir` (cabecera `X-Origen` para separar tráfico de carga) |
| `reentrenamiento/` | Tarea Fargate: drift con Evidently, reentrenamiento y despliegue sin caída |
| `infra/` | CloudFormation: `base.yaml` (S3, DynamoDB, ECR) y `servicio.yaml` (VPC privada, endpoints, ECS, ALB, EventBridge) |
| `monitoreo/` | Pruebas de tráfico, despliegue sin caída y prueba integral |

## Uso

Requiere Docker, Python 3.11+ y credenciales de AWS en las variables de entorno estándar (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`).

```bash
python desplegar.py                 # crea la infraestructura, publica las imágenes y el modelo
python monitoreo/prueba_final.py    # tráfico, reentrenamiento forzado y verificación de disponibilidad
python apagar.py                    # exporta evidencias y borra todo
```
