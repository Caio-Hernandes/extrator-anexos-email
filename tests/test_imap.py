"""Caminho IMAP com um servidor de mentira (FakeImap, em helpers.py)."""
import errno
import imaplib

import pytest

import main
from extractor.imap import folders, process_folder
from helpers import IMAGE, PDF, TEXT, UNNAMED, FakeImap, attachment, build_message, multipart, saved_files

INBOX = b'"INBOX"'


@pytest.fixture
def process(db, stats):
    def run(client, folder=INBOX):
        process_folder(client, folder, db, stats, '/')
    return run


# --- download seletivo ---

def test_downloads_only_the_image_section(process, output, stats):
    client = FakeImap({1: build_message(attachment())})

    process(client)

    assert saved_files(output) == {'2010/foto.jpg': b'conteudo'}
    assert client.partial_downloads == [(1, '2')]
    assert client.full_downloads == []
    assert stats == {'partial': 1, 'saved': 1, 'fotos': 1, 'processed': 1}


def test_text_only_message_is_not_downloaded(process, stats):
    client = FakeImap({1: build_message()}, {1: TEXT})

    process(client)

    assert client.partial_downloads == client.full_downloads == []
    assert stats == {'filtered': 1, 'processed': 1}


@pytest.mark.parametrize('structure', [
    pytest.param(multipart(TEXT, UNNAMED), id='tipo-que-pode-esconder-imagem'),
    pytest.param(b'(estrutura quebrada', id='estrutura-ilegivel'),
])
def test_downloads_everything_when_structure_is_not_enough(process, output, structure):
    client = FakeImap({1: build_message(attachment(mime='application/octet-stream'))}, {1: structure})

    process(client)

    assert client.partial_downloads == []
    assert client.full_downloads == [1]
    assert list(saved_files(output)) == ['2010/foto.jpg']


@pytest.mark.parametrize('setting', [{'FULL_SCAN': True}, {'DEDUPLICATION_MODE': 'none'}])
def test_settings_that_require_full_download(process, configure, setting):
    configure(**setting)
    client = FakeImap({1: build_message(attachment())})

    process(client)

    assert client.partial_downloads == []
    assert client.full_downloads == [1]


def test_downloads_only_the_chosen_types(process, output, configure):
    configure(FILE_TYPES=('documentos',), ORGANIZATION_MODE='year_type')
    raw = build_message(attachment('foto.jpg', b'1'), attachment('a.pdf', b'2', mime='application/pdf'))
    client = FakeImap({1: raw}, {1: multipart(TEXT, IMAGE, PDF)})

    process(client)

    assert client.partial_downloads == [(1, '3')]
    assert client.full_downloads == []
    assert saved_files(output) == {'2010/documentos/a.pdf': b'2'}


def test_adding_a_type_finds_it_in_messages_already_processed(process, output, stats, configure):
    raw = build_message(attachment('foto.jpg', b'1'), attachment('a.pdf', b'2', mime='application/pdf'))
    client = FakeImap({1: raw}, {1: multipart(TEXT, IMAGE, PDF)})
    process(client)
    assert list(saved_files(output)) == ['2010/foto.jpg']
    configure(FILE_TYPES=('fotos', 'documentos'))
    stats.clear()

    process(client)

    assert saved_files(output) == {'2010/foto.jpg': b'1', '2010/a.pdf': b'2'}
    assert stats == {'partial': 1, 'duplicates': 1, 'saved': 1, 'documentos': 1, 'processed': 1}


# --- volta para o download integral ---

