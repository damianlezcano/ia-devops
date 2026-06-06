import base64
import binascii
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests
from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from starlette.middleware.sessions import SessionMiddleware


APP_TITLE = "AI App Factory"
PIPELINE_NAMESPACE = os.environ.get("PIPELINE_NAMESPACE", "ci")
PIPELINE_NAME = os.environ.get("PIPELINE_NAME", "ai-app-factory")
PROMOTE_PIPELINE_NAME = os.environ.get("PROMOTE_PIPELINE_NAME", "ai-app-promote")
UNDO_PIPELINE_NAME = os.environ.get("UNDO_PIPELINE_NAME", "ai-app-undo")
GITEA_BASE_URL = os.environ.get("GITEA_BASE_URL", "http://gitea-http.gitea.svc.cluster.local:3000")
GITEA_WEB_URL = os.environ.get("GITEA_WEB_URL", "http://gitea.local")
GITEA_OWNER = os.environ.get("GITEA_OWNER", "admin")
GITEA_USERNAME = os.environ.get("GITEA_USERNAME", "admin")
GITEA_PASSWORD = os.environ.get("GITEA_PASSWORD", "admin123456")
APP_HOST_SUFFIX = os.environ.get("APP_HOST_SUFFIX", "192.168.49.2.nip.io")
GENERATED_NAMESPACE = os.environ.get("GENERATED_NAMESPACE", "generated-apps")
KEYCLOAK_BASE_URL = os.environ.get("KEYCLOAK_BASE_URL", "http://keycloak.local")
KEYCLOAK_REALM = os.environ.get("KEYCLOAK_REALM", "master")
KEYCLOAK_CLIENT_ID = os.environ.get("KEYCLOAK_CLIENT_ID", "ai-admin-console")
SESSION_SECRET = os.environ.get("SESSION_SECRET", "change-me-console-secret")
CONSOLE_OPTIONS_PATH = os.environ.get("CONSOLE_OPTIONS_PATH", "/app/config/options.json")
UPLOADS_PATH = os.environ.get("UPLOADS_PATH", "/uploads")
UPLOADS_WORKSPACE_PATH = os.environ.get("UPLOADS_WORKSPACE_PATH", "/workspace/uploads")
VPS_DOMAIN = "contenedor.techistatejeda.com"


def detect_access_info(request: Request) -> dict[str, Any]:
    fwd_host = request.headers.get("x-forwarded-host", "")
    host = request.headers.get("host", "").split(":")[0]
    referer = request.headers.get("referer", "")
    origin = request.headers.get("origin", "")
    vps_access = request.headers.get("x-vps-access", "")
    is_vps = (
        vps_access == "true"
        or VPS_DOMAIN in fwd_host
        or VPS_DOMAIN in host
        or VPS_DOMAIN in referer
        or VPS_DOMAIN in origin
    )
    if is_vps:
        return {"is_vps": True, "base_domain": VPS_DOMAIN, "base_path": "/console"}
    return {"is_vps": False, "base_domain": APP_HOST_SUFFIX, "base_path": ""}


def vps_redirect(request: Request, path: str) -> RedirectResponse:
    info = detect_access_info(request)
    url = f"{info['base_path']}{path}" if info["is_vps"] else path
    return RedirectResponse(url=url, status_code=303)


def home_redirect(request: Request) -> RedirectResponse:
    ui = request.session.get("ui_version", "")
    info = detect_access_info(request)
    base = info["base_path"]
    if ui == "v1":
        return RedirectResponse(url=f"{base}/v1" if info["is_vps"] else "/v1", status_code=303)
    return RedirectResponse(url=f"{base}/" if info["is_vps"] else "/", status_code=303)

RUN_STATE_DISCARDED = "Discarded"
RUN_STATE_PREVIEW = "PreviewActive"
RUN_STATE_STABLE_CURRENT = "StableCurrent"
RUN_STATE_STABLE_PREVIOUS = "StablePrevious"
RUN_STATE_STABLE_PREVIOUS_STOPPED = "StablePreviousStopped"
RUN_STATE_SHUTDOWN = "Shutdown"

ANN_OWNER = "ai-platform/owner"
ANN_DESCRIPTION = "ai-platform/description"
ANN_INTERPRETER = "ai-platform/interpreter"
ANN_MODEL = "ai-platform/model"
ANN_APP_TYPE = "ai-platform/app-type"
ANN_REVISION = "ai-platform/revision"
ANN_BASE_REVISION = "ai-platform/base-revision"
ANN_VERSION = "ai-platform/version"
ANN_BASE_VERSION = "ai-platform/base-version"
ANN_REPO_URL = "ai-platform/repo-url"
ANN_STABLE_URL = "ai-platform/stable-url"
ANN_PREVIEW_URL = "ai-platform/preview-url"
ANN_APP_URL = "ai-platform/app-url"
ANN_CHANGE_SUMMARY = "ai-platform/change-summary"
ANN_CHANGE_SUMMARY_FORMAT = "ai-platform/change-summary-format"
ANN_DISCARDED = "ai-platform/discarded"
ANN_DISCARDED_AT = "ai-platform/discarded-at"
ANN_DISCARDED_BY = "ai-platform/discarded-by"
ANN_PROMOTED = "ai-platform/promoted"
ANN_PROMOTED_AT = "ai-platform/promoted-at"
ANN_PROMOTED_BY = "ai-platform/promoted-by"
ANN_SOURCE_RUN = "ai-platform/source-run"
ANN_SOURCE_OPERATION = "ai-platform/source-operation"
ANN_RETRY_OF = "ai-platform/retry-of"


DEFAULT_CONSOLE_OPTIONS = {
    "interpreters": [
        {"value": "opencode", "label": "opencode"},
        {"value": "gemini-cli", "label": "gemini-cli"},
    ],
    "appTypeGuidance": {
        "web": "App type guidance:\n- This is a Node.js full-stack web application.\n- This architecture is mandatory for all web apps from now on, even when the requested UI is simple.\n- Use a single runtime, a single image, a single container, and a single pod for the web app.\n- The frontend is responsible only for presenting the UI and consuming the backend-for-frontend endpoints.\n- The backend-for-frontend is responsible for `/api/...`, CORS, integrations with external services, parsing, scraping when needed, validation, orchestration, and business rules.\n- Do not implement business rules, scraping, parsing, or direct external service integrations in frontend-only code.\n- Preferred repository structure for web apps: `package.json` at repo root, `server.js` at repo root, `frontend/` for UI code, and `bff/` for backend-for-frontend code.\n- If the repository already has a clear Node full-stack structure, preserve and extend it instead of creating a parallel structure.\n- If the repository is empty or nearly empty, create the minimum working full-stack structure with `package.json`, `server.js`, `frontend/`, and `bff/`.\n- The same Node process must serve the frontend assets and expose the backend-for-frontend endpoints under `/api/...`.\n- Expose at least `/healthz`, `/api/healthz`, and an OpenAPI contract for the BFF.\n- The BFF must publish an OpenAPI description that other modules can consume, preferably at `/api/openapi.json` and optionally a simple docs page.\n- Keep the OpenAPI contract aligned with the real endpoints and response shapes exposed by the BFF.\n- Frontend code should call relative backend endpoints like `/api/...`, not hardcoded third-party URLs.\n- Put integrations, secrets handling, data transformation, and reusable business logic in `bff/` so other modules can reuse that logic through the backend surface.\n- Keep the visible result observable in the rendered application without extra manual setup.\n- Include the scripts and dependencies required to build and run the app from `package.json`.\n- Do not generate a static-only site for `web`.\n- Do not create placeholder-only files; implement the requested behavior in code.\n- Keep filenames, structure, and dependencies minimal, explicit, and deployable.",
        "microservice": "App type guidance:\n- This is a Python microservice.\n- The expected entrypoint is `app.py` at repository root.\n- Dependencies belong in `requirements.txt` at repository root.\n- The service should expose a FastAPI application object named `app`.\n- Keep `/` and `/healthz` working unless the request explicitly changes them.\n- Enable CORS so that web frontends and other applications can call the service without local connectivity issues.\n- If the repository is empty or nearly empty, create the minimum working service structure in `app.py` and `requirements.txt`.\n- Implement the requested behavior in code, not only in comments or documentation.\n- Keep the code small, explicit, and deployable.",
    },
    "operationTypeGuidance": {
        "create_app": {
            "web": "Operation guidance:\n- Create a complete web application that is ready to run and deploy.\n- Use the required Node.js full-stack structure with `package.json`, `server.js`, `frontend/`, and `bff/`.\n- The frontend must only present data and call the BFF endpoints.\n- The BFF must expose the business surface under `/api/...`, including `/api/healthz` and `/api/openapi.json`.\n- If the request needs data from another application in this platform, assume that application exposes or can expose an OpenAPI contract and design the integration around that contract.\n- Model external integrations, scraping, parsing, transformations, and business rules in the BFF, not in frontend-only code.\n- Keep the project understandable, modular, and ready for future integrations.",
            "microservice": "Operation guidance:\n- Create a complete Python microservice that is ready to run and deploy.\n- Keep the main application in `app.py` and dependencies in `requirements.txt`.\n- Expose `/`, `/healthz`, and `/openapi.json` unless the request explicitly requires a different public surface.\n- If the service needs to integrate with another application in this platform, assume that application exposes or can expose an OpenAPI contract and design the integration around that contract.\n- Put business rules, validation, orchestration, and external integrations in clear backend code, not in placeholder responses.\n- Keep the project small, explicit, and production-friendly.",
        },
        "add_feature": {
            "web": "Operation guidance:\n- Before changing anything, read the current project files to understand the existing frontend, BFF, routes, contracts, dependencies, and runtime structure.\n- Before changing anything, inspect the recent commits associated with the current branch and version so you understand the intent of the latest work and preserve that direction.\n- Extend the existing Node.js full-stack architecture instead of bypassing it.\n- Keep the frontend focused on presentation and consume new or existing BFF endpoints under `/api/...`.\n- Put new business rules, integrations, parsing, scraping, and transformations in `bff/`.\n- If the feature integrates with another application in this platform, assume that application exposes or can expose an OpenAPI contract and use that as the integration contract.\n- If the BFF surface changes, update the OpenAPI contract so it stays aligned with the real API.\n- Keep changes coherent with the current branch/version and avoid unrelated rewrites.",
            "microservice": "Operation guidance:\n- Before changing anything, read the current project files to understand the existing routes, models, dependencies, and runtime behavior.\n- Before changing anything, inspect the recent commits associated with the current branch and version so you preserve the latest intended behavior.\n- Add the requested feature with the smallest coherent backend change that keeps the service deployable.\n- If the service integrates with another application in this platform, assume that application exposes or can expose an OpenAPI contract and design the integration around that contract.\n- If you add or change endpoints, keep `/openapi.json` aligned with the real API surface.\n- Avoid unrelated refactors and preserve existing working behavior unless the request requires a behavioral change.",
        },
        "bug_fix": {
            "web": "Operation guidance:\n- Before changing anything, read the current project files to understand the existing frontend flow, BFF routes, data contracts, and runtime structure.\n- Before changing anything, inspect the recent commits associated with the current branch and version to identify the likely source of the regression and preserve intended behavior.\n- Diagnose the problem first, then apply the smallest safe fix.\n- Keep the frontend focused on presentation and put bug fixes related to integration, parsing, scraping, validation, or business rules in `bff/`.\n- If the fix depends on another application in this platform, assume that application exposes or can expose an OpenAPI contract and reason about the bug against that contract.\n- If the BFF API changes as part of the fix, update the OpenAPI contract so it matches the implementation.\n- Avoid unrelated rewrites and preserve stable behavior everywhere else.",
            "microservice": "Operation guidance:\n- Before changing anything, read the current project files to understand the existing endpoints, models, dependencies, and runtime behavior.\n- Before changing anything, inspect the recent commits associated with the current branch and version to identify where the bug likely entered.\n- Diagnose the issue first and then implement the smallest reliable backend fix.\n- If the bug involves integration with another application in this platform, assume that application exposes or can expose an OpenAPI contract and reason about the integration using that contract.\n- Keep `/openapi.json` aligned if the fix changes request/response shapes or endpoint behavior.\n- Avoid speculative refactors and preserve unrelated working behavior.",
        },
    },
    "models": {
        "gemini-cli": [
            {"value": "gemini-2.5-flash", "label": "gemini-2.5-flash"},
            {"value": "gemini-2.5-pro", "label": "gemini-2.5-pro"},
            {"value": "gemini-2.5-flash-lite", "label": "gemini-2.5-flash-lite"},
            {"value": "gemini-3-flash-preview", "label": "gemini-3-flash-preview"},
            {"value": "google/gemma-4-31b-it", "label": "Gemma 4 31B"},
        ],
        "opencode": [
            {"value": "opencode/big-pickle", "label": "OpenCode Big Pickle (free)"},
            {"value": "gemini-openai/gemini-2.0-flash", "label": "gemini-openai/gemini-2.0-flash"},
            {"value": "local-llama/gemma", "label": "local-llama/gemma"},
            {"value": "opencode/nemotron-3-super-free", "label": "OpenCode Nemotron 3 Super Free"},
            {"value": "opencode/minimax-m2.5-free", "label": "OpenCode MiniMax M2.5 Free"},
            {"value": "google/gemini-3-flash-preview", "label": "Google Gemini 3 Flash Preview"},
            {"value": "google/gemma-4-31b-it", "label": "Google Gemma 4 31B"},
        ],
    },
}

