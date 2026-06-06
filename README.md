# AI Platform Demo

Plataforma de demostracion para generar y evolucionar aplicaciones con IA sobre Kubernetes.

## Finalidad

Este sistema provee una `web-console` para que usuarios autenticados puedan:

- crear aplicaciones web full-stack o microservicios
- solicitar nuevas funcionalidades (`add_feature`)
- reportar y corregir bugs (`bug_fix`)
- **adjuntar archivos** (imagenes, documentos, excels) al crear apps o solicitar cambios; el LLM los lee y genera codigo que incorpora esos datos
- trabajar con versiones `preview`
- usar un identificador unico de `version` para cada ejecucion preview, manteniendo trazabilidad hacia la version base
- promover manualmente versiones aprobadas a `stable`, alineando tambien `main` con la preview aprobada cuando corresponde
- hacer rollback a versiones historicas
- **apagar y encender aplicaciones** (escalar pods a 0 o 1) desde la consola, solo para administradores
- **monitorear recursos del cluster** (CPU, RAM) en tiempo real desde el footer
- deshacer el ultimo cambio de una preview activa mediante `git revert` y redeploy de esa misma preview
- ver en `Detalles tecnicos` el resumen real devuelto por el runner LLM en la task que genera codigo
- reintentar ejecuciones fallidas desde la consola sin relanzar manualmente manifests o comandos externos
- operar el flujo principal directamente desde `Ejecuciones recientes`, sin un panel separado de aplicaciones desplegadas

La consola se apoya en un backend Python/FastAPI que funciona como BFF y expone logica tanto para la UI como para una API REST reutilizable.

## Novedades del flujo actual

