"""Leitura por IMAP: conexão, pastas e download seletivo."""
import email
import imaplib
import logging
import re
import ssl
import time
from email import policy
from email.parser import BytesParser

from . import config
from .filetypes import file_type
from .names import imap_folder_parts
from .storage import save_files

EXCLUDE_FLAGS = {b'\\trash', b'\\junk', b'\\spam', b'\\noselect'}
# Só dizem como exibir o texto; qualquer outro (como NAME) pode indicar um anexo.
TEXT_PARAMS = {b'CHARSET', b'FORMAT', b'DELSP'}
log = logging.getLogger('extracao')


def connect(host, password):
    client = imaplib.IMAP4_SSL(host, config.IMAP_PORT, ssl_context=ssl.create_default_context(), timeout=config.TIMEOUT)
    try:
        client.login(config.EMAIL, password)
    except Exception:
        client.shutdown()
        raise
    return client


def close(client):
    if client:
        try:
            client.logout()
        except Exception:
            pass


def folders(client, host):
    status, rows = client.list()
    if status != 'OK':
        raise RuntimeError(f'LIST falhou: {rows!r}')
    eligible = []
    for row in rows:
        if not isinstance(row, bytes):
            raise RuntimeError(f'LIST não suportado: {row!r}')
        match = re.fullmatch(rb'\((.*?)\) (?:"(?:\\.|[^"\\])*"|NIL) (.+)', row)
        if not match:
            raise RuntimeError(f'LIST não reconhecido: {row!r}')
        flags, name = match.groups()
        delimiter_match = re.match(rb'\(.*?\) ("(?:\\.|[^"\\])*"|NIL) ', row)
        raw_delimiter = delimiter_match.group(1)
        delimiter = None if raw_delimiter == b'NIL' else re.sub(rb'\\(.)', rb'\1', raw_delimiter[1:-1]).decode()
        flags = set(flags.lower().split())
        if EXCLUDE_FLAGS & flags:
            continue
        name = name if name.startswith(b'"') else b'"' + name.replace(b'\\', b'\\\\').replace(b'"', b'\\"') + b'"'
        if host == 'imap.gmail.com' and config.ORGANIZATION_MODE in ('year', 'year_type') and config.DEDUPLICATION_MODE == 'global' and b'\\all' in flags:
            return [(name, delimiter)]
        eligible.append((name, delimiter))
    if host == 'imap.gmail.com' and config.ORGANIZATION_MODE in ('year', 'year_type') and config.DEDUPLICATION_MODE == 'global':
        for name, delimiter in eligible:
            if name.lower() in (b'"[gmail]/all mail"', b'"[googlemail]/all mail"'):
                return [(name, delimiter)]
        log.warning('All Mail não localizada; percorrendo pastas disponíveis.')
    return eligible


def parse_structure(raw):
    tokens = re.findall(rb'"(?:\\.|[^"\\])*"|[()]|[^\s()"]+', raw)
    def read(i):
        t = tokens[i]
        if t == b'(':
            out = []
            i += 1
            while tokens[i] != b')':
                v, i = read(i)
                out.append(v)
            return out, i + 1
        if t == b')' or t.startswith(b'{'):
            raise ValueError('Estrutura inesperada')
        return (re.sub(rb'\\(.)', rb'\1', t[1:-1]) if t.startswith(b'"') else t), i+1
    node, end = read(0)
    if end != len(tokens):
        raise ValueError('Estrutura incompleta')
    return node


def structure_name(params, disposition):
    """Nome do arquivo no BODYSTRUCTURE, ou None se só o cabeçalho completo resolver."""
    sources = [disposition[1] if isinstance(disposition, list) and len(disposition) > 1 else None, params]
    for source, wanted in zip(sources, (b'FILENAME', b'NAME')):
        if not isinstance(source, list):
            continue
        fields = {key.upper(): value for key, value in zip(source[::2], source[1::2])}
        # Nome dividido ou codificado (RFC 2231), ou com acento sem codificação.
        if any(b'*' in key for key in fields) or not fields.get(wanted, b'').isascii():
            return None
        if fields.get(wanted):
            return fields[wanted].decode()
    return None