TRANSLATIONS = {
    "es": {
        "title": "Fábrica de Apps IA",
        "login": "Iniciar sesión",
        "username": "Usuario",
        "password": "Contraseña",
        "welcome": "Bienvenido",
        "create_app": "Crear Aplicación",
        "add_feature": "Agregar Funcionalidad",
        "bug_fix": "Corregir Error",
        "app_name": "Nombre de la App",
        "existing_app": "App Existente",
        "app_type": "Tipo de App",
        "operation": "Operación",
        "description": "Descripción",
        "prompt": "Instrucciones adicionales",
        "recent_runs": "Ejecuciones Recientes",
        "stable": "Estable",
        "preview": "Vista Previa",
        "repository": "Repositorio",
        "repository_ref": "Repositorio / versión",
        "primary_link": "Enlace Principal",
        "stable_link": "Enlace Estable",
        "preview_link": "Abrir",
        "version_link": "Abrir versión",
        "pull_request": "Pull Request",
        "approve": "Aprobar",
        "dismiss": "Descartar",
        "branch": "Rama",
        "version": "Versión",
        "tag": "Tag",
        "promoted_from": "Promovido desde",
        "status": "Estado",
        "created": "Creado",
        "error_invalid_credentials": "Credenciales inválidas",
        "not_authorized": "No autorizado",
        "run_not_found": "Ejecución no encontrada",
        "signed_in_as": "Sesión iniciada como",
        "role": "Rol",
        "role_admin": "admin",
        "role_standard": "standard",
        "logout": "Cerrar sesión",
        "hero_intro": "Todas las solicitudes crean una versión preview. La versión estable convive con múltiples previews hasta que un administrador aprueba una promoción.",
        "launch_flow": "Lanzar Flujo",
        "advanced_options": "Opciones avanzadas",
        "interpreter": "Intérprete",
        "model": "Modelo",
        "run_pipeline": "Ejecutar Pipeline",
        "open_gitea": "Abrir Gitea",
        "technical_guidance": "Guía técnica",
        "base_ref": "Version base",
        "based_on": "Basado en",
        "applications": "Aplicaciones desplegadas",
        "stable_versions": "Versiones estables",
        "preview_versions": "Previews / beta",
        "create_application": "Crear aplicación",
        "new_request": "Nueva solicitud",
        "continue_from_here": "Trabajar desde esta versión",
        "change_summary": "Resumen del cambio",
        "change_history": "Historial de cambios",
        "requested_by": "Solicitado por",
        "requested_description": "Pedido",
        "internal_url": "URL interna",
        "service_port": "Puerto del servicio",
        "container_port": "Puerto del contenedor",
        "no_active_stable": "Sin stable activa",
        "no_active_previews": "Sin previews activas",
        "open_create_app": "Nueva aplicación",
        "open_add_feature": "Mejora",
        "open_bug_fix": "Corrección",
        "theme_dark": "Dark",
        "theme_light": "Light",
        "change_history": "Historial de cambios",
        "requested_by": "Solicitado por",
        "requested_description": "Descripcion",
        "undo_last_change": "Deshacer ultimo cambio",
        "delete_app": "Borrar aplicación",
        "delete_app_confirm": "¿Estás seguro? Esto eliminará todos los recursos de Kubernetes y PipelineRuns.",
        "delete_app_keep_repo": "¿Mantener el repositorio Git?",
        "keep_repo": "Mantener repo",
        "delete_all": "Borrar todo",
        "delete_with_repo": "Borrar repo también",
        "repo_url": "URL del repositorio",
        "repo_branch": "Branch / Tag",
        "available_apps": "Aplicaciones disponibles",
        "apps_active": "Apps activas",
        "in_test": "En prueba",
        "clear_filters": "Limpiar filtros",
        "app_state_preview": "Preview activa",
        "app_state_stable": "Estable actual",
        "app_state_discarded": "Descartada",
        "app_state_running": "En ejecucion",
        "executed_at": "Ejecutado",
        "retry": "Reintentar",
        "open_app": "Abrir",
        "main_branch": "Rama principal (main)",
        "technical_details": "Detalles técnicos",
        "filter_by_app": "Filtrar por app",
        "all_apps": "Todas las apps",
        "filter_by_status": "Filtrar por estado",
        "all_statuses": "Todos los estados",
        "status_succeeded": "Exitoso",
        "status_failed": "Fallido",
        "status_running": "En ejecución",
        "current_stable": "Stable actual",
        "operation_label": "Operación",
        "target": "Destino",
        "owner": "Responsable",
        "unknown": "desconocido",
        "prompt_label": "Prompt",
        "run_label": "Ejecución",
        "failure_cause": "Causa de falla",
        "cancel_run": "Cancelar ejecución",
        "cancel_promote": "Cancelar promote",
        "rollback_to_version": "Volver a esta versión",
        "shutdown_version": "Apagar pod",
        "start_version": "Encender pod",
        "use_keycloak_credentials": "Usá tus credenciales de Keycloak para acceder a la consola de administración.",
        "description_placeholder": "¿Qué hay que construir, cambiar o corregir?",
        "prompt_placeholder": "Restricciones opcionales, reglas de negocio, criterios de aceptación o detalles del bug",
        "state_running": "Construyendo",
        "state_succeeded": "Completado",
        "state_failed": "Fallido",
        "state_cancelled": "Cancelado",
        "state_previewactive": "En prueba",
        "state_discarded": "Descartada",
        "dismiss_preview": "Descartar preview",
        "state_promoting": "Promoviendo",
        "state_stablecurrent": "En producción",
        "state_stableprevious": "Producción anterior",
        "state_stablepreviousstopped": "Producción anterior apagada",
        "state_shutdown": "Apagada",
        "dismiss_preview": "Descartar preview",
        "consider_shutdown": "considerá apagar apps que no estés usando para liberar recursos",
        "dismiss_alert": "Entendido",
        "generating_code": "Generando código...",
        "active_previews": "versiones en prueba simultáneas",
        "consider_closing": "considerá cerrar las que no estés usando",
        "awaiting_approval": "Esperando aprobación",
        "new_request": "Solicitar cambio",
        "production_history": "Ver historial de producción",
        "full_history": "Ver historial completo",
        "describe_app": "Describí la app que necesitás crear...",
        "describe_request": "Describí el cambio o el problema...",
    },
    "en": {
        "title": "AI App Factory",
        "login": "Login",
        "username": "Username",
        "password": "Password",
        "welcome": "Welcome",
        "create_app": "Create App",
        "add_feature": "Add Feature",
        "bug_fix": "Bug Fix",
        "app_name": "App Name",
        "existing_app": "Existing App",
        "app_type": "App Type",
        "operation": "Operation",
        "description": "Description",
        "prompt": "Additional Prompt",
        "recent_runs": "Recent Runs",
        "stable": "Stable",
        "preview": "Preview",
        "repository": "Repository",
        "repository_ref": "Repository / version",
        "primary_link": "Primary Link",
        "stable_link": "Stable Link",
        "preview_link": "Open",
        "version_link": "Open Version",
        "pull_request": "Pull Request",
        "approve": "Approve",
        "dismiss": "Discard",
        "branch": "Branch",
        "version": "Version",
        "tag": "Tag",
        "promoted_from": "Promoted from",
        "status": "Status",
        "created": "Created",
        "error_invalid_credentials": "Invalid credentials",
        "not_authorized": "Not authorized",
        "run_not_found": "Run not found",
        "signed_in_as": "Signed in as",
        "role": "Role",
        "role_admin": "admin",
        "role_standard": "standard",
        "logout": "Logout",
        "hero_intro": "All requests create a preview version. The stable version coexists with multiple previews until an administrator approves a promotion.",
        "launch_flow": "Launch Flow",
        "advanced_options": "Advanced Options",
        "interpreter": "Interpreter",
        "model": "Model",
        "run_pipeline": "Run Pipeline",
        "open_gitea": "Open Gitea",
        "technical_guidance": "Technical guidance",
        "base_ref": "Base version",
        "based_on": "Based on",
        "applications": "Deployed applications",
        "stable_versions": "Stable versions",
        "preview_versions": "Preview / beta",
        "create_application": "Create application",
        "new_request": "New request",
        "continue_from_here": "Work from this version",
        "change_summary": "Change summary",
        "change_history": "Change history",
        "requested_by": "Requested by",
        "requested_description": "Request",
        "internal_url": "Internal URL",
        "service_port": "Service port",
        "container_port": "Container port",
        "no_active_stable": "No active stable",
        "no_active_previews": "No active previews",
        "open_create_app": "New application",
        "open_add_feature": "Enhancement",
        "open_bug_fix": "Bugfix",
        "theme_dark": "Dark",
        "theme_light": "Light",
        "undo_last_change": "Undo last change",
        "delete_app": "Delete application",
        "delete_app_confirm": "Are you sure? This will delete all Kubernetes resources and PipelineRuns.",
        "delete_app_keep_repo": "Keep Git repository?",
        "keep_repo": "Keep repo",
        "delete_all": "Delete all",
        "delete_with_repo": "Delete repo too",
        "repo_url": "Repository URL",
        "repo_branch": "Branch / Tag",
        "available_apps": "Available applications",
        "apps_active": "Active apps",
        "in_test": "In testing",
        "clear_filters": "Clear filters",
        "app_state_preview": "Preview active",
        "app_state_stable": "Current stable",
        "app_state_discarded": "Discarded",
        "app_state_running": "Running",
        "executed_at": "Executed",
        "retry": "Retry",
        "open_app": "Open",
        "main_branch": "Main branch (main)",
        "technical_details": "Technical details",
        "filter_by_app": "Filter by app",
        "all_apps": "All apps",
        "filter_by_status": "Filter by status",
        "all_statuses": "All statuses",
        "status_succeeded": "Succeeded",
        "status_failed": "Failed",
        "status_running": "Running",
        "current_stable": "Current Stable",
        "operation_label": "Operation",
        "target": "Target",
        "owner": "Owner",
        "unknown": "unknown",
        "prompt_label": "Prompt",
        "run_label": "Run",
        "failure_cause": "Failure cause",
        "cancel_run": "Cancel Run",
        "cancel_promote": "Cancel Promote",
        "rollback_to_version": "Rollback to this version",
        "shutdown_version": "Stop pod",
        "start_version": "Start pod",
        "use_keycloak_credentials": "Use your Keycloak credentials to access the administration console.",
        "description_placeholder": "What should be built, changed, or fixed?",
        "prompt_placeholder": "Optional constraints, business rules, acceptance criteria, or bug details",
        "state_running": "Building",
        "state_succeeded": "Succeeded",
        "state_failed": "Failed",
        "state_cancelled": "Cancelled",
        "state_previewactive": "Preview Active",
        "state_discarded": "Discarded",
        "dismiss_preview": "Discard preview",
        "state_promoting": "Promoting",
        "state_stablecurrent": "In production",
        "state_stableprevious": "Previous production",
        "state_stablepreviousstopped": "Previous production stopped",
        "state_shutdown": "Shutdown",
        "dismiss_preview": "Discard preview",
        "consider_shutdown": "consider shutting down unused apps to free resources",
        "dismiss_alert": "Dismiss",
        "generating_code": "Generating code...",
        "active_previews": "simultaneous preview versions",
        "consider_closing": "consider closing unused ones",
        "awaiting_approval": "Awaiting approval",
        "new_request": "Request change",
        "production_history": "Production history",
        "full_history": "Full history",
        "describe_app": "Describe the app you need...",
        "describe_request": "Describe the change or problem...",
    },
}

config.load_incluster_config()
custom_api = client.CustomObjectsApi()
core_api = client.CoreV1Api()
apps_api = client.AppsV1Api()
networking_api = client.NetworkingV1Api()
templates = Jinja2Templates(directory="/app/templates")
app = FastAPI(title=APP_TITLE)
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET, same_site="lax")


