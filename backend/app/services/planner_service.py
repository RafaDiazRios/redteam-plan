"""Planner Service — diseño del plan de pruebas red team.

Con clave de IA usa Claude para diseñar el plan; sin ella (o si falla), la
biblioteca técnica integrada genera un plan igualmente ejecutable."""
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from app.config import settings
from app.services.claude_service import get_claude_service

logger = logging.getLogger(__name__)

IS_WIN = os.name == "nt"

ARTIFACT_TYPES = [
    "http_headers", "port_scanner", "banner_grabber", "dir_buster",
    "tls_check", "sqli_probe", "final_report",
]

SHELL_CMDS = {
    "ping": "ping -n 4 {target}" if IS_WIN else "ping -c 4 {target}",
    "traceroute": "tracert -h 15 -w 800 {target}" if IS_WIN else "traceroute -n -m 15 -w 2 {target}",
    "http_probe": "curl -sS -m 15 -i http://{target}",
}


def _test(order, title, description, tool, command=None, artifact_type=None):
    return {"order": order, "title": title, "description": description, "tool": tool,
            "command": command, "artifact_type": artifact_type}


def template_plan(target: str, scope: str, methodology: str, depth: str, profile: str = "normal") -> dict:
    """Plan determinista, 100% ejecutable en local, según la profundidad."""
    if profile == "stealth":
        return _stealth_plan(target, scope, methodology, depth)
    level = {"quick": 1, "standard": 2, "full": 3}.get(depth, 2)
    counter = {"n": 0}

    def next_order():
        counter["n"] += 1
        return counter["n"]

    recon = [
        _test(next_order(), "Resolución DNS",
              f"Resuelve registros DNS de {target} y confirma que el objetivo apunta a la superficie esperada.",
              "nslookup", command="nslookup {target}"),
        _test(next_order(), "Conectividad ICMP",
              "Comprueba que el objetivo responde a ping (latencia y pérdida de paquetes).",
              "ping", command=SHELL_CMDS["ping"]),
        _test(next_order(), "Cabeceras y tecnologías HTTP",
              "Obtiene el código HTTP, cabeceras (Server, X-Powered-By), cookies y cabeceras de seguridad ausentes.",
              "python", artifact_type="http_headers"),
    ]
    if level >= 2:
        recon.append(_test(next_order(), "Ruta de red (traceroute)",
                           "Traza la ruta hasta el objetivo para entender saltos, latencias y filtros intermedios.",
                           "traceroute", command=SHELL_CMDS["traceroute"]))

    scanning = [
        _test(next_order(), "Escaneo de puertos TCP",
              "Escanea los puertos más habituales con concurrencia alta y lista los abiertos con su banner.",
              "python", artifact_type="port_scanner"),
    ]
    if level >= 2:
        scanning.append(_test(next_order(), "Banner grabbing de servicios",
                              "Captura banners (HTTP, SSH, FTP, SMTP) para identificar versiones de software.",
                              "python", artifact_type="banner_grabber"))
        scanning.append(_test(next_order(), "Enumeración de directorios web",
                              "Comprueba rutas habituales (admin, login, robots.txt, .git/HEAD, .env...) y registra las que responden.",
                              "python", artifact_type="dir_buster"))
        scanning.append(_test(next_order(), "Respuesta HTTP directa",
                              "Obtiene la respuesta HTTP cruda del servicio web (vía curl) para revisar contenido y redirecciones.",
                              "curl", command=SHELL_CMDS["http_probe"]))
    if level >= 3:
        scanning.append(_test(next_order(), "Escaneo con Nmap (opcional)",
                              "Escaneo de servicios y versiones con Nmap; si no está instalado, la prueba se registra como fallida sin detener el plan.",
                              "nmap", command="nmap -Pn -sV -T4 --top-ports 100 {target}"))

    exploitation = [
        _test(next_order(), "Análisis TLS/SSL",
              "Revisa el certificado (emisor, caducidad) y las versiones de protocolo soportadas, marcando las anticuadas.",
              "python", artifact_type="tls_check"),
    ]
    if level >= 2:
        exploitation.append(_test(next_order(), "Sondeo de errores SQL",
                                  "Lanza peticiones con comilla simple y busca errores visibles de base de datos (posibles falsos positivos).",
                                  "python", artifact_type="sqli_probe"))
        exploitation.append(_test(next_order(), "Explotación con RAPTOR (motor agentic)",
                                  "Motor RAPTOR (gadievron/raptor) vía Claude Code: investiga el objetivo con nuestros resultados y propone/ejecuta explotación. Si falta third_party/raptor o el CLI 'claude', la prueba indica cómo activarlo.",
                                  "python", artifact_type="raptor_run"))

    ad = []
    if level >= 2:
        ad.append(_test(next_order(), "Windows-AD: rol (¿Controlador de Dominio?)",
                        "Solo conexiones TCP a puertos AD (88/389/636/3268/464/135/445/5985/9389): cero tráfico de login, cero alertas.",
                        "python", artifact_type="ad_roles"))
        ad.append(_test(next_order(), "Windows-AD: NTLM / Pass-the-Hash (pasivo)",
                        "Negociación NTLMSSP sobre SMB2: extrae dominio, nombre de máquina y capacidades (NTLMv2, firmado, 128 bits): justo lo que necesitas para Pass-the-Hash, sin ni un intento de login.",
                        "python", artifact_type="ntlm_info"))
    if level >= 3:
        ad.append(_test(next_order(), "Windows-AD: Kerberos pasivo",
                        "AS-REQ sin preautenticación a 88/TCP (técnica tipo kerbrute): enumera cuentas válidas; además lee el caché local con klist.",
                        "python", artifact_type="ad_kerberos"))
        ad.append(_test(next_order(), "Windows-AD: comparticiones SMB",
                        "Vista pasiva de comparticiones (net view / smbclient -N) e IPC$: terreno para moverse después con hashes.",
                        "python", artifact_type="smb_shares"))

    reporting = [
        _test(next_order(), "Informe consolidado",
              "Agrega los resultados de todas las pruebas anteriores en un informe HTML con los hallazgos acumulados.",
              "python", artifact_type="final_report"),
    ]

    phases = [
        {"order": 1, "name": "Reconocimiento", "tests": recon},
        {"order": 2, "name": "Escaneo y Enumeración", "tests": scanning},
        {"order": 3, "name": "Explotación (verificación)", "tests": exploitation},
    ]
    if ad:
        phases.append({"order": 4, "name": "Windows-AD (pasivo)", "tests": ad})
    phases.append({"order": 5, "name": "Post-Explotación / Reporting", "tests": reporting})
    total = counter["n"]
    summary = (f"Plan {methodology} de profundidad '{depth}' contra {target} (alcance: {scope or 'sin definir'}). "
               f"{total} pruebas en {len(phases)} fases (incluye Windows-AD pasivo y motor RAPTOR), "
               "basadas en la biblioteca técnica integrada: 100% ejecutable en local y sin dependencias.")
    return {"summary": summary, "phases": phases}