def plan(node, prefix=''):
    # None = fallback integral; lista vazia = nada a baixar.
    if not isinstance(node, list) or not node:
        return None
    if isinstance(node[0], list):
        children = []
        for i, child in enumerate(node, 1):
            if not isinstance(child, list):
                if child.upper() not in (b'MIXED', b'ALTERNATIVE', b'RELATED', b'PARALLEL', b'SIGNED'):
                    return None
                return children
            result = plan(child, f'{prefix}.{i}' if prefix else str(i))
            if result is None:
                return None
            children.extend(result)
        return None
    if len(node) < 7 or not all(isinstance(x, bytes) for x in node[:2]):
        return None
    typ, sub = (x.upper() for x in node[:2])
    section = [prefix or '1']
    if typ == b'IMAGE':
        # O tamanho informado é o codificado, sempre maior ou igual ao real.
        too_small = node[6].isdigit() and int(node[6]) < config.MIN_IMAGE_KB * 1024
        return section if 'fotos' in config.FILE_TYPES and not too_small else []
    # Texto sem nome e sem marca de anexo é o corpo do e-mail, em qualquer formato.
    if typ == b'TEXT':
        params = node[2]
        if params != b'NIL' and (not isinstance(params, list) or len(params)%2 or any(k.upper() not in TEXT_PARAMS for k in params[::2])):
            return None
        if len(node) < 8:
            return None
        # Disposition (após linhas e MD5), se presente.
        if len(node) > 9 and node[9] != b'NIL':
            return None
        return []
    # Mensagem encaminhada pode ter anexos dentro; sem nome não dá para classificar.
    if typ == b'MESSAGE' or len(node) < 9:
        return None
    name = structure_name(node[2], node[8])
    if name is None:
        return None
    if file_type(f'{typ.decode()}/{sub.decode()}'.lower(), name) in config.FILE_TYPES:
        return section
    # Só descarta com extensão conhecida: o servidor pode informar um nome incompleto.
    return None if file_type('', name) == 'outros' else []


def candidates(client, uids):
    result = {uid: (None, None) for uid in uids}
    if config.FULL_SCAN or not uids:
        return result
    try:
        status, rows = client.uid('FETCH', b','.join(uids), '(UID INTERNALDATE BODYSTRUCTURE)')
    except imaplib.IMAP4.abort:
        raise
    except imaplib.IMAP4.error:
        return result
    if status != 'OK':
        return result
    for row in rows:
        if not isinstance(row, bytes):
            continue
        # A ordem dos atributos pode variar; respostas literais usam fallback.
        # Aceita atributos em qualquer ordem; BODYSTRUCTURE é uma lista balanceada.
        head = re.match(rb'\d+ \(', row)
        if not head or not row.endswith(b')'):
            continue
        try:
            attrs = parse_structure(row[head.end()-1:])
            if len(attrs) % 2:
                continue
            fields = dict(zip(attrs[::2], attrs[1::2]))
            uid, date, body = fields[b'UID'], fields[b'INTERNALDATE'], fields[b'BODYSTRUCTURE']
        except (ValueError, IndexError, KeyError, TypeError, AttributeError, RecursionError):
            continue
        if uid not in result:
            continue
        try:
            year = re.search(rb'-(\d{4}) ', date).group(1).decode()
            result[uid] = (plan(body), year)
        except (ValueError, IndexError, AttributeError, TypeError, RecursionError):
            pass
    return result


