import email
import mailbox
import json
from email.utils import parsedate_to_datetime
import os
from dotenv import load_dotenv
import base64
import quopri
from email.parser import BytesParser
import hashlib
import imaplib
import logging
import re
import sqlite3
import ssl
import time
from email import policy
from getpass import getpass
from pathlib import Path
from logging.handlers import RotatingFileHandler

load_dotenv(Path(__file__).resolve().parent / '.env')


def env_bool(name, default):
    value = os.getenv(name, str(default)).strip().lower()
    if value not in {'true', 'false', '1', '0'}:
        raise ValueError(f'{name}: use true ou false')
    return value in {'true', '1'}


def positive_int(name, default):
    value = int(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f'{name} deve ser positivo')
    return value


EMAIL = os.getenv('EMAIL', '').strip()
OUTPUT_PATH = Path(os.getenv('OUTPUT_PATH', './output')).expanduser()
DB_PATH = Path(os.getenv('DB_PATH', '').strip() or (OUTPUT_PATH / 'progresso.sqlite3')).expanduser()
HOSTS = {'gmail.com': 'imap.gmail.com', 'googlemail.com': 'imap.gmail.com', 'yahoo.com': 'imap.mail.yahoo.com', 'yahoo.com.br': 'imap.mail.yahoo.com'}
EXTENSIONS = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.tif', '.tiff', '.heic', '.heif', '.avif'}
INCLUDE_INLINE = env_bool('INCLUDE_INLINE', True)
TEST_LIMIT = positive_int('TEST_LIMIT', 100) if os.getenv('TEST_LIMIT', '').strip() else None
BATCH_SIZE = positive_int('BATCH_SIZE', 200)
HOST_OVERRIDE = os.getenv('IMAP_HOST', '').strip() or None
FULL_SCAN = env_bool('FULL_SCAN', False)
MAX_ATTEMPTS = positive_int('MAX_ATTEMPTS', 3)
TIMEOUT = positive_int('TIMEOUT', 90)
IMAP_PORT = positive_int('IMAP_PORT', 993)
EXCLUDE_FLAGS = {b'\\trash', b'\\junk', b'\\spam', b'\\noselect'}
SOURCE_TYPE = os.getenv('SOURCE_TYPE', 'imap').lower()
MBOX_PATH = Path(os.getenv('MBOX_PATH', '')).expanduser()
ORGANIZATION_MODE = os.getenv('ORGANIZATION_MODE', 'year').lower()
DEDUPLICATION_MODE = os.getenv('DEDUPLICATION_MODE', 'global').lower()
log = logging.getLogger('extracao')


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


def rules_key():
    return f'v4-{INCLUDE_INLINE}-{FULL_SCAN}-{ORGANIZATION_MODE}-{DEDUPLICATION_MODE}'



def setup():
    OUTPUT_PATH.mkdir(parents=True, exist_ok=True)
    log.setLevel(logging.INFO)
    fmt = logging.Formatter('%(asctime)s | %(levelname)s | %(message)s')
    for handler in (logging.StreamHandler(), RotatingFileHandler(OUTPUT_PATH / 'extracao.log', maxBytes=5_000_000, backupCount=3, encoding='utf-8')):
        handler.setFormatter(fmt)
        log.addHandler(handler)


def connect(host, password):
    client = imaplib.IMAP4_SSL(host, IMAP_PORT, ssl_context=ssl.create_default_context(), timeout=TIMEOUT)
    try:
        client.login(EMAIL, password)
    except Exception:
        client.shutdown()
        raise
    return client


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
        if host == 'imap.gmail.com' and ORGANIZATION_MODE == 'year' and DEDUPLICATION_MODE == 'global' and b'\\all' in flags:
            return [(name, delimiter)]
        eligible.append((name, delimiter))
    if host == 'imap.gmail.com' and ORGANIZATION_MODE == 'year' and DEDUPLICATION_MODE == 'global':
        for name, delimiter in eligible:
            if name.lower() in (b'"[gmail]/all mail"', b'"[googlemail]/all mail"'):
                return [(name, delimiter)]
        log.warning('All Mail não localizada; percorrendo pastas disponíveis.')
    return eligible