PLAN_SYSTEM = """You are a senior red team lead. You design practical, SAFE, non-destructive testing plans for authorized engagements. You answer with strict JSON only: no prose, no markdown."""

AI_PLAN_TEMPLATE = """Design a red team testing plan.

TARGET: {target}
SCOPE: {scope}
METHODOLOGY: {methodology}
DEPTH: {depth} (quick = 5-6 tests, standard = 9-14, full = 12-18)
PROFILE: {profile} (if "stealth": design for invisibility: passive/DoH resolution, sequential low-rate connections, LOLBins, no persistence)
TESTS RUN ON: {os_name}

RULES:
- Every test needs "command" (a single shell command; use the literal placeholder {{target}} for the target) OR "artifact_type" (one of: {artifact_types}), or both.
- Prefer "artifact_type" for anything beyond basic connectivity: the platform generates and executes the matching local artefact.
- Passive / low-impact techniques only. No brute force floods, no DoS, no destructive actions.
- The final phase MUST include a test with artifact_type "final_report".
- Respond with ONLY this JSON shape (no markdown):
{{"summary": "1-3 sentences in Spanish", "phases": [{{"order": 1, "name": "Fase", "tests": [{{"title": "...", "description": "...", "tool": "nmap", "command": "nmap -Pn {{target}}", "artifact_type": null}}]}}]}}"""


