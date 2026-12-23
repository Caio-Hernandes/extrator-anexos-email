# Extrator de Anexos de E-mails

Ferramenta em Python que extrai fotos, vídeos, áudios e documentos de caixas de e-mail inteiras, por IMAP ou pelos arquivos MBOX do Thunderbird.

Foi criada para recuperar cerca de 20 anos de fotos de uma conta do Yahoo Mail.

- **Baixa só os anexos** via IMAP, sem baixar a mensagem inteira.
- **Retoma de onde parou** se for interrompida, com o progresso salvo em SQLite.
- **Não repete arquivos**, comparando o conteúdo por SHA-256.
- **Organiza** por ano, tipo ou pastas originais do e-mail.

![Terminal: o programa salva os anexos, reconhece uma foto repetida e, na segunda execução, pula o que já foi lido](docs/images/execucao.gif)

O resultado, nas mesmas pastas do e-mail e separado por ano:

![Arquivos extraídos nas pastas Viagens e Amigos, por ano](docs/images/resultado.png)

*Execução real com uma caixa de exemplo, em ritmo mais lento e com cores para facilitar a leitura.*

## Resultados

Caixas reais completas, com Python nativo no Windows (Ryzen 5 5500 e SSD):

| | Gmail (IMAP) | Yahoo (MBOX) |
|---|---:|---:|
| E-mails | 10.792 | 28.456 |
| Tempo | 5min 29s | 12min 24s |
| E-mails/s | 32,8 | 38,2 |
| Arquivos salvos | 193, de todos os tipos | 9.445 fotos |
| Duplicatas evitadas | 38 | 7.465 |
| Erros | 0 | 0 |

O acervo do Yahoo tem 20,42 GiB, lidos a 28,1 MiB/s. No Gmail, o tempo depende da conexão.

### O que deixou mais rápido

- **IMAP, 4x:** 27% dos e-mails eram baixados inteiros sem necessidade, porque o texto trazia um `Content-ID` ou uma versão AMP, confundidos com anexos. Agora são 10 em 10.792.
- **MBOX, 2,7x:** o SQLite esperava o disco a cada mensagem. Com `journal_mode=WAL` e `synchronous=NORMAL`, isso acabou. O custo: numa queda de energia, as últimas mensagens podem ser lidas de novo.
- **Docker, 2,3x:** named volumes no lugar de bind mounts, que são lentos entre Windows e Linux.

O ganho do MBOX é a mediana de 3 execuções com 2 GiB de e-mails reais, com fotos idênticas nas duas versões. Para medir com os seus arquivos, sem alterar os originais:

```powershell
python benchmark.py "C:\caminho\da\pasta-mbox"
```

## Como usar

