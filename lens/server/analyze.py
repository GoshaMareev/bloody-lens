"""Translate Nginx combined logs for the Blood analyzer."""

from decimal import Decimal, ROUND_HALF_UP
import json
import re

# Combined log format with a trailing $request_time in seconds.
NGINX = re.compile(
    rb'(?P<ip>\S+) \S+ \S+ \[[^\]]+\] "\S+ (?P<path>\S+) [^"]+" (?P<status>\d{3}) \S+ "(?:[^"\\]|\\.)*" "(?:[^"\\]|\\.)*" (?P<seconds>\d+(?:\.\d+)?)'
)


def convert(line):
    match = NGINX.fullmatch(line.rstrip(b"\r\n"))
    if not match:
        return b"{}\n"
    try:
        seconds = Decimal(match["seconds"].decode())
        if seconds > 600:
            return b"{}\n"
        event = dict(
            ip=match["ip"].decode(),
            path=match["path"].decode().split("?")[0],
            status=int(match["status"]),
            ms=int((seconds * 1000).to_integral_value(rounding=ROUND_HALF_UP)),
        )
        return json.dumps(event, separators=(",", ":")).encode() + b"\n"
    except UnicodeError:
        return b"{}\n"