@pytest.mark.parametrize('failure', [
    pytest.param(('NO', [b'recusado']), id='recusado'),
    pytest.param(('OK', [None]), id='sem-conteudo'),
    pytest.param(imaplib.IMAP4.error('comando invalido'), id='erro-imap'),
    pytest.param(('OK', [(b'1 (BODY[2.MIME] {5}', b'Content-Type: text/plain\r\n\r\n'), (b' BODY[2] {3}', b'abc'), b')']), id='nao-e-imagem'),
    pytest.param(('OK', [(b'1 (BODY[2.MIME] {5}', b'Content-Type: image/jpeg\r\n\r\n'), (b' BODY[2] {0}', b''), b')']), id='imagem-vazia'),
])
def test_falls_back_to_full_download_when_partial_fails(process, output, stats, failure):
    client = FakeImap({1: build_message(attachment())})
    client.partial_failures['2'] = failure

    process(client)

    assert client.full_downloads == [1]
    assert saved_files(output) == {'2010/foto.jpg': b'conteudo'}
    assert stats == {'downloaded': 1, 'saved': 1, 'fotos': 1, 'processed': 1}


def test_fallback_does_not_repeat_images_already_saved(process, output):
    raw = build_message(attachment('a.jpg', b'1'), attachment('b.jpg', b'2'))
    client = FakeImap({1: raw}, {1: multipart(TEXT, IMAGE, IMAGE)})
    client.partial_failures['3'] = ('NO', [])

    process(client)

    assert saved_files(output) == {'2010/a.jpg': b'1', '2010/b.jpg': b'2'}


# --- erros e retomada ---

def test_message_with_error_stays_pending(process, output, stats, configure):
    configure(FULL_SCAN=True)
    client = FakeImap({1: build_message(attachment('a.jpg', b'1')), 2: build_message(attachment('b.jpg', b'2'))})
    client.full_failures[1] = ('NO', [b'indisponivel'])

    process(client)
    assert list(saved_files(output)) == ['2010/b.jpg']
    assert stats == {'errors': 1, 'downloaded': 1, 'saved': 1, 'fotos': 1, 'processed': 1}

    client.full_failures.clear()
    client.full_downloads.clear()
    process(client)
    assert client.full_downloads == [1]
    assert sorted(saved_files(output)) == ['2010/a.jpg', '2010/b.jpg']


def test_second_run_downloads_nothing(process, stats):
    client = FakeImap({1: build_message(attachment()), 2: build_message()}, {1: multipart(TEXT, IMAGE), 2: TEXT})
    process(client)
    client.partial_downloads.clear()
    client.structure_requests = 0
    stats.clear()

    process(client)

    assert client.partial_downloads == client.full_downloads == []
    assert client.structure_requests == 0
    assert stats == {'skipped': 2}


def test_new_uidvalidity_processes_messages_again(process, stats):
    # O servidor renumerou a pasta: o UID 1 pode ser outra mensagem.
    messages = {1: build_message(attachment())}
    process(FakeImap(messages, validity=b'1'))
    stats.clear()

    process(FakeImap(messages, validity=b'2'))

    assert stats == {'partial': 1, 'duplicates': 1, 'processed': 1}


def test_changing_rules_processes_messages_again(process, stats, configure):
    client = FakeImap({1: build_message(attachment())})
    process(client)
    configure(ORGANIZATION_MODE='folder')
    stats.clear()

    process(client)

    assert stats['processed'] == 1
    assert stats['skipped'] == 0


def test_all_batches_are_processed(process, stats, configure):
    configure(BATCH_SIZE=2)
    client = FakeImap({uid: build_message(attachment(f'{uid}.jpg', b'%d' % uid)) for uid in range(1, 6)})

    process(client)

    assert client.structure_requests == 3
    assert stats == {'partial': 5, 'saved': 5, 'fotos': 5, 'processed': 5}


def test_limit_uses_the_most_recent_messages(process, output, configure):
    configure(TEST_LIMIT=2)
    client = FakeImap({uid: build_message(attachment(f'{uid}.jpg', b'%d' % uid)) for uid in range(1, 5)})

    process(client)

    assert sorted(saved_files(output)) == ['2010/3.jpg', '2010/4.jpg']


# --- pastas ---

