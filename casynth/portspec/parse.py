"""Extract a PortSpec from a Circuit Artist level (.lua) without a Lua interpreter."""

import re

from casynth.common.ports import Port, PortSpec


class PortSpecError(Exception):
    pass


_COMB_RE = re.compile(r"comb_level\s*\(?\s*\[(=*)\[(.*?)\]\1\]", re.S)
_EASY_RE = re.compile(r"easyAddTest\s*\(")
_ADDPORT_RE = re.compile(
    r"AddPort(In|Out)\s*\(\s*(\d+)\s*,\s*(['\"])(\w+)\3\s*(?:,\s*(\w+)\s*)?\)")


def _bits(token, port=None):
    """(value, don't-care mask) of a 0/1/2 token, MSB first; each `2` bit is don't-care (value bit 0)."""
    if not token or any(c not in "012" for c in token):
        raise PortSpecError("bad binary value %r" % token)
    value = int(token.replace("2", "0"), 2)
    mask = int("".join("1" if c == "2" else "0" for c in token), 2)
    return value, mask


def _check_width(name, width):
    if width < 1:
        raise PortSpecError("port '%s' has width %d (must be at least 1)" % (name, width))


def _parse_comb(body):
    ports, cases, names, masks = [], [], [], []
    for line in body.splitlines():
        tok = line.split()
        if not tok:
            continue
        if tok[0] == "conn":
            if len(tok) < 4 or tok[1] not in ("in", "out") or not tok[2].isdigit():
                raise PortSpecError("bad conn line: %r" % line)
            _check_width(tok[3], int(tok[2]))
            # Lua 'out' = driven by the level = input of the circuit.
            ports.append(Port(tok[3], int(tok[2]), tok[1] == "out"))
        elif tok[0] == "test":
            n = len(ports)
            if len(tok) < n + 1:
                raise PortSpecError("test line has too few values: %r" % line)
            case, mask = {}, {}
            for p, t in zip(ports, tok[1:n + 1]):
                value, m = _bits(t)
                if m and p.is_input:
                    raise PortSpecError("don't-care value %r for input port '%s': %r" % (t, p.name, line))
                case[p.name] = value
                if m:
                    mask[p.name] = m
            cases.append(case)
            masks.append(mask)
            names.append(" ".join(tok[n + 1:]))
    return PortSpec(ports, cases, names, masks)


def _balanced(text, start):
    """text[start] == '{'; return the index just past the matching '}'."""
    depth = 0
    i = start
    while i < len(text):
        c = text[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise PortSpecError("unbalanced braces in level")


def _table_entries(text, key):
    """Return the top-level {...} entry bodies of the table assigned to `key`."""
    m = re.search(r"\b%s\s*=\s*\{" % key, text)
    if not m:
        return []
    start = m.end() - 1
    end = _balanced(text, start)
    inner = text[start + 1:end - 1]
    entries = []
    i = 0
    while True:
        j = inner.find("{", i)
        if j < 0:
            break
        k = _balanced(inner, j)
        entries.append(inner[j + 1:k - 1])
        i = k
    return entries


def _parse_easy(text):
    ports = []
    for e in _table_entries(text, "ports"):
        name = re.search(r"\bname\s*=\s*[\"'](\w+)[\"']", e)
        width = re.search(r"\bwidth\s*=\s*(\d+)", e)
        inp = re.search(r"\binput\s*=\s*(true|false)", e)
        if not (name and width and inp):
            raise PortSpecError("bad port entry: %r" % e)
        _check_width(name.group(1), int(width.group(1)))
        ports.append(Port(name.group(1), int(width.group(1)), inp.group(1) == "false"))
    if not ports:
        raise PortSpecError("easyAddTest without ports")
    cases, names = [], []
    for e in _table_entries(text, "cases"):
        case = {}
        for k, v in re.findall(r"\b(\w+)\s*=\s*bits\(\s*[\"']([01]+)[\"']\s*\)", e):
            case[k] = int(v, 2)
        if not case:
            continue
        nm = re.search(r"\bname\s*=\s*[\"']([^\"']*)[\"']", e)
        cases.append(case)
        names.append(nm.group(1) if nm else "")
    return PortSpec(ports, cases, names, [{} for _ in cases])


def _parse_addport(text):
    ports = []
    for m in _ADDPORT_RE.finditer(text):
        kind, width, _, name, side = m.groups()
        if side == "RIGHT":
            raise PortSpecError("ports on the RIGHT side are not supported: %s" % name)
        _check_width(name, int(width))
        # AddPortOut = driven by the level = input of the circuit.
        ports.append(Port(name, int(width), kind == "Out"))
    return PortSpec(ports, [], [])


def parse_level(text):
    m = _COMB_RE.search(text)
    if m:
        spec = _parse_comb(m.group(2))
    elif _EASY_RE.search(text):
        spec = _parse_easy(text)
    else:
        spec = _parse_addport(text)
    if not spec.ports:
        raise PortSpecError(
            "no ports found in level (unsupported level form); give the ports with --ports instead, "
            "e.g. --ports \"a:in:1,b:in:1,sum:out:1\" (name:in|out:width, comma separated, in declaration order)")
    return spec


def load_level(path):
    with open(path, encoding="utf-8") as f:
        return parse_level(f.read())


def parse_ports_arg(s):
    ports = []
    for item in s.split(","):
        parts = item.strip().split(":")
        if len(parts) != 3 or parts[1] not in ("in", "out") or not parts[2].isdigit():
            raise PortSpecError("bad port spec %r (want name:in|out:width)" % item)
        _check_width(parts[0], int(parts[2]))
        ports.append(Port(parts[0], int(parts[2]), parts[1] == "in"))
    return PortSpec(ports, [], [])
