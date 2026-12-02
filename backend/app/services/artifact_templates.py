"""Plantillas técnicas para los artefactos generados (100% stdlib, sin dependencias).

Cada plantilla define `run(args, results)` y se ensambla con SCRIPT_SKELETON de
artifact_service. Interfaz común: args.target / args.port / args.timeout /
args.output (JSON de resultados) / args.results_dir. Devuelven 0 = OK, 1 = fallo.

Las cadenas van en raw ('''...''') para que \\n, \\d, \\. lleguen literales al
script final.
"""

TEMPLATE_TITLES = {
    "http_headers": "Cabeceras y tecnologías HTTP",
    "doh_resolve": "Resolución pasiva vía DoH",
    "port_scanner": "Escaneo de puertos TCP",
    "banner_grabber": "Banner grabbing de servicios",
    "dir_buster": "Enumeración de directorios web",
    "tls_check": "Análisis TLS/SSL",
    "sqli_probe": "Sondeo de errores SQL",
    "final_report": "Informe consolidado del plan",
}

TEMPLATE_BODIES = {}

TEMPLATE_BODIES["http_headers"] = r'''
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"

SECURITY_HEADERS = ["strict-transport-security", "content-security-policy", "x-frame-options",
                    "x-content-type-options", "referrer-policy", "permissions-policy"]


def run(args, results):
    target = args.target if "://" in args.target else "https://" + args.target
    resp = None
    for url in (target, target.replace("https://", "http://", 1)):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            resp = urllib.request.urlopen(req, timeout=args.timeout)
            results["final_url"] = url
            break
        except Exception as exc:
            results.setdefault("connection_notes", []).append(f"{url} -> {exc}")
    if resp is None:
        results["error"] = "Sin respuesta HTTP (¿puertos 80/443 cerrados?)"
        print("[!] Sin respuesta HTTP del objetivo")
        return 1
    results["status"] = resp.getcode()
    results["headers"] = dict(resp.headers.items())
    lower = {k.lower(): v for k, v in resp.headers.items()}
    missing = [h for h in SECURITY_HEADERS if h not in lower]
    results["security"] = {"present": [h for h in SECURITY_HEADERS if h in lower], "missing": missing}
    results["security_score"] = "%d/%d" % (len(SECURITY_HEADERS) - len(missing), len(SECURITY_HEADERS))
    results["technologies"] = {k: lower[k] for k in
                               ("server", "x-powered-by", "x-aspnet-version", "x-generator", "via") if k in lower}
    cookies = resp.headers.get("Set-Cookie") or ""
    results["cookie_flags"] = {"has_httponly": "httponly" in cookies.lower(), "has_secure": "secure" in cookies.lower()}
    print(f"[*] Estado: {resp.getcode()} ({resp.url})")
    for k, v in results["technologies"].items():
        print(f"[*] {k}: {v}")
    print(f"[*] Cabeceras de seguridad: {results['security_score']}")
    for h in missing:
        print(f"    [!] Falta: {h}")
    if cookies and not (results["cookie_flags"]["has_httponly"] and results["cookie_flags"]["has_secure"]):
        print("[!] Cookies sinflags de seguridad (HttpOnly/Secure)")
    return 0
'''

TEMPLATE_BODIES["port_scanner"] = r'''
COMMON_PORTS = [21, 22, 23, 25, 53, 80, 110, 135, 139, 143, 443, 445, 873, 1433, 1521,
                2049, 2375, 3306, 3389, 5432, 5900, 6379, 8080, 8443, 9200, 27017]


def _scan(target, port, timeout, open_ports):
    try:
        with socket.create_connection((target, port), timeout=timeout) as s:
            s.settimeout(2)
            try:
                banner = s.recv(128).decode("utf-8", "ignore").strip().replace("\n", " | ")
            except Exception:
                banner = ""
            open_ports.append({"port": port, "banner": banner})
    except OSError:
        pass


STEALTH_PORTS = [21, 22, 25, 53, 80, 110, 443, 445, 3389, 8080]


def run(args, results):
    target = args.target.split("://")[-1].split("/")[0]
    stealth = getattr(args, "delay", 0) > 0
    if stealth:
        # low & slow: solo puertos comunes, 1 conexión cada 0,2-1,0 s, sin ráfagas
        ports = list(STEALTH_PORTS)
        if args.port:
            ports = sorted(set(ports + [args.port]))
    else:
        ports = sorted(set(COMMON_PORTS + ([args.port] if args.port else [])))
    results["ports_tested"] = len(ports)
    results["stealth"] = stealth
    results["open_ports"] = []
    open_ports = results["open_ports"]
    started = time.time()
    if stealth:
        for port in ports:
            _scan(target, port, max(3, args.timeout / 3), open_ports)
            _pause(args)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=40) as pool:
            list(pool.map(lambda p: _scan(target, p, max(2, args.timeout / 3), open_ports), ports))
    open_ports.sort(key=lambda item: item["port"])
    results["elapsed_s"] = round(time.time() - started, 1)
    if not open_ports:
        print("[!] Sin puertos abiertos en la lista comun")
    for item in open_ports:
        extra = f" - {item['banner'][:80]}" if item["banner"] else ""
        print(f"[*] Puerto {item['port']}/TCP ABIERTO{extra}")
    if stealth:
        print(f"[*] Perfil sigiloso: {len(ports)} puertos, 1 conexion cada 0,2-1,0 s")
    return 0
'''