- Cuando una solicitud sale desde `main`, se crea una nueva branch preview y una nueva `version` con formato `vYYYYMMDD-HHMMSS`
- Cuando una solicitud sale desde una branch preview existente, se reutiliza esa misma branch como base pero se genera una nueva `version` para evitar colisiones de tag y mantener historial claro
- Cada nueva `version` preview genera su propio deployment, service e ingress; la trazabilidad con la preview de origen se conserva en `base_version`
- Los tags Git visibles en Gitea se crean solo al promover una preview a `stable`
- Cuando un administrador aprueba una preview, la plataforma promueve la version a `stable` y ademas intenta dejar `main` alineada con esa preview aprobada mediante merge de la branch preview hacia `main`
- La UI principal concentra las acciones sobre `Ejecuciones recientes`
- La consola muestra un panel superior de `Aplicaciones disponibles` con autofiltro hacia `Ejecuciones recientes`
- Los administradores crean apps desde un boton destacado en el header, junto a la sesion activa
- Tanto administradores como usuarios estandar pueden lanzar `add_feature` y `bug_fix` desde cada ejecucion visible
- Los campos de seleccion de app, rama, interprete, modelo y filtros muestran opciones visibles sin necesidad de escribir primero
- En `Nueva solicitud`, los campos bloqueados se muestran grisados para dejar claro que no son editables y los campos avanzados editables salen del BFF/configuracion, no de valores hardcodeados en el HTML
- El interprete/modelo por defecto de nuevas solicitudes sale de `admin-console/options.json` y hoy prioriza `opencode` con `opencode/big-pickle`
- El texto visible en `Opciones avanzadas / Instrucciones adicionales` se refresca al abrir cada modal y sale de la configuracion cargada por el backend desde `admin-console/options.json` / `ConfigMap`, no de texto estatico en el frontend
- El boton `Abrir` de cada ejecucion se muestra como accion destacada al final de la tarjeta
- El resumen tecnico mostrado por la consola se obtiene primero desde resultados del `TaskRun` generador y, si hace falta, desde `pods/log` del runner o del run original reintentado
- El resumen tecnico del runner tambien se reutiliza como mensaje descriptivo del commit en Gitea para que el historial quede mas claro
- El retry desde web-console reutiliza el contexto existente de la corrida solo si esa branch no avanzo desde la ejecucion fallida; si ya avanzo, genera una nueva `version` para no reciclar tags o artefactos viejos
- En `Ejecuciones recientes`, cada operacion preview queda identificada por su `version` y referencia de base
- Los `PipelineRun` nuevos incluyen la `version` en el prefijo del nombre para que `TaskRun` y pods hereden una referencia mas util al contexto funcional
- La consola ofrece themes `Dark` y `Light`, una lista de aplicaciones arriba de `Ejecuciones recientes`, autofiltro por app y estados dinamicos derivados del estado real de las corridas
- En el historial de cambios de una preview activa puede aparecer una accion sutil para `Deshacer ultimo cambio`; esa accion crea una corrida `undo`, revierte el ultimo commit de la branch preview y vuelve a desplegar la misma preview
- Los microservicios generados deben habilitar CORS por defecto para facilitar integracion con UIs web y otros servicios
- Las aplicaciones `web` ahora se generan con arquitectura Node.js full-stack obligatoria: `frontend/` para UI, `bff/` para backend-for-frontend, `server.js` y `package.json` en raiz, con un unico runtime/contenedor/pod
- El BFF de las aplicaciones `web` debe exponer contrato OpenAPI para facilitar integracion con otros modulos, preferentemente en `/api/openapi.json`, ademas de `/healthz` y `/api/healthz`
- La guia tecnica adicional que acompaña al prompt del usuario sale del `ConfigMap` de opciones (`appTypeGuidance`), no de valores hardcodeados en la UI
- Los combos de app, branch, interprete y modelo se llenan desde `Gitea`, Kubernetes o el `ConfigMap` de opciones segun corresponda
- **Al crear o modificar una app se pueden adjuntar archivos** (imagenes, excels, documentos); se guardan en un volumen compartido y el path se incluye en el prompt para que el LLM los procese
- **El LLM recibe instruccion de incorporar los datos del archivo en el codigo generado**, no de referenciar paths externos en runtime; aun asi, las apps generadas tambien montan el volumen de uploads para acceso runtime si hace falta
- **Los administradores pueden apagar y encender cualquier aplicacion** desde `Ejecuciones recientes`; al apagar, el estado cambia a `Apagada` y el boton `Abrir` desaparece; al encender, vuelve a `Ejecutandose`
- **Durante la construccion de una nueva version**, el panel muestra `Construyendo` con animacion, y los botones `Abrir` y `Apagar pod` se ocultan
- **Los filtros de app y estado persisten en la URL** (`?app=...&status=...`), sobreviven refresh
- **El boton `Abrir` se adapta automaticamente** al dominio de acceso: subdominios en LAN (`<app>.192.168.0.5.nip.io`) o paths en VPS (`contenedor.techistatejeda.com/<app>/`)
- **Consola V2 (`/v2`)**: interfaz moderna con cards colapsables tipo acordeon (solo una expandida a la vez), metricas con desglose stable/preview, auto-refresh sin recarga via polling, descripcion original de la app (no del ultimo cambio)
- **Redireccion inteligente**: todas las acciones POST (crear app, add_feature, bug_fix, aprobar, apagar, encender, etc.) redirigen a la misma version de UI desde donde se originaron (V1 ↔ V1, V2 ↔ V2)
- **Limites de recursos**: las apps generadas tienen 100m-500m CPU y 128Mi-512Mi RAM; las tasks de Tekton tienen stepTemplate con limits; `MAX_PIPELINERUNS=20` con pruner automatico para prevenir acumulacion de PVCs/PVs
- **ResourceQuotas por namespace**: `ci` limitado a 4 CPU/6Gi RAM y 25 PVCs; `generated-apps` a 3 CPU/4Gi RAM y 30 deployments

## Estados de las ejecuciones

La consola muestra etiquetas de estado basadas en el estado real de los pods y pipelines:

| Estado | Significado | Color |
|---|---|---|
| `Construyendo` | Pipeline ejecutandose, generando codigo | Amarillo pulsante |
| `Ejecutandose` | Pod corriendo (estable o preview) | Verde |
| `Apagada` | Pod escalado a 0 (shutdown) | Gris |
| `Completado` | Pipeline finalizo exitosamente | Verde |
| `Fallido` | Pipeline fallo | Rojo |
| `Cancelado` | Pipeline cancelado | Gris |
| `Promoviendo` | En proceso de promocion a stable | Amarillo |
| `Descartada` | Preview descartada | Gris |
| `Preview activa` | Preview con pod corriendo | Verde |

La insignia amarilla `Estable actual` aparece en la esquina superior derecha de la version productiva (promovida, fusionada a main).

## Componentes

