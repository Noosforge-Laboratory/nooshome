"""Remove secrets from log text before it leaves the helper or the web server."""
import re

_RULES = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), "•••"),
    (re.compile(r"(?im)((?:set-)?cookie\s*:\s*).+$"), r"\1•••"),
    (re.compile(r"(?i)(authorization[\"']?\s*[:=]\s*[\"']?)(?:(?:bearer|basic|digest)\s+)?[^\s\"',;]+"), r"\1•••"),
    (re.compile(r"(?i)((?:[\w-]*(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|credential|session[_-]?id|dsn|database_url)[\w-]*)[\"']?\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s\"',;&}]+)"), r"\1•••"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[\w.~+/=-]{8,}"), r"\1 •••"),
    (re.compile(r"(\b[a-z][\w+.-]*://[^\s:/@]*:)[^\s@/]+@"), r"\1•••@"),
    (re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}(?:\.[\w-]*)?"), "•••"),
    (re.compile(r"\b(?:sk|pk|rk|ghp|gho|ghs|github_pat|glpat|xox[abprs]|AKIA|AIza|hf)[-_\w]{12,}"), "•••"),
    (re.compile(r"\b\d{8,10}:[\w-]{30,}"), "•••"),
]
_CONTROL = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]|[\x00-\x08\x0b-\x1f\x7f]")

def redact(text):
    text = _CONTROL.sub("", text)
    for rx, to in _RULES: text = rx.sub(to, text)
    return text