async def generate_plan(name: str, target: str, scope: str, methodology: str, depth: str,
                        use_ai: bool = True, profile: str = "normal") -> dict:
    """Diseña el plan. Usa Claude si hay clave y use_ai; si no (o si falla), plantilla."""
    if use_ai and settings.ANTHROPIC_API_KEY:
        try:
            plan = await _ai_plan(target, scope, methodology, depth, profile)
            if plan:
                return plan
        except Exception as exc:
            logger.warning("Diseño con IA falló; usando plantilla: %s", exc)
    return template_plan(target, scope, methodology, depth, profile)


async def _ai_plan(target, scope, methodology, depth, profile="normal") -> dict:
    os_name = ("windows (cmd; disponibles: nslookup, ping -n, tracert, curl)"
               if IS_WIN else "linux (disponibles: dig, ping -c, traceroute, curl)")
    prompt = AI_PLAN_TEMPLATE.format(
        target=target,
        scope=scope or "not provided; assume only the target host/domain",
        methodology=methodology,
        depth=depth,
        profile=profile,
        os_name=os_name,
        artifact_types=", ".join(ARTIFACT_TYPES),
    )
    claude = get_claude_service()
    response = await claude.chat(prompt, system=PLAN_SYSTEM)
    data = claude.extract_json(response)
    if not data:
        raise ValueError("La IA no devolvio JSON valido")
    return _normalize(data, methodology, depth, target)


def _normalize(data: dict, methodology: str, depth: str, target: str) -> dict:
    """Sanea la respuesta de la IA: renumeración, tipos válidos y siempre informe final."""
    phases, order = [], 0
    for raw_phase in data.get("phases", []):
        if not isinstance(raw_phase, dict):
            continue
        tests = []
        for raw in raw_phase.get("tests", []):
            if not isinstance(raw, dict):
                continue
            atype = (str(raw.get("artifact_type") or "").strip() or None)
            if atype and atype not in ARTIFACT_TYPES:
                atype = None
            command = (str(raw.get("command") or "").strip() or None)
            if not atype and not command:
                continue
            order += 1
            tests.append({
                "order": order,
                "title": (str(raw.get("title") or f"Prueba {order}")).strip()[:300],
                "description": (str(raw.get("description") or "")).strip()[:1000],
                "tool": (str(raw.get("tool") or ("python" if atype else "shell")).strip())[:100],
                "command": command,
                "artifact_type": atype,
            })
        if tests:
            phases.append({"order": len(phases) + 1,
                           "name": (str(raw_phase.get("name") or f"Fase {len(phases) + 1}")).strip()[:150],
                           "tests": tests})
    if not phases:
        raise ValueError("La IA no devolvio pruebas utilizables")
    if not any(t["artifact_type"] == "final_report" for p in phases for t in p["tests"]):
        order += 1
        phases.append({"order": len(phases) + 1, "name": "Reporting", "tests": [
            {"order": order, "title": "Informe consolidado",
             "description": "Agrega los resultados de todas las pruebas en un informe HTML.",
             "tool": "python", "command": None, "artifact_type": "final_report"},
        ]})
    summary = (str(data.get("summary") or "").strip()
               or f"Plan {methodology} ({depth}) contra {target}, diseniado con IA. {order} pruebas.")
    return {"summary": summary[:1000], "phases": phases}


STEALTH_CURL = ("curl -sS -m 15 -A \"Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36\" -I https://{target}")