- `Minikube`: cluster Kubernetes local
- `ingress-nginx`: exposicion HTTP
- `Tekton`: ejecucion de pipelines
- `Gitea`: repos Git de las apps generadas
- `Keycloak`: autenticacion y roles
- `local-registry`: registro OCI interno
- `admin-console`: UI web + backend FastAPI
- `opencode` / `gemini-cli`: runners de LLM para modificar codigo
- **Storage compartido**: volumen `hostPath` en el nodo Minikube (`/data/user-uploads`) para compartir archivos entre la consola y los pipelines

## Inventario de archivos clave

Los archivos estan organizados por namespace de Kubernetes, reflejando la estructura del cluster:

### `ci/` — Pipelines, tasks, registry y storage

- `ci/local-registry.yaml` — deployment, service y PVC del registry local
- `ci/tekton-app-factory.yaml` — tasks y pipelines principales, incluye montaje de uploads y volumen `user-uploads` en apps generadas
- `ci/tekton-runner-images.yaml` — pipeline para construir imagenes runner (`opencode`, `gemini-cli`)
- `ci/tekton-task-clone-gitea-repo.yaml` — task auxiliar para clonar repos
- `ci/tekton-task-commit-push-tag.yaml` — task auxiliar para commit/push/tag
- `ci/tekton-task-run-opencode-skill.yaml` — task auxiliar para ejecutar `opencode`
- `ci/tekton-task-run-gemini-cli-skill.yaml` — task auxiliar para ejecutar `gemini-cli`
- `ci/opencode-config.yaml` — configuracion del provider/modelos de OpenCode
- `ci/user-uploads-storage.yaml` — PVs y PVCs con `hostPath` para almacenamiento compartido RWX entre `preview-app` y `ci`
- `ci/ci-resource-quota.yaml` — ResourceQuota de `ci` (pods: 200, PVCs: 25)
- `ci/ci-secret-gitea-basic-auth.yaml` — credenciales Gitea para los pipelines en `ci`

### `preview-app/` — Consola de administracion

- `preview-app/admin-console/admin-console.yaml` — service account, roles (incluye `deployments/scale`, `replicasets` y `metrics.k8s.io`), bindings, service e ingress
- `preview-app/admin-console/app.py` — backend FastAPI: API REST, upload de archivos, apagar/encender apps, monitoreo de cluster, deteccion de dominio VPS
- `preview-app/admin-console/templates/index.html` — UI V1: cards por ejecucion con modales, filtros, themes
- `preview-app/admin-console/templates/index-v2.html` — UI V2: cards por app con acordeon, metricas, auto-refresh
- `preview-app/admin-console/templates/login.html` — login
- `preview-app/admin-console/options.json` — interpretes, modelos y guias tecnicas
- `preview-app/remote-access.yaml` — ingresses remotos para consola via `nip.io`
- `preview-app/ui-mockup.html` — maqueta de diseño de la UI V2

### `generated-apps/` — Limites de recursos para apps generadas

- `generated-apps/generated-apps-resource-quota.yaml` — ResourceQuota (deployments: 50, CPU: 3/6, RAM: 4Gi/8Gi)
- `generated-apps/generated-apps-limitrange.yaml` — LimitRange (default: 100m-500m CPU, 128Mi-512Mi RAM)

### `gitea/` — Servidor Git

- `gitea/gitea-values.yaml` — valores Helm para Gitea

### `keycloak/` — Autenticacion

- `keycloak/keycloak-manifests.yaml` — despliegue manual: Postgres + Keycloak + init job
- `keycloak/keycloak-values.yaml` — alternativa Helm (no usada actualmente)

### `skupper/` — Enlace VPS

- `skupper/skupper-ingress-site.yaml` — definicion del site Skupper local
- `skupper/skupper-ingress-connector.yaml` — connector Skupper local
- `skupper/skupper-public-vps-link.yaml` — enlace Skupper hacia la VPS
- `skupper/skupper-public-vps-site.yaml` — site Skupper remoto en la VPS
- `skupper/skupper-public-vps-listener.yaml` — listener Skupper remoto

### `vps/` — Nginx en la VPS

- `vps/vps-nginx-contenedor.techistatejeda.com.conf` — configuracion nginx de la VPS con path-based routing, inyeccion de deteccion VPS y proxy_redirect

### `kube-system/` — Servicios del host

