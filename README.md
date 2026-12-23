# RedTeam Plan

App ligera **reciclada de [RedTeam Forge](https://github.com/RafaDiazRios/redteam-forge)** (mismo stack: FastAPI + React/Tailwind) que reduce la plataforma a lo esencial: **crear un plan de pruebas red team, generar sus artefactos y ejecutarlo todo sin fricción**.

## Flujo

1. **Plan** — introduces nombre, objetivo, alcance, metodología (PTES, OSSTMM, OWASP WSTG, Custom), profundidad (quick / standard / full) y **perfil** (Normal / **Sigiloso, low & slow**). La app diseña el plan por fases: Reconocimiento → Escaneo y Enumeración → Explotación (verificación) → Post-Explotación / Reporting.
2. **Artefactos** — cada prueba que necesita tooling propio recibe un script Python (solo stdlib, sin dependencias) generado en `artifacts/plan_<id>/`: cabeceras HTTP, port scanner, banner grabbing, dir buster, análisis TLS/SSL, sondeo de errores SQL e informe final. Con clave de IA, los tipos desconocidos (o "Regenerar" en una prueba) se generan con Claude, con caída automática a plantilla.
3. **Ejecución seamless** — un solo botón (`Ejecutar todo`) lanza todas las pruebas en orden, en segundo plano: la UI hace polling y muestra estado por prueba (pendiente / ejecutando / PASÓ / FALLÓ), duración, salida y resultados estructurados. Al terminar, `final_report` deja un **informe HTML** en `results/plan_<id>/informe.html` (visible desde el detalle del plan).
4. **Resultados + Companion** — página *Resultados* con todo lo que encontraron los artefactos (salida, JSON, errores, hallazgos consolidados y exportación) y un **Companion** que analiza los resultados y hace estrategia contigo: *briefing* inicial (estado, hallazgos, prioridades) + chat. Sin clave funciona igual (**analista local determinista**); con `ANTHROPIC_API_KEY` responde Claude.
5. **Copiloto IA global** — disponible en todas las secciones mediante el botón flotante o **Ctrl+K**. Detecta la página y el plan activo, mantiene la conversación al navegar, resume resultados reales y propone próximos pasos. Sus botones abren el plan, resultados, artefactos o ajustes; nunca ejecuta pruebas automáticamente. El historial global se guarda solo en el navegador y puede reiniciarse desde el panel.

Las pruebas son **pasivas / de bajo impacto** y van dirigidas al objetivo que introduzcas (comprueba que está dentro de tu alcance autorizado). No se instala nada ni se modifica el sistema.

## Ejecutar / instalar

### Windows (nativo o VM) — 3 pasos
1. Descarga y descomprime el release (`redteam-plan-1.0.0-windows-kali.zip`), o clona este repo.
2. Doble clic en **`install.bat`**: crea `.venv`, instala las dependencias y deja un acceso directo **"RedTeam Plan"** en tu escritorio. Solo necesita Python 3.9+ (sin Node: la interfaz ya viene compilada).
3. Doble clic en **"RedTeam Plan"**: arranca todo (backend + interfaz, un solo proceso) en `http://127.0.0.1:8000` y abre tu navegador. Para parar: **`stop_desktop.bat`** (o cierra la ventana minimizada "RedTeam Plan").

> Sin servicios, sin tareas programadas, sin cambios de registro ni de firewall: solo `python.exe` dentro de `.venv/` (borrable con un clic). Para abrirlo desde otro equipo: `--host 0.0.0.0` en `run_desktop.bat`.

### Kali / Debian
```bash
bash install.sh      # .venv + dependencias + acceso directo (menú/escritorio)
./run_desktop.sh     # en marcha: http://127.0.0.1:8000  |  ./stop_desktop.sh para parar
```

### Modo desarrollo (2 terminales, solo si vas a tocar la interfaz)
```bash
cd backend  && .venv/Scripts/python -m uvicorn main:app --port 8000   # (Kali: .venv/bin/python)
cd frontend && npm start
```

Sin configuración adicional todo funciona en modo 100% local. Si exportas `ANTHROPIC_API_KEY`, el diseño del plan (y los artefactos de tipos desconocidos) se hace con Claude; si falla, hay caída automática a la biblioteca técnica integrada.

## IA: Anthropic o inference endpoints

El **Copiloto global**, el **Companion** (briefing/chat), el **autofix** (botón 🔧: la IA revisa una prueba fallida y la reejecuta hasta que pase, máx. 3 intentos) y el **Autopilot IA** usan el motor configurado. Copiloto y Companion conservan un respaldo local determinista; las funciones de reparación/ejecución autónoma se desactivan con un aviso si no hay IA.

La ventana del Copiloto se puede **mover arrastrando su cabecera** y **redimensionar desde la esquina inferior derecha** (también con las flechas del teclado sobre el control de tamaño). Su posición y dimensiones se guardan en `localStorage`; el botón de restaurar devuelve la disposición inicial sin borrar la conversación.

Por defecto usa **Anthropic**: `ANTHROPIC_API_KEY` (+ `CLAUDE_MODEL`, opcional). Para cualquier **inference endpoint OpenAI-compatible** — Hugging Face Inference Endpoints, OpenRouter, Groq, Together, Ollama, vLLM…:

```powershell
# Windows (PowerShell) — p. ej. Hugging Face Inference Endpoint
$env:AI_BASE_URL = "https://xxx.eu-west-1.aws.endpoints.huggingface.cloud/v1"
$env:AI_API_KEY  = "hf_..."
$env:AI_MODEL    = "meta-llama/Llama-3.1-8B-Instruct"
.\run_desktop.bat
```

El selector de motor (Anthropic nativo ↔ OpenAI-compatible) está **arriba y abajo de Ajustes**: se aplica en caliente y las credenciales quedan separadas.

Para cualquier **inference endpoint OpenAI-compatible**, usa el campo de Base URL, modelo y clave y guarda en Ajustes; también puedes configurarlo por entorno:

```
```bash
# Kali / bash — p. ej. Ollama en local
export AI_BASE_URL="http://localhost:11434/v1"
export AI_API_KEY="ollama"            # Ollama no la valida: cualquier valor
export AI_MODEL="qwen2.5-coder:7b"
./run_desktop.sh
```

`AI_PROVIDER` fuerza `anthropic` | `openai` (si no se indica: con `AI_BASE_URL` → openai). `GET /api/health` devuelve `ai_provider`, `ai_model` y `ai_base_url` activos, y el tooltip del botón Autopilot muestra el modelo en uso.

## Perfil Objetivo (IA al mando, dentro del RoE)

Además de Normal y Sigiloso, el generador admite el perfil **Objetivo**: escribes lo que quieres conseguir (*"conseguir lectura de secretos del DC"*), y la IA planea y ejecuta **acción a acción** hasta lograrlo — nunca fuera del sobre de reglas que definas. Cada acción se valida **en código** antes de ejecutarse (la IA no puede saltárselo con un prompt inyectado):

1. **Alcance** (hosts/subdominios/CIDR): se comprueba el destino *real* (todos los hosts del comando, no lo que la IA declare). Fuera de alcance → **parada dura inmediata**. Las IPs de metadatos de cloud (169.254.169.254…), link-local y multicast están vetadas salvo listado exacto.
2. **Niveles de acción** con auto-aprobación independiente: `0` pasivo, `1` recon activo, `2` explotación, `3` post-explotación, `4` destructivo. Los niveles marcados como "preguntar" muestran una **tarjeta de aprobación** (aprobar / aprobar nivel / denegar); **sin respuesta a tiempo se deniega**. El nivel 4 pide permiso siempre y viene bloqueado.
3. **Presupuesto de sigilo**: techo de acciones/min (ventana deslizante), pausa mínima y ventana horaria. El código aplica la cadencia; la IA no decide el ritmo.
4. **Paradas duras automáticas**: alcance violado, firma de honeypot en la salida, degradación del objetivo (timeouts repetidos) o N fallos seguidos. Botón de parada manual siempre visible.
5. **Hilo de auditoría** (JSONL): cada decisión con su nivel, MITRE, comando, resultado y evidencia — es la base del informe.

Requiere IA configurada (ver arriba). Endpoints: `POST/GET /api/plans/{id}/objective`, `POST .../objective/approval`, `POST .../objective/stop`, `GET .../objective/audit`.

## API

| Método | Ruta | Descripción |
|---|---|---|
| POST | `/api/plans/generate` | Genera plan + pruebas + artefactos |
| GET | `/api/plans` · `/api/plans/{id}` | Lista / detalle con resultados |
| POST | `/api/plans/{id}/run` | Ejecución secuencial en segundo plano |
| POST | `/api/plans/{id}/autopilot` | Ejecuta todo y repara cada fallo (determinista + IA, autónomo) |
| POST | `/api/plans/{id}/stop` | Emergency stop: mata el árbol del proceso y detiene el plan |
| POST | `/api/plans/{id}/exploit-plan` | Qué ha encontrado cada prueba + plan de explotación (IA, fallback local) |
| GET | `/api/plans/{id}/exploit-plan` | Progreso y documento del plan de explotación |
| POST | `/api/plans/{id}/objective` | Perfil Objetivo: la IA decide y ejecuta hasta el objetivo (RoE) |
| GET | `/api/plans/{id}/objective` | Progreso + aprobación pendiente + señal de parada |
| POST | `/api/plans/{id}/objective/approval` | Contesta la propuesta: approve / approve_tier / deny |
| POST | `/api/plans/{id}/objective/stop` | Kill switch del bucle objetivo |
| GET | `/api/plans/{id}/objective/audit` | Hilo de auditoría (decisiones + salida de cada acción) |
| POST | `/api/plans/{id}/reset` | Reinicia resultados |
| DELETE | `/api/plans/{id}` | Borra plan, artefactos y resultados |
| POST | `/api/tests/{id}/execute` | Ejecuta una prueba |
| POST | `/api/tests/{id}/stop` | Parar el artefacto que está en ejecución |
| POST | `/api/tests/{id}/heal` | Auto-reparación determinista; si hay IA y no basta, encadena con ella |
| POST | `/api/tests/{id}/autofix` | Reparación IA de la prueba fallida (máx. 3 intentos) |
| POST | `/api/tests/{id}/regenerate` | Regenera su artefacto (IA opcional) |
| PUT | `/api/tests/{id}` | Edita comando/título (pasa a pendiente) |
| GET | `/api/artifacts?plan_id=` · `/{id}` | Lista / código fuente |
| GET | `/api/companion/briefing/{id}` · `/history/{id}` | Briefing y conversación del Companion |
| POST | `/api/companion/chat` | Habla con el Companion sobre los resultados |
| POST | `/api/copilot/chat` | Chat global con página, plan, historial y acciones de navegación |
| GET | `/api/health` | Estado + proveedor/modelo de IA activo |
| — | `/results/...` | Informes HTML, streams en vivo y progreso (ficheros estáticos) |

## Estructura

```
backend/  FastAPI: routers (plans, tests, artifacts, companion, copilot) + servicios
frontend/ React + Tailwind: Plans, PlanDetail, Artefacts, Results, Copilot (bilingüe ES/EN)
```

## Windows sin ser detectado (perfil "Sigiloso")

Funciona igual de nativo en Windows (físico o VM) —solo requiere Python y Node— y el perfil **Sigiloso (low & slow)** está diseñado para objetivos con EDR/AV, SIEM, NIDS o SOC:

| Contramedida | Por qué apenas se detecta |
|---|---|
| EDR / Antivirus | Solo se ejecutan binarios nativos y siempre presentes: `python.exe` y `curl.exe` (LOLBins). Sin servicios, sin tareas programadas, sin cambios de registro ni de firewall, **sin persistencia**: todo se ejecuta y desaparece. |
| SIEM / NetFlow | Todo sale por **HTTPS**: resolución por **DoH (1.1.1.1 / 8.8.8.8)** —cero consultas visibles al resolvedor— y peticiones web con **User-Agent de Chrome**. En el tráfico solo se distingue navegación. |
| NIDS / rate-limiting | Puerto-scanner **low & slow**: solo puertos comunes, 1 conexión cada 0,2-1,0 s, nunca en ráfaga; banners y rutas web en secuencial, no en paralelo. |
| Correlación temporal (SOC) | **Jitter** de 2-6 s entre pruebas y pausas aleatorias entre conexiones: no hay patrón maquinal que agregar. |
| Administradores | Sin privilegios: solo conexiones salientes (80/443/8080/8443...). Solo escribe en su propia carpeta (`artifacts/`, `results/`). |
| Logs del objetivo | Solo lo mínimo: 1-2 SYN por puerto, 1 petición HTTP, 1 AS-REQ de Kerberos (evento 4768). Sin 4624/4625 (ningún login) hasta que lances el Pass-the-Hash. |
| RAPTOR (explotación) | Motor agentic (gadievron/raptor) sobre Claude Code: usa solo herramientas estándar (nmap/curl/openssl...) y deja su informe en `results/plan_*/raptor_report.md`. |

Cada resultado marca `"stealth": true` y el informe final indica el perfil usado. Sin clave de IA, además, el plan "stealth" no toca la red más de lo necesario: 5 pruebas, todas pasivas.

## Limitaciones

- Ejecución local: los comandos y artefactos corren en la máquina del backend (sin agente remoto ni SSH).
- Nmap solo si está instalado; el plan sigue sin él.
- Sin autenticación: pensado para uso en local.

## Distribución

- **Repo**: https://github.com/RafaDiazRios/redteam-plan — `git clone` + `install.bat` (Windows) o `bash install.sh` (Kali).
- **Descargable**: release `v1.0.0` → `redteam-plan-1.0.0-windows-kali.zip` (también generado en `dist/`): incluye la interfaz ya compilada. Ni Node ni pasos extra: descomprimir, doble clic en `install.bat` (Windows) o `bash install.sh` (Kali), y a funcionar.
