import ipaddress
import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator


def valid_host(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return len(value) <= 253 and all(
            re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
            for label in value.rstrip(".").split(".")
        )


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)
    kind: Literal["icmp", "http", "dns", "tcp"]
    scope: Literal["local", "internet", "other"] = "internet"
    address: str = Field(min_length=1, max_length=2048)
    interval_seconds: int = Field(default=10, ge=5, le=86400)
    timeout_seconds: float = Field(default=2, ge=0.1, le=10)
    attempts: int = Field(default=1, ge=1, le=4)
    enabled: bool = True
    port: int | None = Field(default=None, ge=1, le=65535)
    dns_name: str = Field(default="example.com", min_length=1, max_length=253)
    dns_type: Literal["A", "AAAA", "MX", "TXT", "NS", "CNAME"] = "A"
    expected_status: int = Field(default=200, ge=100, le=599)

    @model_validator(mode="after")
    def check_address(self):
        if self.kind == "http":
            try:
                url = urlsplit(self.address)
                port = url.port
            except ValueError as exc:
                raise ValueError("Invalid HTTP URL or port") from exc
            if (
                url.scheme not in ("http", "https")
                or not url.hostname
                or not valid_host(url.hostname)
                or url.username is not None
                or url.password is not None
                or url.fragment
                or (port is not None and not 1 <= port <= 65535)
            ):
                raise ValueError("Use an http(s) URL without credentials or fragments")
        elif not valid_host(self.address):
            raise ValueError("Address must be an IP address or hostname, not a URL")
        if self.kind == "dns":
            try:
                ipaddress.ip_address(self.address)
            except ValueError as exc:
                raise ValueError("DNS server address must be an IP address") from exc
            if not valid_host(self.dns_name):
                raise ValueError("DNS query name must be a hostname")
        if self.kind == "tcp" and self.port is None:
            raise ValueError("TCP checks require a port")
        return self
