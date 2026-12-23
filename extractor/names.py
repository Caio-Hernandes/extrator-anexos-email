"""Nomes de pastas e arquivos seguros para o sistema."""
import base64
import hashlib
import re
from pathlib import Path


def decode_folder(name):
    def decode(match):
        value = match.group(1)
        if not value:
            return '&'
        try:
            return base64.b64decode(value.replace(',', '/') + '=' * (-len(value) % 4), validate=True).decode('utf-16-be')
        except (ValueError, UnicodeError):
            return match.group(0)
    return re.sub(r'&([A-Za-z0-9+,]*)-', decode, name)


def folder_component(name):
    decoded = decode_folder(name)
    clean = safe_name(decoded)
    if clean != decoded:
        clean += '_' + hashlib.sha256(decoded.encode()).hexdigest()[:10]
    return clean


def imap_folder_parts(folder, delimiter):
    name = re.sub(rb'\\(.)', rb'\1', folder[1:-1]).decode('utf-8', errors='replace')
    return tuple(folder_component(x) for x in (name.split(delimiter) if delimiter else [name]))


def safe_name(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .') or 'foto'
    stem, suffix = Path(name).stem, Path(name).suffix
    if stem.split('.')[0].upper() in {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}:
        stem = '_' + stem
    return stem[:100] + suffix[:15]
