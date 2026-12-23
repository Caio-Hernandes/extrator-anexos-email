"""Isola os testes da máquina: sem .env, sem rede e sem a pasta de saída real."""
import os
import sqlite3
from collections import Counter
from unittest.mock import patch

import pytest

# O main.py lê o .env e o ambiente ao ser importado. Aqui ele é importado sem
# nenhum dos dois, então os testes sempre partem dos valores padrão.
with patch('dotenv.load_dotenv'), patch.dict(os.environ, clear=True):
    import main


@pytest.fixture
def configure(monkeypatch):
    """Muda configurações só durante o teste: configure(ORGANIZATION_MODE='folder').

    É o único lugar que sabe onde as configurações ficam. Ao separar o main.py em
    módulos, basta ajustar aqui.
    """
    def apply(**settings):
        for name, value in settings.items():
            monkeypatch.setattr(main, name, value)
    return apply


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch, configure):
    mbox_path = tmp_path / 'mbox'
    mbox_path.mkdir()
    configure(
        OUTPUT_PATH=tmp_path / 'output',
        DB_PATH=tmp_path / 'dados' / 'progresso.sqlite3',
        MBOX_PATH=mbox_path,
        EMAIL='teste@exemplo.com',
        HOST_OVERRIDE='imap.exemplo.com',
    )
    # Estas duas o main.py lê de novo durante a execução.
    monkeypatch.setenv('MBOX_PATH', str(mbox_path))
    monkeypatch.setenv('APP_PASSWORD', 'senha-de-teste')

    def no_network(*args, **kwargs):
        raise AssertionError('Teste tentou abrir uma conexão IMAP real')
    monkeypatch.setattr(main.imaplib, 'IMAP4_SSL', no_network)

    yield

    # O setup() do main.py adiciona handlers a cada execução.
    for handler in list(main.log.handlers):
        main.log.removeHandler(handler)
        handler.close()


@pytest.fixture
def output(tmp_path):
    return tmp_path / 'output'


@pytest.fixture
def mbox_path(tmp_path):
    return tmp_path / 'mbox'


@pytest.fixture
def stats():
    return Counter()


@pytest.fixture
def db(configure):
    """Banco temporário com as tabelas reais, criadas pelo próprio main()."""
    configure(SOURCE_TYPE='mbox')
    main.main()  # pasta MBOX vazia: só cria as tabelas
    connection = sqlite3.connect(main.DB_PATH)
    yield connection
    connection.close()
