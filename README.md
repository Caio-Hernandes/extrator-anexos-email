# Extrator de Anexos de E-mails

Ferramenta Python para extração automatizada de fotos, vídeos, áudios, documentos e outros anexos de e-mails via IMAP ou arquivos MBOX, com processamento incremental, deduplicação e preservação da estrutura original das pastas.

Desenvolvida para recuperar um acervo de aproximadamente 20 anos de e-mails do Yahoo Mail.

## Funcionalidades

- Extração via IMAP ou arquivos MBOX (Thunderbird).
- Escolha dos tipos de arquivo: fotos, vídeos, áudios, documentos e outros.
- Deduplicação por SHA-256.
- Checkpoints persistidos em SQLite.
- Retomada de execuções interrompidas.
- Organização por pasta, ano ou tipo de arquivo.
- Preservação da hierarquia original das pastas.
- Download seletivo de anexos via IMAP.
- Extração opcional de imagens inline.
- Logs de processamento e desempenho.
- Execução nativa ou via Docker.

## Tecnologias

Python · SQLite · IMAP · MIME · MBOX · Docker · Docker Compose

## Instalação

```bash
git clone https://github.com/Caio-Hernandes/extrator-anexos-email.git
cd extrator-anexos-email
```

## Configuração

Copie um dos arquivos de exemplo para `.env`:

- `.env.imap.example`: conexão direta ao servidor de e-mail.
- `.env.mbox.example`: processamento de arquivos MBOX locais.

### Principais configurações

| Variável | Descrição |
|---|---|
| `SOURCE_TYPE` | `imap` ou `mbox` |
| `MBOX_PATH` | Diretório dos arquivos MBOX |
| `OUTPUT_PATH` | Diretório de saída dos arquivos |
| `DB_PATH` | Caminho opcional do SQLite |
| `EMAIL` | Endereço de e-mail |
| `APP_PASSWORD` | Senha de aplicativo |
| `IMAP_HOST` | Servidor IMAP |
| `FILE_TYPES` | Tipos de arquivo a salvar (padrão: `fotos`) |
| `ORGANIZATION_MODE` | Organização dos arquivos |
| `DEDUPLICATION_MODE` | Estratégia de deduplicação |
| `INCLUDE_INLINE` | Incluir imagens inline |
| `MIN_IMAGE_KB` | Ignorar imagens menores que este tamanho, em KB (padrão: `0`, salva todas) |
| `FULL_SCAN` | Desativar filtragem otimizada IMAP |
| `TEST_LIMIT` | Limite global de mensagens examinadas |

### Organização

| Modo | Exemplo |
|---|---|
| `year` | `output/2010/foto.jpg` |
| `folder` | `output/Amigos/foto.jpg` |
| `folder_year` | `output/Amigos/2010/foto.jpg` |
| `year_folder` | `output/2010/Amigos/foto.jpg` |
| `year_type` | `output/2010/fotos/foto.jpg` |

### Tipos de arquivo

Por padrão, só as fotos são salvas. Para incluir outros tipos, separados em `2026/fotos`, `2026/documentos` etc.:

```dotenv
FILE_TYPES=fotos,videos,audios,documentos,outros
ORGANIZATION_MODE=year_type
```

- O tipo vem do MIME; quando ele é genérico, vem da extensão. O que não é reconhecido, como um ZIP, vai para `outros`.
- Programas, scripts, assinaturas digitais (`.p7s`) e convites (`.ics`) nunca são salvos. Arquivos ZIP não são abertos.
- Ao mudar `FILE_TYPES`, todas as mensagens são lidas de novo, para encontrar os novos tipos.
- Ao mudar `ORGANIZATION_MODE`, use uma pasta de saída nova: os arquivos já salvos não são movidos, e seriam gravados de novo na outra organização.
- `INCLUDE_INLINE` e `MIN_IMAGE_KB` valem só para imagens. Com `MIN_IMAGE_KB=2`, ícones e linhas de propagandas são ignorados, mas QR Codes, com cerca de 3 KB, continuam.
- Arquivos que chegam sem extensão recebem a que corresponde ao tipo informado no e-mail.

### Deduplicação

- `global`: elimina duplicatas em todo o acervo.
- `folder`: elimina duplicatas dentro da mesma pasta.
- `none`: desativa a deduplicação por conteúdo.

## Fontes de dados

### IMAP

Configure as credenciais e o servidor no `.env`.

| Provedor | Servidor | Porta |
|---|---|---:|
| Gmail | imap.gmail.com | 993 |
| Yahoo | imap.mail.yahoo.com | 993 |
| Outlook | outlook.office365.com | 993 |

A autenticação depende das políticas do provedor. O projeto não possui suporte direto a OAuth2.

### MBOX (Thunderbird)

Alternativa para contas com restrições de autenticação IMAP.

1. Adicione a conta ao Thunderbird.
2. Habilite a sincronização offline de todas as pastas desejadas.
3. Aguarde o download completo das mensagens.
4. Feche o Thunderbird.
5. Configure `MBOX_PATH` com o diretório correspondente.