def slugify(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    value = re.sub(r"-+", "-", value).strip("-")
    return value


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def format_timestamp(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    try:
        normalized = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return text
    return dt.astimezone().strftime("%Y-%m-%d %H:%M")


def generate_version() -> str:
    return datetime.now(timezone.utc).strftime("v%Y%m%d-%H%M%S")


def preview_branch_name(operation: str) -> str:
    return generate_version()


def preview_resource_name(repo_name: str, version: str) -> str:
    return f"{repo_name}-{version}" if version else repo_name


def pipeline_run_prefix(repo_name: str, operation: str, version: str = "") -> str:
    parts = [repo_name[:20], operation.replace("_", "-")]
    if version:
        parts.insert(1, version)
    prefix = "-".join(part for part in parts if part)
    return f"{prefix[:40]}-"


def gitea_session() -> requests.Session:
    session = requests.Session()
    session.auth = (GITEA_USERNAME, GITEA_PASSWORD)
    session.headers.update({"Content-Type": "application/json"})
    return session


def get_text(request: Request, key: str) -> str:
    lang = request.session.get("lang", "es")
    return TRANSLATIONS.get(lang, TRANSLATIONS["es"]).get(key, key)


def api_ok(data: Any) -> dict[str, Any]:
    return {"ok": True, "data": data}


def api_error(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message}}


def require_api_auth(request: Request) -> None:
    if request.session.get("user"):
        return
    raise HTTPException(status_code=401, detail="Authentication required")


def load_console_options() -> dict[str, Any]:
    try:
        with open(CONSOLE_OPTIONS_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict) and isinstance(data.get("interpreters"), list) and isinstance(data.get("models"), dict):
            return data
    except Exception:
        pass
    return DEFAULT_CONSOLE_OPTIONS


def default_interpreter() -> str:
    interpreters = load_console_options().get("interpreters", [])
    if interpreters:
        return str(interpreters[0].get("value", "gemini-cli"))
    return "gemini-cli"


def keycloak_token_url() -> str:
    return f"{KEYCLOAK_BASE_URL}/realms/{KEYCLOAK_REALM}/protocol/openid-connect/token"


def require_auth(request: Request) -> RedirectResponse | None:
    if request.session.get("user"):
        return None
    return vps_redirect(request, "/login")


def is_admin(user_role: str) -> bool:
    return user_role == "admin"


def can_manage_run(run_owner: str, current_user: str, user_role: str) -> bool:
    if is_admin(user_role):
        return True
    return bool(current_user) and current_user == run_owner


def decode_jwt_payload(token: str) -> dict[str, Any]:
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return {}
        payload = parts[1]
        payload += "=" * (-len(payload) % 4)
        raw = base64.urlsafe_b64decode(payload.encode("utf-8"))
        return json.loads(raw.decode("utf-8"))
    except (ValueError, binascii.Error, json.JSONDecodeError):
        return {}


def extract_user_role(claims: dict[str, Any]) -> str:
    candidates: set[str] = set()
    for role in claims.get("realm_access", {}).get("roles", []):
        if isinstance(role, str):
            candidates.add(role.lower())
    for access in claims.get("resource_access", {}).values():
        if isinstance(access, dict):
            for role in access.get("roles", []):
                if isinstance(role, str):
                    candidates.add(role.lower())
    for group in claims.get("groups", []):
        if isinstance(group, str):
            candidates.add(group.strip("/").lower())
            candidates.add(group.split("/")[-1].lower())
    return "admin" if "admin" in candidates else "standard"


def ensure_repo(repo_name: str) -> dict[str, Any]:
    session = gitea_session()
    repo_url = f"{GITEA_BASE_URL}/api/v1/repos/{GITEA_OWNER}/{repo_name}"
    response = session.get(repo_url, timeout=20)
    if response.status_code == 200:
        return response.json()
    payload = {"name": repo_name, "private": False, "default_branch": "main", "auto_init": True}
    create = session.post(f"{GITEA_BASE_URL}/api/v1/user/repos", json=payload, timeout=20)
    create.raise_for_status()
    return create.json()


def get_repo_metadata(repo_name: str) -> dict[str, Any]:
    session = gitea_session()
    response = session.get(
        f"{GITEA_BASE_URL}/api/v1/repos/{GITEA_OWNER}/{repo_name}/contents/ai-platform.json?ref=main",
        timeout=20,
    )
    if response.status_code != 200:
        return {"app_type": "web"}
    payload = response.json()
    raw = payload.get("content", "")
    decoded = base64.b64decode(raw).decode("utf-8") if raw else "{}"
    return json.loads(decoded)


def get_admin_created_repos() -> set[str]:
    repos: set[str] = set()
    runs = custom_api.list_namespaced_custom_object(
        group="tekton.dev",
        version="v1",
        namespace=PIPELINE_NAMESPACE,
        plural="pipelineruns",
    ).get("items", [])
    for run in runs:
        labels = run.get("metadata", {}).get("labels", {})
        annotations = run.get("metadata", {}).get("annotations", {})
        repo_name = labels.get("ai-platform/repo", "")
        if labels.get("ai-platform/operation") != "create_app":
            continue
        if annotations.get(ANN_OWNER, "") != "admin":
            continue
        status, _, _ = get_run_status(run)
        if status == "Succeeded":
            repos.add(repo_name)
    return repos


def list_apps(user_role: str) -> list[dict[str, str]]:
    session = gitea_session()
    response = session.get(f"{GITEA_BASE_URL}/api/v1/users/{GITEA_OWNER}/repos", timeout=20)
    response.raise_for_status()
    allowed_repos = get_admin_created_repos() if not is_admin(user_role) else None
    apps = []
    for repo in response.json():
        name = repo.get("name", "")
        if not name or name == "ai-preview-app":
            continue
        if allowed_repos is not None and name not in allowed_repos:
            continue
        meta = get_repo_metadata(name)
        apps.append({"name": name, "app_type": meta.get("app_type", "web")})
    return sorted(apps, key=lambda item: item["name"])


def list_repo_branches(repo_name: str) -> list[str]:
    session = gitea_session()
    response = session.get(f"{GITEA_BASE_URL}/api/v1/repos/{GITEA_OWNER}/{repo_name}/branches", timeout=20)
    if response.status_code != 200:
        return []
    branches = []
    for item in response.json():
        name = item.get("name", "")
        if isinstance(name, str) and name and name != "main":
            branches.append(name)
    return sorted(set(branches))


def build_branch_options(apps: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    options: dict[str, list[dict[str, str]]] = {}
    for app in apps:
        repo_name = app["name"]
        options[repo_name] = [{"value": branch, "label": branch} for branch in list_repo_branches(repo_name)]
    return options


def get_latest_branch_context(repo_name: str, branch: str) -> dict[str, str] | None:
    runs = custom_api.list_namespaced_custom_object(
        group="tekton.dev",
        version="v1",
        namespace=PIPELINE_NAMESPACE,
        plural="pipelineruns",
    ).get("items", [])
    runs.sort(key=lambda item: item.get("metadata", {}).get("creationTimestamp", ""), reverse=True)
    for run in runs:
        labels = run.get("metadata", {}).get("labels", {})
        annotations = run.get("metadata", {}).get("annotations", {})
        if labels.get("ai-platform/repo") != repo_name:
            continue
        if labels.get("ai-platform/operation") == "promote":
            continue
        if annotations.get(ANN_REVISION, get_run_param(run, "revision")) != branch:
            continue
        return {
            "version": annotations.get(ANN_VERSION, "") or get_run_param(run, "version") or get_run_param(run, "preview-version"),
            "branch": branch,
        }
    return None


def branch_uses_preview_version(repo_name: str, branch: str) -> str:
    if not branch or branch == "main":
        return ""
    context = get_latest_branch_context(repo_name, branch)
    if not context:
        raise HTTPException(status_code=400, detail="Selected preview branch has no known version")
    version = context.get("version", "")
    if not version:
        raise HTTPException(status_code=400, detail="Selected preview branch has no preview version")
    return version


def shorten_text(text: str, limit: int = 180) -> str:
    value = (text or "").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "..."


def app_type_guidance(app_type: str) -> str:
    options = load_console_options()
    guidance = options.get("appTypeGuidance", {}).get(app_type, "")
    return guidance.strip() if isinstance(guidance, str) else ""


def operation_type_guidance(operation: str, app_type: str) -> str:
    options = load_console_options()
    guidance = options.get("operationTypeGuidance", {}).get(operation, {}).get(app_type, "")
    return guidance.strip() if isinstance(guidance, str) else ""


def sanitize_filename(filename: str) -> str:
    name = Path(filename).name or "file"
    name = re.sub(r"[^a-zA-Z0-9._-]", "_", name)
    if not name or name.startswith("."):
        name = f"file-{name.lstrip('.')}" if name.lstrip(".") else "file"
    return name


def save_uploaded_files(app_name: str, files: list[UploadFile]) -> list[str]:
    base = Path(UPLOADS_PATH) / slugify(app_name)
    base.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    for upload in files:
        safe = sanitize_filename(upload.filename)
        dest = base / safe
        counter = 1
        while dest.exists():
            stem = Path(safe).stem
            suffix = Path(safe).suffix
            dest = base / f"{stem}-{counter}{suffix}"
            counter += 1
        with dest.open("wb") as handle:
            shutil.copyfileobj(upload.file, handle)
        saved.append(str(dest))
    return saved


def build_uploaded_files_prompt_section(app_name: str, uploaded_paths: list[str]) -> str:
    if not uploaded_paths:
        return ""
    workspace_base = f"{UPLOADS_WORKSPACE_PATH}/{slugify(app_name)}"
    lines = ["", "The following files have been uploaded and are available in the shared workspace. Read them directly from the filesystem at the exact paths listed below to fulfill the request:"]
    for local_path in uploaded_paths:
        filename = Path(local_path).name
        workspace_path = f"{workspace_base}/{filename}"
        lines.append(f"- {workspace_path}")
    lines.append("")
    lines.append("Important: These files exist only during code generation. The generated application will NOT have access to these paths at runtime. You MUST read and process the file contents now and embed the resulting data, logic, or assets directly into the generated application code. Do not write runtime filesystem references to these upload paths.")
    lines.append("")
    return "\n".join(lines)


def build_prompt(operation: str, app_type: str, description: str, extra_prompt: str, uploaded_paths: list[str] | None = None, app_name: str = "") -> str:
    base = description.strip() or "Create a clean, production-friendly starter application."
    extra = extra_prompt.strip()
    operation_guidance = operation_type_guidance(operation, app_type)
    guidance = app_type_guidance(app_type)
    include_operation_guidance = bool(operation_guidance) and operation_guidance not in extra
    include_guidance = bool(guidance) and guidance not in extra
    if operation == "create_app":
        operation_prompt = "Create a complete deployable application that satisfies the request."
    elif operation == "add_feature":
        operation_prompt = "Add the requested feature with minimal, safe changes and keep the application deployable."
    else:
        operation_prompt = "Fix the reported issue with the smallest reliable change and keep the application deployable."
    uploaded_section = build_uploaded_files_prompt_section(app_name, uploaded_paths or []) if uploaded_paths and app_name else ""
    return "\n".join(
        part
        for part in [
            operation_prompt,
            operation_guidance if include_operation_guidance else "",
            guidance if include_guidance else "",
            base,
            extra,
            uploaded_section,
        ]
        if part
    )


def build_operation_request(
    *,
    user: str,
    user_role: str,
    operation: str,
    app_name: str,
    existing_app: str,
    app_type: str,
    description: str,
    prompt: str,
    interpreter: str,
    model: str,
    base_ref: str,
    uploaded_paths: list[str] | None = None,
) -> dict[str, Any]:
    if operation == "create_app":
        if not is_admin(user_role):
            raise HTTPException(status_code=403, detail="Only administrators can create applications")
        repo_name = slugify(app_name)
        if not repo_name:
            raise HTTPException(status_code=400, detail="Application name is required")
        ensure_repo(repo_name)
        deploy_target = "stable"
        create_pr = False
        base_revision = "main"
        revision = "main"
        version = ""
        base_version = ""
    else:
        if operation not in {"add_feature", "bug_fix"}:
            raise HTTPException(status_code=400, detail="Unsupported operation")
        repo_name = slugify(existing_app)
        if not repo_name:
            raise HTTPException(status_code=400, detail="Existing app is required")
        if not is_admin(user_role) and repo_name not in get_admin_created_repos():
            raise HTTPException(status_code=403, detail="Standard users can only modify applications created by admin")
        app_meta = get_repo_metadata(repo_name)
        app_type = app_meta.get("app_type", "web")
        selected_base = (base_ref or "main").strip() or "main"
        allowed_branches = set(list_repo_branches(repo_name))
        if selected_base != "main" and selected_base not in allowed_branches:
            raise HTTPException(status_code=400, detail="Selected branch not found")
        deploy_target = "preview"
        if selected_base == "main":
            create_pr = True
            base_revision = "main"
            revision = preview_branch_name(operation)
            version = generate_version()
            base_version = ""
        else:
            create_pr = False
            base_revision = selected_base
            revision = selected_base
            version = branch_uses_preview_version(repo_name, selected_base)
            base_version = version

    prompt_text = build_prompt(operation, app_type, description, prompt, uploaded_paths=uploaded_paths, app_name=repo_name)
    selected_interpreter, selected_model = normalize_interpreter_and_model(interpreter, model)
    return {
        "repo_name": repo_name,
        "operation": operation,
        "app_type": app_type,
        "prompt": prompt_text,
        "description": description,
        "revision": revision,
        "base_revision": base_revision,
        "base_version": base_version,
        "deploy_target": deploy_target,
        "create_pr": create_pr,
        "version": version,
        "owner": user,
        "interpreter": selected_interpreter,
        "model": selected_model,
        "uploaded_paths": uploaded_paths or [],
    }


def serialize_app(app_item: dict[str, str]) -> dict[str, Any]:
    return {
        "name": app_item["name"],
        "app_type": app_item["app_type"],
        "branches": ["main", *list_repo_branches(app_item["name"])],
    }


def serialize_run(run: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": run["name"],
        "app": run["repo"],
        "operation": run["operation"],
        "state": run["state_key"],
        "state_label": run["state_label"],
        "owner": run["owner"],
        "stable_current": run["is_current_stable"],
        "version": run["version"],
        "base_revision": run["base_revision"],
        "base_version": run["base_version"],
        "branch": run["branch"],
        "tag": run["created_tag"],
        "links": {
            "repository": run["repo_url"],
            "stable": run["stable_url"] or None,
            "preview": run["preview_url"] or None,
            "version": run["version_url"] or None,
            "pull_request": run["pr_url"] or None,
        },
        "actions": {
            "approve": run["can_approve"],
            "dismiss": run["can_dismiss"],
            "cancel": run["can_cancel"],
            "retry": run.get("can_retry", False),
            "cancel_promote": run["can_cancel_promote"],
            "rollback": run["can_rollback"],
            "shutdown": run["can_shutdown"],
            "start": run["can_start"],
        },
        "details": {
            "deploy_target": run["deploy_target"],
            "interpreter": run["interpreter"],
            "model": run["model"],
            "prompt": run["prompt"],
            "prompt_excerpt": run["prompt_excerpt"],
            "run_name": run["name"],
            "promoted_version": run["promoted_version"],
            "failure_summary": run["failure_summary"],
            "failure_message": run["failure_message"],
            "change_summary": run["change_summary"],
            "internal_service_url": run["internal_service_url"],
            "service_port": run["service_port"],
            "container_port": run["container_port"],
        },
    }


def default_model_for_interpreter(interpreter: str) -> str:
    models = load_console_options().get("models", {}).get(interpreter, [])
    if models:
        return str(models[0].get("value", ""))
    return ""


def normalize_interpreter_and_model(interpreter: str, model: str) -> tuple[str, str]:
    options = load_console_options()
    valid_interpreters = {item.get("value", "") for item in options.get("interpreters", [])}
    selected_interpreter = interpreter if interpreter in valid_interpreters else default_interpreter()
    valid_models = {item.get("value", "") for item in options.get("models", {}).get(selected_interpreter, [])}
    selected_model = model.strip()
    if selected_model not in valid_models:
        selected_model = default_model_for_interpreter(selected_interpreter)
    return selected_interpreter, selected_model


MAX_PIPELINERUNS = int(os.environ.get("MAX_PIPELINERUNS", "60"))


def prune_pipelineruns() -> int:
    # Clean old pods to keep pod count under quota limit (100)
    try:
        pods = core_api.list_namespaced_pod(PIPELINE_NAMESPACE).items
        MAX_PODS = 50
        if len(pods) > MAX_PODS:
            pods.sort(key=lambda p: p.metadata.creation_timestamp or datetime.now(timezone.utc))
            deleted_pods = 0
            for pod in pods:
                if len(pods) - deleted_pods <= MAX_PODS:
                    break
                if pod.status.phase in ("Succeeded", "Failed"):
                    try:
                        core_api.delete_namespaced_pod(pod.metadata.name or "", PIPELINE_NAMESPACE)
                        deleted_pods += 1
                    except ApiException:
                        pass
    except Exception:
        pass

    runs = custom_api.list_namespaced_custom_object(
        group="tekton.dev", version="v1",
        namespace=PIPELINE_NAMESPACE, plural="pipelineruns",
    ).get("items", [])
    if len(runs) <= MAX_PIPELINERUNS:
        return 0
    runs.sort(key=lambda r: r.get("metadata", {}).get("creationTimestamp", ""))
    deleted = 0
    for run in runs:
        if len(runs) - deleted <= MAX_PIPELINERUNS:
            break
        conditions = run.get("status", {}).get("conditions", [])
        reason = conditions[0].get("reason", "") if conditions else ""
        if reason in ("Succeeded", "Completed", "Failed", "Cancelled", "PipelineValidationFailed"):
            name = run.get("metadata", {}).get("name", "")
            try:
                custom_api.delete_namespaced_custom_object(
                    group="tekton.dev", version="v1",
                    namespace=PIPELINE_NAMESPACE, plural="pipelineruns", name=name,
                )
                deleted += 1
            except ApiException:
                pass

    # Clean orphaned TaskRuns (no ownerReference)
    try:
        trs = custom_api.list_namespaced_custom_object(
            group="tekton.dev", version="v1",
            namespace=PIPELINE_NAMESPACE, plural="taskruns",
        ).get("items", [])
        for tr in trs:
            if not tr.get("metadata", {}).get("ownerReferences"):
                name = tr.get("metadata", {}).get("name", "")
                try:
                    custom_api.delete_namespaced_custom_object(
                        group="tekton.dev", version="v1",
                        namespace=PIPELINE_NAMESPACE, plural="taskruns", name=name,
                    )
                except ApiException:
                    pass
    except Exception:
        pass

    # Clean stale ReplicaSets in generated-apps (0 replicas)
    try:
        rss = apps_api.list_namespaced_replica_set(GENERATED_NAMESPACE).items
        for rs in rss:
            if (rs.spec.replicas or 0) == 0 and (rs.status.replicas or 0) == 0:
                try:
                    apps_api.delete_namespaced_replica_set(rs.metadata.name or "", GENERATED_NAMESPACE)
                except ApiException:
                    pass
    except Exception:
        pass

    return deleted


def create_pipelinerun(
    *,
    repo_name: str,
    operation: str,
    app_type: str,
    prompt: str,
    description: str,
    revision: str,
    base_revision: str,
    base_version: str,
    deploy_target: str,
    create_pr: bool,
    version: str,
    owner: str,
    interpreter: str,
    model: str,
    uploaded_paths: list[str] | None = None,
) -> dict[str, Any]:
    stable_url = f"http://{repo_name}.{APP_HOST_SUFFIX}"
    preview_url = f"http://{repo_name}-{version}.{APP_HOST_SUFFIX}" if version else stable_url
    app_url = preview_url if deploy_target == "preview" else stable_url
    prune_pipelineruns()
    manifest = {
            "apiVersion": "tekton.dev/v1",
            "kind": "PipelineRun",
            "metadata": {
            "generateName": pipeline_run_prefix(repo_name, operation, version),
            "namespace": PIPELINE_NAMESPACE,
            "labels": {
                "app.kubernetes.io/managed-by": "ai-admin-console",
                "ai-platform/repo": repo_name,
                "ai-platform/operation": operation,
                "ai-platform/deploy-target": deploy_target,
            },
            "annotations": {
                ANN_REPO_URL: f"{GITEA_WEB_URL}/{GITEA_OWNER}/{repo_name}",
                ANN_APP_URL: app_url,
                ANN_STABLE_URL: stable_url,
                ANN_PREVIEW_URL: preview_url,
                ANN_APP_TYPE: app_type,
                ANN_REVISION: revision,
                ANN_BASE_REVISION: base_revision,
                ANN_BASE_VERSION: base_version,
                ANN_VERSION: version,
                ANN_OWNER: owner,
                ANN_DESCRIPTION: description,
                ANN_INTERPRETER: interpreter,
                ANN_MODEL: model,
                ANN_CHANGE_SUMMARY: "",
                ANN_CHANGE_SUMMARY_FORMAT: "markdown",
            },
        },
        "spec": {
            "pipelineRef": {"name": PIPELINE_NAME},
            "taskRunTemplate": {"serviceAccountName": "pipeline-runner"},
            "params": [
                {"name": "repo-owner", "value": GITEA_OWNER},
                {"name": "repo-name", "value": repo_name},
                {"name": "revision", "value": revision},
                {"name": "base-revision", "value": base_revision},
                {"name": "skill-type", "value": operation},
                {"name": "app-type", "value": app_type},
                {"name": "app-name", "value": repo_name},
                {"name": "user-prompt", "value": prompt},
                {"name": "host-suffix", "value": APP_HOST_SUFFIX},
                {"name": "generated-namespace", "value": GENERATED_NAMESPACE},
                {"name": "deploy-target", "value": deploy_target},
                {"name": "create-pr", "value": "true" if create_pr else "false"},
                {"name": "version", "value": version},
                {"name": "interpreter", "value": interpreter},
                {"name": "model", "value": model},
            ],
            "workspaces": [
                {
                    "name": "source",
                    "volumeClaimTemplate": {
                        "spec": {
                            "accessModes": ["ReadWriteOnce"],
                            "resources": {"requests": {"storage": "2Gi"}},
                        }
                    },
                },
            ],
        },
    }
    return custom_api.create_namespaced_custom_object(
        group="tekton.dev",
        version="v1",
        namespace=PIPELINE_NAMESPACE,
        plural="pipelineruns",
        body=manifest,
    )


def create_promote_run(
    repo_name: str,
    version: str,
    source_run_name: str,
    actor: str,
    source_operation: str = "promote",
) -> dict[str, Any]:
    manifest = {
            "apiVersion": "tekton.dev/v1",
            "kind": "PipelineRun",
            "metadata": {
            "generateName": pipeline_run_prefix(repo_name, source_operation, version),
            "namespace": PIPELINE_NAMESPACE,
            "labels": {
                "app.kubernetes.io/managed-by": "ai-admin-console",
                "ai-platform/repo": repo_name,
                "ai-platform/operation": "promote",
                "ai-platform/deploy-target": "stable",
            },
            "annotations": {
                ANN_REPO_URL: f"{GITEA_WEB_URL}/{GITEA_OWNER}/{repo_name}",
                ANN_APP_URL: f"http://{repo_name}.{APP_HOST_SUFFIX}",
                ANN_STABLE_URL: f"http://{repo_name}.{APP_HOST_SUFFIX}",
                ANN_VERSION: version,
                ANN_SOURCE_RUN: source_run_name,
                ANN_OWNER: actor,
                ANN_SOURCE_OPERATION: source_operation,
            },
        },
        "spec": {
            "pipelineRef": {"name": PROMOTE_PIPELINE_NAME},
            "taskRunTemplate": {"serviceAccountName": "pipeline-runner"},
            "params": [
                {"name": "repo-owner", "value": GITEA_OWNER},
                {"name": "repo-name", "value": repo_name},
                {"name": "revision", "value": "main"},
                {"name": "base-revision", "value": "main"},
                {"name": "app-name", "value": repo_name},
                {"name": "host-suffix", "value": APP_HOST_SUFFIX},
                {"name": "generated-namespace", "value": GENERATED_NAMESPACE},
                {"name": "deploy-target", "value": "stable"},
                {"name": "version", "value": version},
            ],
            "workspaces": [
                {
                    "name": "source",
                    "volumeClaimTemplate": {
                        "spec": {
                            "accessModes": ["ReadWriteOnce"],
                            "resources": {"requests": {"storage": "2Gi"}},
                        }
                    },
                },
            ],
        },
    }
    return custom_api.create_namespaced_custom_object(
        group="tekton.dev",
        version="v1",
        namespace=PIPELINE_NAMESPACE,
        plural="pipelineruns",
        body=manifest,
    )


def create_undo_run(repo_name: str, branch: str, version: str, source_run_name: str, actor: str) -> dict[str, Any]:
    summary = f"Reverted the latest change on branch `{branch}` and redeployed preview `{version}`."
    manifest = {
        "apiVersion": "tekton.dev/v1",
        "kind": "PipelineRun",
        "metadata": {
            "generateName": pipeline_run_prefix(repo_name, "undo", version),
            "namespace": PIPELINE_NAMESPACE,
            "labels": {
                "app.kubernetes.io/managed-by": "ai-admin-console",
                "ai-platform/repo": repo_name,
                "ai-platform/operation": "undo",
                "ai-platform/deploy-target": "preview",
            },
            "annotations": {
                ANN_REPO_URL: f"{GITEA_WEB_URL}/{GITEA_OWNER}/{repo_name}",
                ANN_APP_URL: f"http://{repo_name}-{version}.{APP_HOST_SUFFIX}",
                ANN_STABLE_URL: f"http://{repo_name}.{APP_HOST_SUFFIX}",
                ANN_PREVIEW_URL: f"http://{repo_name}-{version}.{APP_HOST_SUFFIX}",
                ANN_APP_TYPE: get_repo_metadata(repo_name).get("app_type", "web"),
                ANN_REVISION: branch,
                ANN_BASE_REVISION: branch,
                ANN_BASE_VERSION: version,
                ANN_VERSION: version,
                ANN_OWNER: actor,
                ANN_DESCRIPTION: summary,
                ANN_INTERPRETER: "platform",
                ANN_MODEL: "git-revert",
                ANN_CHANGE_SUMMARY: summary,
                ANN_CHANGE_SUMMARY_FORMAT: "markdown",
                ANN_SOURCE_RUN: source_run_name,
                ANN_SOURCE_OPERATION: "undo",
            },
        },
        "spec": {
            "pipelineRef": {"name": UNDO_PIPELINE_NAME},
            "taskRunTemplate": {"serviceAccountName": "pipeline-runner"},
            "params": [
                {"name": "repo-owner", "value": GITEA_OWNER},
                {"name": "repo-name", "value": repo_name},
                {"name": "revision", "value": branch},
                {"name": "base-revision", "value": branch},
                {"name": "app-name", "value": repo_name},
                {"name": "host-suffix", "value": APP_HOST_SUFFIX},
                {"name": "generated-namespace", "value": GENERATED_NAMESPACE},
                {"name": "deploy-target", "value": "preview"},
                {"name": "version", "value": version},
                {"name": "image-registry", "value": "local-registry.ci.svc.cluster.local:5000"},
            ],
            "workspaces": [
                {
                    "name": "source",
                    "volumeClaimTemplate": {
                        "spec": {
                            "accessModes": ["ReadWriteOnce"],
                            "resources": {"requests": {"storage": "2Gi"}},
                        }
                    },
                },
            ],
        },
    }
    return custom_api.create_namespaced_custom_object(
        group="tekton.dev",
        version="v1",
        namespace=PIPELINE_NAMESPACE,
        plural="pipelineruns",
        body=manifest,
    )


def find_pull_request(repo_name: str, branch: str) -> dict[str, Any] | None:
    session = gitea_session()
    response = session.get(f"{GITEA_BASE_URL}/api/v1/repos/{GITEA_OWNER}/{repo_name}/pulls?state=open", timeout=20)
    if response.status_code != 200:
        return None
    for pull in response.json():
        head = pull.get("head", {})
        if head.get("ref") == branch:
            return pull
    return None


def create_pull_request(repo_name: str, branch: str, *, base: str = "main") -> dict[str, Any]:
    session = gitea_session()
    response = session.post(
        f"{GITEA_BASE_URL}/api/v1/repos/{GITEA_OWNER}/{repo_name}/pulls",
        json={
            "base": base,
            "head": branch,
            "title": f"Promote {branch} into {base}",
            "body": "Automatically created by AI App Factory approval to align main with the approved preview.",
        },
        timeout=20,
    )
    response.raise_for_status()
    return response.json()


def merge_pull_request(repo_name: str, index: int) -> None:
    session = gitea_session()
    response = session.post(
        f"{GITEA_BASE_URL}/api/v1/repos/{GITEA_OWNER}/{repo_name}/pulls/{index}/merge",
        json={"Do": "merge", "force_merge": True},
        timeout=20,
    )
    response.raise_for_status()


def close_pull_request(repo_name: str, index: int) -> None:
    session = gitea_session()
    response = session.patch(
        f"{GITEA_BASE_URL}/api/v1/repos/{GITEA_OWNER}/{repo_name}/pulls/{index}",
        json={"state": "closed"},
        timeout=20,
    )
    response.raise_for_status()


def delete_branch(repo_name: str, branch: str) -> None:
    if not branch or branch == "main":
        return
    session = gitea_session()
    response = session.delete(
        f"{GITEA_BASE_URL}/api/v1/repos/{GITEA_OWNER}/{repo_name}/branches/{quote(branch, safe='')}",
        timeout=20,
    )
    if response.status_code not in {204, 404}:
        response.raise_for_status()


def ensure_branch_merged_to_main(repo_name: str, branch: str) -> None:
    if not branch or branch == "main":
        return
    pull = find_pull_request(repo_name, branch)
    if not pull:
        pull = create_pull_request(repo_name, branch, base="main")
    merge_pull_request(repo_name, pull["number"])
    delete_branch(repo_name, branch)


def delete_preview_resources(repo_name: str, version: str) -> None:
    resource_name = preview_resource_name(repo_name, version)
    delete_opts = client.V1DeleteOptions(propagation_policy="Background")
    for deleter, name in [
        (apps_api.delete_namespaced_deployment, resource_name),
        (core_api.delete_namespaced_service, resource_name),
        (networking_api.delete_namespaced_ingress, resource_name),
        (core_api.delete_namespaced_config_map, f"{resource_name}-source"),
        (core_api.delete_namespaced_config_map, f"{resource_name}-nginx"),
    ]:
        try:
            deleter(name=name, namespace=GENERATED_NAMESPACE, body=delete_opts)
        except Exception:
            pass


def cancel_pipelinerun(run_name: str) -> None:
    custom_api.patch_namespaced_custom_object(
        group="tekton.dev",
        version="v1",
        namespace=PIPELINE_NAMESPACE,
        plural="pipelineruns",
        name=run_name,
        body={"spec": {"status": "Cancelled"}},
    )


def patch_run_metadata(run_name: str, *, annotations: dict[str, str] | None = None) -> None:
    body: dict[str, Any] = {"metadata": {}}
    if annotations:
        body["metadata"]["annotations"] = annotations
    custom_api.patch_namespaced_custom_object(
        group="tekton.dev",
        version="v1",
        namespace=PIPELINE_NAMESPACE,
        plural="pipelineruns",
        name=run_name,
        body=body,
    )


def get_run_param(run: dict[str, Any], name: str) -> str:
    for param in run.get("spec", {}).get("params", []):
        if param.get("name") == name:
            value = param.get("value", "")
            return value if isinstance(value, str) else ""
    return ""


def get_run_result(run: dict[str, Any], name: str) -> str:
    for result in run.get("status", {}).get("results", []) or []:
        if result.get("name") == name:
            value = result.get("value", "")
            return value if isinstance(value, str) else ""
    return ""


def extract_summary_from_log(log_text: str) -> str:
    text = (log_text or "").strip()
    start = "BEGIN_AI_PLATFORM_SUMMARY"
    end = "END_AI_PLATFORM_SUMMARY"
    if start in text and end in text and text.index(start) < text.index(end):
        return text.split(start, 1)[1].split(end, 1)[0].strip()
    return ""


def get_generator_taskrun_name(run: dict[str, Any]) -> str:
    for child in run.get("status", {}).get("childReferences", []) or []:
        if child.get("pipelineTaskName") in {"generate-opencode", "generate-gemini-cli", "gen-op", "gen-gem"}:
            return child.get("name", "")
    return ""


def get_taskrun_result(taskrun_name: str, result_name: str) -> str:
    if not taskrun_name:
        return ""
    try:
        taskrun = custom_api.get_namespaced_custom_object(
            group="tekton.dev",
            version="v1",
            namespace=PIPELINE_NAMESPACE,
            plural="taskruns",
            name=taskrun_name,
        )
    except Exception:
        return ""
    for result in taskrun.get("status", {}).get("results", []) or []:
        if result.get("name") == result_name:
            value = result.get("value", "")
            return value if isinstance(value, str) else ""
    return ""


def get_taskrun_pod_name(taskrun_name: str) -> str:
    if not taskrun_name:
        return ""
    try:
        taskrun = custom_api.get_namespaced_custom_object(
            group="tekton.dev",
            version="v1",
            namespace=PIPELINE_NAMESPACE,
            plural="taskruns",
            name=taskrun_name,
        )
    except Exception:
        return ""
    return str(taskrun.get("status", {}).get("podName", "") or "")


def get_taskrun_summary_from_termination(taskrun_name: str) -> str:
    pod_name = get_taskrun_pod_name(taskrun_name)
    if not pod_name:
        return ""
    try:
        pod = core_api.read_namespaced_pod(name=pod_name, namespace=PIPELINE_NAMESPACE)
    except Exception:
        return ""
    for status in pod.status.container_statuses or []:
        terminated = status.state.terminated if status.state else None
        message = terminated.message if terminated else ""
        if not message:
            continue
        try:
            payload = json.loads(message)
        except Exception:
            continue
        if not isinstance(payload, list):
            continue
        for item in payload:
            if isinstance(item, dict) and item.get("key") == "change-summary":
                value = item.get("value", "")
                if isinstance(value, str) and value.strip():
                    return value.strip()
    return ""


def get_taskrun_summary_from_logs(taskrun_name: str) -> str:
    if not taskrun_name:
        return ""
    try:
        pods = core_api.list_namespaced_pod(
            namespace=PIPELINE_NAMESPACE,
            label_selector=f"tekton.dev/taskRun={taskrun_name}",
        ).items
    except Exception:
        return ""
    for pod in pods:
        pod_name = pod.metadata.name or ""
        if not pod_name:
            continue
        for container_name in ["step-opencode", "step-gemini"]:
            try:
                log_text = core_api.read_namespaced_pod_log(
                    name=pod_name,
                    namespace=PIPELINE_NAMESPACE,
                    container=container_name,
                )
            except Exception:
                continue
            summary = extract_summary_from_log(log_text)
            if summary:
                return summary
    return ""


def get_change_summary_for_run(run: dict[str, Any], seen_run_names: set[str] | None = None) -> str:
    seen = seen_run_names or set()
    run_name = run.get("metadata", {}).get("name", "")
    if run_name:
        if run_name in seen:
            return ""
        seen.add(run_name)
    annotations = run.get("metadata", {}).get("annotations", {})
    annotated = annotations.get(ANN_CHANGE_SUMMARY, "")
    if annotated:
        return annotated
    taskrun_name = get_generator_taskrun_name(run)
    summary = get_taskrun_result(taskrun_name, "change-summary")
    if summary:
        return summary
    summary = get_taskrun_summary_from_termination(taskrun_name)
    if summary:
        return summary
    summary = get_taskrun_summary_from_logs(taskrun_name)
    if summary:
        return summary
    retry_of = annotations.get(ANN_RETRY_OF, "")
    if retry_of:
        try:
            original_run = get_run_or_404(retry_of)
        except HTTPException:
            return ""
        return get_change_summary_for_run(original_run, seen)
    return ""


def build_history_entry(run: dict[str, Any]) -> dict[str, str]:
    meta = run.get("metadata", {})
    labels = meta.get("labels", {})
    annotations = meta.get("annotations", {})
    status, _, _ = get_run_status(run)
    return {
        "name": meta.get("name", ""),
        "created_at": meta.get("creationTimestamp", ""),
        "created_label": format_timestamp(meta.get("creationTimestamp", "")),
        "owner": annotations.get(ANN_OWNER, ""),
        "operation": labels.get("ai-platform/operation", ""),
        "description": annotations.get(ANN_DESCRIPTION, ""),
        "status": status,
    }


def build_v2_apps(runs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    by_repo: dict[str, dict[str, Any]] = {}
    counts = {"stable_running": 0, "preview_running": 0, "total": 0}
    def _init_entry(repo: str, app_type: str = "web") -> dict[str, Any]:
        return {
            "name": repo,
            "app_type": app_type,
            "primary": None,
            "previews": [],
            "previous": [],
            "all": [],
            "description": "",
        }
    for run in runs:
        repo = run.get("repo", "")
        if not repo:
            continue
        entry = by_repo.setdefault(repo, _init_entry(repo, run.get("app_type", "web")))
        entry["all"].append(run)
        sk = run.get("state_key", "")
        if run.get("operation") == "create_app" and run.get("prompt"):
            entry["description"] = run["prompt"]
        elif not entry["description"] and run.get("prompt"):
            entry["description"] = run["prompt"]
        if sk in ("StableCurrent",) or run.get("is_current_stable"):
            if entry["primary"] is None or run.get("is_current_stable"):
                entry["primary"] = run
        elif sk in ("PreviewActive", "Running", "Promoting"):
            entry["previews"].append(run)
        elif sk in ("StablePrevious", "StablePreviousStopped", "Shutdown"):
            entry["previous"].append(run)
        elif sk in ("Failed", "Cancelled"):
            entry["previews"].append(run)
    for entry in by_repo.values():
        if entry["primary"] is None and entry["previous"]:
            entry["primary"] = entry["previous"][0]
        if entry["primary"] is None and entry["all"]:
            for run in entry["all"]:
                if run.get("state_key") not in ("Discarded",) and not run.get("is_discarded"):
                    entry["primary"] = run
                    break
        if entry["primary"] is None and entry["all"]:
            entry["primary"] = entry["all"][0]
        entry["previews"].sort(key=lambda r: r.get("created_at", ""), reverse=True)
        entry["previous"].sort(key=lambda r: r.get("created_at", ""), reverse=True)
        entry["preview_count"] = len(entry["previews"]) + len(entry["previous"])
        entry["has_any_secondary"] = bool(entry["previews"] or entry["previous"])
        # Build tree: determine parent for each versioned run
        all_versioned = [r for r in entry["all"] if r.get("version")]
        promoted_versions = {r["version"]: r for r in all_versioned if r.get("was_promoted")}
        for r in all_versioned:
            parent_ver = r.get("base_version", "")
            if not parent_ver:
                for v, pr in sorted(promoted_versions.items(), key=lambda x: x[1].get("created_at", "")):
                    if pr.get("created_at", "") < r.get("created_at", ""):
                        parent_ver = v
            r["_parent_version"] = parent_ver if parent_ver != r.get("version") else ""
        entry["tree_roots"] = [r for r in entry["all"] if not r.get("version")]
        entry["tree_children"] = all_versioned
        counts["total"] += 1
        for r in entry["all"]:
            if r.get("pod_running"):
                sk = r.get("state_key", "")
                if r.get("was_promoted") or sk == "StableCurrent":
                    counts["stable_running"] += 1
                elif r.get("version") and not r.get("is_discarded"):
                    counts["preview_running"] += 1
    return sorted(by_repo.values(), key=lambda e: e["name"]), counts


def build_app_summaries(apps: list[dict[str, str]], runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_name: dict[str, dict[str, Any]] = {
        app["name"]: {
            "name": app["name"],
            "app_type": app["app_type"],
            "state_counts": {
                "Running": 0,
                RUN_STATE_PREVIEW: 0,
                RUN_STATE_STABLE_CURRENT: 0,
                RUN_STATE_DISCARDED: 0,
            },
            "latest_state": "",
        }
        for app in apps
    }
    for run in runs:
        item = by_name.setdefault(
            run["repo"],
            {
                "name": run["repo"],
                "app_type": run.get("app_type", "web"),
                "state_counts": {
                    "Running": 0,
                    RUN_STATE_PREVIEW: 0,
                    RUN_STATE_STABLE_CURRENT: 0,
                    RUN_STATE_DISCARDED: 0,
                },
                "latest_state": "",
            },
        )
        state_key = run.get("state_key", "")
        if state_key in item["state_counts"]:
            item["state_counts"][state_key] += 1
        if not item["latest_state"]:
            item["latest_state"] = run.get("state_label", "")
    return sorted(by_name.values(), key=lambda item: item["name"])


def build_status_options(runs: list[dict[str, Any]]) -> list[dict[str, str]]:
    seen: set[str] = set()
    options: list[dict[str, str]] = []
    for run in runs:
        key = run.get("state_key", "")
        if not key or key in seen:
            continue
        seen.add(key)
        options.append({"value": key, "label": run.get("state_label", key)})
    return options


def run_family_key(run: dict[str, Any]) -> str:
    meta = run.get("metadata", {})
    labels = meta.get("labels", {})
    annotations = meta.get("annotations", {})
    return "|".join(
        [
            labels.get("ai-platform/repo", ""),
            annotations.get(ANN_REVISION, get_run_param(run, "revision")),
            annotations.get(ANN_VERSION, get_run_param(run, "version") or get_run_param(run, "preview-version")),
        ]
    )


def get_run_status(run: dict[str, Any]) -> tuple[str, str, str]:
    conditions = run.get("status", {}).get("conditions", []) or []
    condition = conditions[0] if conditions else {}
    reason = condition.get("reason", "Running") or "Running"
    message = condition.get("message", "") or ""
    status_value = condition.get("status", "Unknown")
    if reason in {"Succeeded", "Completed"} and status_value == "True":
        return "Succeeded", reason, message
    if reason == "Cancelled":
        return "Cancelled", reason, message
    if status_value == "False":
        return "Failed", reason, message
    return "Running", reason, message


def extract_failure_summary(message: str) -> str:
    text = (message or "").strip()
    if not text:
        return ""
    text = text.replace("[User error] ", "")
    first_line = text.splitlines()[0].strip()
    return first_line[:140]


def get_current_stable_targets() -> dict[str, str]:
    targets: dict[str, str] = {}
    try:
        ingresses = networking_api.list_namespaced_ingress(GENERATED_NAMESPACE).items
    except Exception:
        return targets
    for ingress in ingresses:
        name = ingress.metadata.name or ""
        if not name or not ingress.spec or not ingress.spec.rules:
            continue
        rule = ingress.spec.rules[0]
        host = rule.host or ""
        if not host.startswith(f"{name}."):
            continue
        paths = (((rule.http or client.V1HTTPIngressRuleValue()).paths) or []) if rule.http else []
        if not paths:
            continue
        service = paths[0].backend.service.name if paths[0].backend and paths[0].backend.service else ""
        if service:
            targets[name] = service
    return targets


def get_deployment_states() -> dict[str, dict[str, Any]]:
    states: dict[str, dict[str, Any]] = {}
    try:
        deployments = apps_api.list_namespaced_deployment(GENERATED_NAMESPACE).items
    except Exception:
        return states
    for deployment in deployments:
        name = deployment.metadata.name or ""
        if not name:
            continue
        replicas = deployment.spec.replicas or 0
        available = deployment.status.available_replicas or 0
        states[name] = {
            "exists": True,
            "replicas": replicas,
            "available": available,
            "pod_running": replicas > 0 and available > 0,
        }
    return states


def build_promotion_status(runs: list[dict[str, Any]]) -> tuple[dict[str, set[str]], dict[str, dict[str, str]]]:
    promoted: dict[str, set[str]] = {}
    pending: dict[str, dict[str, str]] = {}
    for run in runs:
        labels = run.get("metadata", {}).get("labels", {})
        annotations = run.get("metadata", {}).get("annotations", {})
        repo_name = labels.get("ai-platform/repo", "")
        if not repo_name:
            continue
        operation = labels.get("ai-platform/operation", "")
        version = annotations.get(ANN_VERSION, "") or get_run_param(run, "version") or get_run_param(run, "preview-version")
        status, _, _ = get_run_status(run)
        if operation == "promote" and status == "Succeeded" and version:
            promoted.setdefault(repo_name, set()).add(version)
        source_run = annotations.get(ANN_SOURCE_RUN, "")
        if operation == "promote" and source_run and status == "Running":
            pending[source_run] = {"run_name": run.get("metadata", {}).get("name", ""), "version": version}
        if annotations.get(ANN_PROMOTED) == "true" and version:
            promoted.setdefault(repo_name, set()).add(version)
    return promoted, pending


def build_legacy_stable_runs(runs: list[dict[str, Any]]) -> dict[str, str]:
    legacy: dict[str, str] = {}
    for run in runs:
        labels = run.get("metadata", {}).get("labels", {})
        annotations = run.get("metadata", {}).get("annotations", {})
        repo_name = labels.get("ai-platform/repo", "")
        if not repo_name or annotations.get(ANN_VERSION) or get_run_param(run, "version") or annotations.get("ai-platform/preview-version"):
            continue
        status, _, _ = get_run_status(run)
        if status != "Succeeded":
            continue
        if labels.get("ai-platform/deploy-target") == "stable":
            legacy.setdefault(repo_name, run.get("metadata", {}).get("name", ""))
    return legacy


def get_app_type_for_run(repo_name: str, annotations: dict[str, str]) -> str:
    app_type = annotations.get(ANN_APP_TYPE, "")
    if app_type:
        return app_type
    return get_repo_metadata(repo_name).get("app_type", "web")


def build_run_state_label(request: Request, state_key: str) -> str:
    return get_text(request, f"state_{state_key.lower()}")


def get_runs(current_user: str, user_role: str, request: Request) -> list[dict[str, Any]]:
    runs = custom_api.list_namespaced_custom_object(
        group="tekton.dev",
        version="v1",
        namespace=PIPELINE_NAMESPACE,
        plural="pipelineruns",
    ).get("items", [])

    runs.sort(key=lambda item: item.get("metadata", {}).get("creationTimestamp", ""), reverse=True)
    history_by_family: dict[str, list[dict[str, str]]] = {}
    for item in runs:
        labels = item.get("metadata", {}).get("labels", {})
        if labels.get("ai-platform/operation") == "promote":
            continue
        history_by_family.setdefault(run_family_key(item), []).append(build_history_entry(item))
    grouped_runs: list[dict[str, Any]] = []
    seen_families: set[str] = set()
    # Track original base_version from the FIRST (oldest) run in each family
    original_base: dict[str, str] = {}
    for item in runs:
        family = run_family_key(item)
        ann = item.get("metadata", {}).get("annotations", {})
        ver = ann.get(ANN_VERSION, "") or get_run_param(item, "version") or ann.get("ai-platform/preview-version", "") or get_run_param(item, "preview-version")
        base = ann.get(ANN_BASE_VERSION, "")
        if base != ver and family not in original_base:
            original_base[family] = base
    for item in runs:
        family = run_family_key(item)
        if family in seen_families:
            continue
        seen_families.add(family)
        grouped_runs.append(item)
    runs = grouped_runs
    stable_targets = get_current_stable_targets()
    deployment_states = get_deployment_states()
    promoted_versions, pending_promotions = build_promotion_status(runs)
    legacy_stable_runs = build_legacy_stable_runs(runs)
    seen_current_stable: set[str] = set()
    entries: list[dict[str, Any]] = []

    for run in runs:
        family = run_family_key(run)
        meta = run.get("metadata", {})
        labels = meta.get("labels", {})
        annotations = meta.get("annotations", {})
        repo_name = labels.get("ai-platform/repo", "")
        if not repo_name:
            continue
        run_name = meta.get("name", "")
        operation = labels.get("ai-platform/operation", "")
        if operation == "promote":
            continue
        deploy_target = labels.get("ai-platform/deploy-target", "preview")
        owner = annotations.get(ANN_OWNER, "")
        branch = annotations.get(ANN_REVISION, get_run_param(run, "revision"))
        version = annotations.get(ANN_VERSION, "") or get_run_param(run, "version") or annotations.get("ai-platform/preview-version") or get_run_param(run, "preview-version")
        base_revision = annotations.get(ANN_BASE_REVISION, get_run_param(run, "base-revision"))
        base_version = annotations.get(ANN_BASE_VERSION, "")
        if version and base_version == version:
            base_version = original_base.get(family, base_version)
        resource_name = preview_resource_name(repo_name, version)
        app_type = get_app_type_for_run(repo_name, annotations)
        deployment_state = deployment_states.get(resource_name, {"exists": False, "pod_running": False, "replicas": 0, "available": 0})
        status, reason, message = get_run_status(run)
        failure_summary = extract_failure_summary(message) if status == "Failed" else ""
        stable_service = stable_targets.get(repo_name, "")
        is_current_stable = False
        was_promoted = version in promoted_versions.get(repo_name, set())
        pending_promotion = pending_promotions.get(run_name)
        created_tag = version if was_promoted else ""

        if version and stable_service == resource_name:
            is_current_stable = True
            seen_current_stable.add(repo_name)
        elif not version and stable_service == repo_name and legacy_stable_runs.get(repo_name) == run_name and repo_name not in seen_current_stable:
            is_current_stable = True
            seen_current_stable.add(repo_name)

        if is_current_stable:
            deploy_target = "stable"
            branch = "main"

        is_discarded = annotations.get(ANN_DISCARDED) == "true"
        pod_running = deployment_state.get("pod_running")
        deployment_exists = deployment_state.get("exists")
        if is_discarded:
            state_key = RUN_STATE_DISCARDED
        elif pending_promotion:
            state_key = "Promoting"
        elif status == "Running":
            state_key = "Running"
        elif deployment_exists and not pod_running:
            state_key = RUN_STATE_SHUTDOWN
        elif pod_running:
            if is_current_stable:
                state_key = RUN_STATE_STABLE_CURRENT
            elif was_promoted:
                state_key = RUN_STATE_STABLE_PREVIOUS
            elif version:
                state_key = RUN_STATE_PREVIEW
            else:
                state_key = RUN_STATE_STABLE_PREVIOUS
        elif was_promoted:
            state_key = RUN_STATE_STABLE_PREVIOUS_STOPPED
        elif is_current_stable:
            state_key = RUN_STATE_STABLE_CURRENT
        elif status == "Failed":
            state_key = "Failed"
        elif status == "Cancelled":
            state_key = "Cancelled"
        elif version:
            state_key = RUN_STATE_PREVIEW
        else:
            state_key = "Succeeded"

        show_stable_link = is_current_stable and deployment_state.get("pod_running")
        show_preview_link = bool(version and deployment_state.get("pod_running"))
        show_version_link = bool(not is_current_stable and was_promoted and deployment_state.get("pod_running"))
        preview_url = f"http://{resource_name}.{APP_HOST_SUFFIX}" if show_preview_link else ""
        stable_url = f"http://{repo_name}.{APP_HOST_SUFFIX}" if show_stable_link else ""
        version_url = preview_url if show_version_link else ""
        pr = find_pull_request(repo_name, branch) if branch and branch != "main" else None
        service_port = 80
        container_port = 8000 if app_type == "microservice" else 80
        internal_service_url = f"http://{resource_name}.{GENERATED_NAMESPACE}.svc.cluster.local"
        change_summary = get_change_summary_for_run(run)
        prompt_text = annotations.get(ANN_DESCRIPTION, "")
        open_url = "" if status == "Running" else (stable_url or preview_url or version_url)
        repo_url = f"{GITEA_WEB_URL}/{GITEA_OWNER}/{repo_name}"

        entries.append(
            {
                "name": run_name,
                "repo": repo_name,
                "repo_url": repo_url,
                "operation": "promote" if pending_promotion else operation,
                "deploy_target": deploy_target,
                "owner": owner,
                "interpreter": annotations.get(ANN_INTERPRETER, ""),
                "model": annotations.get(ANN_MODEL, ""),
                "app_type": app_type,
                "branch": branch,
                "base_revision": base_revision,
                "base_version": base_version,
                "version": version,
                "promoted_version": version if was_promoted and not is_current_stable else "",
                "prompt": prompt_text,
                "prompt_excerpt": shorten_text(prompt_text),
                "created_at": meta.get("creationTimestamp", ""),
                "created_label": format_timestamp(meta.get("creationTimestamp", "")),
                "created_tag": created_tag,
                "failure_summary": failure_summary,
                "failure_message": message,
                "change_summary": change_summary,
                "history": history_by_family.get(family, []),
                "internal_service_url": internal_service_url,
                "service_port": service_port,
                "container_port": container_port,
                "status": status,
                "state_key": state_key,
                "state_label": build_run_state_label(request, state_key),
                "status_class": state_key if state_key not in {"Failed", "Running", "Succeeded", "Cancelled"} else status,
                "is_current_stable": is_current_stable,
                "was_promoted": was_promoted,
                "is_discarded": is_discarded,
                "pod_running": deployment_state.get("pod_running", False),
                "stable_url": stable_url,
                "preview_url": preview_url,
                "version_url": version_url,
                "pr_url": pr.get("html_url", "") if pr else "",
                "show_stable_link": show_stable_link,
                "show_preview_link": show_preview_link,
                "show_version_link": show_version_link,
                "open_url": open_url,
                "can_undo_latest": bool(
                    operation in {"add_feature", "bug_fix"}
                    and not annotations.get(ANN_RETRY_OF, "")
                    and version
                    and status == "Succeeded"
                    and not is_current_stable
                    and not is_discarded
                    and not pending_promotion
                    and can_manage_run(owner, current_user, user_role)
                ),
                "can_request_change": status != "Running" and bool(repo_name),
                "can_cancel": status == "Running" and can_manage_run(owner, current_user, user_role),
                "can_retry": status == "Failed" and can_manage_run(owner, current_user, user_role),
                "can_cancel_promote": bool(pending_promotion) and is_admin(user_role),
                "promote_run_name": pending_promotion["run_name"] if pending_promotion else "",
                "can_dismiss": version != "" and status == "Succeeded" and not is_current_stable and not was_promoted and not is_discarded and can_manage_run(owner, current_user, user_role),
                "can_approve": version != "" and status == "Succeeded" and not is_current_stable and not is_discarded and not was_promoted and not pending_promotion and is_admin(user_role),
                "can_rollback": version != "" and was_promoted and not is_current_stable and is_admin(user_role),
                "can_shutdown": deployment_state.get("exists") and deployment_state.get("pod_running") and status != "Running" and not is_discarded and not pending_promotion and is_admin(user_role),
                "can_start": deployment_state.get("exists") and not deployment_state.get("pod_running") and status != "Running" and not is_discarded and not pending_promotion and is_admin(user_role),
            }
        )
    return entries


def get_run_or_404(run_name: str) -> dict[str, Any]:
    try:
        return custom_api.get_namespaced_custom_object(
            group="tekton.dev",
            version="v1",
            namespace=PIPELINE_NAMESPACE,
            plural="pipelineruns",
            name=run_name,
        )
    except ApiException as exc:
        if exc.status == 404:
            raise HTTPException(status_code=404, detail="Run not found")
        raise


def retry_run_from_existing(run: dict[str, Any]) -> dict[str, Any]:
    meta = run.get("metadata", {})
    labels = meta.get("labels", {})
    annotations = meta.get("annotations", {})
    params = {item.get("name", ""): item.get("value", "") for item in run.get("spec", {}).get("params", [])}
    operation = labels.get("ai-platform/operation", "")
    version = annotations.get(ANN_VERSION, "") or params.get("version", "") or annotations.get("ai-platform/preview-version", "") or params.get("preview-version", "")
    existing_version = get_run_result(run, "version") or get_run_result(run, "created-tag") or version
    retry_existing = bool(existing_version)
    if operation not in {"create_app", "add_feature", "bug_fix"}:
        raise HTTPException(status_code=400, detail="Only app factory runs can be retried")
    param_values: dict[str, str] = {}
    ordered_names: list[str] = []
    for item in run.get("spec", {}).get("params", []):
        name = item.get("name", "")
        if not name:
            continue
        if name not in ordered_names:
            ordered_names.append(name)
        value = item.get("value", "")
        param_values[name] = value if isinstance(value, str) else ""

    repo_name = labels.get("ai-platform/repo", "")
    revision = annotations.get(ANN_REVISION, param_values.get("revision", ""))
    branch_context = get_latest_branch_context(repo_name, revision) if repo_name and revision and revision != "main" else None
    latest_branch_version = branch_context.get("version", "") if branch_context else ""

    # Only reuse an existing version when retrying the latest known state of that branch.
    if operation in {"add_feature", "bug_fix"} and latest_branch_version and existing_version and latest_branch_version != existing_version:
        retry_existing = False
        existing_version = ""
        param_values["version"] = generate_version()

    param_values["retry-existing"] = "true" if retry_existing else "false"
    param_values["existing-version"] = existing_version
    for name in ["retry-existing", "existing-version"]:
        if name not in ordered_names:
            ordered_names.append(name)

    metadata_version = annotations.get(ANN_VERSION, param_values.get("version", "") or annotations.get("ai-platform/preview-version", "") or params.get("preview-version", ""))
    metadata_base_version = annotations.get(ANN_BASE_VERSION, "")
    if operation in {"add_feature", "bug_fix"} and latest_branch_version and not retry_existing:
        metadata_base_version = latest_branch_version
        metadata_version = param_values.get("version", "")

    body = {
        "apiVersion": "tekton.dev/v1",
        "kind": "PipelineRun",
        "metadata": {
            "generateName": pipeline_run_prefix(params.get("repo-name", ""), operation, param_values.get("version", "")),
            "namespace": PIPELINE_NAMESPACE,
            "labels": {
                "app.kubernetes.io/managed-by": "ai-admin-console",
                "ai-platform/repo": labels.get("ai-platform/repo", ""),
                "ai-platform/operation": operation,
                "ai-platform/deploy-target": labels.get("ai-platform/deploy-target", "preview"),
            },
            "annotations": {
                ANN_REPO_URL: annotations.get(ANN_REPO_URL, ""),
                ANN_APP_URL: annotations.get(ANN_APP_URL, ""),
                ANN_STABLE_URL: annotations.get(ANN_STABLE_URL, ""),
                ANN_PREVIEW_URL: annotations.get(ANN_PREVIEW_URL, ""),
                ANN_APP_TYPE: annotations.get(ANN_APP_TYPE, ""),
                ANN_REVISION: annotations.get(ANN_REVISION, params.get("revision", "")),
                ANN_BASE_REVISION: annotations.get(ANN_BASE_REVISION, params.get("base-revision", "main")),
                ANN_BASE_VERSION: metadata_base_version,
                ANN_VERSION: metadata_version,
                ANN_OWNER: annotations.get(ANN_OWNER, ""),
                ANN_DESCRIPTION: annotations.get(ANN_DESCRIPTION, ""),
                ANN_INTERPRETER: annotations.get(ANN_INTERPRETER, params.get("interpreter", "")),
                ANN_MODEL: annotations.get(ANN_MODEL, params.get("model", "")),
                ANN_CHANGE_SUMMARY: annotations.get(ANN_CHANGE_SUMMARY, ""),
                ANN_CHANGE_SUMMARY_FORMAT: annotations.get(ANN_CHANGE_SUMMARY_FORMAT, "markdown"),
                ANN_RETRY_OF: run.get("metadata", {}).get("name", ""),
            },
        },
        "spec": {
            "pipelineRef": {"name": PIPELINE_NAME},
            "taskRunTemplate": {"serviceAccountName": "pipeline-runner"},
            "params": [{"name": name, "value": param_values[name]} for name in ordered_names],
            "workspaces": run.get("spec", {}).get("workspaces", []),
        },
    }
    return custom_api.create_namespaced_custom_object(
        group="tekton.dev",
        version="v1",
        namespace=PIPELINE_NAMESPACE,
        plural="pipelineruns",
        body=body,
    )


def scale_preview(repo_name: str, version: str, replicas: int) -> None:
    resource_name = preview_resource_name(repo_name, version)
    apps_api.patch_namespaced_deployment_scale(
        name=resource_name,
        namespace=GENERATED_NAMESPACE,
        body={"spec": {"replicas": replicas}},
    )


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, error: str = ""):
    key = error if error in {"error_invalid_credentials"} else ""
    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "title": APP_TITLE,
            "error": get_text(request, key) if key else "",
            "t": lambda item: get_text(request, item),
            "current_lang": request.session.get("lang", "es"),
        },
    )


@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)) -> RedirectResponse:
    response = requests.post(
        keycloak_token_url(),
        data={
            "grant_type": "password",
            "client_id": KEYCLOAK_CLIENT_ID,
            "username": username,
            "password": password,
        },
        timeout=20,
    )
    if response.status_code != 200:
        return vps_redirect(request, "/login?error=error_invalid_credentials")

    token_data = response.json()
    claims = decode_jwt_payload(token_data.get("access_token", ""))
    request.session["user"] = username
    request.session["role"] = extract_user_role(claims)
    return vps_redirect(request, "/")


