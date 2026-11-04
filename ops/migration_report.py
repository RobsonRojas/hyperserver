#!/usr/bin/env python3
"""Writes docs/postgres-migration-report.md from the logs of a verification run (openspec: migrate-sqlite-to-postgres, 10.3).

Every number in the report is read from a log file produced by the run; nothing is typed in by hand. A log that is missing or
does not contain a result line makes the report say so instead of guessing.

    python3 ops/migration_report.py --logs DIR [--out docs/postgres-migration-report.md]

DIR holds: f_ctest.log f_sqlite.log f_pga.log f_pgb.log f_pgtools.log f_deploy.log (see the run script in the change's notes).
"""
import argparse
import datetime
import os
import re
import subprocess

RESULT = re.compile(r"^Ran (\d+) tests? in ([\d.]+)s", re.M)


def read(path):
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return None


def unittest_result(text):
    """-> (ran, seconds, status, skipped, failures) from a unittest log, or None when there is no result line."""
    if text is None:
        return None
    m = RESULT.search(text)
    if not m:
        return None
    tail = text[m.end():]
    status = "OK" if re.search(r"^OK", tail, re.M) else ("FAILED" if re.search(r"^FAILED", tail, re.M) else "?")
    skipped = re.search(r"skipped=(\d+)", tail)
    fails = re.findall(r"^(?:FAIL|ERROR): (\S+)", text, re.M)
    return int(m.group(1)), float(m.group(2)), status, int(skipped.group(1)) if skipped else 0, fails


def fmt(res, label):
    if res is None:
        return "| %s | **no result in the log** | | | |" % label
    ran, secs, status, skipped, fails = res
    return "| %s | %d | %.0f s | %s | %d |" % (label, ran, secs, status + ("" if not fails else " (" + ", ".join(fails[:3]) + ")"), skipped)


def grep_line(text, pattern):
    if text is None:
        return None
    m = re.search(pattern, text, re.M)
    return m.group(0).strip() if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", required=True)
    ap.add_argument("--out", default="docs/postgres-migration-report.md")
    ap.add_argument("--rehearsal", help="log of ops/rehearse-deploy.sh")
    args = ap.parse_args()
    L = lambda n: read(os.path.join(args.logs, n))
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip() or "?"
    dirty = bool(subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True).stdout.strip())
    out = []
    w = out.append
    w("# Relatório de verificação: SQLite → Postgres\n")
    w("Gerado por `ops/migration_report.py` a partir dos logs de uma rodada de verificação. **Nenhum número foi digitado à mão.**\n")
    w("- Data: %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    w("- Commit base: `%s`%s" % (commit, " **com alterações ainda não commitadas** (o trabalho desta change está no working tree)" if dirty else ""))
    w("- Ambiente: o notebook de desenvolvimento, Postgres 17 em contêiner local, tudo na mesma máquina (sem rede entre app e banco).")
    w("- **Isto não é produção.** Tempos e vazões mudam com rede, disco e dados reais; o ensaio com a cópia dos dados reais (tarefa 9.3) e a virada (9.4) continuam por fazer.\n")

    w("## 1. Suítes\n")
    w("| Conjunto | Testes | Tempo | Resultado | Pulados |")
    w("|---|---|---|---|---|")
    w(fmt(unittest_result(L("f_sqlite.log")), "Plataforma inteira, edge em SQLite"))
    a, b = unittest_result(L("f_pga.log")), unittest_result(L("f_pgb.log"))
    w(fmt(a, "Plataforma, edge em Postgres (parte 1: `test_[!p]*`)"))
    w(fmt(b, "Plataforma, edge em Postgres (parte 2: `test_p[!g]*`)"))
    w(fmt(unittest_result(L("f_pgtools.log")), "Ferramentas de migração, fidelidade, volume, falhas, backup, somente leitura"))
    w(fmt(unittest_result(L("f_deploy.log")), "Deploy (scripts, inclui o passo do banco em Postgres)"))
    ct = L("f_ctest.log")
    ctl = grep_line(ct, r"\d+% tests passed.*")
    w("| Testes C++ (`ctest`, inclui o backend Postgres e a trava somente leitura) | %s | | | |" % (ctl or "**no result in the log**"))
    w("")
    for name in ("f_pga.log", "f_pgb.log"):
        g = grep_line(L(name), r"^postgres log: .*")
        w("- Log do servidor Postgres (%s): %s" % (name, g or "**gate não executou (sem linha de resultado)**"))
    w("")
    pgtools = L("f_pgtools.log") or ""
    vol = re.findall(r"^\s*volume: .*$", pgtools, re.M)
    drill = re.findall(r"^\s*restore drill: .*$", pgtools, re.M)
    w("## 2. Volume e restauração (impressos pelos próprios testes)\n")
    w("```")
    for line in vol + drill:
        w(line.strip())
    if not (vol or drill):
        w("(nenhuma linha de volume ou de restauração no log)")
    w("```\n")
    if args.rehearsal:
        r = read(args.rehearsal)
        w("## 3. Ensaio de deploy do zero\n")
        w("```")
        if r:
            for line in r.splitlines():
                if re.match(r"^\s*(ok|FAIL)\b", line) or line.startswith(("==", "total", "REHEARSAL")):
                    w(line.rstrip())
        else:
            w("(log do ensaio ausente)")
        w("```\n")
    w("## 4. O que NÃO foi provado\n")
    w("- Nada foi executado em produção, nem com dados reais.")
    w("- Sem Caddy/TLS, Stripe real, LLM real e DNS no ensaio de deploy; sem balanceador e sem mais de um servidor físico.")
    w("- A \"máquina limpa\" é este notebook, com cache de camadas do Docker e imagens de base presentes.")
    w("- Os números de vazão e de tempo de cópia são de um ambiente pequeno e local.")
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as f:
        f.write("\n".join(out) + "\n")
    print("wrote", args.out)


if __name__ == "__main__":
    main()
