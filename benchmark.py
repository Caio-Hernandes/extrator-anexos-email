"""Mede a extração de MBOX sempre com os mesmos dados, em várias repetições.

    python benchmark.py PASTA_MBOX [--gb 2] [--repeticoes 3] [--comparar COMMIT]

Copia uma amostra de arquivos inteiros, extrai em pastas temporárias e apaga tudo no
fim. Os originais só são lidos. Mostra totais, nunca nomes ou conteúdo.
"""
import argparse
import ast
import hashlib
import os
import shutil
import statistics
import subprocess
import sys
import tarfile
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
WORK = PROJECT / 'output' / 'benchmark'


def is_mbox(path):
    if not path.is_file() or path.is_symlink():
        return False
    with path.open('rb') as f:
        return f.read(5) == b'From '


def copy_sample(source, target, limit):
    """Escolhe sempre os mesmos arquivos, em ordem embaralhada fixa, até o limite."""
    files = sorted(filter(is_mbox, source.rglob('*')), key=lambda p: hashlib.sha256(str(p.relative_to(source)).encode()).digest())
    total = 0
    for path in files:
        size = path.stat().st_size
        if total + size <= limit:
            copy = target / path.relative_to(source)
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, copy)
            total += size
    return total


def checkout(commit, target):
    """Outra versão do programa, sem mexer na pasta do projeto."""
    target.mkdir(parents=True)
    archive = target / 'versao.tar'
    subprocess.run(['git', 'archive', '-o', str(archive), commit], cwd=PROJECT, check=True)
    with tarfile.open(archive) as tar:
        tar.extractall(target, filter='data')
    return target


def extract(program, sample, output):
    # Define tudo aqui para o .env não interferir na medição.
    settings = dict(
        SOURCE_TYPE='mbox', MBOX_PATH=str(sample), OUTPUT_PATH=str(output), DB_PATH=str(output / 'progresso.sqlite3'),
        ORGANIZATION_MODE='year', DEDUPLICATION_MODE='global', FILE_TYPES='fotos', INCLUDE_INLINE='true',
        MIN_IMAGE_KB='0', TEST_LIMIT='', BATCH_SIZE='200', FULL_SCAN='false', PYTHONIOENCODING='utf-8',
    )
    start = time.perf_counter()
    run = subprocess.run([sys.executable, 'main.py'], cwd=program, env={**os.environ, **settings}, capture_output=True, encoding='utf-8', errors='replace')
    seconds = time.perf_counter() - start
    if run.returncode:
        raise SystemExit(f'A extração falhou: {run.stderr.strip().splitlines()[-1]}')
    summary = next(line for line in run.stderr.splitlines() if 'Resumo da sessão' in line)
    files = sorted(
        hashlib.sha256(path.read_bytes()).hexdigest() for path in output.rglob('*')
        if path.is_file() and not path.name.startswith(('progresso.sqlite3', 'extracao.log'))
    )
    shutil.rmtree(output)
    return seconds, ast.literal_eval(summary.split('sessão: ')[1]), files


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('pasta', type=Path)
    parser.add_argument('--gb', type=float, default=2)
    parser.add_argument('--repeticoes', type=int, default=3)
    parser.add_argument('--comparar', metavar='COMMIT')
    args = parser.parse_args()
    if not args.pasta.is_dir():
        raise SystemExit('A pasta MBOX não existe')
    if WORK.exists():
        raise SystemExit(f'{WORK} já existe: outro benchmark está rodando ou foi interrompido. Apague a pasta e tente de novo.')
    try:
        size = copy_sample(args.pasta, WORK / 'amostra', args.gb * 1024**3) / 1024**2
        if not size:
            raise SystemExit('Nenhum arquivo MBOX cabe na amostra; aumente --gb')
        versions = {'atual': PROJECT}
        if args.comparar:
            versions = {args.comparar: checkout(args.comparar, WORK / 'versao'), **versions}
        times, extracted = {name: [] for name in versions}, []
        for number in range(1, args.repeticoes + 1):
            # Alterna a ordem, para nenhuma versão ser sempre favorecida pelo cache.
            for name in list(versions)[::1 if number % 2 else -1]:
                seconds, stats, files = extract(versions[name], WORK / 'amostra', WORK / 'saida')
                times[name].append(seconds)
                extracted.append(files)
                print(f'{number}/{args.repeticoes} {name}: {seconds:.1f} s', flush=True)
        messages = stats['processed'] + stats['errors']
        print(f'\nAmostra: {messages} e-mails, {size:.0f} MiB, {len(files)} fotos, {stats["errors"]} erros')
        for name, values in times.items():
            median = statistics.median(values)
            print(f'{name}: mediana {median:.1f} s (de {min(values):.1f} a {max(values):.1f}) | {size / median:.1f} MiB/s | {messages / median:.1f} e-mails/s')
        print('Fotos iguais em todas as execuções:', 'sim' if all(files == extracted[0] for files in extracted) else 'NÃO')
    finally:
        shutil.rmtree(WORK, ignore_errors=True)


if __name__ == '__main__':
    main()