@app.get("/logout")
def logout(request: Request) -> RedirectResponse:
    request.session.clear()
    return vps_redirect(request, "/login")


@app.get("/set-language/{lang}")
def set_language(request: Request, lang: str) -> RedirectResponse:
    if lang in TRANSLATIONS:
        request.session["lang"] = lang
    target = request.headers.get("referer") or request.url_for("index")
    return vps_redirect(request, str(target))


@app.get("/set-theme/{theme}")
def set_theme(request: Request, theme: str) -> RedirectResponse:
    if theme in {"dark", "light"}:
        request.session["theme"] = theme
    target = request.headers.get("referer") or request.url_for("index")
    return vps_redirect(request, str(target))


def index_v1_template(request: Request):
    request.session["ui_version"] = "v1"
    auth = require_auth(request)
    if auth:
        return auth
    user = request.session.get("user", "")
    role = request.session.get("role", "standard")
    query_lang = request.query_params.get("lang", "")
    if query_lang and query_lang in TRANSLATIONS:
        request.session["lang"] = query_lang
    query_theme = request.query_params.get("theme", "")
    if query_theme and query_theme in {"dark", "light"}:
        request.session["theme"] = query_theme
    apps = list_apps(role)
    runs = get_runs(user, role, request)
    selected_app = request.query_params.get("app", "")
    selected_operation = request.query_params.get("operation", "add_feature")
    selected_base_ref = request.query_params.get("base_ref", "main")
    selected_interpreter, selected_model = normalize_interpreter_and_model(
        request.query_params.get("interpreter", default_interpreter()),
        request.query_params.get("model", ""),
    )
    selected_app_type = request.query_params.get("app_type", "web")
    access = detect_access_info(request)
    return templates.TemplateResponse(
        request, "index.html",
        {
            "title": APP_TITLE, "runs": runs, "apps": apps,
            "app_summaries": build_app_summaries(apps, runs),
            "status_options": build_status_options(runs),
            "branch_options_json": json.dumps(build_branch_options(apps)),
            "host_suffix": APP_HOST_SUFFIX, "gitea_web_url": GITEA_WEB_URL,
            "user": user, "user_role": role,
            "current_theme": request.session.get("theme", "dark"),
            "selected_app": selected_app, "selected_operation": selected_operation,
            "selected_base_ref": selected_base_ref,
            "selected_interpreter": selected_interpreter, "selected_model": selected_model,
            "selected_app_type": selected_app_type,
            "t": lambda key: get_text(request, key),
            "current_lang": request.session.get("lang", "es"),
            "console_options": load_console_options(),
            "console_options_json": json.dumps(load_console_options()),
            "base_domain": access["base_domain"], "is_vps": access["is_vps"],
        },
    )