def partial_message(client, uid, section):
    query = f'(BODY.PEEK[{section}.MIME] BODY.PEEK[{section}])'
    status, rows = client.uid('FETCH', uid, query)
    if status != 'OK':
        raise ValueError('FETCH parcial recusado')
    parts = {}
    for item in rows:
        if isinstance(item, tuple):
            match = re.search(rb'BODY\[([^\]]+)\]', item[0], re.I)
            if match:
                parts[match.group(1).decode().upper()] = item[1]
    header = parts[section+'.MIME']
    body = parts[section]
    msg = BytesParser(policy=policy.default).parsebytes(header.rstrip(b'\r\n') + b'\r\n\r\n' + body)
    kind = file_type(msg.get_content_type().lower(), msg.get_filename(), msg.get_content_disposition())
    if msg.is_multipart() or kind not in config.FILE_TYPES or not msg.get_payload(decode=True):
        raise ValueError('Parte parcial inválida')
    return msg


def process_folder(client, folder, db, stats, delimiter=None):
    remaining = config.remaining_test_limit(stats)
    if remaining == 0:
        return
    parts = imap_folder_parts(folder, delimiter)
    status, data = client.select(folder, readonly=True)
    if status != 'OK':
        raise RuntimeError(f'SELECT falhou: {data!r}')
    _, validity = client.response('UIDVALIDITY')
    if not validity or not validity[0] or not validity[0].isdigit():
        raise RuntimeError('Servidor não informou UIDVALIDITY')
    validity = validity[0].decode()
    status, data = client.uid('SEARCH', None, 'ALL')
    if status != 'OK':
        raise RuntimeError(f'SEARCH falhou: {data!r}')
    uids = data[0].split()
    if remaining is not None:
        uids = uids[-remaining:]
    total = len(uids)
    start = time.monotonic()
    rules = config.rules_key()
    log.info('Pasta %r: %d mensagens', folder, total)
    for offset in range(0, total, config.BATCH_SIZE):
        batch = uids[offset:offset+config.BATCH_SIZE]
        pending = []
        for uid in batch:
            key = (config.EMAIL.lower(), folder, validity, int(uid), rules)
            if db.execute('SELECT 1 FROM processed_v3 WHERE account=? AND folder=? AND validity=? AND uid=? AND rules=?', key).fetchone():
                stats['skipped'] += 1
            else:
                pending.append(uid)
        possible = candidates(client, pending)
        for uid in pending:
            key = (config.EMAIL.lower(), folder, validity, int(uid), rules)
            try:
                sections, year = possible[uid]
                if config.DEDUPLICATION_MODE == 'none':
                    sections = None
                if sections:
                    try:
                        for section in sections:
                            save_files(partial_message(client, uid, section), year, db, stats, parts, repr(key))
                        stats['partial'] += 1
                    except (imaplib.IMAP4.abort, OSError):
                        raise
                    except Exception:
                        log.warning('Extração parcial falhou UID %s; fallback integral', uid)
                        sections = None
                if sections is None:
                    status, data = client.uid('FETCH', uid, '(INTERNALDATE BODY.PEEK[])')
                    if status != 'OK':
                        raise RuntimeError(f'FETCH falhou: {data!r}')
                    item = next((x for x in data if isinstance(x, tuple)), None)
                    if item is None:
                        raise RuntimeError('Mensagem não retornada')
                    date = re.search(rb'INTERNALDATE "\s*\d{1,2}-[A-Za-z]{3}-(\d{4}) ', item[0])
                    year = date.group(1).decode() if date else 'ano_desconhecido'
                    msg = email.message_from_bytes(item[1], policy=policy.default)
                    save_files(msg, year, db, stats, parts, repr(key))
                    stats['downloaded'] += 1
                elif not sections:
                    stats['filtered'] += 1
                db.execute('INSERT INTO processed_v3 VALUES (?, ?, ?, ?, ?)', key)
                db.commit()
                stats['processed'] += 1
            except (imaplib.IMAP4.abort, OSError):
                raise
            except Exception:
                db.rollback()
                stats['errors'] += 1
                log.exception('Erro pasta %r UID %s; mensagem pendente', folder, uid.decode())
        db.commit()
        done = offset + len(batch)
        speed = done / max(time.monotonic() - start, 0.001)
        log.info('Pasta %r: %d/%d (%.1f%%) | %.1f emails/s | ETA %.0fs | sessão: %s', folder, done, total, 100*done/total, speed, (total-done)/speed, stats)