```powershell
git clone https://github.com/Caio-Hernandes/extrator-anexos-email.git
cd extrator-anexos-email
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

No Linux, ative com `source .venv/bin/activate`.

Copie `.env.imap.example` ou `.env.mbox.example` para `.env`, preencha e rode:

```powershell
python main.py
```

Para continuar uma extração interrompida, rode de novo. Para testar antes com poucas mensagens, use `TEST_LIMIT=100`.

### IMAP

Preencha `EMAIL` e use uma **senha de aplicativo**, não a senha da conta. Se `APP_PASSWORD` ficar vazia, o programa pergunta ao iniciar.

Gmail e Yahoo são reconhecidos pelo endereço; para outros, informe `IMAP_HOST`. Contas que exigem OAuth2, como as do Outlook, não são suportadas: use o Thunderbird.

### MBOX (Thunderbird)

Para contas sem senha de aplicativo:

1. Adicione a conta ao Thunderbird e ative a sincronização offline das pastas.
2. Espere baixar tudo e feche o Thunderbird.
3. Aponte `MBOX_PATH` para a pasta da conta, em `%APPDATA%\Thunderbird\Profiles\<perfil>\ImapMail\`.

### Docker

```powershell
docker compose build extrator
docker compose run --rm importador
docker compose run --rm extrator
docker compose run --rm exportador
```

O `importador` copia os arquivos MBOX para um volume; pule essa etapa se usar IMAP. O `exportador` copia o resultado para `OUTPUT_PATH`.

`docker compose down -v` apaga os volumes, com os arquivos extraídos e o progresso.

## Configuração

Tudo fica no `.env`. Os arquivos de exemplo já funcionam: só é obrigatório preencher `EMAIL` no IMAP ou `MBOX_PATH` no MBOX.

| Variável | O que faz | Padrão |
|---|---|---|
| `SOURCE_TYPE` | `imap` ou `mbox` | `imap` |
| `EMAIL` | Endereço da conta (só IMAP) | |
| `APP_PASSWORD` | Senha de aplicativo (só IMAP) | pergunta ao iniciar |
| `MBOX_PATH` | Pasta dos arquivos do Thunderbird (só MBOX) | |
| `OUTPUT_PATH` | Pasta de saída | `./output` |
| `FILE_TYPES` | `fotos`, `videos`, `audios`, `documentos`, `outros`, separados por vírgula | `fotos` |
| `ORGANIZATION_MODE` | Pastas de saída, na tabela abaixo | `year` |
| `DEDUPLICATION_MODE` | `global`: uma cópia no total; `folder`: uma por pasta do e-mail; `none`: guarda todas | `global` |
| `INCLUDE_INLINE` | Inclui imagens do corpo do e-mail | `true` |
| `MIN_IMAGE_KB` | Ignora imagens menores que isso; `2` tira a maioria dos ícones | `0` |
| `TEST_LIMIT` | Máximo de mensagens examinadas | sem limite |

| `ORGANIZATION_MODE` | Resultado |
|---|---|
| `year` | `2010/foto.jpg` |
| `folder` | `Amigos/foto.jpg` |
| `folder_year` | `Amigos/2010/foto.jpg` |
| `year_folder` | `2010/Amigos/foto.jpg` |
| `year_type` | `2010/fotos/foto.jpg` |

Os dois exemplos organizam de formas diferentes, de propósito:

| Exemplo | Organização | Deduplicação | Por quê |
|---|---|---|---|
| IMAP | `year` | `global` | O Gmail mostra o mesmo e-mail em várias pastas; basta uma cópia |
| MBOX | `folder_year` | `folder` | Mantém as pastas originais; a mesma foto pode aparecer em mais de uma |

Para não repetir fotos no MBOX, use `DEDUPLICATION_MODE=global`.

- Ao mudar a organização, use uma pasta de saída nova: os arquivos já salvos não são movidos.
- Programas, scripts, assinaturas digitais e convites nunca são salvos. Arquivos ZIP vão para `outros`, sem serem abertos.

<details>
<summary>Opções avançadas</summary>

Raramente precisam ser alteradas.

| Variável | O que faz | Padrão |
|---|---|---|
| `DB_PATH` | Arquivo SQLite com o progresso | `progresso.sqlite3`, na pasta de saída |
| `BATCH_SIZE` | Mensagens por lote e intervalo entre os avisos de progresso | `200` |
| `IMAP_HOST` | Servidor IMAP | definido pelo e-mail |
| `IMAP_PORT` | Porta do servidor | `993` |
| `FULL_SCAN` | Baixa todas as mensagens inteiras, sem escolher só os anexos; bem mais lento | `false` |
| `MAX_ATTEMPTS` | Tentativas de conexão antes de desistir | `3` |
| `TIMEOUT` | Segundos de espera pelo servidor | `90` |

</details>

## Estrutura e testes

```text
main.py            # ponto de entrada
benchmark.py       # medição com arquivos MBOX
extractor/
├── config.py      # variáveis do .env
├── filetypes.py   # classificação dos anexos
├── names.py       # nomes seguros de pastas e arquivos
├── storage.py     # gravação, deduplicação e SQLite
├── imap.py        # conexão e download seletivo
└── mbox.py        # leitura dos arquivos do Thunderbird
```

São 172 testes, sem internet nem conta de e-mail: mensagens, arquivos MBOX e servidor IMAP são simulados.

```powershell
pip install -r requirements-dev.txt
python -m pytest
```

## Segurança

- O programa só lê: nunca apaga nem altera e-mails ou arquivos MBOX.
- Não versione o `.env`, que guarda a senha de aplicativo.
- Confira os arquivos extraídos antes de apagar qualquer e-mail.

## Licença e autor

Feito por [Caio Hernandes](https://github.com/Caio-Hernandes), sob a [licença MIT](LICENSE): você pode usar, modificar e distribuir, mantendo o aviso de autoria. Contribuições são bem-vindas.