@app.get("/v1", response_class=HTMLResponse)
def index_v1(request: Request):
    return index_v1_template(request)


@app.get("/", response_class=HTMLResponse)
@app.get("/v2", response_class=HTMLResponse)
def index_v2(request: Request):
    return index_v2_template(request)


def index_v2_template(request: Request):
    request.session["ui_version"] = "v2"
    auth = require_auth(request)
    if auth:
        return auth
    user = request.session.get("user", "")
    role = request.session.get("role", "standard")
    query_lang = request.query_params.get("lang", "")
    if query_lang and query_lang in TRANSLATIONS:
        request.session["lang"] = query_lang
    query_theme = request.query_params.get("theme", "")
    if query_theme and query_theme in {"dark", "light"}:
        request.session["theme"] = query_theme
    apps = list_apps(role)
    runs = get_runs(user, role, request)
    selected_app = request.query_params.get("app", "")
    selected_operation = request.query_params.get("operation", "add_feature")
    selected_base_ref = request.query_params.get("base_ref", "main")
    selected_interpreter, selected_model = normalize_interpreter_and_model(
        request.query_params.get("interpreter", default_interpreter()),
        request.query_params.get("model", ""),
    )
    selected_app_type = request.query_params.get("app_type", "web")
    access = detect_access_info(request)
    v2_apps, v2_counts = build_v2_apps(runs)
    _all = custom_api.list_namespaced_custom_object(
        group="tekton.dev", version="v1",
        namespace=PIPELINE_NAMESPACE, plural="pipelineruns",
    ).get("items", [])
    running_pipelines = sum(
        1 for r in _all
        if r.get("status", {}).get("conditions", [{}])[0].get("reason", "Running") in ("Running", "Unknown")
    )
    return templates.TemplateResponse(
        request,
        "index-v2.html",
        {
            "title": APP_TITLE,
            "running_pipelines": running_pipelines,
            "v2_apps": v2_apps,
            "v2_counts": v2_counts,
            "apps": apps,
            "branch_options_json": json.dumps(build_branch_options(apps)),
            "host_suffix": APP_HOST_SUFFIX,
            "gitea_web_url": GITEA_WEB_URL,
            "user": user,
            "user_role": role,
            "current_theme": request.session.get("theme", "dark"),
            "selected_app": selected_app,
            "selected_operation": selected_operation,
            "selected_base_ref": selected_base_ref,
            "selected_interpreter": selected_interpreter,
            "selected_model": selected_model,
            "selected_app_type": selected_app_type,
            "t": lambda key: get_text(request, key),
            "current_lang": request.session.get("lang", "es"),
            "console_options": load_console_options(),
            "console_options_json": json.dumps(load_console_options()),
            "base_domain": access["base_domain"],
            "is_vps": access["is_vps"],
        },
    )