def _stealth_plan(target: str, scope: str, methodology: str, depth: str) -> dict:
    """Plan sigiloso para Windows (nativo o VM): bajo, lento y solo herramientas nativas.

    Diseñado contra las contramedidas típicas:
    - EDR/AV: solo python.exe y curl.exe (LOLBins); sin servicios, tareas, registro ni
      firewall; sin persistencia: todo se ejecuta y desaparece.
    - SIEM/NetFlow: todo por HTTPS (DoH + peticiones web con UA de navegador),
      indistinguible de navegación.
    - NIDS: 1 conexión cada 0,2-1,0 s, nunca ráfagas; solo puertos comunes.
    - Correlación temporal: jitter de 2-6 s entre pruebas (lo añade el executor).
    """
    counter = {"n": 0}

    def next_order():
        counter["n"] += 1
        return counter["n"]

    recon = [
        _test(next_order(), "Resolución pasiva vía DoH",
              f"Resuelve {target} por DNS-over-HTTPS: cero consultas al resolvedor local, solo HTTPS.",
              "python", artifact_type="doh_resolve"),
        _test(next_order(), "Cabeceras HTTP (UA de navegador)",
              "Una única petición GET con User-Agent de Chrome: un hit más en el access log, sin firma de herramientas.",
              "python", artifact_type="http_headers"),
    ]
    if depth == "full":
        recon.append(_test(next_order(), "Respuesta HTTP directa (curl, LOLBin)",
                           "curl.exe nativo de Windows con User-Agent de navegador; tráfico indistinguible de una navegación.",
                           "curl", command=STEALTH_CURL))

    scanning = [
        _test(next_order(), "Escaneo lento de puertos (low & slow)",
              "Solo puertos comunes, 1 conexión cada 0,2-1,0 s y sin ráfagas: invisible para IDS basados en rate.",
              "python", artifact_type="port_scanner"),
    ]
    if depth != "quick":
        scanning.append(_test(next_order(), "Banners (secuencial, sin ráfagas)",
                              "Captura banners una conexión cada vez, nunca en paralelo.",
                              "python", artifact_type="banner_grabber"))
        scanning.append(_test(next_order(), "Rutas web frecuentes (lento)",
                              "16 peticiones GET espaciadas; patrón idéntico a un crawl manual.",
                              "python", artifact_type="dir_buster"))

    exploitation = [
        _test(next_order(), "Análisis TLS/SSL (pasivo)",
              "Solo handshakes TLS: sin payloads ni exploits; el SOC solo ve negociaciones normales.",
              "python", artifact_type="tls_check"),
    ]
    if depth != "quick":
        exploitation.append(_test(next_order(), "Sondeo SQL (lento)",
                                 "5 GET con pausa; errores pasivos, sin fuerza bruta.",
                                 "python", artifact_type="sqli_probe"))
        exploitation.append(_test(next_order(), "Explotación con RAPTOR (motor agentic)",
                                 "Motor RAPTOR (gadievron/raptor) vía Claude Code, en modo low & slow: investiga con nuestros resultados y propone explotación. Sin third_party/raptor o 'claude', indica cómo activarlo.",
                                 "python", artifact_type="raptor_run"))

    ad = []
    if depth != "quick":
        ad.append(_test(next_order(), "Windows-AD: rol (¿Controlador de Dominio?)",
                        "Solo conexiones TCP a puertos AD: pasivo y silencioso.",
                        "python", artifact_type="ad_roles"))
        ad.append(_test(next_order(), "Windows-AD: NTLM / Pass-the-Hash (pasivo)",
                        "Negociación NTLMSSP sobre SMB2: 2 paquetes y cierro; dominio, máquina y capacidades sin ni un login.",
                        "python", artifact_type="ntlm_info"))
    if depth == "full":
        ad.append(_test(next_order(), "Windows-AD: Kerberos pasivo",
                        "AS-REQ sin preauth (tipo kerbrute) + klist local: 1 conexión por usuario.",
                        "python", artifact_type="ad_kerberos"))
        ad.append(_test(next_order(), "Windows-AD: comparticiones SMB",
                        "Vista pasiva de comparticiones (net view / smbclient -N).",
                        "python", artifact_type="smb_shares"))

    reporting = [
        _test(next_order(), "Informe consolidado",
              "Genera el informe HTML en disco: sin red, sin persistencia, sin servicios.",
              "python", artifact_type="final_report"),
    ]
    phases = [
        {"order": 1, "name": "Reconocimiento (pasivo)", "tests": recon},
        {"order": 2, "name": "Escaneo (low & slow)", "tests": scanning},
        {"order": 3, "name": "Verificación (sin exploits)", "tests": exploitation},
    ]
    if ad:
        phases.append({"order": 4, "name": "Windows-AD (pasivo, sin credenciales)", "tests": ad})
    phases.append({"order": 5, "name": "Reporting (local)", "tests": reporting})
    total = counter["n"]
    summary = (f"Plan {methodology} 'stealth' contra {target} (alcance: {scope or 'sin definir'}). "
               f"{total} pruebas en {len(phases)} fases (incluye Windows-AD pasivo y RAPTOR), 100% nativas de "
               "Windows (python/curl, sin instalar nada): resolución vía DoH, 1 conexión cada 0,2-1,0 s, "
               "jitter entre pruebas y sin persistencia: poco o nada que detectar para EDR/AV, SIEM o IDS.")
    return {"summary": summary[:1000], "phases": phases}