- `kube-system/minikube-ingress-http-relay.service` — servicio `systemd` relay HTTP para exponer ingress en el host
- `kube-system/llama-openai-proxy.service` — servicio `systemd` auxiliar para modelo local

### Raiz — Documentacion

- `README.md` — este archivo
- `IMPLEMENTATION_BACKLOG.md` — backlog tecnico
- `session-ses_*.md` — historial de sesiones de desarrollo
- `keycloak/keycloak-values.yaml` — valores Helm para Keycloak (alternativa)
- `keycloak/keycloak-manifests.yaml` — alternativa manual para Keycloak + Postgres

### Documentacion

- `README.md` — este archivo
- `IMPLEMENTATION_BACKLOG.md` — backlog tecnico

## Artefactos resguardados

Los siguientes archivos constituyen la fuente de verdad para reconstruir el ambiente, organizados por namespace:

**Raiz:**
- `README.md`
- `IMPLEMENTATION_BACKLOG.md`
- `session-ses_24e4-202604210000.md`
- `session-ses_24e4-202604221759.md`
- `session-ses_24e4-202604260524.md`
- `session-ses_2468-202604260924.md`
- `session-ses_233c-202604272235.md`
- `session-ses_22c1-202604291703.md`

**`ci/`:**
- `local-registry.yaml`, `tekton-app-factory.yaml`, `tekton-runner-images.yaml`
- `tekton-task-clone-gitea-repo.yaml`, `tekton-task-commit-push-tag.yaml`
- `tekton-task-run-opencode-skill.yaml`, `tekton-task-run-gemini-cli-skill.yaml`
- `opencode-config.yaml`, `user-uploads-storage.yaml`
- `ci-resource-quota.yaml`, `ci-secret-gitea-basic-auth.yaml`

**`preview-app/`:**
- `admin-console/` (completo: `app.py`, `templates/index.html`, `templates/index-v2.html`, `templates/login.html`, `options.json`, `admin-console.yaml`)
- `remote-access.yaml`, `ui-mockup.html`

**`generated-apps/`:**
- `generated-apps-resource-quota.yaml`, `generated-apps-limitrange.yaml`

**`gitea/`:**
- `gitea-values.yaml`

**`keycloak/`:**
- `keycloak-manifests.yaml`, `keycloak-values.yaml`

**`skupper/`:**
- `skupper-ingress-site.yaml`, `skupper-ingress-connector.yaml`
- `skupper-public-vps-link.yaml`, `skupper-public-vps-site.yaml`, `skupper-public-vps-listener.yaml`

**`vps/`:**
- `vps-nginx-contenedor.techistatejeda.com.conf`

**`kube-system/`:**
- `minikube-ingress-http-relay.service`, `llama-openai-proxy.service`

**Nota:** El secret `gemini-api-key` en `ci` debe crearse manualmente: `kubectl -n ci create secret generic gemini-api-key --from-literal=api-key=TU_KEY`. El secret `gitea-basic-auth` en `ci` se crea desde `ci/ci-secret-gitea-basic-auth.yaml`.

No se consideran artefactos fuente los archivos generados localmente como `__pycache__/`.

## Estado de reproducibilidad

1. `Tekton`, `Gitea`, `Keycloak` e `ingress-nginx` se instalan a partir de charts/upstream, usando los archivos de este repo como configuracion.
2. Las aplicaciones generadas dinamicamente y los repos creados en Gitea no se versionan aqui; se recrean usando la plataforma.
3. Algunas credenciales de demo estan embebidas en manifiestos/values para facilidad de laboratorio.
4. El storage compartido usa `hostPath` en el nodo Minikube; en produccion se recomendaria NFS externo o CSI driver con `ReadWriteMany`.

## Requisitos previos

Linux con:

- Docker o Podman con soporte para Minikube
- `kubectl`
- `helm`
- `minikube`
- `curl`, `jq`, `socat`
- `systemctl` (para servicios opcionales)

## Instalacion de herramientas

```bash
# Minikube
curl -LO https://storage.googleapis.com/minikube/releases/latest/minikube-linux-amd64
sudo install minikube-linux-amd64 /usr/local/bin/minikube

# kubectl
curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"
sudo install kubectl /usr/local/bin/kubectl

# helm
curl https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash
```

## Levantar el cluster