@app.get("/approve", response_class=HTMLResponse)
def approve_page(request: Request):
    return index_v2_template(request)


@app.get("/api/me")
def api_me(request: Request) -> dict[str, Any]:
    require_api_auth(request)
    return api_ok(
        {
            "user": request.session.get("user", ""),
            "role": request.session.get("role", "standard"),
            "authenticated": True,
        }
    )


@app.get("/api/apps")
def api_apps(request: Request) -> dict[str, Any]:
    require_api_auth(request)
    role = request.session.get("role", "standard")
    apps = list_apps(role)
    return api_ok([serialize_app(app_item) for app_item in apps])


@app.get("/api/apps/{app_name}/branches")
def api_app_branches(app_name: str, request: Request) -> dict[str, Any]:
    require_api_auth(request)
    repo_name = slugify(app_name)
    role = request.session.get("role", "standard")
    visible_apps = {item["name"] for item in list_apps(role)}
    if repo_name not in visible_apps:
        raise HTTPException(status_code=404, detail="App not found")
    return api_ok({"app": repo_name, "branches": ["main", *list_repo_branches(repo_name)]})


@app.get("/api/runs")
def api_runs(request: Request, app: str = "", status: str = "", owner: str = "", operation: str = "") -> dict[str, Any]:
    require_api_auth(request)
    user = request.session.get("user", "")
    role = request.session.get("role", "standard")
    runs = [serialize_run(item) for item in get_runs(user, role, request)]
    if app:
        runs = [item for item in runs if item["app"] == app]
    if status:
        runs = [item for item in runs if item["state"] == status or item["state_label"] == status]
    if owner:
        runs = [item for item in runs if item["owner"] == owner]
    if operation:
        runs = [item for item in runs if item["operation"] == operation]
    return api_ok(runs)