TEMPLATE_BODIES["banner_grabber"] = r'''
PROBE_PORTS = [21, 22, 25, 80, 443, 445, 3306, 3389, 5432, 6379, 8080]


def _grab(target, port, timeout):
    sock = None
    try:
        sock = socket.create_connection((target, port), timeout=timeout)
        sock.settimeout(3)
        if port in (80, 443, 445, 8080, 8443):
            if port in (443, 8443):
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                sock = ctx.wrap_socket(sock, server_hostname=target)
                sock.settimeout(3)
            sock.sendall(("HEAD / HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n\r\n" % target).encode("ascii", "ignore"))
        data = sock.recv(512)
        return data.decode("utf-8", "ignore").strip().replace("\r", "")
    except Exception as exc:
        return "(sin banner: %s)" % type(exc).__name__
    finally:
        try:
            if sock:
                sock.close()
        except Exception:
            pass


def _add(banner, port, results):
    item = {"port": port, "banner": banner[:400]}
    if "Server:" in banner:
        item["server"] = banner.split("Server:")[1].split("\n")[0].strip()
    if "SSH" in banner or "vsftpd" in banner or "220" == banner[:3]:
        item["product"] = banner.split("\n")[0][:80]
    results["services"].append(item)
    first = banner.splitlines()[0][:80] if banner.splitlines() else "(vacio)"
    extra = (" | " + item["server"]) if "server" in item else ""
    print(f"[*] {port}/TCP: {first}{extra}")


def run(args, results):
    target = args.target.split("://")[-1].split("/")[0]
    stealth = getattr(args, "delay", 0) > 0
    results["stealth"] = stealth
    results["services"] = []
    started = time.time()
    if stealth:
        # secuencial: una conexión cada vez, sin ráfagas
        for port in [21, 22, 25, 80, 443, 8080, 8443]:
            _add(_grab(target, port, max(3, args.timeout / 3)), port, results)
            _pause(args)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            futures = {port: pool.submit(_grab, target, port, max(2, args.timeout / 3)) for port in PROBE_PORTS}
            for port in PROBE_PORTS:
                _add(futures[port].result(), port, results)
    results["elapsed_s"] = round(time.time() - started, 1)
    return 0
'''

TEMPLATE_BODIES["dir_buster"] = r'''
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"

COMMON_PATHS = ["", "admin", "administrator", "login", "wp-admin", "api", "api/v1", "docs",
                "backup", "phpmyadmin", "robots.txt", "sitemap.xml", ".env", ".git/HEAD",
                "actuator/health", "server-status"]


def _check(base, path, timeout):
    url = base + "/" + path
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return {"path": "/" + path, "status": resp.getcode(), "size": len(resp.read(4096)),
                    "server": resp.headers.get("Server", "")}
    except urllib.error.HTTPError as exc:
        return {"path": "/" + path, "status": exc.code, "size": 0, "server": ""}
    except Exception as exc:
        return {"path": "/" + path, "status": 0, "size": 0, "error": type(exc).__name__}


def run(args, results):
    base = (args.target if "://" in args.target else "http://" + args.target).rstrip("/")
    results["base_url"] = base
    results["stealth"] = getattr(args, "delay", 0) > 0
    results["paths_found"] = []
    hits = results["paths_found"]
    errors = 0
    for path in COMMON_PATHS:
        item = _check(base, path, max(3, args.timeout // 2))
        if item.get("error"):
            errors += 1
        elif item["status"] and (item["status"] < 400 or item["status"] in (401, 403)):
            hits.append(item)
            print(f"[*] {item['status']:3d} {item['path']} ({item['size']}B)")
        _pause(args)
    results["connection_errors"] = errors
    if errors:
        print(f"[!] {errors} errores de conexion")
    if results["stealth"]:
        print("[*] Perfil sigiloso: 1 peticion cada 0,2-1,0 s")
    return 0 if errors < len(COMMON_PATHS) else 1
'''

