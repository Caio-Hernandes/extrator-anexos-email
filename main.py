"""Ponto de entrada: valida a configuração, abre o banco e executa a extração."""
import imaplib
import logging
import os
import sqlite3
import time
from getpass import getpass
from logging.handlers import RotatingFileHandler

from extractor import config
from extractor.imap import close, connect, folders, process_folder
from extractor.mbox import process_mbox
from extractor.storage import create_tables

log = logging.getLogger('extracao')


def setup():
    config.OUTPUT_PATH.mkdir(parents=True, exist_ok=True)
    log.setLevel(logging.INFO)
    fmt = logging.Formatter('%(asctime)s | %(levelname)s | %(message)s')
    for handler in (logging.StreamHandler(), RotatingFileHandler(config.OUTPUT_PATH / 'extracao.log', maxBytes=5_000_000, backupCount=3, encoding='utf-8')):
        handler.setFormatter(fmt)
        log.addHandler(handler)


def main():
    if config.SOURCE_TYPE not in {'imap', 'mbox'} or config.ORGANIZATION_MODE not in {'year', 'folder', 'folder_year', 'year_folder', 'year_type'} or config.DEDUPLICATION_MODE not in {'global', 'folder', 'none'}:
        raise ValueError('Configuração de fonte, organização ou deduplicação inválida')
    if config.SOURCE_TYPE == 'imap' and (not config.EMAIL or '@' not in config.EMAIL):
        raise ValueError('Configure EMAIL no .env')
    setup()
    host = config.HOST_OVERRIDE or config.HOSTS.get(config.EMAIL.rsplit('@', 1)[-1].lower())
    if config.SOURCE_TYPE == 'imap' and not host:
        raise ValueError('Provedor não suportado')
    if config.TEST_LIMIT is not None and config.TEST_LIMIT <= 0:
        raise ValueError('TEST_LIMIT deve ser positivo ou None')
    password = (os.getenv('APP_PASSWORD') or getpass('Senha de aplicativo: ')) if config.SOURCE_TYPE == 'imap' else None
    stats = dict(processed=0, skipped=0, downloaded=0, partial=0, filtered=0, saved=0, duplicates=0, errors=0)
    stats.update(dict.fromkeys(config.FILE_TYPES, 0))  # salvos por tipo
    client = None
    if config.SOURCE_TYPE == 'mbox' and config.DB_PATH.resolve().is_relative_to(config.MBOX_PATH.resolve()):
        raise ValueError('DB_PATH deve ficar fora do perfil Thunderbird')
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    log.info('Banco SQLite: %s', config.DB_PATH)
    with sqlite3.connect(config.DB_PATH) as db:
        # Não espera o disco a cada gravação. Numa queda de energia, as últimas
        # mensagens podem voltar a pendentes, mas o banco continua íntegro.
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA synchronous=NORMAL')
        create_tables(db)
        try:
            if config.SOURCE_TYPE == 'mbox':
                process_mbox(db, stats)
                return
            client = connect(host, password)
            names = folders(client, host)
            log.info('Servidor: %s | Pastas: %r', host, names)
            for folder, delimiter in names:
                if config.remaining_test_limit(stats) == 0:
                    break
                for attempt in range(1, config.MAX_ATTEMPTS+1):
                    try:
                        if client is None:
                            client = connect(host, password)
                        process_folder(client, folder, db, stats, delimiter)
                        break
                    except (imaplib.IMAP4.abort, OSError):
                        log.exception('Falha de conexão/I/O: tentativa %d/%d', attempt, config.MAX_ATTEMPTS)
                        close(client)
                        client = None
                        if attempt == config.MAX_ATTEMPTS:
                            raise
                        time.sleep(5*attempt)
        except KeyboardInterrupt:
            log.warning('Interrompido; progresso concluído preservado.')
        finally:
            close(client)
            log.info('Resumo da sessão: %s', stats)
            log.info('Total de arquivos registrados no banco: %d', db.execute('SELECT COUNT(*) FROM photos_v4').fetchone()[0])


if __name__ == '__main__':
    main()