```bash
minikube start --driver=docker --cpus=4 --memory=8192
minikube addons enable ingress
minikube addons enable metrics-server

kubectl get nodes
kubectl -n ingress-nginx get pods
```

## DNS local y acceso

Acceso local en la misma PC:

```text
# /etc/hosts
127.0.0.1 console.local gitea.local keycloak.local
```

Para acceso desde otra PC en LAN, usar `remote-access.yaml` con `nip.io`.

## Relay HTTP del ingress

```bash
minikube ip  # anotar la IP
# Editar minikube-ingress-http-relay.service: reemplazar REPLACE_MINIKUBE_IP

sudo cp minikube-ingress-http-relay.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now minikube-ingress-http-relay.service
```

## Instalar Gitea

```bash
helm repo add gitea-charts https://dl.gitea.com/charts/
helm repo update
helm upgrade --install gitea gitea-charts/gitea --namespace gitea --create-namespace -f gitea-values.yaml
```

Credenciales: `admin` / `admin123456`

## Instalar Keycloak

### Opcion A: Helm (usar solo si se prefiere el chart)

```bash
helm repo add bitnami https://charts.bitnami.com/bitnami
helm repo update
helm upgrade --install keycloak bitnami/keycloak --namespace keycloak --create-namespace -f keycloak-values.yaml
```

### Opcion B: despliegue manual (recomendado para este ambiente)

El archivo `keycloak-manifests.yaml` contiene un despliegue completo y autosuficiente que incluye:

- PostgreSQL 16 como base de datos
- Keycloak 26.1 con `KC_HOSTNAME_STRICT=false` (usa el Host del request dinamicamente)
- Ingress para `keycloak.local` (acceso local via /etc/hosts)
- Job de inicializacion `keycloak-init-users` que crea el cliente `ai-admin-console` y los usuarios demo

```bash
kubectl create namespace keycloak
kubectl apply -f keycloak-manifests.yaml
kubectl -n keycloak wait --for=condition=Complete job/keycloak-init-users --timeout=300s
```

### Usuarios y credenciales por defecto

| Usuario | Contraseña | Rol |
|---|---|---|
| `admin` | `admin123456` | Administrador Keycloak |
| `demian` | `damian` | Usuario estandar |
| `ceci` | `damian` | Usuario estandar |
| `damian` | `damian` | Usuario estandar |

> El rol de cada usuario en la consola se define revisando si tiene el realm-role `admin`. Si no lo tiene, se considera `standard`.

### Acceso remoto desde LAN (nip.io)

Aplicar `remote-access.yaml` agrega un ingress adicional con host `keycloak.192.168.0.5.nip.io` para que otras maquinas en la red puedan acceder.

> **Importante**: `KC_HOSTNAME_STRICT=false` es necesario para que Keycloak use el Host del request en lugar de redirigir a `keycloak.local` (que solo resuelve en la maquina local).

### Recuperacion ante corrupcion de PostgreSQL

Si los pods de Keycloak o PostgreSQL estan en `CrashLoopBackOff` y los logs de PostgreSQL muestran:

```
PANIC: could not locate a valid checkpoint record
```

La base de datos se corrompio por un shutdown abrupto del cluster. Para recuperar:

```bash
# Escalar a 0
kubectl -n keycloak scale deployment keycloak postgres --replicas=0

# Borrar PVC, PV y datos fisicos
kubectl -n keycloak delete pvc keycloak-postgres-data
kubectl delete pv --selector='app=postgres' 2>/dev/null || true
minikube ssh "sudo rm -rf /tmp/hostpath-provisioner/keycloak/keycloak-postgres-data"

# Recrear y levantar
kubectl apply -f keycloak-manifests.yaml
kubectl -n keycloak scale deployment postgres --replicas=1
kubectl -n keycloak wait --for=condition=Ready pod -l app=postgres --timeout=120s
kubectl -n keycloak scale deployment keycloak --replicas=1
kubectl -n keycloak wait --for=condition=Complete job/keycloak-init-users --timeout=300s
```

## Instalar Tekton

```bash
kubectl apply --filename https://storage.googleapis.com/tekton-releases/pipeline/latest/release.yaml
kubectl wait --for=condition=Available deployment --all -n tekton-pipelines --timeout=300s

kubectl apply -f local-registry.yaml
kubectl apply -f opencode-config.yaml
kubectl apply -f tekton-app-factory.yaml
kubectl apply -f tekton-runner-images.yaml
```

