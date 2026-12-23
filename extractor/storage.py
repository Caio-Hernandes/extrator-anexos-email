"""Gravação dos arquivos em disco e tabelas do SQLite."""
import errno
import hashlib
import json
import logging
import mimetypes
from pathlib import Path

from . import config
from .filetypes import file_type
from .names import safe_name

log = logging.getLogger('extracao')


def create_tables(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS processed_v3 (account TEXT, folder BLOB, validity TEXT, uid INTEGER, rules TEXT, PRIMARY KEY(account, folder, validity, uid, rules));
        CREATE TABLE IF NOT EXISTS photos (hash TEXT PRIMARY KEY, path TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS photos_v4 (scope TEXT, hash TEXT, path TEXT NOT NULL, PRIMARY KEY(scope, hash));
        CREATE TABLE IF NOT EXISTS processed_mbox (source TEXT, folder TEXT, digest TEXT, occurrence INTEGER, rules TEXT, PRIMARY KEY(source, folder, digest, occurrence, rules));''')


def write_file(folder, name, payload, digest):
    """Grava sem sobrescrever outro conteúdo. Devolve o caminho e se o arquivo é novo."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / name
    counter = 1
    while target.exists():
        # Recupera arquivo escrito antes de eventual interrupção do SQLite.
        with target.open('rb') as f:
            h = hashlib.sha256()
            for chunk in iter(lambda: f.read(65536), b''):
                h.update(chunk)
        if h.hexdigest() == digest:
            return target, False
        target = folder / f'{Path(name).stem}_{counter}{Path(name).suffix}'
        counter += 1
    temp = target.with_name(target.name + '.part')
    with temp.open('wb') as f:
        f.write(payload)
    temp.replace(target)
    return target, True


def save_files(msg, year, db, stats, parts=(), message_key=""):
    index = 0
    invalid = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        name = part.get_filename()
        mime = part.get_content_type().lower()
        kind = file_type(mime, name, part.get_content_disposition())
        if kind not in config.FILE_TYPES:
            continue
        # Só fotos: alguns programas enviam PDF e outros anexos como inline.
        if kind == 'fotos' and not config.INCLUDE_INLINE and part.get_content_disposition() == 'inline':
            continue
        payload = part.get_payload(decode=True)
        if not payload:
            # Salva as demais antes de acusar o erro, que mantém a mensagem pendente.
            invalid.append(name)
            continue
        digest = hashlib.sha256(payload).hexdigest()
        index += 1
        scope = json.dumps([config.ORGANIZATION_MODE, config.DEDUPLICATION_MODE, list(parts) if config.DEDUPLICATION_MODE == 'folder' else [], [message_key, index] if config.DEDUPLICATION_MODE == 'none' else []], ensure_ascii=False)
        previous = db.execute('SELECT path FROM photos_v4 WHERE scope=? AND hash=?', (scope, digest)).fetchone()
        if previous and (config.OUTPUT_PATH / previous[0]).is_file():
            stats['duplicates'] += 1
            log.info('Arquivo já registrado: %s', previous[0])
            continue
        if not name and kind != 'fotos':
            # Tabela própria do Python, para não depender do registro do Windows.
            name = f"arquivo_{digest[:12]}{mimetypes.MimeTypes().guess_extension(mime) or ''}"
        elif not name:
            ext = {'jpeg': 'jpg', 'svg+xml': 'svg', 'x-icon': 'ico'}.get(mime.split('/')[-1], mime.split('/')[-1])
            name = f'foto_{digest[:12]}.{ext}'
        layout = {'year': (year,), 'folder': parts, 'folder_year': (*parts, year), 'year_folder': (year, *parts), 'year_type': (year, kind)}
        folder = config.OUTPUT_PATH.joinpath(*layout[config.ORGANIZATION_MODE])
        clean = safe_name(name)
        if config.DEDUPLICATION_MODE == "none":
            clean = f"{Path(clean).stem}_{hashlib.sha256(scope.encode()).hexdigest()[:20]}{Path(clean).suffix}"
        try:
            target, created = write_file(folder, clean, payload, digest)
        except OSError as error:
            # Disco cheio afeta todos os arquivos: interrompe. Outra recusa é só deste.
            if error.errno == errno.ENOSPC:
                raise
            log.warning('Arquivo não gravado: %s (%s)', clean, error)
            invalid.append(name)
            continue
        if created:
            stats['saved'] += 1
            stats[kind] += 1
            log.info('Arquivo salvo: %s (%d bytes)', target.name, len(payload))
        else:
            stats['duplicates'] += 1
        db.execute('INSERT OR REPLACE INTO photos_v4 VALUES (?, ?, ?)', (scope, digest, str(target.relative_to(config.OUTPUT_PATH))))
        db.commit()
    if invalid:
        raise ValueError(f'Arquivo vazio ou não gravado: {invalid!r}')
