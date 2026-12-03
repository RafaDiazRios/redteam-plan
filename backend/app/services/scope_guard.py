"""Scope Guard — el alcance se valida AQUI, en codigo, no en el prompt.

La IA propone acciones; antes de ejecutar nada comprobamos el destino REAL
(hosts que aparecen en el comando/URL), no lo que la IA afirme que va a tocar.
Todo lo dudoso se DENIEGA (fail-closed).

Reglas:
  - allowlist vacia          -> nada permitido
  - destino no_parseable     -> denegado
  - IP de metadatos/enlace/
    multicast                -> denegada salvo que la hayas listado EXACTA
  - dominio permitido        -> el dominio y sus subdominios
  - CIDR permitido           -> las IPs dentro del rango
"""
import ipaddress
import re

# Nunca alcanzables salvo listado EXACTO (ni por comodin ni por CIDR):
# metadatos de cloud, link-local, multicast, no especificada.
NEVER_ALLOWED_NET = [
    ipaddress.ip_network("169.254.0.0/16"),      # link-local + metadatos AWS/GCP/Azure/OpenStack
    ipaddress.ip_network("100.100.100.200/32"),  # metadatos Alibaba
    ipaddress.ip_network("fd00:ec2::254/128"),   # metadatos AWS IPv6
    ipaddress.ip_network("224.0.0.0/4"),         # multicast
    ipaddress.ip_network("ff00::/8"),
    ipaddress.ip_network("0.0.0.0/8"),
]
NEVER_ALLOWED_HOSTS = {"metadata", "metadata.google.internal", "metadata.goog",
                       "instance-data", "wpad"}

_HOST_RE = re.compile(
    r"^(?=.{1,253}$)(?!-)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.(?!-)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")

# ultimos dominios que en realidad son ficheros locales, no hosts
_FILE_SUFFIXES = {".py", ".txt", ".json", ".html", ".xml", ".csv", ".log", ".md", ".js",
                  ".sh", ".bat", ".ps1", ".db", ".zip", ".pdf", ".conf", ".yaml", ".yml"}

_URL_RE = re.compile(r"\b(?:https?|ftp|smb|ldaps?|ldap|rdp|ssh|mysql|mssql|oracle)://[^\s'\"<>|&]+", re.I)
_IP_RE = re.compile(r"(?<![\w.:-])((?:\d{1,3}\.){3}\d{1,3})(?![\w.:-])")
# host:puerto o dominio suelto
_BARE_RE = re.compile(r"(?<![\w./-])([a-z0-9][a-z0-9.-]*\.[a-z]{2,})(?::\d{1,5})?(?![\w./-])", re.I)


def normalize_host(raw):
    """Deja solo el host en minusculas: sin esquema, usuario, puerto, ruta ni puntos finales."""
    if not raw:
        return ""
    h = str(raw).strip().strip("'\"`;,()[]{}").lower()
    if "://" in h:
        h = h.split("://", 1)[1]
    if "/" in h:                                # CIDR: conservar la mascara (10.0.0.0/8)
        left, _, right = h.partition("/")
        if right.isdigit() and _as_ip(left) is not None:
            return "%s/%s" % (left, right)
    for sep in ("/", "\\", "?", "#"):
        h = h.split(sep)[0]
    if "@" in h:
        h = h.rsplit("@", 1)[1]
    if h.startswith("["):                      # [::1]:8080
        end = h.find("]")
        if end != -1:
            return h[1:end].rstrip(".")
    if h.count(":") == 1:                       # host:8080
        h = h.split(":")[0]
    return h.strip(".[]").strip()


def _as_ip(host):
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def _in_net(ip, nets):
    return any(ip in n for n in nets)


def _net(entry):
    """Convierte una entrada del allowlist en red (host/32 si es IP suelta)."""
    try:
        if "/" in entry:
            return ipaddress.ip_network(entry, strict=False)
        return ipaddress.ip_network(u"%s/%d" % (entry, ipaddress.ip_address(entry).max_prefixlen),
                                    strict=False)
    except ValueError:
        return None


def target_allowed(target, allowlist):
    """True solo si el destino esta explicitamente dentro del allowlist. Fail-closed."""
    host = normalize_host(target)
    if not host or not allowlist:
        return False

    ip = _as_ip(host)
    explicit = host in {normalize_host(e) for e in allowlist}

    # metadatos / link-local / multicast: solo con listado exacto
    if not explicit:
        if host in NEVER_ALLOWED_HOSTS:
            return False
        if ip is not None and _in_net(ip, NEVER_ALLOWED_NET):
            return False

    for raw in allowlist:
        entry = normalize_host(raw)
        if not entry:
            continue
        if entry == host:                                        # exacto
            return True
        is_net_entry = "/" in str(raw).strip().lower() or _as_ip(entry) is not None
        if is_net_entry:
            net = _net(entry)
            if net is not None and ip is not None and ip in net:  # dentro del rango
                return True
            continue
        # entrada de dominio: vale para el dominio y sus subdominios
        entry = entry[1:].lstrip(".") if entry.startswith("*") else entry
        if entry.startswith("."):
            entry = entry[1:]
        if not entry or not _HOST_RE.match(entry):
            continue
        if (host == entry or host.endswith("." + entry)) and host not in NEVER_ALLOWED_HOSTS:
            return True
    return False


def extract_hosts(text):
    """Hosts reales que contiene un comando: URLs, IPs literales y dominios sueltos."""
    found = []
    if not text:
        return found
    blob = str(text)
    for url in _URL_RE.findall(blob):
        host = normalize_host(url)
        if host:
            found.append(host)
    for ip in _IP_RE.findall(blob):
        found.append(ip)
    for host in _BARE_RE.findall(blob):
        low = host.lower()
        if any(low.endswith(ext) for ext in _FILE_SUFFIXES):
            continue
        if _as_ip(low) is not None:
            continue
        found.append(low)
    seen, out = set(), []
    for h in found:
        if h and h not in seen and "{target}" not in h:
            seen.add(h)
            out.append(h)
    return out


def check_action(command=None, target=None, plan_target=None, allowlist=None):
    """Guarda final antes de ejecutar una accion de la IA.
    Devuelve (ok, motivo). Valida el target declarado Y todos los hosts del comando."""
    if not allowlist:
        return False, "sin allowlist de alcance definida"

    declared = normalize_host(target) or normalize_host(plan_target)
    if not declared:
        return False, "la accion no declara target"
    if not target_allowed(declared, allowlist):
        return False, "target fuera de alcance: %s" % declared

    for host in extract_hosts(command):
        if host == declared or host == normalize_host(plan_target):
            continue
        if not target_allowed(host, allowlist):
            return False, "el comando toca un host fuera de alcance: %s" % host
    return True, ""