## Construir imagenes runner

`tekton-runner-images.yaml` incluye un `PipelineRun` que construye las imagenes.

```bash
kubectl -n ci get pipelinerun
```

## Secretos opcionales para LLMs

```bash
kubectl -n ci create secret generic gemini-api-key --from-literal=api-key=REPLACE_KEY
kubectl -n ci create secret generic opencode-zen-api-key --from-literal=api-key=REPLACE_KEY
```

## Storage compartido para uploads

Volumen compartido via `hostPath` en el nodo Minikube. Dos PVs (`user-uploads-preview-app` y `user-uploads-ci`) apuntan al mismo directorio `/data/user-uploads`.

```bash
minikube ssh "sudo mkdir -p /data/user-uploads && sudo chmod 777 /data/user-uploads"
kubectl apply -f user-uploads-storage.yaml

# Verificar
kubectl get pv user-uploads-preview-app user-uploads-ci
kubectl -n preview-app get pvc user-uploads
kubectl -n ci get pvc user-uploads
```

### Migrar a NFS externo

Editar `user-uploads-storage.yaml` y cambiar los PVs a tipo `nfs`:

```yaml
nfs:
  server: 192.168.1.100
  path: /exports/uploads
```

## Desplegar la consola

```bash
kubectl create namespace preview-app
kubectl apply -f admin-console/admin-console.yaml

# Cargar codigo en ConfigMap
kubectl -n preview-app create configmap ai-admin-console-src \
  --from-file=app.py=admin-console/app.py \
  --from-file=index.html=admin-console/templates/index.html \
  --from-file=login.html=admin-console/templates/login.html \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl -n preview-app create configmap ai-admin-console-config \
  --from-file=options.json=admin-console/options.json \
  --dry-run=client -o yaml | kubectl apply -f -
```

> La IP en `admin-console.yaml` usa `192.168.0.5.nip.io`. Si tu LAN usa otra IP, ajusta `APP_HOST_SUFFIX`, `GITEA_WEB_URL` y el ingress.

```bash
kubectl -n preview-app rollout status deployment/console-web --timeout=300s
```

## Exposicion remota por LAN

Aplicar `remote-access.yaml` (ajustar IP si es necesario):

```bash
kubectl apply -f remote-access.yaml
```

Accesos LAN:

- `http://console.192.168.0.5.nip.io`
- `http://gitea.192.168.0.5.nip.io`
- `http://keycloak.192.168.0.5.nip.io`

## Exposicion publica mediante VPS y Skupper

Publicacion del cluster local en internet via VPS con `Skupper` y `nginx`.

### Topologia

- Site Skupper local en `ingress-nginx` con connector sobre `ingress-nginx-controller:80`
- Site Skupper remoto en la VPS con listener en `localhost:8080`
- `nginx` en la VPS haciendo proxy path-based contra el listener

### Dominio

`contenedor.techistatejeda.com`

### URLs via VPS

| Path VPS | Backend |
|---|---|
| `/console/` | `console.192.168.0.5.nip.io` |
| `/gitea/` | `gitea.192.168.0.5.nip.io` |
| `/keycloak/` | `keycloak.192.168.0.5.nip.io` |
| `/<app>/` | `<app>.192.168.0.5.nip.io` |
| `/<app>-<version>/` | `<app>-<version>.192.168.0.5.nip.io` |

### Configuracion nginx de la VPS

El archivo `vps-nginx-contenedor.techistatejeda.com.conf` maneja:

- `proxy_set_header Host` para enrutamiento correcto en el ingress
- `proxy_redirect` para corregir redirects relativos del backend
- `proxy_cookie_path` para ajustar cookies de sesion
- `sub_filter` para reescribir URLs en HTML/JS
- Inyeccion de `window.IS_VPS=true` para que la consola adapte las URLs del boton `Abrir`

Aplicar en la VPS:

```bash
scp vps-nginx-contenedor.techistatejeda.com.conf root@contenedor.techistatejeda.com:/etc/nginx/sites-available/contenedor.techistatejeda.com.conf
ssh root@contenedor.techistatejeda.com "nginx -t && systemctl reload nginx"
```

### Adaptacion de URLs segun dominio

