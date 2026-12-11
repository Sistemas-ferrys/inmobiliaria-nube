"""Bounded, allowlisted HTTPS with DNS pinning and no inherited proxy/redirect.

Public adapters use this transport. Ollama's separately restricted internal
transport is not accepted here. No URL, body or credential is included in errors.
"""
import http.client
import ipaddress
import json
import socket
import ssl
from dataclasses import dataclass
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, HTTPSHandler, HTTPRedirectHandler, ProxyHandler, build_opener


@dataclass(frozen=True)
class Result:
    status: int
    headers: dict
    body: bytes


def target(url, hosts=(), suffixes=()):
    try:
        parsed=urlsplit(url)
        host=(parsed.hostname or '').encode('idna').decode().lower()
        if parsed.scheme!='https' or not host or parsed.username is not None or parsed.password is not None or parsed.port not in (None,443) or parsed.fragment:
            raise ValueError()
        if any(c.isspace() or ord(c)<32 for c in url) or '\\' in url or '%' in host:
            raise ValueError()
        if host not in set(hosts) and not any(host.endswith(s) and host!=s.lstrip('.') for s in suffixes):
            raise ValueError()
    except (ValueError,UnicodeError):
        raise ValueError('Destino HTTPS no autorizado') from None
    try:
        records=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
        addresses=list(dict.fromkeys(record[4][0] for record in records))
        if not addresses:raise ValueError()
        for address in addresses:
            ip=ipaddress.ip_address(address)
            ip=ip.ipv4_mapped if isinstance(ip,ipaddress.IPv6Address) and ip.ipv4_mapped else ip
            if not ip.is_global:raise ValueError()
    except (OSError,ValueError):
        raise ValueError('Destino no público o resolución no verificable') from None
    return host,addresses


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self,host,addresses,**kwargs):
        self.addresses=addresses
        super().__init__(host,**kwargs)
    def connect(self):
        # Connect to the already-validated literal, never resolve the name twice.
        if self._tunnel_host:raise ValueError('Proxy no permitido')
        raw=None
        try:
            raw=socket.create_connection((self.addresses[0],self.port),self.timeout,self.source_address)
            self.sock=self._context.wrap_socket(raw,server_hostname=self.host)
        except Exception:
            if raw is not None:raw.close()
            raise


class PinnedHandler(HTTPSHandler):
    def __init__(self,addresses):
        super().__init__(context=ssl.create_default_context());self.addresses=addresses
    def https_open(self,request):
        def connection(host,**kwargs):return PinnedHTTPSConnection(host,self.addresses,**kwargs)
        return self.do_open(connection,request,context=self._context)


def request_bytes(url,data=None,headers=None,method=None,hosts=(),suffixes=(),timeout=35,max_bytes=2_000_000,max_request_bytes=2_000_000):
    from .deployment import external_allowed
    external_allowed('solicitud HTTPS a proveedor')
    from deploy.external import guard_http
    guard_http(url,data,method)
    if not 1<=max_bytes<=15_000_000:raise ValueError('Límite de descarga inválido')
    _,addresses=target(url,hosts,suffixes)
    if not 1<=max_request_bytes<=20_000_000:raise ValueError('Límite de solicitud inválido')
    if data is not None and len(data)>max_request_bytes:raise ValueError('Solicitud demasiado grande')
    request=Request(url,data=data,headers=headers or {},method=method)
    opener=build_opener(ProxyHandler({}),PinnedHandler(addresses),NoRedirect())
    try:
        response=opener.open(request,timeout=timeout)
    except HTTPError as error:
        result=Result(error.code,dict(error.headers or {}),b'');error.close();return result
    with response:
        length=response.headers.get('Content-Length')
        if length and int(length)>max_bytes:raise ValueError('Respuesta demasiado grande')
        body=response.read(max_bytes+1)
        if len(body)>max_bytes:raise ValueError('Respuesta demasiado grande')
        return Result(response.status,dict(response.headers),body)


def json_body(result):
    mime=next((v for k,v in result.headers.items() if k.lower()=='content-type'),'').split(';',1)[0].strip().lower()
    if mime!='application/json' and not (mime.startswith('application/') and mime.endswith('+json')):raise ValueError('El proveedor no entregó contenido JSON')
    try:return json.loads(result.body)
    except (ValueError,UnicodeError):raise ValueError('Respuesta JSON no válida del proveedor') from None


def json_request(url,data=None,headers=None,method=None,hosts=()):
    result=request_bytes(url,json.dumps(data).encode() if data is not None else None,{'Content-Type':'application/json',**(headers or {})},method,hosts=hosts)
    if not 200<=result.status<300:raise HTTPError('provider',result.status,'Proveedor no disponible',{},None)
    return json_body(result)
