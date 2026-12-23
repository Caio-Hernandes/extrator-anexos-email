"""Classificação dos anexos e a configuração FILE_TYPES."""
import pytest

from extractor import config
from extractor.filetypes import complete_name, file_type


@pytest.mark.parametrize('mime, name, expected', [
    ('image/jpeg', None, 'fotos'),
    ('application/octet-stream', 'FOTO.JPG', 'fotos'),
    ('video/mp4', None, 'videos'),
    ('application/octet-stream', 'praia.MOV', 'videos'),
    ('audio/ogg', 'audio-do-whatsapp', 'audios'),
    ('application/octet-stream', 'musica.mp3', 'audios'),
    ('application/pdf', None, 'documentos'),
    ('application/octet-stream', 'contrato.pdf', 'documentos'),
    ('application/octet-stream', 'planilha.xlsx', 'documentos'),
    ('text/plain', 'notas.txt', 'documentos'),
    ('application/octet-stream', 'nota-fiscal.xml', 'documentos'),
    ('application/zip', 'fotos.zip', 'outros'),
    ('application/octet-stream', None, 'outros'),
])
def test_classification(mime, name, expected):
    assert file_type(mime, name) == expected


@pytest.mark.parametrize('mime, name', [
    ('application/octet-stream', 'virus.EXE'),
    ('application/octet-stream', 'contrato.pdf.js'),
    ('video/mp4', 'video.scr'),
    ('application/pkcs7-signature', 'smime.p7s'),
    ('text/calendar', None),
    ('application/octet-stream', 'convite.ics'),
    ('text/x-moz-deleted', 'Deleted: contrato.pdf'),
])
def test_never_saved(mime, name):
    assert file_type(mime, name, 'attachment') is None


def test_message_text_is_not_an_attachment():
    assert file_type('text/html', None) is None
    assert file_type('text/html', None, 'inline') is None
    assert file_type('text/html', None, 'attachment') == 'outros'


@pytest.mark.parametrize('name, mime, expected', [
    ('BoletimOcorrencia', 'application/pdf', 'BoletimOcorrencia.pdf'),
    ('attached file', 'image/png', 'attached file.png'),
    ('foto', 'image/jpeg', 'foto.jpg'),
    ('Contrato Dr. Silva', 'application/pdf', 'Contrato Dr. Silva.pdf'),
    ('foto.JPG', 'image/png', 'foto.JPG'),
    ('dados.xyz', 'application/pdf', 'dados.xyz'),
    ('sem tipo', 'application/octet-stream', 'sem tipo'),
])
def test_missing_extension_comes_from_mime(name, mime, expected):
    assert complete_name(name, mime) == expected


@pytest.mark.parametrize('value, expected', [
    ('', ('fotos',)),
    ('fotos', ('fotos',)),
    (' Documentos, fotos ,', ('fotos', 'documentos')),
])
def test_file_types_setting(monkeypatch, value, expected):
    monkeypatch.setenv('FILE_TYPES', value)

    assert config.file_types() == expected


def test_unknown_file_type_is_refused(monkeypatch):
    monkeypatch.setenv('FILE_TYPES', 'fotos,planilhas')

    with pytest.raises(ValueError, match='FILE_TYPES'):
        config.file_types()


def test_photos_only_keeps_the_key_of_existing_databases(configure):
    # Se este texto mudar, quem já extraiu as fotos vai reprocessar tudo.
    assert config.rules_key() == 'v4-True-False-year-global'

    configure(FILE_TYPES=('fotos', 'documentos'))
    assert config.rules_key() == 'v4-True-False-year-global-fotos,documentos'

    configure(MIN_IMAGE_KB=2)
    assert config.rules_key() == 'v4-True-False-year-global-fotos,documentos-min2'