No Windows, os arquivos geralmente estão em:

```text
%APPDATA%\Thunderbird\Profiles\<perfil>\ImapMail\
```

Recomenda-se utilizar uma cópia independente dos arquivos MBOX.

## Execução nativa

### Windows

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

### Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Os arquivos serão armazenados diretamente em `OUTPUT_PATH`.

## Execução com Docker

O projeto utiliza **named volumes** para melhorar o desempenho das operações de I/O, especialmente no Docker Desktop para Windows.

```mermaid
flowchart LR
    A[MBOX local] --> B[Importador]
    B --> C[(mbox_data)]
    C --> D[Extrator]
    E[IMAP] --> D
    D --> F[(checkpoint_data)]
    D --> G[(photos_data)]
    G --> H[Exportador]
    H --> I[Arquivos locais]
```

### 1. Configurar o `.env`

Exemplo para processamento MBOX:

```dotenv
SOURCE_TYPE=mbox
MBOX_PATH=C:/BackupEmail
OUTPUT_PATH=C:/FotosEmail

ORGANIZATION_MODE=folder_year
DEDUPLICATION_MODE=folder

INCLUDE_INLINE=true
TEST_LIMIT=
```

Mantenha as demais configurações do arquivo de exemplo.

### 2. Importar os arquivos MBOX

```bash
docker compose run --rm importador
```

Copia os arquivos locais para o volume `mbox_data`.

A importação não apresenta barra de progresso e pode levar alguns minutos. Certifique-se de possuir espaço disponível em disco.

**Ignore esta etapa caso utilize IMAP.**

### 3. Construir e executar

```bash
docker compose build extrator
docker compose run --rm extrator
```

### 4. Exportar os arquivos

```bash
docker compose run --rm exportador
```

Os arquivos serão copiados para o diretório definido em `OUTPUT_PATH`, preservando a estrutura de pastas.

No Windows:

```powershell
explorer C:\FotosEmail
```

Também é possível visualizar os arquivos diretamente pelo Docker Desktop, na seção **Volumes → photos_data → Stored data**.

### Persistência

| Volume | Conteúdo |
|---|---|
| `mbox_data` | Arquivos MBOX importados |
| `photos_data` | Arquivos extraídos |
| `checkpoint_data` | Banco SQLite |

Os volumes permanecem disponíveis após a remoção dos containers.

**Atenção:** `docker compose down -v` exclui os volumes do projeto. Mantenha backups independentes e preserve os volumes de arquivos e checkpoints em conjunto.

## Benchmarks

### SQLite em modo WAL

A análise com `cProfile` mostrou que 62% do tempo era o SQLite esperando o disco a cada gravação. Com `journal_mode=WAL` e `synchronous=NORMAL`, essa espera deixa de acontecer a cada mensagem.

600 e-mails gerados (385 MB), só fotos, mediana de 3 execuções:

| Ambiente | Antes | Com WAL | Ganho |
|---|---:|---:|---:|
| Python nativo | 59,2 s | 13,9 s | 4,3x |
| Docker, named volumes | 39,9 s | 15,0 s | 2,7x |

5.000 e-mails gerados (2,9 GB), com fotos, vídeos e documentos, já com WAL, uma execução:

| Ambiente | Extração | E-mails/s | Nova execução, sem novidades |
|---|---:|---:|---:|
| Python nativo | 2min 07s | 39,4 | 33 s |
| Docker, named volumes | 1min 59s | 42,1 | 32 s |

- Os hashes SHA-256 dos arquivos extraídos foram iguais em todas as versões e ambientes.
- **Trade-off:** numa queda de energia, as últimas mensagens podem voltar a pendentes e são lidas de novo. Encerrando o programa à força no meio da extração, a retomada produziu os mesmos arquivos.
- O WAL exige que o banco fique em disco local ou named volume, não em pasta de rede.
- Medido com arquivos MBOX, no Windows 10 com Ryzen 5 5500 e SSD. O tempo do Docker não inclui a cópia para o volume (16 s nos 2,9 GB). Via IMAP, a rede pesa mais e o ganho tende a ser menor.

### E-mails reais, antes e depois

Amostra fixa de um acervo real do Yahoo, baixado pelo Thunderbird: 2.296 e-mails, 2 GiB e 1.714 fotos. Mediana de 3 execuções de cada versão, em ordem alternada, com Python nativo:

| Versão | Tempo (mínimo a máximo) | MiB/s | E-mails/s |
|---|---:|---:|---:|
| Antes do WAL (`a564eb2`) | 211,8 s (206,7 a 312,6) | 9,7 | 10,8 |
| Atual | 77,4 s (72,7 a 78,7) | 26,4 | 29,6 |

**2,7x mais rápido**, com fotos idênticas em todas as execuções e nenhum erro. Entre acervos diferentes, compare MiB/s: e-mails por segundo depende do tamanho das mensagens.

Para repetir com os seus arquivos:

```powershell
python benchmark.py "C:\caminho\da\pasta-mbox" --comparar a564eb2
```

O script copia até 2 GB de arquivos MBOX inteiros para `output/benchmark`, mede e apaga a cópia no fim. Os originais só são lidos.

