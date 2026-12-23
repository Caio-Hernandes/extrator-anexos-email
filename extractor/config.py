"""Configurações lidas do .env e do ambiente.

Use sempre como config.NOME: importar o valor direto criaria uma cópia, que não
acompanha as mudanças feitas pelos testes.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

from .filetypes import TYPES

load_dotenv(Path(__file__).resolve().parent.parent / '.env')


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


def file_types():
    chosen = {x.strip().lower() for x in os.getenv('FILE_TYPES', '').split(',') if x.strip()} or {'fotos'}
    if not chosen <= set(TYPES):
        raise ValueError(f'FILE_TYPES: use {", ".join(TYPES)}')
    return tuple(x for x in TYPES if x in chosen)


EMAIL = os.getenv('EMAIL', '').strip()
OUTPUT_PATH = Path(os.getenv('OUTPUT_PATH', './output')).expanduser()
DB_PATH = Path(os.getenv('DB_PATH', '').strip() or (OUTPUT_PATH / 'progresso.sqlite3')).expanduser()
HOSTS = {'gmail.com': 'imap.gmail.com', 'googlemail.com': 'imap.gmail.com', 'yahoo.com': 'imap.mail.yahoo.com', 'yahoo.com.br': 'imap.mail.yahoo.com'}
INCLUDE_INLINE = env_bool('INCLUDE_INLINE', True)
TEST_LIMIT = positive_int('TEST_LIMIT', 100) if os.getenv('TEST_LIMIT', '').strip() else None
BATCH_SIZE = positive_int('BATCH_SIZE', 200)
HOST_OVERRIDE = os.getenv('IMAP_HOST', '').strip() or None
FULL_SCAN = env_bool('FULL_SCAN', False)
MAX_ATTEMPTS = positive_int('MAX_ATTEMPTS', 3)
TIMEOUT = positive_int('TIMEOUT', 90)
IMAP_PORT = positive_int('IMAP_PORT', 993)
SOURCE_TYPE = os.getenv('SOURCE_TYPE', 'imap').lower()
MBOX_PATH = Path(os.getenv('MBOX_PATH', '')).expanduser()
ORGANIZATION_MODE = os.getenv('ORGANIZATION_MODE', 'year').lower()
DEDUPLICATION_MODE = os.getenv('DEDUPLICATION_MODE', 'global').lower()
FILE_TYPES = file_types()
MIN_IMAGE_KB = positive_int('MIN_IMAGE_KB', 0) if os.getenv('MIN_IMAGE_KB', '').strip() not in {'', '0'} else 0


def rules_key():
    rules = f'v4-{INCLUDE_INLINE}-{FULL_SCAN}-{ORGANIZATION_MODE}-{DEDUPLICATION_MODE}'
    # Os padrões mantêm a chave antiga: bancos existentes continuam de onde pararam.
    if FILE_TYPES != ('fotos',):
        rules += f'-{",".join(FILE_TYPES)}'
    if MIN_IMAGE_KB:
        rules += f'-min{MIN_IMAGE_KB}'
    return rules


def remaining_test_limit(stats):
    if TEST_LIMIT is None:
        return None
    return max(0, TEST_LIMIT - stats['processed'] - stats['skipped'] - stats['errors'])
