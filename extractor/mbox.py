"""Leitura de arquivos MBOX do Thunderbird."""
import hashlib
import logging
import mailbox
import os
import time
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime

from . import config
from .names import folder_component
from .storage import save_files

log = logging.getLogger('extracao')


def process_mbox(db, stats):
    if not os.getenv('MBOX_PATH') or not config.MBOX_PATH.is_dir():
        raise ValueError('Configure MBOX_PATH com o diretório do Thunderbird')
    if config.OUTPUT_PATH.resolve().is_relative_to(config.MBOX_PATH.resolve()):
        raise ValueError('OUTPUT_PATH deve ficar fora do perfil Thunderbird')
    for path in sorted(config.MBOX_PATH.rglob('*')):
        remaining = config.remaining_test_limit(stats)
        if remaining == 0:
            break
        if not path.is_file() or path.is_symlink():
            continue
        with path.open('rb') as f:
            if not f.read(5) == b'From ':
                continue
        relative = path.relative_to(config.MBOX_PATH)
        parts = tuple(folder_component(x[:-4] if x.endswith('.sbd') and i < len(relative.parts)-1 else x) for i, x in enumerate(relative.parts))
        before = path.stat()
        box = mailbox.mbox(path, create=False)
        try:
            keys = list(box.iterkeys())
            if remaining is not None:
                keys = keys[:remaining]
            log.info('MBOX %s: %d mensagens', relative, len(keys))
            start = time.monotonic()
            occurrences = {}
            for i, key in enumerate(keys, 1):
                try:
                    raw = box.get_bytes(key)
                    digest = hashlib.sha256(raw).hexdigest()
                    occurrences[digest] = occurrences.get(digest, 0) + 1
                    identity = (str(config.MBOX_PATH.resolve()), str(relative), digest, occurrences[digest], config.rules_key())
                    if db.execute('SELECT 1 FROM processed_mbox WHERE source=? AND folder=? AND digest=? AND occurrence=? AND rules=?', identity).fetchone():
                        stats['skipped'] += 1
                        continue
                    msg = BytesParser(policy=policy.default).parsebytes(raw)
                    if msg.get('X-Mozilla-Status') and int(msg['X-Mozilla-Status'], 16) & 0x0400:
                        raise ValueError('Mensagem parcial/offline incompleta')
                    try:
                        year = str(parsedate_to_datetime(str(msg['Date'])).year)
                    except (ValueError, TypeError, OverflowError, AttributeError):
                        year = 'ano_desconhecido'
                    save_files(msg, year, db, stats, parts, repr(identity))
                    db.execute('INSERT INTO processed_mbox VALUES (?, ?, ?, ?, ?)', identity)
                    db.commit()
                    stats['processed'] += 1
                except Exception:
                    db.rollback()
                    stats['errors'] += 1
                    log.exception('Erro MBOX %s mensagem %s', relative, key)
                finally:
                    if i % config.BATCH_SIZE == 0 or i == len(keys):
                        log.info('MBOX %s: %d/%d | %.1f emails/s | %s', relative, i, len(keys), i / max(time.monotonic()-start, .001), stats)
        finally:
            box.close()
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise RuntimeError('MBOX alterado durante leitura; feche Thunderbird e execute novamente')
