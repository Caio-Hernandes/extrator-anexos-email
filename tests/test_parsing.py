"""Funções puras: nomes de pastas e arquivos, e leitura do BODYSTRUCTURE."""
import pytest

from extractor.imap import parse_structure, plan
from extractor.names import decode_folder, folder_component, imap_folder_parts, safe_name
from helpers import IMAGE, PDF, TEXT, UNNAMED, multipart


# --- nomes ---

@pytest.mark.parametrize('encoded, expected', [
    ('INBOX', 'INBOX'),
    ('Fam&AO0-lia', 'Família'),
    ('&AOk-t&AOk-', 'été'),
    ('&2D3eAA-', '😀'),
    ('Pai &- Filho', 'Pai & Filho'),
    ('&A-', '&A-'),  # sequência inválida fica como veio
])
def test_decode_folder(encoded, expected):
    assert decode_folder(encoded) == expected


@pytest.mark.parametrize('name, expected', [
    ('foto.jpg', 'foto.jpg'),
    ('ação.png', 'ação.png'),
    ('a:b*c?.jpg', 'a_b_c_.jpg'),
    ('../../foto.jpg', '_.._foto.jpg'),
    ('..\\foto.jpg', '_foto.jpg'),
    (' foto.jpg. ', 'foto.jpg'),
    ('', 'foto'),
    ('...', 'foto'),
    ('CON.jpg', '_CON.jpg'),
    ('com1.tar.gz', '_com1.tar.gz'),
    ('CONTA.jpg', 'CONTA.jpg'),
    ('x' * 200 + '.jpg', 'x' * 100 + '.jpg'),
])
def test_safe_name(name, expected):
    assert safe_name(name) == expected


def test_folder_component_keeps_valid_names():
    assert folder_component('Fam&AO0-lia') == 'Família'


def test_folder_component_adds_hash_so_different_folders_do_not_merge():
    names = [folder_component(name) for name in ('a:b', 'a?b', 'a_b')]

    assert names[2] == 'a_b'
    assert all(name.startswith('a_b_') for name in names[:2])
    assert len(set(names)) == 3


@pytest.mark.parametrize('folder, delimiter, expected', [
    (b'"INBOX"', '/', ('INBOX',)),
    (b'"INBOX/Fam&AO0-lia/2010"', '/', ('INBOX', 'Família', '2010')),
    (b'"INBOX.Amigos"', '.', ('INBOX', 'Amigos')),
    (b'"INBOX.Amigos"', None, ('INBOX.Amigos',)),
    (b'"INBOX\\\\Amigos"', '\\', ('INBOX', 'Amigos')),
])
def test_imap_folder_parts(folder, delimiter, expected):
    assert imap_folder_parts(folder, delimiter) == expected


def test_imap_folder_parts_splits_before_decoding():
    # &AC8- é uma barra que faz parte do nome, não um nível de pasta.
    parts = imap_folder_parts(b'"INBOX/a&AC8-b"', '/')

    assert len(parts) == 2
    assert parts[1].startswith('a_b_')


# --- BODYSTRUCTURE ---

@pytest.mark.parametrize('raw, expected', [
    (b'()', []),
    (b'(a NIL 10)', [b'a', b'NIL', b'10']),
    (b'(a (b (c)) d)', [b'a', [b'b', [b'c']], b'd']),
    (b'("com (parenteses) e espaco")', [b'com (parenteses) e espaco']),
    (b'("aspas \\" e barra \\\\")', [b'aspas " e barra \\']),
])
def test_parse_structure(raw, expected):
    assert parse_structure(raw) == expected


@pytest.mark.parametrize('raw', [b'', b'(a', b')', b'(a) b', b'(a {3})'])
def test_parse_structure_rejects_invalid_input(raw):
    with pytest.raises((ValueError, IndexError)):
        parse_structure(raw)


TEXT_ATTACHMENT = b'("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "7BIT" 8 1 NIL ("ATTACHMENT" NIL) NIL NIL)'
TEXT_WITH_NAME = b'("TEXT" "PLAIN" ("NAME" "foto.jpg") NIL NIL "7BIT" 8 1 NIL NIL NIL NIL)'
HTML = TEXT.replace(b'PLAIN', b'HTML')
TEXT_WITH_ID = TEXT.replace(b') NIL NIL', b') "<texto@exemplo>" NIL', 1)
HTML_WITH_ID = TEXT_WITH_ID.replace(b'PLAIN', b'HTML')
AMP = TEXT.replace(b'PLAIN', b'X-AMP-HTML')
FLOWED = TEXT.replace(b'("CHARSET" "utf-8")', b'("CHARSET" "UTF-8" "DELSP" "yes" "FORMAT" "flowed")')