La consola detecta automaticamente el dominio de acceso:

- **LAN** (`192.168.0.5`): `<app>.192.168.0.5.nip.io` o `<app>-<version>.192.168.0.5.nip.io`
- **VPS** (`contenedor.techistatejeda.com`): `contenedor.techistatejeda.com/<app>/` o `contenedor.techistatejeda.com/<app>-<version>/`

## Orden recomendado de reconstruccion desde cero

1. Instalar herramientas (`minikube`, `kubectl`, `helm`, `socat`)
2. Levantar Minikube y habilitar ingress + metrics-server
3. Instalar relay `socat` del ingress
4. Instalar Gitea
5. Instalar Keycloak
6. Instalar Tekton
7. Aplicar `ci/local-registry.yaml`
8. Aplicar `ci/opencode-config.yaml`
9. Aplicar `ci/tekton-app-factory.yaml`
10. Aplicar `ci/tekton-runner-images.yaml`
11. Crear secretos opcionales de APIs LLM
12. Crear directorio de uploads: `minikube ssh "sudo mkdir -p /data/user-uploads && sudo chmod 777 /data/user-uploads"`
13. Aplicar `ci/user-uploads-storage.yaml`
14. Desplegar `preview-app/admin-console`
15. Aplicar `preview-app/remote-access.yaml`
16. Instalar Skupper y configurar VPS
17. Aplicar config nginx en la VPS
18. Probar login por LAN y VPS

## Fuente de verdad de configuracion

| Archivo | Controla |
|---|---|
| `preview-app/admin-console/options.json` | Interpretes, modelos, `appTypeGuidance` |
| `preview-app/admin-console/admin-console.yaml` | RBAC, deployment, env vars |
| `ci/tekton-app-factory.yaml` | Tasks y pipelines |
| `ci/user-uploads-storage.yaml` | Storage compartido (PVs/PVCs) |
| `ci/ci-resource-quota.yaml` | Limite de pods y PVCs en `ci` |
| `ci/ci-secret-gitea-basic-auth.yaml` | Credenciales Gitea para pipelines |
| `generated-apps/generated-apps-resource-quota.yaml` | Limites de apps generadas |
| `generated-apps/generated-apps-limitrange.yaml` | Defaults CPU/RAM por contenedor |
| `vps/vps-nginx-contenedor.techistatejeda.com.conf` | Nginx VPS |
| `preview-app/admin-console/app.py` + `templates/*.html` | Backend y UI |

## Verificaciones basicas

```bash
kubectl get ns
kubectl -n ci get pipeline,task
kubectl -n preview-app get deploy,svc,ingress
kubectl -n gitea get pods,ingress
kubectl -n keycloak get pods,ingress
kubectl get pv | grep user-uploads
kubectl -n preview-app get pvc user-uploads
kubectl -n ci get pvc user-uploads
curl -I http://console.192.168.0.5.nip.io/login
```

## API REST del backend

- `GET /api/me`
- `GET /api/apps`
- `GET /api/apps/{app_name}/branches`
- `GET /api/runs`
- `GET /api/runs/{run_name}`
- `POST /api/operations`
- `POST /api/uploads/{app_name}` — subir archivos
- `GET /api/cluster-status` — CPU, RAM, disco del cluster

## Pipelines principales

- `ai-app-factory` — crea apps y procesa `add_feature` / `bug_fix`
- `ai-app-promote` — promueve preview a stable
- `ai-app-undo` — revierte ultimo cambio de preview

## Limpieza del ambiente

```bash
kubectl -n ci delete pipelinerun --all
kubectl -n ci delete taskrun --all
kubectl -n generated-apps delete deployment --all
kubectl -n generated-apps delete service --all
kubectl -n generated-apps delete ingress --all
kubectl -n generated-apps get configmap -o name | grep -v kube-root | xargs -r kubectl -n generated-apps delete
```

## Notas

