"""Mensagens, arquivos MBOX e servidor IMAP de mentira usados nos testes."""
import email
import mailbox
from email import policy
from email.message import EmailMessage

TEXT = b'("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "7BIT" 8 1 NIL NIL NIL NIL)'
IMAGE = b'("IMAGE" "JPEG" ("NAME" "foto.jpg") NIL NIL "BASE64" 20 NIL ("ATTACHMENT" ("FILENAME" "foto.jpg")) NIL NIL)'
PDF = b'("APPLICATION" "PDF" ("NAME" "a.pdf") NIL NIL "BASE64" 20 NIL ("ATTACHMENT" ("FILENAME" "a.pdf")) NIL NIL)'
UNNAMED = b'("APPLICATION" "OCTET-STREAM" NIL NIL NIL "BASE64" 20 NIL ("ATTACHMENT" NIL) NIL NIL)'


def multipart(*parts, subtype=b'MIXED'):
    return b'(' + b''.join(parts) + b' "' + subtype + b'" ("BOUNDARY" "b") NIL NIL)'


def attachment(name='foto.jpg', content=b'conteudo', mime='image/jpeg', disposition='attachment'):
    maintype, subtype = mime.split('/')
    return dict(content=content, maintype=maintype, subtype=subtype, filename=name, disposition=disposition)


def build_message(*attachments, date='Mon, 15 Mar 2010 10:00:00 -0300', headers=()):
    """Mensagem com um texto e os anexos, em bytes, como chega do servidor."""
    msg = EmailMessage()
    msg['Subject'] = 'Teste'
    if date:
        msg['Date'] = date
    for name, value in headers:
        msg[name] = value
    msg.set_content('Ola')
    for item in attachments:
        item = dict(item)
        msg.add_attachment(item.pop('content'), **item)
    return msg.as_bytes(policy=policy.SMTP)


def parse(raw):
    return email.message_from_bytes(raw, policy=policy.default)


def write_mbox(path, *messages):
    path.parent.mkdir(parents=True, exist_ok=True)
    box = mailbox.mbox(path)
    for raw in messages:
        box.add(raw)
    box.close()


def saved_files(folder):
    """{'2010/foto.jpg': b'conteudo'}, sem o log que o programa grava na mesma pasta."""
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob('*')
        if path.is_file() and path.name != 'extracao.log'
    }


class FakeImap:
    """Responde no mesmo formato do imaplib e anota o que foi baixado."""

    def __init__(self, messages, structures=None, validity=b'1', folders=(b'(\\HasNoChildren) "/" "INBOX"',)):
        self.messages = messages
        self.structures = structures or {uid: multipart(TEXT, IMAGE) for uid in messages}
        self.validity = validity
        self.folder_rows = list(folders)
        self.selected = []
        self.structure_requests = 0
        self.partial_downloads = []
        self.full_downloads = []
        # Falhas: exceção a lançar ou resposta (status, linhas) a devolver.
        self.partial_failures = {}  # por seção: {'2': ...}
        self.full_failures = {}     # por UID: {1: ...}

    def login(self, user, password):
        pass

    def logout(self):
        pass

    def list(self):
        return 'OK', self.folder_rows

    def select(self, folder, readonly=False):
        assert readonly, 'A pasta precisa ser aberta somente para leitura'
        self.selected.append(folder)
        return 'OK', [str(len(self.messages)).encode()]

    def response(self, code):
        return code, [self.validity]

    def uid(self, command, *args):
        if command == 'SEARCH':
            return 'OK', [b' '.join(str(uid).encode() for uid in self.messages)]
        uids, query = args
        uids = [int(uid) for uid in uids.split(b',')]
        if 'BODYSTRUCTURE' in query:
            self.structure_requests += 1
            return 'OK', [self._structure(uid) for uid in uids]
        # Sem PEEK, o servidor marcaria a mensagem como lida.
        assert 'BODY[' not in query
        if '.MIME]' in query:
            return self._partial(uids[0], query.split('BODY.PEEK[')[1].split('.MIME]')[0])
        return self._full(uids[0])

    def _structure(self, uid):
        return b'%d (UID %d INTERNALDATE "15-Mar-2010 10:00:00 -0300" BODYSTRUCTURE %s)' % (uid, uid, self.structures[uid])

    def _partial(self, uid, section):
        self.partial_downloads.append((uid, section))
        if section in self.partial_failures:
            return self._fail(self.partial_failures[section])
        part = parse(self.messages[uid]).get_payload()[int(section) - 1]
        header, body = part.as_bytes(policy=policy.SMTP).split(b'\r\n\r\n', 1)
        name = section.encode()
        return 'OK', [
            (b'%d (UID %d BODY[%s.MIME] {%d}' % (uid, uid, name, len(header) + 4), header + b'\r\n\r\n'),
            (b' BODY[%s] {%d}' % (name, len(body)), body),
            b')',
        ]

    def _full(self, uid):
        self.full_downloads.append(uid)
        if uid in self.full_failures:
            return self._fail(self.full_failures[uid])
        raw = self.messages[uid]
        head = b'%d (UID %d INTERNALDATE "15-Mar-2010 10:00:00 -0300" BODY[] {%d}' % (uid, uid, len(raw))
        return 'OK', [(head, raw), b')']

    @staticmethod
    def _fail(failure):
        if isinstance(failure, Exception):
            raise failure
        return failure
