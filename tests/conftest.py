"""Isola os testes da máquina: sem .env, sem rede e sem a pasta de saída real."""
import imaplib
import os
import sqlite3
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import pytest

# O config.py lê o .env e o ambiente ao ser importado. Aqui ele é importado sem
# nenhum dos dois, então os testes sempre partem dos valores padrão.
with patch('dotenv.load_dotenv'), patch.dict(os.environ, clear=True):
    import main
    from extractor import config
    from extractor.storage import create_tables


@pytest.fixture
def configure(monkeypatch):
    """Muda configurações só durante o teste: configure(ORGANIZATION_MODE='folder').

    É o único lugar dos testes que sabe onde as configurações ficam.
    """
    def apply(**settings):
        for name, value in settings.items():
            monkeypatch.setattr(config, name, value)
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
    # Estas duas o programa lê de novo durante a execução.
    monkeypatch.setenv('MBOX_PATH', str(mbox_path))
    monkeypatch.setenv('APP_PASSWORD', 'senha-de-teste')

    def no_network(*args, **kwargs):
        raise AssertionError('Teste tentou abrir uma conexão IMAP real')
    monkeypatch.setattr(imaplib, 'IMAP4_SSL', no_network)

    yield

    # O setup() do main.py adiciona handlers a cada execução.
    for handler in list(main.log.handlers):
        main.log.removeHandler(handler)
        handler.close()


@pytest.fixture
def refuse_to_write(monkeypatch):
    """Faz o sistema recusar a gravação de um arquivo, com o código de erro escolhido."""
    def refuse(name, code):
        original = Path.open

        def fake_open(self, *args, **kwargs):
            if self.name == name + '.part':
                raise OSError(code, 'recusado pelo sistema')
            return original(self, *args, **kwargs)
        monkeypatch.setattr(Path, 'open', fake_open)
    return refuse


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
def db():
    """Banco em memória com as tabelas reais."""
    connection = sqlite3.connect(':memory:')
    create_tables(connection)
    yield connection
    connection.close()
