"""A deliberately limited, portable Compose format shared by all install paths."""

import json
import re
import socket

import yaml
from flask import abort
from werkzeug.exceptions import HTTPException

NAME = r"[a-z][a-z0-9_-]{0,39}"
BUILTINS = {
    "navidrome": {
        "services": {
            "music": {
                "image": "deluan/navidrome:latest",
                "ports": ["4533:4533"],
                "volumes": ["data:/data", "music:/music:ro"],
                "restart": "unless-stopped",
            }
        },
        "volumes": {"data": {}, "music": {}},
    },
    "database": {
        "services": {
            "db": {
                "image": "postgres:16-alpine",
                "environment": {"POSTGRES_PASSWORD": "GENERATE_ON_INSTALL"},
                "volumes": ["database:/var/lib/postgresql/data"],
                "restart": "unless-stopped",
            },
            "adminer": {
                "image": "adminer:standalone",
                "ports": ["8088:8080"],
                "environment": {"ADMINER_DEFAULT_SERVER": "db"},
                "depends_on": ["db"],
                "restart": "unless-stopped",
            },
        },
        "volumes": {"database": {}},
    },
}


def require(
    ok, message="Unsupported Compose configuration. Review the supported fields."
):
    if not ok:
        abort(400, message)


def slug(value):
    require(
        isinstance(value, str) and re.fullmatch(NAME, value),
        "Names must start with a lowercase letter and contain only lowercase letters, digits, underscores and hyphens.",
    )
    return value


class StrictLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        require(len(result) == len(node.value), "Duplicate mapping keys.")
        return result


def parse(raw):
    require(
        isinstance(raw, str) and 0 < len(raw) <= 65536 and "$" not in raw,
        "Enter up to 64 KB of Compose YAML with literal values. Variable expansion is disabled.",
    )
    try:
        require(
            not any(isinstance(t, yaml.tokens.AliasToken) for t in yaml.scan(raw)),
            "YAML aliases are disabled.",
        )
        doc = yaml.load(raw, Loader=StrictLoader)
        return validate(doc)
    except (yaml.YAMLError, TypeError, ValueError, RecursionError, AttributeError):
        abort(400, "Invalid Compose document.")


def validate(doc):
    require(isinstance(doc, dict) and set(doc) <= {"services", "volumes", "version"})
    services = doc.get("services")
    require(
        isinstance(services, dict) and 1 <= len(services) <= 16,
        "Specify 1–16 services.",
    )
    volumes = doc.get("volumes", {})
    require(isinstance(volumes, dict))
    for name, opts in volumes.items():
        slug(name)
        require(opts in (None, {}), "Only project-owned named volumes are supported.")
    used = set()
    ports = set()
    for name, s in services.items():
        slug(name)
        require(
            isinstance(s, dict)
            and set(s)
            <= {
                "image",
                "ports",
                "environment",
                "volumes",
                "restart",
                "depends_on",
                "cpus",
                "mem_limit",
                "command",
            }
        )
        require(
            re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9./_:@-]{0,255}", s.get("image", ""))
        )
        for key in ("ports", "volumes", "depends_on", "command"):
            require(
                isinstance(s.get(key, []), list)
                and all(isinstance(v, str) for v in s.get(key, []))
            )
        require(all(dep in services and dep != name for dep in s.get("depends_on", [])))
        require(
            s.get("restart", "no") in ("no", "always", "unless-stopped", "on-failure")
        )
        env = s.get("environment", {})
        if isinstance(env, list):
            require(all(isinstance(v, str) and "=" in v for v in env))
            env = s["environment"] = dict(v.split("=", 1) for v in env)
        require(isinstance(env, dict))
        for k, v in env.items():
            require(
                re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", k)
                and isinstance(v, (int, str, float))
            )
            env[k] = str(v)
        if "cpus" in s:
            require(0 < float(s["cpus"]) <= 256)
        if "mem_limit" in s:
            require(re.fullmatch(r"[1-9]\d{0,5}[mMgG]", s["mem_limit"]))
        for mount in s.get("volumes", []):
            match = re.fullmatch(
                r"([a-z][a-z0-9_-]*):(/[A-Za-z0-9_./-]+)(?::(?:ro|rw))?", mount
            )
            require(
                match and match[1] in volumes and ".." not in match[2],
                "Declare each named volume. Host paths are disabled.",
            )
            used.add(match[1])
        normalized = []
        for entry in s.get("ports", []):
            match = re.fullmatch(r"(?:(127\.0\.0\.1):)?(\d{1,5}):(\d{1,5})", entry)
            require(
                match and 0 < int(match[2]) <= 65535 and 0 < int(match[3]) <= 65535,
                "Use host:container TCP ports.",
            )
            port = int(match[2])
            require(port not in ports, f"Port {port} is published twice.")
            ports.add(port)
            normalized.append(f"127.0.0.1:{port}:{int(match[3])}")
        if normalized:
            s["ports"] = normalized
    require(
        used == set(volumes), "Every declared volume must be attached to a service."
    )
    return {"services": services, "volumes": {v: {} for v in volumes}}


def bindings(doc):
    return {
        int(mapping.split(":")[1])
        for s in doc["services"].values()
        for mapping in s.get("ports", [])
    }


def preflight(doc, previous=None):
    for port in bindings(doc) - (bindings(previous) if previous else set()):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                abort(
                    409,
                    f"Port {port} is already in use. Edit the host port before installing.",
                )


def catalog(base):
    items = {name: parse(json.dumps(doc)) for name, doc in BUILTINS.items()}
    folder = base / "catalog"
    for path in sorted(folder.glob("*.yaml")):
        try:
            name = slug(path.stem)
            if name not in items:
                items[name] = parse(path.read_text("utf8"))
        except (HTTPException, OSError, ValueError):
            continue  # One damaged file must not close the whole catalog.
    return items