@pytest.mark.parametrize('structure, expected', [
    pytest.param(IMAGE, ['1'], id='so-imagem'),
    pytest.param(multipart(TEXT, IMAGE), ['2'], id='texto-e-imagem'),
    pytest.param(multipart(TEXT, IMAGE, IMAGE), ['2', '3'], id='duas-imagens'),
    pytest.param(
        multipart(multipart(multipart(TEXT, HTML, subtype=b'ALTERNATIVE'), IMAGE, subtype=b'RELATED'), IMAGE),
        ['1.2', '2'], id='imagem-aninhada'),
    pytest.param(TEXT, [], id='so-texto'),
    pytest.param(FLOWED, [], id='texto-do-gmail'),
    pytest.param(multipart(FLOWED, IMAGE), ['2'], id='texto-do-gmail-e-imagem'),
    pytest.param(multipart(TEXT_WITH_ID, HTML_WITH_ID, subtype=b'ALTERNATIVE'), [], id='texto-com-content-id'),
    pytest.param(multipart(TEXT, AMP, HTML, subtype=b'ALTERNATIVE'), [], id='texto-amp'),
    pytest.param(multipart(TEXT, HTML, subtype=b'ALTERNATIVE'), [], id='texto-e-html'),
])
def test_plan_selects_sections(structure, expected):
    assert plan(parse_structure(structure)) == expected


GENERIC_PHOTO = PDF.replace(b'"PDF"', b'"OCTET-STREAM"').replace(b'a.pdf', b'foto.jpg')


@pytest.mark.parametrize('types, expected', [
    (('fotos',), ['2', '4']),
    (('documentos',), ['3']),
    (('fotos', 'documentos'), ['2', '3', '4']),
    (('videos',), []),
])
def test_plan_follows_chosen_types(configure, types, expected):
    configure(FILE_TYPES=types)

    assert plan(parse_structure(multipart(TEXT, IMAGE, PDF, GENERIC_PHOTO))) == expected


def test_plan_skips_small_images_without_downloading(configure):
    configure(MIN_IMAGE_KB=2)
    small, large = (IMAGE.replace(b' 20 ', b' %d ' % size) for size in (2047, 2048))

    assert plan(parse_structure(multipart(TEXT, small, large))) == ['3']


def test_plan_uses_content_type_name_when_disposition_has_none(configure):
    configure(FILE_TYPES=('documentos',))
    structure = PDF.replace(b'("FILENAME" "a.pdf")', b'NIL')

    assert plan(parse_structure(structure)) == ['1']


@pytest.mark.parametrize('structure', [
    pytest.param(multipart(TEXT, IMAGE, UNNAMED), id='anexo-sem-nome'),
    pytest.param(multipart(TEXT, PDF.replace(b'a.pdf', b'foto')), id='nome-incompleto'),
    pytest.param(multipart(TEXT, PDF.replace(b'"a.pdf"', b'"=?UTF-8?B?Zm90by5qcGc=?="')), id='nome-codificado'),
    pytest.param(multipart(TEXT, PDF.replace(b'"FILENAME"', b'"FILENAME*"')), id='nome-rfc2231'),
    pytest.param(multipart(TEXT, PDF.replace(b'a.pdf', b'f\xe9rias.pdf')), id='nome-com-acento-cru'),
    pytest.param(multipart(TEXT, b'("MESSAGE" "RFC822" NIL NIL NIL "7BIT" 20 NIL NIL NIL NIL)'), id='mensagem-encaminhada'),
    pytest.param(TEXT_ATTACHMENT, id='texto-como-anexo'),
    pytest.param(TEXT_WITH_NAME, id='texto-com-nome'),
    pytest.param(multipart(TEXT, IMAGE, subtype=b'DESCONHECIDO'), id='multipart-desconhecido'),
    pytest.param(b'()', id='vazia'),
    pytest.param(b'("IMAGE" "JPEG")', id='incompleta'),
])
def test_plan_asks_for_full_download_when_unsure(structure):
    # None é diferente de []: [] descarta a mensagem, None baixa ela inteira.
    assert plan(parse_structure(structure)) is None
