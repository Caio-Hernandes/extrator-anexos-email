"""Gravação: o que é salvo, onde, com que nome e quando é duplicata."""
import pytest

import main
from helpers import attachment, build_message, parse, saved_files


@pytest.fixture
def save(db, stats):
    def run(*attachments, year='2010', parts=('Amigos',), key='mensagem-1'):
        main.save_images(parse(build_message(*attachments)), year, db, stats, parts, key)
    return run


# --- o que é salvo ---

def test_saves_image_with_original_content(save, output, stats):
    save(attachment('foto.jpg', b'\x00\xff\r\nbytes'))

    assert saved_files(output) == {'2010/foto.jpg': b'\x00\xff\r\nbytes'}
    assert stats == {'saved': 1}


def test_generic_mime_is_recognized_by_extension(save, output):
    save(attachment('FOTO.JPG', mime='application/octet-stream'))

    assert list(saved_files(output)) == ['2010/FOTO.JPG']


def test_other_attachments_are_ignored(save, output, stats):
    save(attachment('contrato.pdf', mime='application/pdf'), attachment('dados.bin', mime='application/octet-stream'))

    assert saved_files(output) == {}
    assert stats == {}


@pytest.mark.parametrize('include, expected', [(True, ['2010/anexo.jpg', '2010/corpo.jpg']), (False, ['2010/anexo.jpg'])])
def test_inline_images_follow_configuration(save, output, configure, include, expected):
    configure(INCLUDE_INLINE=include)

    save(attachment('corpo.jpg', b'1', disposition='inline'), attachment('anexo.jpg', b'2'))

    assert sorted(saved_files(output)) == expected


@pytest.mark.parametrize('mime, extension', [('image/jpeg', 'jpg'), ('image/png', 'png'), ('image/svg+xml', 'svg')])
def test_image_without_name_gets_one_from_its_content(save, output, mime, extension):
    save(attachment(None, b'conteudo', mime=mime))

    [name] = saved_files(output)
    assert name.startswith('2010/foto_')
    assert name.endswith('.' + extension)


def test_image_inside_forwarded_message_is_saved(db, stats, output):
    forwarded = parse(build_message(attachment('antiga.jpg')))
    msg = parse(build_message())
    msg.add_attachment(forwarded)

    main.save_images(parse(msg.as_bytes()), '2010', db, stats)

    assert list(saved_files(output)) == ['2010/antiga.jpg']


# --- onde é salvo ---

@pytest.mark.parametrize('mode, expected', [
    ('year', '2010/foto.jpg'),
    ('folder', 'Amigos/Praia/foto.jpg'),
    ('folder_year', 'Amigos/Praia/2010/foto.jpg'),
    ('year_folder', '2010/Amigos/Praia/foto.jpg'),
])
def test_organization_modes(save, output, configure, mode, expected):
    configure(ORGANIZATION_MODE=mode)

    save(attachment(), parts=('Amigos', 'Praia'))

    assert list(saved_files(output)) == [expected]


def test_name_from_email_cannot_escape_output_folder(save, output, tmp_path):
    save(attachment('../../fora.jpg'))

    assert list(saved_files(output)) == ['2010/_.._fora.jpg']
    assert not list(tmp_path.glob('*.jpg'))


def test_same_name_with_different_content_keeps_both(save, output):
    save(attachment('foto.jpg', b'um'), attachment('foto.jpg', b'dois'), attachment('foto.jpg', b'tres'))

    assert saved_files(output) == {'2010/foto.jpg': b'um', '2010/foto_1.jpg': b'dois', '2010/foto_2.jpg': b'tres'}


# --- deduplicação ---

def test_global_deduplication_ignores_folder_year_and_name(save, output, stats, configure):
    configure(ORGANIZATION_MODE='folder_year')

    save(attachment('a.jpg'), parts=('Amigos',), year='2010')
    save(attachment('b.jpg'), parts=('Trabalho',), year='2015')

    assert list(saved_files(output)) == ['Amigos/2010/a.jpg']
    assert stats == {'saved': 1, 'duplicates': 1}


def test_folder_deduplication_keeps_one_copy_per_folder(save, output, stats, configure):
    configure(ORGANIZATION_MODE='folder', DEDUPLICATION_MODE='folder')

    save(attachment('a.jpg'), parts=('Amigos',))
    save(attachment('b.jpg'), parts=('Amigos',))
    save(attachment('a.jpg'), parts=('Trabalho',))

    assert sorted(saved_files(output)) == ['Amigos/a.jpg', 'Trabalho/a.jpg']
    assert stats == {'saved': 2, 'duplicates': 1}


def test_no_deduplication_keeps_every_copy(save, output, stats, configure):
    configure(DEDUPLICATION_MODE='none')

    save(attachment(), attachment(), key='mensagem-1')
    save(attachment(), key='mensagem-2')

    assert len(saved_files(output)) == 3
    assert stats == {'saved': 3}


def test_no_deduplication_does_not_repeat_the_same_message(save, output, configure):
    configure(DEDUPLICATION_MODE='none')

    save(attachment(), key='mensagem-1')
    save(attachment(), key='mensagem-1')

    assert len(saved_files(output)) == 1


# --- recuperação ---

def test_deleted_file_is_saved_again(save, output):
    save(attachment())
    (output / '2010' / 'foto.jpg').unlink()

    save(attachment())

    assert list(saved_files(output)) == ['2010/foto.jpg']


def test_file_written_before_interruption_is_reused(save, output, db, stats):
    # Arquivo já no disco, mas o programa parou antes de registrar no SQLite.
    (output / '2010').mkdir()
    (output / '2010' / 'foto.jpg').write_bytes(b'conteudo')

    save(attachment('foto.jpg', b'conteudo'))

    assert list(saved_files(output)) == ['2010/foto.jpg']
    assert stats == {'duplicates': 1}
    assert db.execute('SELECT COUNT(*) FROM photos_v4').fetchone() == (1,)


def test_empty_image_is_an_error(save):
    # O erro é o que mantém a mensagem pendente, em vez de perdê-la em silêncio.
    with pytest.raises(ValueError, match='vazia'):
        save(attachment('vazia.gif', b''))


def test_empty_image_does_not_block_the_others(save, output):
    with pytest.raises(ValueError, match='vazia.gif'):
        save(attachment('a.jpg', b'1'), attachment('vazia.gif', b''), attachment('b.jpg', b'2'))

    assert saved_files(output) == {'2010/a.jpg': b'1', '2010/b.jpg': b'2'}
