"""Leitura de arquivos MBOX do Thunderbird, com arquivos gerados no teste."""
import sqlite3

import pytest

import main
from extractor import config
from extractor.mbox import process_mbox
from helpers import attachment, build_message, saved_files, write_mbox


def test_saves_images_by_year_of_the_message(db, stats, mbox_path, output):
    write_mbox(
        mbox_path / 'Inbox',
        build_message(attachment('a.jpg', b'1'), date='Mon, 15 Mar 2010 10:00:00 -0300'),
        build_message(attachment('b.jpg', b'2'), date='Fri, 01 May 2015 10:00:00 -0300'),
        build_message(attachment('c.jpg', b'3'), date=None),
        build_message(),
    )

    process_mbox(db, stats)

    assert sorted(saved_files(output)) == ['2010/a.jpg', '2015/b.jpg', 'ano_desconhecido/c.jpg']
    assert stats == {'processed': 4, 'saved': 3, 'fotos': 3}


def test_preserves_thunderbird_folder_hierarchy(db, stats, mbox_path, output, configure):
    configure(ORGANIZATION_MODE='folder')
    write_mbox(mbox_path / 'Inbox', build_message(attachment('a.jpg', b'1')))
    write_mbox(mbox_path / 'Inbox.sbd' / 'Fam&AO0-lia', build_message(attachment('b.jpg', b'2')))

    process_mbox(db, stats)

    assert sorted(saved_files(output)) == ['Inbox/Família/b.jpg', 'Inbox/a.jpg']


def test_ignores_files_that_are_not_mbox(db, stats, mbox_path, output):
    (mbox_path / 'Inbox.msf').write_bytes(b'// <!-- indice do Thunderbird -->')
    (mbox_path / 'vazio').write_bytes(b'')

    process_mbox(db, stats)

    assert stats == {}


def test_does_not_change_the_original_file(db, stats, mbox_path):
    write_mbox(mbox_path / 'Inbox', build_message(attachment()))
    before = (mbox_path / 'Inbox').read_bytes()

    process_mbox(db, stats)

    assert (mbox_path / 'Inbox').read_bytes() == before
    assert [path.name for path in mbox_path.iterdir()] == ['Inbox']


# --- retomada ---

def test_second_run_only_processes_new_messages(db, stats, mbox_path, output):
    write_mbox(mbox_path / 'Inbox', build_message(attachment('a.jpg', b'1')))
    process_mbox(db, stats)
    # Se a mensagem fosse lida de novo, este arquivo voltaria.
    (output / '2010' / 'a.jpg').unlink()
    write_mbox(mbox_path / 'Inbox', build_message(attachment('b.jpg', b'2')))
    stats.clear()

    process_mbox(db, stats)

    assert list(saved_files(output)) == ['2010/b.jpg']
    assert stats == {'skipped': 1, 'processed': 1, 'saved': 1, 'fotos': 1}


def test_identical_messages_are_counted_separately(db, stats, mbox_path):
    raw = build_message(attachment())
    write_mbox(mbox_path / 'Inbox', raw, raw)

    process_mbox(db, stats)
    assert stats == {'processed': 2, 'saved': 1, 'fotos': 1, 'duplicates': 1}

    stats.clear()
    process_mbox(db, stats)
    assert stats == {'skipped': 2}


@pytest.mark.parametrize('setting', [
    {'INCLUDE_INLINE': True},
    {'ORGANIZATION_MODE': 'folder'},
    {'DEDUPLICATION_MODE': 'folder'},
])
def test_changing_rules_processes_messages_again(db, stats, mbox_path, configure, setting):
    configure(INCLUDE_INLINE=False)
    write_mbox(mbox_path / 'Inbox', build_message(attachment(disposition='inline')))
    process_mbox(db, stats)
    configure(**setting)
    stats.clear()

    process_mbox(db, stats)

    assert stats['processed'] == 1
    assert stats['skipped'] == 0


def test_message_with_error_stays_pending(db, stats, mbox_path, output):
    # 0400: o Thunderbird baixou só parte da mensagem.
    partial = build_message(attachment('a.jpg', b'1'), headers=[('X-Mozilla-Status', '0400')])
    write_mbox(mbox_path / 'Inbox', partial, build_message(attachment('b.jpg', b'2')))

    process_mbox(db, stats)
    assert list(saved_files(output)) == ['2010/b.jpg']
    assert stats == {'errors': 1, 'processed': 1, 'saved': 1, 'fotos': 1}

    stats.clear()
    process_mbox(db, stats)
    assert stats == {'errors': 1, 'skipped': 1}


def test_message_with_empty_image_stays_pending_but_saves_the_others(db, stats, mbox_path, output):
    write_mbox(mbox_path / 'Inbox', build_message(attachment('vazia.gif', b''), attachment('boa.jpg')))

    process_mbox(db, stats)
    assert list(saved_files(output)) == ['2010/boa.jpg']
    assert stats == {'errors': 1, 'saved': 1, 'fotos': 1}

    # Tenta de novo a cada execução, sem repetir o que já foi salvo.
    stats.clear()
    process_mbox(db, stats)
    assert list(saved_files(output)) == ['2010/boa.jpg']
    assert stats == {'errors': 1, 'duplicates': 1}


# --- limites e proteções ---

def test_limit_is_shared_between_files(db, stats, mbox_path, output, configure):
    configure(TEST_LIMIT=3)
    write_mbox(mbox_path / 'A', *(build_message(attachment(f'a{i}.jpg', b'a%d' % i)) for i in range(2)))
    write_mbox(mbox_path / 'B', *(build_message(attachment(f'b{i}.jpg', b'b%d' % i)) for i in range(2)))

    process_mbox(db, stats)

    assert sorted(saved_files(output)) == ['2010/a0.jpg', '2010/a1.jpg', '2010/b0.jpg']


@pytest.mark.parametrize('setting', ['OUTPUT_PATH', 'DB_PATH'])
def test_refuses_to_write_inside_the_thunderbird_folder(mbox_path, tmp_path, configure, setting):
    configure(SOURCE_TYPE='mbox', **{setting: mbox_path / 'dentro'})

    with pytest.raises(ValueError, match=setting):
        main.main()


def test_summary_counts_saved_files_by_chosen_type(mbox_path, configure, caplog):
    configure(SOURCE_TYPE='mbox', FILE_TYPES=('fotos', 'documentos'))
    write_mbox(mbox_path / 'Inbox', build_message(
        attachment('a.jpg', b'1'), attachment('b.jpg', b'2'), attachment('c.pdf', b'3', mime='application/pdf'),
        attachment('d.mp4', b'4', mime='video/mp4'),
    ))

    main.main()

    [summary] = [message for message in caplog.messages if message.startswith('Resumo da sessão')]
    assert "'saved': 3" in summary
    assert "'fotos': 2, 'documentos': 1" in summary
    assert 'videos' not in summary
    assert caplog.messages[-1] == 'Total de arquivos registrados no banco: 3'


def test_database_uses_wal(configure):
    # Sem isso, a extração fica cerca de 4 vezes mais lenta (ver Benchmarks no README).
    configure(SOURCE_TYPE='mbox')

    main.main()

    connection = sqlite3.connect(config.DB_PATH)
    assert connection.execute('PRAGMA journal_mode').fetchone() == ('wal',)
    connection.close()


def test_full_run_through_main(mbox_path, output, configure):
    configure(SOURCE_TYPE='mbox')
    write_mbox(mbox_path / 'Inbox', build_message(attachment()))

    main.main()

    assert saved_files(output) == {'2010/foto.jpg': b'conteudo'}