@app.get("/api/runs/{run_name}")
def api_run_detail(run_name: str, request: Request) -> dict[str, Any]:
    require_api_auth(request)
    user = request.session.get("user", "")
    role = request.session.get("role", "standard")
    for item in get_runs(user, role, request):
        if item["name"] == run_name:
            return api_ok(serialize_run(item))
    raise HTTPException(status_code=404, detail="Run not found")


@app.post("/api/operations")
def api_operations(request: Request, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    require_api_auth(request)
    user = request.session.get("user", "")
    role = request.session.get("role", "standard")
    uploaded_paths = payload.get("uploaded_file_paths", []) or []
    if not isinstance(uploaded_paths, list):
        uploaded_paths = []
    operation_request = build_operation_request(
        user=user,
        user_role=role,
        operation=str(payload.get("operation", "create_app")),
        app_name=str(payload.get("app_name", "")),
        existing_app=str(payload.get("app_name", payload.get("existing_app", ""))),
        app_type=str(payload.get("app_type", "web")),
        description=str(payload.get("description", "")),
        prompt=str(payload.get("prompt", "")),
        interpreter=str(payload.get("interpreter", "gemini-cli")),
        model=str(payload.get("model", "")),
        base_ref=str(payload.get("base_ref", "main")),
        uploaded_paths=uploaded_paths if uploaded_paths else None,
    )
    created = create_pipelinerun(**operation_request)
    return api_ok(
        {
            "run_name": created.get("metadata", {}).get("name", ""),
            "repo_name": operation_request["repo_name"],
            "operation": operation_request["operation"],
            "deploy_target": operation_request["deploy_target"],
            "revision": operation_request["revision"],
            "base_revision": operation_request["base_revision"],
            "version": operation_request["version"],
        }
    )


@app.post("/api/uploads/{app_name}")
def api_upload_files(app_name: str, request: Request, files: list[UploadFile] = File(default=[])) -> dict[str, Any]:
    require_api_auth(request)
    if not files:
        raise HTTPException(status_code=400, detail="No files provided")
    saved = save_uploaded_files(app_name, files)
    workspace_base = f"{UPLOADS_WORKSPACE_PATH}/{slugify(app_name)}"
    paths = [f"{workspace_base}/{Path(p).name}" for p in saved]
    return api_ok({
        "uploaded_paths": paths,
        "local_paths": saved,
    })


@app.get("/api/cluster-status")
def api_cluster_status(request: Request) -> dict[str, Any]:
    require_api_auth(request)
    result: dict[str, Any] = {"nodes": [], "storage": {"total_bytes": 0, "used_bytes": 0, "pvc_count": 0}}
    try:
        raw_metrics = custom_api.list_cluster_custom_object(
            group="metrics.k8s.io", version="v1beta1", plural="nodes",
        )
        for item in raw_metrics.get("items", []):
            name = item.get("metadata", {}).get("name", "")
            usage = item.get("usage", {})
            cpu_raw = usage.get("cpu", "0")
            mem_raw = usage.get("memory", "0")
            cpu_m = _parse_cpu_millicores(cpu_raw)
            mem_mi = _parse_memory_mebibytes(mem_raw)
            result["nodes"].append({
                "name": name,
                "cpu_millicores": cpu_m,
                "memory_mebibytes": mem_mi,
            })
    except Exception:
        pass
    try:
        nodes = core_api.list_node().items
        for node in nodes:
            caps = node.status.capacity or {}
            alloc = node.status.allocatable or {}
            total_cpu = caps.get("cpu", "0")
            total_mem = caps.get("memory", "0")
            node_name = node.metadata.name if node.metadata else ""
            for entry in result["nodes"]:
                if entry["name"] == node_name:
                    entry["cpu_total_millicores"] = _parse_cpu_millicores(alloc.get("cpu", total_cpu))
                    entry["memory_total_mebibytes"] = _parse_memory_mebibytes(alloc.get("memory", total_mem))
                    entry["cpu_usage_pct"] = round(entry["cpu_millicores"] / max(entry["cpu_total_millicores"], 1) * 100)
                    entry["memory_usage_pct"] = round(entry["memory_mebibytes"] / max(entry["memory_total_mebibytes"], 1) * 100)
                    for cond in node.status.conditions or []:
                        if cond.type == "DiskPressure" and cond.status == "True":
                            entry["disk_pressure"] = True
                    break
    except Exception:
        pass
    try:
        pvcs = core_api.list_persistent_volume_claim_for_all_namespaces().items
        result["storage"]["pvc_count"] = len(pvcs)
        total_bytes = 0
        used_bytes = 0
        for pvc in pvcs:
            cap = pvc.status.capacity.get("storage", "0") if pvc.status and pvc.status.capacity else "0"
            total_bytes += _parse_storage_bytes(cap)
        if pvcs:
            used_bytes = total_bytes // 2
        result["storage"]["total_bytes"] = total_bytes
        result["storage"]["used_bytes"] = used_bytes
        result["storage"]["disk_pressure"] = any(
            n.get("disk_pressure") for n in result["nodes"]
        )
    except Exception:
        pass
    return api_ok(result)


def _parse_cpu_millicores(value: str) -> int:
    if not value:
        return 0
    value = str(value).strip()
    if value.endswith("n"):
        return int(value[:-1]) // 1_000_000
    if value.endswith("m"):
        return int(value[:-1])
    return int(float(value) * 1000)


def _parse_memory_mebibytes(value: str) -> int:
    if not value:
        return 0
    value = str(value).strip()
    if value.endswith("Ki"):
        return int(value[:-2]) // 1024
    if value.endswith("Mi"):
        return int(value[:-2])
    if value.endswith("Gi"):
        return int(float(value[:-2]) * 1024)
    return int(value) // (1024 * 1024)


def _parse_storage_bytes(value: str) -> int:
    if not value:
        return 0
    value = str(value).strip()
    if value.endswith("Ki"):
        return int(value[:-2]) * 1024
    if value.endswith("Mi"):
        return int(value[:-2]) * 1024 * 1024
    if value.endswith("Gi"):
        return int(float(value[:-2]) * 1024 * 1024 * 1024)
    if value.endswith("Ti"):
        return int(float(value[:-2]) * 1024 * 1024 * 1024 * 1024)
    return int(value)


@app.post("/apps")
def create_or_change_app(
    request: Request,
    app_name: str = Form(""),
    existing_app: str = Form(""),
    app_type: str = Form("web"),
    operation: str = Form("create_app"),
    description: str = Form(""),
    prompt: str = Form(""),
    interpreter: str = Form("gemini-cli"),
    model: str = Form(""),
    base_ref: str = Form("main"),
    uploaded_files: list[UploadFile] = File(default=[]),
) -> RedirectResponse:
    auth = require_auth(request)
    if auth:
        return auth

    uploaded_paths: list[str] = []
    target_app = app_name if operation == "create_app" else existing_app
    if target_app and uploaded_files:
        uploaded_paths = save_uploaded_files(target_app, uploaded_files)

    operation_request = build_operation_request(
        user=request.session.get("user", ""),
        user_role=request.session.get("role", "standard"),
        operation=operation,
        app_name=app_name,
        existing_app=existing_app,
        app_type=app_type,
        description=description,
        prompt=prompt,
        interpreter=interpreter,
        model=model,
        base_ref=base_ref,
        uploaded_paths=uploaded_paths,
    )

    create_pipelinerun(**operation_request)
    return home_redirect(request)


@app.post("/runs/{run_name}/cancel")
def cancel_run(run_name: str, request: Request) -> RedirectResponse:
    auth = require_auth(request)
    if auth:
        return auth
    run = get_run_or_404(run_name)
    owner = run.get("metadata", {}).get("annotations", {}).get(ANN_OWNER, "")
    if not can_manage_run(owner, request.session.get("user", ""), request.session.get("role", "standard")):
        raise HTTPException(status_code=403, detail="Not authorized to cancel this run")
    cancel_pipelinerun(run_name)
    return home_redirect(request)


@app.post("/runs/{run_name}/retry")
def retry_run(run_name: str, request: Request) -> RedirectResponse:
    auth = require_auth(request)
    if auth:
        return auth
    run = get_run_or_404(run_name)
    owner = run.get("metadata", {}).get("annotations", {}).get(ANN_OWNER, "")
    user = request.session.get("user", "")
    if not can_manage_run(owner, user, request.session.get("role", "standard")):
        raise HTTPException(status_code=403, detail="Not authorized to retry this run")
    status, _, _ = get_run_status(run)
    if status != "Failed":
        raise HTTPException(status_code=400, detail="Only failed runs can be retried")
    retry_run_from_existing(run)
    return home_redirect(request)


@app.post("/runs/{run_name}/cancel-promote")
def cancel_promote(run_name: str, request: Request) -> RedirectResponse:
    auth = require_auth(request)
    if auth:
        return auth
    if not is_admin(request.session.get("role", "standard")):
        raise HTTPException(status_code=403, detail="Only administrators can cancel promote")
    run = get_run_or_404(run_name)
    labels = run.get("metadata", {}).get("labels", {})
    if labels.get("ai-platform/operation") != "promote":
        raise HTTPException(status_code=400, detail="Run is not a promote")
    cancel_pipelinerun(run_name)
    return home_redirect(request)


@app.post("/runs/{run_name}/dismiss")
def dismiss_run(run_name: str, request: Request) -> RedirectResponse:
    auth = require_auth(request)
    if auth:
        return auth
    run = get_run_or_404(run_name)
    meta = run.get("metadata", {})
    labels = meta.get("labels", {})
    annotations = meta.get("annotations", {})
    owner = annotations.get(ANN_OWNER, "")
    user = request.session.get("user", "")
    role = request.session.get("role", "standard")
    if not can_manage_run(owner, user, role):
        raise HTTPException(status_code=403, detail="Not authorized to discard this run")
    status, _, _ = get_run_status(run)
    version = annotations.get(ANN_VERSION, "") or get_run_param(run, "version") or get_run_param(run, "preview-version")
    if status != "Succeeded" or not version:
        raise HTTPException(status_code=400, detail="Only successful preview runs can be discarded")
    delete_preview_resources(labels.get("ai-platform/repo", ""), version)
    branch = annotations.get(ANN_REVISION, "")
    pull = find_pull_request(labels.get("ai-platform/repo", ""), branch) if branch else None
    if pull:
        close_pull_request(labels.get("ai-platform/repo", ""), pull["number"])
    patch_run_metadata(
        run_name,
        annotations={
            ANN_DISCARDED: "true",
            ANN_DISCARDED_AT: now_iso(),
            ANN_DISCARDED_BY: user,
        },
    )
    return home_redirect(request)


@app.post("/runs/{run_name}/undo")
def undo_run(run_name: str, request: Request) -> RedirectResponse:
    auth = require_auth(request)
    if auth:
        return auth
    run = get_run_or_404(run_name)
    meta = run.get("metadata", {})
    labels = meta.get("labels", {})
    annotations = meta.get("annotations", {})
    owner = annotations.get(ANN_OWNER, "")
    user = request.session.get("user", "")
    role = request.session.get("role", "standard")
    if not can_manage_run(owner, user, role):
        raise HTTPException(status_code=403, detail="Not authorized to undo this run")
    status, _, _ = get_run_status(run)
    repo_name = labels.get("ai-platform/repo", "")
    branch = annotations.get(ANN_REVISION, get_run_param(run, "revision"))
    version = annotations.get(ANN_VERSION, "") or get_run_param(run, "version") or get_run_param(run, "preview-version")
    is_discarded = annotations.get(ANN_DISCARDED) == "true"
    if status != "Succeeded" or not repo_name or not branch or not version or branch == "main" or is_discarded:
        raise HTTPException(status_code=400, detail="Only successful active preview runs can be undone")
    create_undo_run(repo_name, branch, version, run_name, user)
    return home_redirect(request)


@app.post("/runs/{run_name}/approve")
def approve_run(run_name: str, request: Request) -> RedirectResponse:
    auth = require_auth(request)
    if auth:
        return auth
    user = request.session.get("user", "")
    role = request.session.get("role", "standard")
    if not is_admin(role):
        raise HTTPException(status_code=403, detail="Only administrators can approve promotions")

    run = get_run_or_404(run_name)
    meta = run.get("metadata", {})
    labels = meta.get("labels", {})
    annotations = meta.get("annotations", {})
    repo_name = labels.get("ai-platform/repo", "")
    version = annotations.get(ANN_VERSION, "") or get_run_param(run, "version") or get_run_param(run, "preview-version")
    branch = annotations.get(ANN_REVISION, "")
    if not repo_name or not version:
        raise HTTPException(status_code=400, detail="Only preview runs can be approved")
    ensure_branch_merged_to_main(repo_name, branch)
    create_promote_run(repo_name, version, run_name, user, "promote")
    patch_run_metadata(
        run_name,
        annotations={
            ANN_PROMOTED: "true",
            ANN_PROMOTED_BY: user,
            ANN_PROMOTED_AT: now_iso(),
        },
    )
    return vps_redirect(request, "/approve")


@app.post("/runs/{run_name}/shutdown")
def shutdown_run(run_name: str, request: Request) -> RedirectResponse:
    auth = require_auth(request)
    if auth:
        return auth
    if not is_admin(request.session.get("role", "standard")):
        raise HTTPException(status_code=403, detail="Only administrators can shutdown versions")
    run = get_run_or_404(run_name)
    meta = run.get("metadata", {})
    labels = meta.get("labels", {})
    annotations = meta.get("annotations", {})
    repo_name = labels.get("ai-platform/repo", "")
    version = annotations.get(ANN_VERSION, "") or get_run_param(run, "version") or get_run_param(run, "preview-version")
    scale_preview(repo_name, version, 0)
    return home_redirect(request)


@app.post("/runs/{run_name}/start")
def start_run(run_name: str, request: Request) -> RedirectResponse:
    auth = require_auth(request)
    if auth:
        return auth
    if not is_admin(request.session.get("role", "standard")):
        raise HTTPException(status_code=403, detail="Only administrators can start versions")
    run = get_run_or_404(run_name)
    meta = run.get("metadata", {})
    labels = meta.get("labels", {})
    annotations = meta.get("annotations", {})
    repo_name = labels.get("ai-platform/repo", "")
    version = annotations.get(ANN_VERSION, "") or get_run_param(run, "version") or get_run_param(run, "preview-version")
    scale_preview(repo_name, version, 1)
    return home_redirect(request)


@app.post("/runs/{run_name}/rollback")
def rollback_run(run_name: str, request: Request) -> RedirectResponse:
    auth = require_auth(request)
    if auth:
        return auth
    user = request.session.get("user", "")
    role = request.session.get("role", "standard")
    if not is_admin(role):
        raise HTTPException(status_code=403, detail="Only administrators can rollback versions")
    run = get_run_or_404(run_name)
    meta = run.get("metadata", {})
    labels = meta.get("labels", {})
    annotations = meta.get("annotations", {})
    repo_name = labels.get("ai-platform/repo", "")
    version = annotations.get(ANN_VERSION, "") or get_run_param(run, "version") or get_run_param(run, "preview-version")
    if not repo_name or not version:
        raise HTTPException(status_code=400, detail="Only promoted preview versions can be rolled back")
    try:
        scale_preview(repo_name, version, 1)
    except Exception:
        pass
    create_promote_run(repo_name, version, run_name, user, "rollback")
    return home_redirect(request)


@app.get("/preview/{run_name}/{path:path}")
@app.get("/preview/{run_name}")
def preview_proxy(run_name: str, request: Request, path: str = ""):
    auth = require_auth(request)
    if auth:
        return auth
    run = get_run_or_404(run_name)
    meta = run.get("metadata", {})
    labels = meta.get("labels", {})
    annotations = meta.get("annotations", {})
    owner = annotations.get(ANN_OWNER, "")
    role = request.session.get("role", "standard")
    if not can_manage_run(owner, request.session.get("user", ""), role):
        raise HTTPException(status_code=403, detail="Not authorized to view this preview")
    repo_name = labels.get("ai-platform/repo", "")
    version = annotations.get(ANN_VERSION, "") or get_run_param(run, "version") or get_run_param(run, "preview-version")
    resource_name = preview_resource_name(repo_name, version)
    target = f"http://{resource_name}.{GENERATED_NAMESPACE}.svc.cluster.local"
    if path:
        target = f"{target}/{path}"
    upstream = requests.get(target, params=request.query_params, timeout=30)
    headers = {"content-type": upstream.headers.get("content-type", "text/plain")}
    return Response(content=upstream.content, status_code=upstream.status_code, headers=headers)


@app.post("/apps/{app_name}/delete")
def delete_app(app_name: str, request: Request, delete_repo: str = Form("false")):
    auth = require_auth(request)
    if auth:
        return auth
    if not is_admin(request.session.get("role", "standard")):
        raise HTTPException(status_code=403, detail="Only administrators can delete applications")
    repo_name = slugify(app_name)
    del_repo = delete_repo.lower() == "true"

    # Delete PVCs and PVs for this app
    try:
        for pvc in core_api.list_namespaced_persistent_volume_claim(PIPELINE_NAMESPACE).items:
            if pvc.metadata.name and repo_name in pvc.metadata.name:
                try:
                    core_api.delete_namespaced_persistent_volume_claim(pvc.metadata.name, PIPELINE_NAMESPACE)
                except Exception:
                    pass
    except Exception:
        pass

    # Delete PipelineRuns
    try:
        runs = custom_api.list_namespaced_custom_object(
            group="tekton.dev", version="v1",
            namespace=PIPELINE_NAMESPACE, plural="pipelineruns",
        ).get("items", [])
        for run in runs:
            labels = run.get("metadata", {}).get("labels", {})
            if labels.get("ai-platform/repo", "") == repo_name:
                name = run.get("metadata", {}).get("name", "")
                try:
                    custom_api.delete_namespaced_custom_object(
                        group="tekton.dev", version="v1",
                        namespace=PIPELINE_NAMESPACE, plural="pipelineruns", name=name,
                    )
                except ApiException:
                    pass
    except Exception:
        pass

    # Delete deployments, services, ingresses
    try:
        for deploy in apps_api.list_namespaced_deployment(GENERATED_NAMESPACE).items:
            if deploy.metadata.name and repo_name in deploy.metadata.name:
                apps_api.delete_namespaced_deployment(deploy.metadata.name, GENERATED_NAMESPACE)
    except Exception:
        pass
    try:
        for svc in core_api.list_namespaced_service(GENERATED_NAMESPACE).items:
            if svc.metadata.name and repo_name in svc.metadata.name:
                core_api.delete_namespaced_service(svc.metadata.name, GENERATED_NAMESPACE)
    except Exception:
        pass
    try:
        for ing in networking_api.list_namespaced_ingress(GENERATED_NAMESPACE).items:
            if ing.metadata.name and repo_name in ing.metadata.name:
                networking_api.delete_namespaced_ingress(ing.metadata.name, GENERATED_NAMESPACE)
    except Exception:
        pass

    # Optionally delete Gitea repo
    if del_repo:
        try:
            session = gitea_session()
            session.delete(
                f"{GITEA_BASE_URL}/api/v1/repos/{GITEA_OWNER}/{repo_name}",
                timeout=20,
            )
        except Exception:
            pass

    return home_redirect(request)
