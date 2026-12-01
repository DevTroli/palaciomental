"""Expressões conservadoras compatíveis com o contrato atual do Safe Browsing."""

import base64
import hashlib
import re
from urllib.parse import unquote_to_bytes, urlsplit

import tldextract

suffixes = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None,
                                include_psl_private_domains=True)


def unescape(value):
    value = value.encode('utf-8')
    for _ in range(32):
        decoded = unquote_to_bytes(value)
        if decoded == value:
            return value
        value = decoded
    raise ValueError('Codificação excessiva')


def escape(value):
    return ''.join(f'%{byte:02X}' if byte <= 32 or byte >= 127 or byte in (35, 37)
                   else chr(byte) for byte in value)


def candidates(url):
    if not isinstance(url, str) or len(url) > 500 or any(ord(c) < 32 or ord(c) == 127 for c in url):
        return None
    try:
        uri = urlsplit(url)
        host = (uri.hostname or '').encode('idna').decode('ascii').lower()
        if (uri.scheme not in ('http', 'https') or uri.username is not None or uri.port == 0
                or not re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)+', host)):
            return None
        domain = suffixes(host)
        root = domain.top_domain_under_public_suffix
        if not domain.suffix or not root:
            return None
        raw = re.sub(b'/+', b'/', unescape(uri.path or '/'))
        if not raw.startswith(b'/') or b'?' in raw:
            return None
        parts = []
        for part in raw.split(b'/'):
            if part == b'..':
                if parts:
                    parts.pop()
            elif part not in (b'', b'.'):
                parts.append(part)
        path = b'/' + b'/'.join(parts)
        if parts and raw.endswith((b'/', b'/.', b'/..')):
            path += b'/'
        path = escape(path)
        has_query = '?' in url.split('#', 1)[0]
        paths = [path + '?' + escape(unescape(uri.query))] if has_query else []
        paths = list(dict.fromkeys([*paths, path, '/']))
        for match in re.finditer('/', path[1:]):
            if len(paths) >= (6 if has_query else 5):
                break
            prefix = path[:match.start() + 2]
            if prefix not in paths:
                paths.append(prefix)
        labels = host.split('.')
        start = len(labels) - len(root.split('.'))
        hosts = list(dict.fromkeys([host, *['.'.join(labels[i:]) for i in range(start, max(-1, start - 4), -1)]]))
        hashes = tuple(hashlib.sha256((h + p).encode()).digest() for h in hosts for p in paths)
        prefixes = tuple(dict.fromkeys(base64.b64encode(h[:4]).decode() for h in hashes))
        return hashes, prefixes
    except (ValueError, UnicodeError):
        return None