TEMPLATE_BODIES["tls_check"] = r'''
def _dn(dn):
    return ", ".join("%s=%s" % (k, v) for rdn in (dn or []) for k, v in rdn)


def _try_version(host, port, ver, timeout):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.minimum_version = ver
    ctx.maximum_version = ver
    with socket.create_connection((host, port), timeout=timeout) as sock:
        with ctx.wrap_socket(sock, server_hostname=host):
            return True


def run(args, results):
    host = args.target.split("://")[-1].split("/")[0]
    port = args.port or 443
    results["port"] = port
    results["versions_supported"] = []
    versions = results["versions_supported"]
    for name, ver in (("TLSv1.0", ssl.TLSVersion.TLSv1), ("TLSv1.1", ssl.TLSVersion.TLSv1_1),
                      ("TLSv1.2", ssl.TLSVersion.TLSv1_2), ("TLSv1.3", ssl.TLSVersion.TLSv1_3)):
        try:
            if _try_version(host, port, ver, args.timeout):
                versions.append(name)
        except Exception:
            pass
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, port), timeout=args.timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls:
                cert = tls.getpeercert() or {}
        results["certificate"] = {"subject": _dn(cert.get("subject")), "issuer": _dn(cert.get("issuer")),
                                  "not_before": cert.get("notBefore"), "not_after": cert.get("notAfter"),
                                  "serial": cert.get("serialNumber")}
        if cert.get("notAfter"):
            try:
                expires = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z")
                results["days_left"] = (expires - datetime.now(timezone.utc).replace(tzinfo=None)).days
            except Exception:
                pass
    except Exception as exc:
        results["certificate_error"] = "%s: %s" % (type(exc).__name__, exc)
    results["outdated_versions"] = [v for v in versions if v in ("TLSv1.0", "TLSv1.1")]
    if "certificate" in results:
        print(f"[*] Emisor: {results['certificate']['issuer']}")
        if results.get("days_left") is not None:
            print(f"[*] Caduca en {results['days_left']} dias ({results['certificate']['not_after']})")
            if results["days_left"] < 30:
                print("[!] ATENCION: certificado proximo a caducar (<30 dias)")
    elif results.get("certificate_error"):
        print(f"[!] No se pudo leer el certificado: {results['certificate_error']}")
    for v in results["outdated_versions"]:
        print(f"[!] Version anticuada soportada: {v}")
    if not versions and "certificate" not in results:
        print(f"[!] Sin TLS en el puerto {port}")
        return 1
    return 0
'''

TEMPLATE_BODIES["sqli_probe"] = r'''
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"

ERROR_PATTERNS = [
    r"SQL syntax", r"SQLException", r"Warning: (mysql|sqlite|pg)_", r"ORA-\d{5}",
    r"PostgreSQL.+(ERROR|error)", r"SQLite3?::|SQLiteException", r"Unclosed quotation mark",
    r"psycopg2|pymysql|mysql2|PG::Error", r"Microsoft OLE DB",
]


def _fetch(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.getcode(), resp.read(20000)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(20000)
    except Exception:
        return 0, b""


def run(args, results):
    base = (args.target if "://" in args.target else "http://" + args.target).rstrip("/")
    results["probes"] = []
    results["stealth"] = getattr(args, "delay", 0) > 0
    detected = False
    targets = [base + "/?id=1", base + "/?id=1%27", base + "/index.php?id=1%27",
               base + "/item.php?id=1%27", base + "/product?id=1%27"]
    for url in targets:
        code, body = _fetch(url, max(3, args.timeout // 2))
        text = body.decode("utf-8", "ignore")
        hits = [p for p in ERROR_PATTERNS if re.search(p, text)]
        results["probes"].append({"url": url, "status": code, "patterns": hits, "size": len(body)})
        if hits:
            detected = True
        print(f"[*] {code:3d} {url} -> {', '.join(hits) if hits else 'sin errores visibles'}")
        _pause(args)
    results["sql_errors_detected"] = detected
    print(f"[*] Errores SQL visibles: {'SI' if detected else 'NO (continuar con otras pruebas)'}")
    return 0
'''