def safe_name(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .') or 'foto'
    stem, suffix = Path(name).stem, Path(name).suffix
    if stem.split('.')[0].upper() in {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}:
        stem = '_' + stem
    return stem[:100] + suffix[:15]


def save_images(msg, year, db, stats, parts=(), message_key=""):
    image_index = 0
    invalid = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        name = part.get_filename()
        mime = part.get_content_type().lower()
        if not (mime.startswith('image/') or (name and Path(name).suffix.lower() in EXTENSIONS)):
            continue
        if not INCLUDE_INLINE and part.get_content_disposition() == 'inline':
            continue
        payload = part.get_payload(decode=True)
        if not payload:
            # Salva as demais antes de acusar o erro, que mantém a mensagem pendente.
            invalid.append(name)
            continue
        digest = hashlib.sha256(payload).hexdigest()
        image_index += 1
        scope = json.dumps([ORGANIZATION_MODE, DEDUPLICATION_MODE, list(parts) if DEDUPLICATION_MODE == 'folder' else [], [message_key, image_index] if DEDUPLICATION_MODE == 'none' else []], ensure_ascii=False)
        previous = db.execute('SELECT path FROM photos_v4 WHERE scope=? AND hash=?', (scope, digest)).fetchone()
        if previous and (OUTPUT_PATH / previous[0]).is_file():
            stats['duplicates'] += 1
            log.info('Foto já registrada: %s', previous[0])
            continue
        if not name:
            ext = {'jpeg': 'jpg', 'svg+xml': 'svg', 'x-icon': 'ico'}.get(mime.split('/')[-1], mime.split('/')[-1])
            name = f'foto_{digest[:12]}.{ext}'
        layout = {'year': (year,), 'folder': parts, 'folder_year': (*parts, year), 'year_folder': (year, *parts)}
        folder = OUTPUT_PATH.joinpath(*layout[ORGANIZATION_MODE])
        folder.mkdir(parents=True, exist_ok=True)
        clean = safe_name(name)
        if DEDUPLICATION_MODE == "none":
            clean = f"{Path(clean).stem}_{hashlib.sha256(scope.encode()).hexdigest()[:20]}{Path(clean).suffix}"
        target = folder / clean
        counter = 1
        while target.exists():
            # Recupera arquivo escrito antes de eventual interrupção do SQLite.
            with target.open('rb') as f:
                h = hashlib.sha256()
                for chunk in iter(lambda: f.read(65536), b''):
                    h.update(chunk)
            if h.hexdigest() == digest:
                break
            target = folder / f'{Path(clean).stem}_{counter}{Path(clean).suffix}'
            counter += 1
        if not target.exists():
            temp = target.with_name(target.name + '.part')
            with temp.open('wb') as f:
                f.write(payload)
            temp.replace(target)
            stats['saved'] += 1
            log.info('Foto salva: %s (%d bytes)', target.name, len(payload))
        else:
            stats['duplicates'] += 1
        db.execute('INSERT OR REPLACE INTO photos_v4 VALUES (?, ?, ?)', (scope, digest, str(target.relative_to(OUTPUT_PATH))))
        db.commit()
    if invalid:
        raise ValueError(f'Imagem vazia ou inválida: {invalid!r}')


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


def plan(node, prefix=''):
    # None = fallback integral; lista vazia = somente texto seguro.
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
    # Nomes RFC2231, MIME genérico e formatos antigos: parser completo.
    if typ == b'IMAGE':
        return [prefix or '1']
    if typ == b'TEXT' and sub in (b'PLAIN', b'HTML'):
        params = node[2]
        if params != b'NIL' and (not isinstance(params, list) or len(params)%2 or any(k.upper() != b'CHARSET' for k in params[::2])):
            return None
        if len(node) < 8 or node[3] != b'NIL':
            return None
        # Disposition (após linhas e MD5), se presente.
        if len(node) > 9 and node[9] != b'NIL':
            return None
        return []
    # Outros tipos podem ocultar imagens com nomes ou MIME incorretos.
    return None


def candidates(client, uids):
    result = {uid: (None, None) for uid in uids}
    if FULL_SCAN or not uids:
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
    if msg.is_multipart() or not msg.get_content_type().startswith('image/') or not msg.get_payload(decode=True):
        raise ValueError('Parte parcial inválida')
    return msg


def remaining_test_limit(stats):
    if TEST_LIMIT is None:
        return None
    return max(0, TEST_LIMIT - stats['processed'] - stats['skipped'] - stats['errors'])


def process_folder(client, folder, db, stats, delimiter=None):
    remaining = remaining_test_limit(stats)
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
    rules = rules_key()
    log.info('Pasta %r: %d mensagens', folder, total)
    for offset in range(0, total, BATCH_SIZE):
        batch = uids[offset:offset+BATCH_SIZE]
        pending = []
        for uid in batch:
            key = (EMAIL.lower(), folder, validity, int(uid), rules)
            if db.execute('SELECT 1 FROM processed_v3 WHERE account=? AND folder=? AND validity=? AND uid=? AND rules=?', key).fetchone():
                stats['skipped'] += 1
            else:
                pending.append(uid)
        possible = candidates(client, pending)
        for uid in pending:
            key = (EMAIL.lower(), folder, validity, int(uid), rules)
            try:
                sections, year = possible[uid]
                if DEDUPLICATION_MODE == 'none':
                    sections = None
                if sections:
                    try:
                        for section in sections:
                            save_images(partial_message(client, uid, section), year, db, stats, parts, repr(key))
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
                    save_images(msg, year, db, stats, parts, repr(key))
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


def process_mbox(db, stats):
    if not os.getenv('MBOX_PATH') or not MBOX_PATH.is_dir():
        raise ValueError('Configure MBOX_PATH com o diretório do Thunderbird')
    if OUTPUT_PATH.resolve().is_relative_to(MBOX_PATH.resolve()):
        raise ValueError('OUTPUT_PATH deve ficar fora do perfil Thunderbird')
    for path in sorted(MBOX_PATH.rglob('*')):
        remaining = remaining_test_limit(stats)
        if remaining == 0:
            break
        if not path.is_file() or path.is_symlink():
            continue
        with path.open('rb') as f:
            if not f.read(5) == b'From ':
                continue
        relative = path.relative_to(MBOX_PATH)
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
                    identity = (str(MBOX_PATH.resolve()), str(relative), digest, occurrences[digest], rules_key())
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
                    save_images(msg, year, db, stats, parts, repr(identity))
                    db.execute('INSERT INTO processed_mbox VALUES (?, ?, ?, ?, ?)', identity)
                    db.commit()
                    stats['processed'] += 1
                except Exception:
                    db.rollback()
                    stats['errors'] += 1
                    log.exception('Erro MBOX %s mensagem %s', relative, key)
                finally:
                    if i % BATCH_SIZE == 0 or i == len(keys):
                        log.info('MBOX %s: %d/%d | %.1f emails/s | %s', relative, i, len(keys), i / max(time.monotonic()-start, .001), stats)
        finally:
            box.close()
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise RuntimeError('MBOX alterado durante leitura; feche Thunderbird e execute novamente')


def close(client):
    if client:
        try:
            client.logout()
        except Exception:
            pass


def main():
    if SOURCE_TYPE not in {'imap', 'mbox'} or ORGANIZATION_MODE not in {'year', 'folder', 'folder_year', 'year_folder'} or DEDUPLICATION_MODE not in {'global', 'folder', 'none'}:
        raise ValueError('Configuração de fonte, organização ou deduplicação inválida')
    if SOURCE_TYPE == 'imap' and (not EMAIL or '@' not in EMAIL):
        raise ValueError('Configure EMAIL no .env')
    setup()
    host = HOST_OVERRIDE or HOSTS.get(EMAIL.rsplit('@', 1)[-1].lower())
    if SOURCE_TYPE == 'imap' and not host:
        raise ValueError('Provedor não suportado')
    if TEST_LIMIT is not None and TEST_LIMIT <= 0:
        raise ValueError('TEST_LIMIT deve ser positivo ou None')
    password = (os.getenv('APP_PASSWORD') or getpass('Senha de aplicativo: ')) if SOURCE_TYPE == 'imap' else None
    stats = dict(processed=0, skipped=0, downloaded=0, partial=0, filtered=0, saved=0, duplicates=0, errors=0)
    client = None
    if SOURCE_TYPE == 'mbox' and DB_PATH.resolve().is_relative_to(MBOX_PATH.resolve()):
        raise ValueError('DB_PATH deve ficar fora do perfil Thunderbird')
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    log.info('Banco SQLite: %s', DB_PATH)
    with sqlite3.connect(DB_PATH) as db:
        db.executescript('''CREATE TABLE IF NOT EXISTS processed_v3 (account TEXT, folder BLOB, validity TEXT, uid INTEGER, rules TEXT, PRIMARY KEY(account, folder, validity, uid, rules));
        CREATE TABLE IF NOT EXISTS photos (hash TEXT PRIMARY KEY, path TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS photos_v4 (scope TEXT, hash TEXT, path TEXT NOT NULL, PRIMARY KEY(scope, hash));
        CREATE TABLE IF NOT EXISTS processed_mbox (source TEXT, folder TEXT, digest TEXT, occurrence INTEGER, rules TEXT, PRIMARY KEY(source, folder, digest, occurrence, rules));''')
        try:
            if SOURCE_TYPE == 'mbox':
                process_mbox(db, stats)
                return
            client = connect(host, password)
            names = folders(client, host)
            log.info('Servidor: %s | Pastas: %r', host, names)
            for folder, delimiter in names:
                if remaining_test_limit(stats) == 0:
                    break
                for attempt in range(1, MAX_ATTEMPTS+1):
                    try:
                        if client is None:
                            client = connect(host, password)
                        process_folder(client, folder, db, stats, delimiter)
                        break
                    except (imaplib.IMAP4.abort, OSError):
                        log.exception('Falha de conexão/I/O: tentativa %d/%d', attempt, MAX_ATTEMPTS)
                        close(client)
                        client = None
                        if attempt == MAX_ATTEMPTS:
                            raise
                        time.sleep(5*attempt)
        except KeyboardInterrupt:
            log.warning('Interrompido; progresso concluído preservado.')
        finally:
            close(client)
            log.info('Resumo da sessão: %s', stats)
            log.info('Registros de fotos V4: %d', db.execute('SELECT COUNT(*) FROM photos_v4').fetchone()[0])


if __name__ == '__main__':
    main()