### Volumes do Docker

Testes anteriores ao WAL, realizados com as mesmas 100 mensagens, no Windows com Docker Desktop.

| Arquitetura | Tempo | E-mails/s |
|---|---:|---:|
| Docker — bind mounts | 24,50 s | 4,08 |
| Docker — híbrido | 16,53 s | 6,05 |
| Docker — named volumes | 10,55 s | 9,48 |
| Python nativo | 4,43 s | 22,55 |

```mermaid
xychart-beta
    title "Mensagens por segundo"
    x-axis ["Bind mounts", "Hibrido", "Volumes", "Nativo"]
    y-axis "Emails/s" 0 --> 25
    bar [4.08, 6.05, 9.48, 22.55]
```

A utilização de named volumes proporcionou:

- **2,32x mais desempenho** em relação aos bind mounts.
- **56,9% de redução** no tempo de extração.
- **96,3% de redução** em três intervalos observados entre arquivos MBOX.

O ganho está associado à redução das operações de I/O entre os filesystems Windows e Linux, sem alterações no algoritmo de extração.

Todos os testes produziram 93 imagens, identificaram 32 duplicatas e registraram zero erros.

Os tempos não incluem importação, exportação ou build. Os testes foram realizados em uma única amostra, sem repetição controlada ou comparação integral dos hashes de saída.

## Resultados em produção real

### Gmail via IMAP

Caixa completa com 10.792 e-mails, todos os tipos de arquivo, executada nativamente no Windows.

| Indicador | Antes | Depois |
|---|---:|---:|
| E-mails baixados inteiros | 2.898 | 10 |
| Tempo de leitura | 22min 23s | 5min 29s |
| Velocidade média | 8,0 e-mails/s | 32,8 e-mails/s |
| Arquivos extraídos | 193 | 193 |
| Erros registrados | 0 | 0 |

O programa consulta a estrutura de cada mensagem (`BODYSTRUCTURE`) e baixa só os anexos. Na dúvida, baixa a mensagem inteira. Um diagnóstico das estruturas mostrou que 27% das mensagens caíam nesse caso sem necessidade: o texto trazia um `Content-ID` ou uma versão AMP, que não são anexos. Com a regra corrigida, 98,6% das mensagens são descartadas sem baixar conteúdo.

Uma execução de cada versão; o tempo depende da conexão. Na primeira, 50 das mensagens já haviam sido lidas em um teste anterior e não entram no tempo.

### Yahoo Mail via MBOX

Acervo completo do Yahoo Mail baixado pelo Thunderbird, em 142 arquivos MBOX, só fotos, executado nativamente no Windows.

| Indicador | Primeira extração | Versão atual |
|---|---:|---:|
| Dados processados | 20,33 GiB | 20,42 GiB |
| E-mails processados | 24.992 | 28.456 |
| Tempo total | 34min 31s | 12min 24s |
| Velocidade | 10,1 MiB/s | 28,1 MiB/s |
| Imagens encontradas | 16.842 | 16.910 |
| Imagens salvas | 11.328 | 9.445 |
| Duplicatas evitadas | 5.514 | 7.465 |
| Erros registrados | 0 | 0 |

A versão atual salva menos imagens porque usou `DEDUPLICATION_MODE=global`, que guarda uma única cópia de cada foto. A primeira extração seguiu o exemplo para MBOX, com `folder`, que guarda uma cópia por pasta do e-mail.

Uma execução de cada, com quantidades de e-mails diferentes. A comparação controlada está em [E-mails reais, antes e depois](#e-mails-reais-antes-e-depois).

## Processamento incremental

Para retomar uma execução interrompida, basta executar novamente o extrator. As mensagens já registradas no SQLite serão ignoradas.

Para testar com apenas 100 mensagens:

```dotenv
TEST_LIMIT=100
```

Para processar todo o acervo:

```dotenv
TEST_LIMIT=
```

O limite também considera mensagens ignoradas pelo checkpoint. Utilize uma saída e um banco novos para benchmarks de extração.

## Estrutura

```text
main.py            # ponto de entrada
extractor/
├── config.py      # variáveis do .env
├── filetypes.py   # classificação dos anexos
├── names.py       # nomes seguros de pastas e arquivos
├── storage.py     # gravação, deduplicação e tabelas do SQLite
├── imap.py        # conexão e download seletivo
└── mbox.py        # leitura dos arquivos do Thunderbird
```

## Testes

Os testes não usam internet, conta de e-mail, o `.env` nem a pasta de saída: mensagens, arquivos MBOX e servidor IMAP são simulados. As dependências ficam em `requirements-dev.txt`, fora da imagem Docker.

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Segurança

- Não versione o arquivo `.env`.
- O extrator não exclui e-mails do servidor.
- O acesso IMAP e a montagem MBOX do extrator são somente leitura.
- Mantenha backups independentes dos arquivos originais.
- Verifique os arquivos extraídos antes de excluir os e-mails.

## Autor

Desenvolvido por [Caio Hernandes](https://github.com/Caio-Hernandes).