TEMPLATE_BODIES["final_report"] = r'''
def run(args, results):
    findings, files = [], []
    results_dir = args.results_dir
    if results_dir and os.path.isdir(results_dir):
        for name in sorted(os.listdir(results_dir)):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(results_dir, name), "r", encoding="utf-8") as fh:
                    data = json.load(fh)
            except Exception:
                continue
            files.append(data)
            tool = data.get("tool", name)
            if data.get("error"):
                findings.append(("AVISO", f"{tool}: {data['error']}"))
                continue
            if tool == "port_scanner":
                for item in data.get("open_ports", []):
                    extra = " - " + item["banner"][:60] if item.get("banner") else ""
                    findings.append(("PUERTO", f"{item['port']}/TCP abierto{extra}"))
            elif tool == "http_headers":
                miss = data.get("security", {}).get("missing", [])
                if miss:
                    findings.append(("WEB", "Cabeceras de seguridad ausentes: " + ", ".join(miss)))
                results["http_status"] = data.get("status")
            elif tool == "tls_check":
                if data.get("days_left") is not None and data["days_left"] < 30:
                    findings.append(("TLS", f"El certificado caduca en {data['days_left']} dias"))
                for v in data.get("outdated_versions", []):
                    findings.append(("TLS", f"Version anticuada soportada: {v}"))
            elif tool == "dir_buster":
                for p in data.get("paths_found", []):
                    findings.append(("RUTA", f"{p['path']} -> {p['status']}"))
            elif tool == "banner_grabber":
                for s in data.get("services", []):
                    if s.get("banner") and "sin banner" not in s["banner"]:
                        findings.append(("SERVICIO", "%d/TCP: %s" % (s["port"], s["banner"][:60].replace("\n", " | "))))
    results["profile"] = "stealth" if any(data.get("stealth") for data in files) else "normal"
    results["sources"] = len(files)
    results["findings"] = [{"type": t, "detail": d} for t, d in findings]
    rows = "".join("<tr><td>%s</td><td>%s</td></tr>" % (t, d) for t, d in findings) \
        or "<tr><td colspan='2'>Sin hallazgos</td></tr>"
    stamp = RESULTS.get("finished_at") or datetime.now(timezone.utc).isoformat()
    html = ("<html><head><meta charset='utf-8'><title>Informe - " + args.target + "</title>"
            "<style>body{font-family:monospace;background:#0b0f19;color:#e5e7eb;padding:2rem}"
            "h1{color:#ef4444}td,th{border:1px solid #374151;padding:.5rem}table{border-collapse:collapse}</style></head>"
            "<body><h1>Informe Red Team - " + args.target + "</h1>"
            "<p>" + stamp + " - " + str(len(files)) + " resultados agregados</p>"
            "<table><tr><th>Tipo</th><th>Hallazgo</th></tr>" + rows + "</table></body></html>")
    report_path = os.path.join(results_dir or os.getcwd(), "informe.html")
    try:
        with open(report_path, "w", encoding="utf-8") as fh:
            fh.write(html)
        results["report"] = report_path
        print(f"[*] Informe HTML: {report_path}")
    except OSError as exc:
        print(f"[!] No se pudo escribir el informe: {exc}")
    for t, d in findings:
        print(f"  [{t}] {d}")
    print(f"[*] Total hallazgos: {len(findings)} (fuentes: {len(files)})")
    print(f"[*] Perfil: {results['profile']}")
    return 0
'''

TEMPLATE_BODIES["doh_resolve"] = r'''
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"

DOH_ENDPOINTS = [
    "https://cloudflare-dns.com/dns-query?name=%s&type=A",
    "https://dns.google/resolve?name=%s&type=A",
]


def _doh(endpoint, name, timeout):
    url = endpoint % name
    req = urllib.request.Request(url, headers={"accept": "application/dns-json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read(20000).decode("utf-8", "ignore"))


def run(args, results):
    name = args.target.split("://")[-1].split("/")[0]
    results["answers"] = []
    results["ipv4"] = []
    results["stealth"] = getattr(args, "delay", 0) > 0
    for endpoint in DOH_ENDPOINTS:
        provider = endpoint.split("/")[2]
        try:
            data = _doh(endpoint, name, args.timeout)
            results["provider"] = provider
            for ans in data.get("Answer", []):
                results["answers"].append({
                    "type": ans.get("type", ans.get("Type")),
                    "ttl": ans.get("TTL"),
                    "data": ans.get("data"),
                })
            break
        except Exception as exc:
            results.setdefault("errors", []).append("%s: %s" % (provider, type(exc).__name__))
    results["ipv4"] = [a["data"] for a in results["answers"] if a.get("type") == 1]
    if not results["answers"]:
        results["error"] = "DoH sin respuesta (revisa conectividad HTTPS)"
        print("[!] Ningun proveedor DoH respondio")
        return 1
    for a in results["answers"]:
        print(f"[*] {a['data']} (TTL {a['ttl']}s)")
    print(f"[*] Resuelto via DoH ({results['provider']}): 0 consultas al resolvedor local, solo HTTPS")
    return 0
'''