def test_lists_folders_without_trash_and_spam():
    client = FakeImap({}, folders=[
        b'(\\HasNoChildren) "/" "INBOX"',
        b'(\\HasNoChildren \\Trash) "/" "Lixeira"',
        b'(\\Junk) "/" "Spam"',
        b'(\\Noselect) "/" "Grupo"',
        b'() "." Sem_aspas',
        b'() NIL "Sem nivel"',
    ])

    assert folders(client, 'imap.exemplo.com') == [
        (b'"INBOX"', '/'), (b'"Sem_aspas"', '.'), (b'"Sem nivel"', None),
    ]


@pytest.mark.parametrize('mode', ['year', 'year_type'])
def test_gmail_uses_all_mail_only_when_folders_do_not_matter(configure, mode):
    configure(ORGANIZATION_MODE=mode)
    client = FakeImap({}, folders=[b'() "/" "INBOX"', b'(\\All) "/" "[Gmail]/Todos"'])

    assert folders(client, 'imap.gmail.com') == [(b'"[Gmail]/Todos"', '/')]

    configure(ORGANIZATION_MODE='folder')
    assert len(folders(client, 'imap.gmail.com')) == 2


# --- execução completa e reconexão ---

@pytest.fixture
def run_main(configure, monkeypatch):
    """Executa main() entregando um cliente da lista a cada conexão."""
    def run(*clients):
        queue = list(clients)
        configure(SOURCE_TYPE='imap')
        monkeypatch.setattr(imaplib, 'IMAP4_SSL', lambda *args, **kwargs: queue.pop(0))
        monkeypatch.setattr(main.time, 'sleep', lambda seconds: None)
        main.main()
    return run


def test_full_run_through_main(run_main, output):
    client = FakeImap({1: build_message(attachment())})

    run_main(client)

    assert client.selected == [INBOX]
    assert saved_files(output) == {'2010/foto.jpg': b'conteudo'}


def test_reconnects_and_continues_where_it_stopped(run_main, output):
    messages = {1: build_message(attachment('a.jpg', b'1')), 2: build_message(attachment('b.jpg', b'2'))}
    structures = {1: multipart(TEXT, IMAGE), 2: multipart(TEXT, UNNAMED)}
    first, second = FakeImap(messages, structures), FakeImap(messages, structures)
    first.full_failures[2] = imaplib.IMAP4.abort('conexao caiu')

    run_main(first, second)

    assert second.partial_downloads == []
    assert second.full_downloads == [2]
    assert sorted(saved_files(output)) == ['2010/a.jpg', '2010/b.jpg']


def test_refused_file_does_not_stop_the_run(run_main, output, refuse_to_write):
    refuse_to_write('ruim.jpg', errno.EINVAL)
    client = FakeImap({1: build_message(attachment('ruim.jpg', b'1')), 2: build_message(attachment('boa.jpg', b'2'))})

    run_main(client)
    assert list(saved_files(output)) == ['2010/boa.jpg']

    # A mensagem fica pendente: a próxima execução tenta só ela.
    client.partial_downloads.clear()
    run_main(client)
    assert client.partial_downloads == [(1, '2')]


def test_full_disk_stops_the_run(run_main, configure, refuse_to_write):
    configure(MAX_ATTEMPTS=1)
    refuse_to_write('foto.jpg', errno.ENOSPC)
    client = FakeImap({uid: build_message(attachment()) for uid in (1, 2)})

    with pytest.raises(OSError):
        run_main(client)

    assert client.partial_downloads == [(1, '2')]


def test_gives_up_after_max_attempts(run_main, configure):
    configure(MAX_ATTEMPTS=2)
    clients = [FakeImap({1: build_message(attachment())}) for _ in range(3)]
    for client in clients:
        # Queda no download parcial não pode virar download integral.
        client.partial_failures['2'] = imaplib.IMAP4.abort('conexao caiu')

    with pytest.raises(imaplib.IMAP4.abort):
        run_main(*clients)

    assert [len(client.partial_downloads) for client in clients] == [1, 1, 0]
    assert all(client.full_downloads == [] for client in clients)
