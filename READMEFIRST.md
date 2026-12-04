# READMEFIRST — RedTeam Plan (v1.1.0)

> **Estado del proyecto:** v1.1.0 publicada. Repo: https://github.com/RafaDiazRios/redteam-plan  
> **Release:** https://github.com/RafaDiazRios/redteam-plan/releases/tag/v1.1.0 → `redteam-plan-1.1.0-windows-kali.zip` (552.7 KB)

## 1. Qué es esta app (en 10 segundos)

App ligera **reciclada de [RedTeam Forge](https://github.com/RafaDiazRios/redteam-forge)** (mismo stack: FastAPI + React/Tailwind) reducida a lo esencial: **crear un plan de pruebas red team, generar sus artefactos y ejecutarlo todo sin fricción**, con una página de Resultados y un Companion IA que analiza lo encontrado y propone el siguiente movimiento.

> **Uso autorizado únicamente.** Las pruebas son pasivas/bajo impacto y van dirigidas al objetivo que introduzcas. Comprueba que está dentro de tu alcance autorizado antes de ejecutar nada.

## 2. Instalación (un clic)

### Windows (nativo o VM)
1. Descarga y descomprime el release `redteam-plan-1.1.0-windows-kali.zip`, o clona el repo.
2. Doble clic en **`install.bat`**: crea `.venv`, instala dependencias y deja un acceso directo **"RedTeam Plan"** en el escritorio. Solo necesita **Python 3.9+** (sin Node: la UI ya viene compilada).
3. Doble clic en **"RedTeam Plan"**: arranca backend + UI en `http://127.0.0.1:8000` y abre el navegador. Para parar: **`stop_desktop.bat`**.

> Sin servicios, tareas programadas, registro ni firewall: solo `python.exe` dentro de `.venv/` (borrable con un clic).

### Kali / Debian
```bash
bash install.sh      # .venv + dependencias + acceso directo (menú/escritorio)
./run_desktop.sh     # en marcha: http://127.0.0.1:8000  |  ./stop_desktop.sh para parar
```

### Modo desarrollo (solo si vas a tocar el código)
```bash
# Terminal 1 — backend :8000
cd backend && .venv/Scripts/python -m uvicorn main:app --port 8000   # Kali: .venv/bin/python
# Terminal 2 — frontend :3000
cd frontend && npm start
```

> Sin configuración adicional todo funciona en modo 100% local. Si exportas `ANTHROPIC_API_KEY`, el diseño del plan (y los artefactos de tipos desconocidos) se hace con Claude; si falla, hay caída automática a la biblioteca técnica integrada.

## 3. Flujo de uso (pantalla principal)

1. **Plan** — nombre, objetivo, alcance, metodología (PTES/OSSTMM/OWASP WSTG/Custom), profundidad (quick/standard/full) y perfil (Normal / **Sigiloso, low & slow**). La app diseña el plan por fases: Reconocimiento → Escaneo y Enumeración → Explotación (verificación) → Post-Explotación / Reporting.
2. **Artefactos** — cada prueba con tooling propio recibe un script Python (stdlib puro) en `artifacts/plan_<id>/`: cabeceras HTTP, port scanner, banner grabbing, dir buster, TLS/SSL, sondeo SQL, informe final. Con `ANTHROPIC_API_KEY`, los tipos desconocidos (o "Regenerar" en una prueba) se generan con Claude; cae a plantilla si falla.
3. **Ejecución seamless** — `Ejecutar todo` lanza pruebas en orden, segundo plano, polling en vivo. Estado por prueba (pendiente/ejecutando/PASÓ/FALLÓ), duración, salida, JSON estructurado. Al terminar, `final_report` deja **informe HTML** en `results/plan_<id>/informe.html`.
4. **Resultados + Companion** — página Resultados con salida/JSON/errores, hallazgos consolidados, export JSON, PDF e informe HTML. El **Companion** analiza los resultados reales y hace estrategia contigo: briefing (estado, hallazgos, prioridades) + chat. Sin clave = analista local determinista; con clave = Claude.

## 3a. Copiloto IA global

El botón flotante **Copiloto IA** (o **Ctrl+K**) está disponible en Planes, Detalle, Artefactos, Resultados y Ajustes. La conversación se mantiene al cambiar de sección y el selector permite elegir el plan que quieres comentar.

- Resume progreso, resultados y hallazgos reales; explica fallos y propone próximos pasos.
- Ofrece acciones para abrir la ficha del plan, resultados, artefactos o ajustes.
- Usa el motor IA configurado en Ajustes y cae al analista local si no está disponible.
- Guarda el historial global únicamente en `localStorage` del navegador; el botón de reinicio lo borra.
- Se mueve arrastrando la cabecera y cambia de tamaño desde la esquina inferior derecha. Posición y dimensiones se conservan en el navegador; el botón de restaurar recupera la disposición inicial.
- No ejecuta pruebas ni cambia ajustes: esas acciones siguen bajo control del usuario.

## 3b. Perfil "Sigiloso" (low & slow) — para no ser detectado

Diseñado para objetivos con EDR/AV, SIEM, NIDS o SOC:

| Contramedida | Por qué apenas se detecta |
|---|---|
| EDR / Antivirus | Solo binarios nativos presentes: `python.exe`, `curl.exe` (LOLBins). Sin servicios, tareas, registro ni firewall. Sin persistencia. |
| SIEM / NetFlow | Todo por HTTPS: resolución por **DoH** (cero consultas al resolvedor local) y peticiones web con User-Agent de Chrome. Parece navegación. |
| NIDS / rate-limiting | Scanner low & slow: 1 conexión cada 0,2-1,0 s, sin ráfagas; banners y rutas en secuencial. |
| Correlación SOC | Jitter 2-6 s entre pruebas; pausas aleatorias entre conexiones. |
| Logs del objetivo | 1-2 SYN/puerto, 1 HTTP, 1 AS-REQ Kerberos (evento 4768). Sin 4624/4625 hasta que lances Pass-the-Hash. |
| RAPTOR | Motor agentic que usa solo herramientas estándar y deja informe en `results/plan_*/raptor_report.md`. |

Cada resultado marca `"stealth": true` y el informe indica el perfil usado.
## 3c. Metodologias - que eliges y que cambia

Al crear un plan eliges una **metodologia**: PTES, OSSTMM, OWASP WSTG o Custom. La metodologia **no cambia las herramientas que se ejecutan** - define el **marco de referencia** con el que se estructura el informe, el orden de las fases y el contexto que se le da a la IA si la activas:

| Metodologia | Descripcion | Cuando usarla |
|---|---|---|
| **PTES** (Penetration Testing Execution Standard) | El estandar de facto para pentests. Siete fases: pre-engagement, inteligencia, modelado de amenazas, analisis de vulnerabilidades, explotacion, post-explotacion, reporting. Cubre red, web, social. | **Default de la app.** Pentest general: servidor, red, web, AD. |
| **OSSTMM** (Open Source Security Testing Methodology Manual) | Metricas operacionales de seguridad. Canales: humano, fisico, wireless, telecomunicaciones, redes de datos. Mas cuantitativo que PTES. | Auditorias con metricas cuantificables, seguridad operacional. |
| **OWASP WSTG** (Web Security Testing Guide) | Foco en aplicaciones web: autenticacion, gestion de sesiones, validacion de entrada, inyecciones, logica de negocio, APIs, criptografia aplicada. | El objetivo es una webapp o API (no red/infraestructura). |
| **Custom** | Sin marco fijo: la IA (o tu, editando comandos) disena un enfoque a medida del objetivo. | Objetivos atipicos: IoT, OT, movil, aplicaciones legacy, combo web+red+AD. |

**En la practica, que cambia en la app:**
- **Etiqueta el plan** y las fases: quien lee el informe PDF sabe que estandar se siguio.
- **Contextualiza el diseno con IA**: si activas "Disenar el plan con IA (Claude)", la metodologia se pasa al prompt junto con el objetivo, alcance y profundidad - asi Claude prioriza las pruebas que el marco espera (PTES: red + web + AD; WSTG: solo web; OSSTMM: metricas y canales).
- **No cambia las plantillas tecnicas**: los artefactos (port_scanner, http_headers, ad_roles...) son los mismos independientemente de la metodologia; lo que cambia es el orden y la narrativa del informe.

En resumen: la metodologia es el **lenguaje y la estructura** con la que defines y presentas el test - no el motor de ejecucion.

## 3d. RAPTOR - que es y que NO es

| Pregunta | Respuesta |
|---|---|
| Es una metodologia? | **No.** La metodologia (PTES, OSSTMM...) estructura el informe y guia el diseno con IA. RAPTOR es independiente del marco elegido. |
| Es un rol o perfil? | **No.** El perfil (Normal / Sigiloso) define la velocidad y el sigilo de las conexiones. RAPTOR respeta el perfil (en stealth, el agente usa low & slow) pero no lo define. |
| Es el motor de explotacion? | **Si.** RAPTOR es un **framework agentic** (gadievron/raptor, MIT) sobre Claude Code que investiga el objetivo, prioriza vias de explotacion y ejecuta pruebas no destructivas - como una prueba mas del plan. |

**Como se integra en la arquitectura:**

`
Tu plan (PTES/OSSTMM/...) define el QUIEN, el QUE y el COMO:
  Fase 1: Reconocimiento        -> artefactos locales (DoH, headers, port-scan)
  Fase 2: Escaneo               -> artefactos locales (banners, dir-buster, TLS)
  Fase 3: Explotacion           -> artefactos locales (SQLi, TLS)  +  RAPTOR <- motor agentic
  Fase 4: Windows-AD (pasivo)   -> artefactos locales (ad_roles, ntlm_info, kerberos, shares)
  Fase 5: Reporting             -> artefacto final_report (HTML)  +  PDF
`

RAPTOR entra en la **fase 3 (Explotacion)** como una prueba mas (aptor_run). Cuando se ejecuta:

1. **Lee los resultados** de las pruebas anteriores (puertos, tecnologias, hallazgos, errores) desde esults/plan_<id>/.
2. **Escribe la mision** (aptor_mission.md): objetivo, hallazgos, instrucciones estilo RAPTOR (adversarial, evidencia, timebox, no destructivo).
3. **Lanza el agente**: claude -p "<mision>" dentro de 	hird_party/raptor - Claude Code carga las skills, sub-agentes y reglas de RAPTOR.
4. **Guarda el informe** (aptor_report.md): hallazgos del agente, evidencia (comandos + salida), siguiente movimiento.
5. El **Companion** lee el informe RAPTOR y lo incorpora al briefing y al chat para que decidas la explotacion manual con contexto.

**Diferencia entre RAPTOR y el Companion:**

| | Companion | RAPTOR |
|---|---|---|
| Que hace | **Analiza** los resultados y te sugiere que hacer | **Ejecuta** la explotacion (investiga, prueba, documenta) |
| Es... | Consultor estrategico | Motor operativo |
| Donde vive | Siempre disponible, en el lateral de la pagina Resultados | En la fase Explotacion (tercera prueba en standard/full) |
| Sin Claude | Analista local determinista (funciona sin clave) | Indica como lanzarlo a mano (la mision queda preparada) |

En resumen: el **Companion te dice que hacer**; **RAPTOR lo hace** (dentro de su marco de seguridad: no destructivo, timebox, evidencia documentada).

## 4. Artefactos disponibles (todos stdlib, sin dependencias externas)

| Tipo | Qué hace | Perfil |
|---|---|---|
| `http_headers` | Cabeceras HTTP, tecnologías, cookies, cabeceras de seguridad ausentes | normal/stealth (UA de Chrome) |
| `doh_resolve` | Resolución pasiva vía DNS-over-HTTPS (Cloudflare/Google): 0 consultas locales | stealth |
| `port_scanner` | Puertos comunes, concurrente o 1 cada 0,2-1,0 s (stealth) | normal/stealth |
| `banner_grabber` | Banners HTTP/SSH/FTP/SMTP, secuencial en stealth | normal/stealth |
| `dir_buster` | 16 rutas web habituales, 1 petición cada 0,2-1,0 s en stealth | normal/stealth |
| `tls_check` | Versiones TLS soportadas, certificado (emisor, caducidad, días restantes) | normal/stealth |
| `sqli_probe` | 5 peticiones con comilla simple, detección de errores SQL pasiva | normal/stealth |
| `ad_roles` | Puertos AD (88/389/636/3268/464/135/445/5985/9389): ¿es DC? | normal/stealth |
| `ntlm_info` | Negociación NTLMSSP SMB2: dominio, máquina, NTLMv2, firmado, 128 bits, challenge | normal/stealth |
| `ad_kerberos` | AS-REQ sin preauth (tipo kerbrute) + `klist` local: usuarios válidos | normal/stealth (full) |
| `smb_shares` | `net view` / `smbclient -N`: IPC$, SYSVOL, escritura | normal/stealth (full) |
| `raptor_run` | Motor RAPTOR (gadievron/raptor) vía Claude Code: misión + informe agentic | normal/stealth (necesita `third_party/raptor` + `claude`) |
| `final_report` | Agrega todos los resultados en informe HTML con hallazgos | todos |

## 5. API completa

| Método | Ruta | Descripción |
|---|---|---|
| POST | `/api/plans/generate` | Genera plan + pruebas + artefactos |
| GET | `/api/plans` · `/api/plans/{id}` | Lista / detalle con resultados |
| POST | `/api/plans/{id}/run` | Ejecución secuencial en segundo plano |
| POST | `/api/plans/{id}/reset` | Reinicia resultados |
| DELETE | `/api/plans/{id}` | Borra plan, artefactos y resultados |
| POST | `/api/tests/{id}/execute` | Ejecuta una prueba |
| POST | `/api/tests/{id}/regenerate` | Regenera su artefacto (IA opcional) |
| PUT | `/api/tests/{id}` | Edita comando/título (pasa a pendiente) |
| GET | `/api/artifacts?plan_id=` · `/{id}` | Lista / código fuente |
| GET | `/api/companion/briefing/{id}` | Briefing: estado, hallazgos, prioridades |
| GET | `/api/companion/history/{id}` | Conversación previa del Companion |
| POST | `/api/companion/chat` | Habla con el Companion sobre los resultados |
| GET | `/api/plans/{id}/report.pdf` | Informe PDF (reportlab, sin IA) |
| GET | `/api/health` | Estado + disponibilidad de IA |
| — | `/results/...` | Informes HTML y Markdown estáticos |

## 6. Companion (estrategia sobre los resultados)

El Companion lee **todos** los resultados reales de las pruebas y responde en español:

- **Briefing** (`/api/companion/briefing/{id}`): estado, hallazgos clave y prioridades numeradas.
- **Chat** (`/api/companion/chat`): preguntas sobre puertos, web, TLS, errores, informe, estrategia, Kerberos, NTLM/Pass-the-Hash, shares SMB, RAPTOR, dominios/controladores.

Responde con el modo detectado:
- **IA (Claude)** si hay `ANTHROPIC_API_KEY` y el SDK `anthropic`.
- **Analista local determinista** si no hay clave (cero dependencias, funciona 100% offline).

Respuestas de ejemplo que da el Companion:
- "Puertos abiertos: 80, 443, 8080. Los alternativos (8080) suelen estar menos vigilados: repite ahí cabeceras, rutas y banners."
- "NTLM: NTLMv2 · objetivo: DC01 · firmado: False · 128: True · challenge: ... Con el hash NT (no hace falta la contraseña): Pass-the-Hash por 445/5985; firmado no lo bloquea, solo firma los paquetes."
- "Windows-AD: Controlador de Dominio (KDC + LDAP + GC + SMB + kpasswd) (puertos: 88, 389, 445, 636). Es DC: todo Pass-the-Hash/Kerberos aquí mueve el dominio."

## 7. RAPTOR — motor de explotación agentic

Integración con [gadievron/raptor](https://github.com/gadievron/raptor) (MIT): "Recursive Autonomous Penetration Testing and Observation Robot", framework agentic sobre Claude Code para investigación ofensiva/defensiva.

**Cómo se instala:** los instaladores (`install.bat` / `install.sh`) clonan `third_party/raptor` si no está. También puedes hacerlo a mano:
```bash
git clone --depth 1 https://github.com/gadievron/raptor third_party/raptor
```

**Cómo se usa en la app:** en la fase "Explotación" aparece la prueba "Explotación con RAPTOR". La app:
1. Lee todos los resultados previos del plan.
2. Escribe `results/plan_<id>/raptor_mission.md` con la misión y los hallazgos.
3. Lanza `claude -p "<misión>"` dentro de `third_party/raptor` (carga sus skills/agentes/CLAUDE.md).
4. Guarda el informe en `results/plan_<id>/raptor_report.md`.

Si no hay CLI `claude`, la prueba indica cómo activarlo (npm install del CLI + clave Anthropic). El Companion también informa del informe RAPTOR si existe.

## 8. Exportación PDF

`GET /api/plans/{id}/report.pdf` devuelve un PDF (reportlab, funciona sin clave de IA) con: portada, resumen ejecutivo, hallazgos, tabla de pruebas (estado, rc, duración), detalle clave por prueba y pie de uso autorizado. Botón "Informe (PDF)" en la página Resultados y en el detalle del plan.

## 9. Estructura del proyecto

```
backend/      FastAPI: routers (plans, tests, artifacts, companion) + servicios (planner, artifact, executor, claude, companion, report_pdf)
frontend/     React + Tailwind: Plans, PlanDetail, Artefacts, Results (bilingüe ES/EN)
artifacts/    Scripts Python generados por prueba (artifacts/plan_<id>/)
results/      Resultados JSON, informe HTML, informe RAPTOR (results/plan_<id>/)
```

## 10. Troubleshooting

| Problema | Solución |
|---|---|
| "Falta frontend/build" | Ejecuta `install.bat` (Windows) o `bash install.sh` (Kali). El release ya lo incluye. |
| Puerto 8000 ocupado | Ejecuta `stop_desktop.bat` / `stop_desktop.sh` y vuelve a iniciar. |
| IA no responde | Faltan `ANTHROPIC_API_KEY` o el paquete `anthropic`. La app cae al analista local automáticamente. |
| RAPTOR no se activa | Falta `third_party/raptor/raptor.py` o el CLI `claude`. La prueba indica cómo instalar. |
| 404 en `/plans/1` | Es el SPA (404.html = index.html): los deep-links funcionan en el navegador. |

## 11. Limitaciones

- Ejecución local: los comandos y artefactos corren en la máquina del backend (sin agente remoto ni SSH).
- Nmap solo si está instalado; el plan sigue sin él.
- Sin autenticación: pensado para uso en local.
- RAPTOR completo requiere el CLI de Claude Code y clave Anthropic; sin ellos la misión queda preparada para lanzar a mano.

## 12. Distribución

- **Repo:** https://github.com/RafaDiazRios/redteam-plan — `git clone` + `install.bat` (Windows) o `bash install.sh` (Kali).
- **Descargable:** release `v1.1.0` → `redteam-plan-1.1.0-windows-kali.zip` (también en `dist/`): incluye la interfaz ya compilada. Descomprimir, doble clic en `install.bat` (Windows) o `bash install.sh` (Kali), y a funcionar.