- La IP en los YAML es `192.168.0.5.nip.io`. Ajustar si cambia la red.
- El storage compartido usa `hostPath`. Para produccion migrar a NFS (ver seccion "Migrar a NFS externo").
- Las credenciales embebidas son solo para laboratorio.
- Si Minikube se cuelga (API server timeout), reiniciar con: `docker restart minikube && sleep 30 && minikube start`
- **Tras reiniciar la PC o el cluster con `minikube start`, el addon `storage-provisioner` puede aparecer como `enabled` pero no tener su pod corriendo.** Los PipelineRuns quedarán en Pending por falta de PVCs. Verificar con `kubectl -n kube-system get pods | grep storage-provisioner` y si no aparece, re-ejecutar: `minikube addons disable storage-provisioner && minikube addons enable storage-provisioner`
- **Los `ResourceQuota` en `ci` y `generated-apps` controlan que ningun namespace consuma todos los recursos del nodo.** Si los pipelines fallan con `PodCreationFailed`, verificar que los limites de pods/PVCs/deployments no se hayan alcanzado: `kubectl -n ci describe resourcequota ci-quota` y `kubectl -n generated-apps describe resourcequota app-quota`
- **NO usar `LimitRange` en el namespace `ci`** — Tekton inyecta sidecars (`place-scripts`, `prepare`) sin especificar `resources`, y un LimitRange que exija limits/requests rompe la creacion de pods
- **Limpiar el ambiente para pruebas:** `kubectl -n ci delete pipelinerun --all && kubectl -n generated-apps delete deploy,svc,ingress --all && kubectl get pv -o jsonpath='{range .items[?(@.status.phase=="Released")]}{.metadata.name}{"\n"}{end}' | xargs -r kubectl delete pv`

## Maquina de estados de las ejecuciones

La consola deriva el estado de cada ejecucion combinando el estado del `PipelineRun` de Tekton, el estado del deployment en Kubernetes y las anotaciones de promocion:

| Orden | Condicion | Estado | Significado |
|---|---|---|---|
| 1 | `is_discarded` | Descartada | Preview descartada manualmente |
| 2 | `pending_promotion` | Promoviendo | Promocion en curso |
| 3 | `status == "Running"` | Construyendo | Pipeline ejecutandose (generacion de codigo) |
| 4 | `deployment_exists and not pod_running` | Apagada | Pod escalado a 0 |
| 5 | `pod_running and is_current_stable` | Estable actual | Version productiva corriendo |
| 6 | `pod_running and was_promoted` | Estable anterior | Version promovida anterior, aun corriendo |
| 7 | `pod_running and version` | Preview activa | Preview nunca promovida con pod corriendo |
| 8 | `was_promoted` | Estable anterior apagada | Version promovida anterior, apagada |
| 9 | `is_current_stable` | Estable actual | Version productiva sin deployment propio |
| 10 | `status == "Failed"` | Fallido | Pipeline fallo |
| 11 | `status == "Cancelled"` | Cancelado | Pipeline cancelado |
| 12 | `version` | Preview activa | Preview existente |
| 13 | (default) | Completado | Pipeline finalizo exitosamente |

### Notas sobre el estado "Construyendo"

- Cuando un `PipelineRun` esta en ejecucion, el panel muestra **Construyendo** (no "Ejecutandose")
- Durante la construccion se **ocultan** los botones `Abrir`, `Apagar pod` y `Encender pod`
- Solo se muestra el boton `Cancelar ejecucion`
- Esto aplica tanto para `add_feature` como para `bug_fix`

## Flujo de promocion a estable

Cuando un administrador aprueba una version preview:

1. Se crea un Pull Request de la branch preview hacia `main` en Gitea
2. Se mergea el PR y se borra la branch preview
3. Se crea un `PipelineRun` de tipo `ai-app-promote` que:
   - Clona `main` del repositorio
   - Actualiza el ingress estable (`<app>.<host>`) para apuntar al servicio de la version promovida
   - Crea un tag Git con el numero de version (ej: `v20260427-193819`)
4. El `PipelineRun` original de la preview se marca con `ai-platform/promoted: "true"`
5. En la consola, la version promovida muestra:
   - Etiqueta **Estable actual** con badge amarillo
   - `branch: main` (refleja que el codigo fue mergeado a main)
   - `deploy_target: stable`

### URL de acceso para versiones estables

Las versiones estables usan una URL limpia sin sufijo de version:
- LAN: `http://<app>.192.168.0.5.nip.io/`
- VPS: `http://contenedor.techistatejeda.com/<app>/`

Las versiones preview usan URL con version:
- LAN: `http://<app>-<version>.192.168.0.5.nip.io/`
- VPS: `http://contenedor.techistatejeda.com/<app>-<version>/`
