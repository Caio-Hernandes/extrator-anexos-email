"""Classificação dos anexos: fotos, videos, audios, documentos ou outros."""
from pathlib import Path

EXTENSIONS = {
    'fotos': {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.tif', '.tiff', '.heic', '.heif', '.avif'},
    'videos': {'.mp4', '.m4v', '.mov', '.avi', '.wmv', '.mkv', '.mpg', '.mpeg', '.3gp', '.flv', '.webm'},
    'audios': {'.mp3', '.m4a', '.wav', '.ogg', '.opus', '.aac', '.wma', '.amr', '.flac', '.mid'},
    'documentos': {
        '.pdf', '.txt', '.rtf', '.csv', '.epub', '.doc', '.docx', '.docm', '.odt',
        '.xls', '.xlsx', '.xlsm', '.xlsb', '.ods', '.ppt', '.pptx', '.pps', '.ppsx', '.odp',
    },
}
TYPES = (*EXTENSIONS, 'outros')

# Nunca são salvos: programas e scripts, assinaturas digitais e convites de agenda.
IGNORED_EXTENSIONS = {
    '.exe', '.msi', '.dll', '.scr', '.pif', '.com', '.cpl', '.jar', '.apk', '.lnk', '.reg', '.hta',
    '.bat', '.cmd', '.ps1', '.sh', '.vbs', '.vbe', '.js', '.jse', '.wsf',
    '.p7s', '.ics',
}
IGNORED_MIMES = {
    'application/pkcs7-signature', 'application/x-pkcs7-signature', 'application/pgp-signature', 'text/calendar',
    'text/x-moz-deleted',  # aviso que o Thunderbird deixa no lugar de um anexo apagado
}


def file_type(mime, name, disposition=None):
    """Tipo do anexo, ou None se for o texto do e-mail ou algo que nunca é salvo."""
    extension = Path(name).suffix.lower() if name else ''
    if mime.startswith('image/') or extension in EXTENSIONS['fotos']:
        return 'fotos'
    if mime in IGNORED_MIMES or extension in IGNORED_EXTENSIONS:
        return None
    if mime.startswith('text/') and not name and disposition != 'attachment':
        return None
    if mime.startswith('video/'):
        return 'videos'
    if mime.startswith('audio/'):
        return 'audios'
    if mime == 'application/pdf':
        return 'documentos'
    # O MIME dos demais costuma ser genérico: quem decide é a extensão.
    return next((kind for kind, extensions in EXTENSIONS.items() if extension in extensions), 'outros')
