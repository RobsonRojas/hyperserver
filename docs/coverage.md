# Cobertura do core do edge-host

`ops/coverage.sh` compila os testes C++ com instrumentação gcov, roda o `ctest` e falha se
a cobertura de linhas de `edge-host/src/core/` ficar abaixo do limite em
`ops/coverage-threshold.txt`. O mesmo script roda na CI, no job de build.

## Ratchet

- O limite começa em **60%** (requisito inicial de `productionize-runtime-p1`).
- Quando a cobertura subir, aumente `ops/coverage-threshold.txt` no mesmo commit. Nunca
  reduza o limite para fazer um teste passar; se não der para cobrir um trecho, justifique
  no commit.
- Medição atual: linhas 98,8% (158 de 160), funções 100%.

## Escopo

Só `edge-host/src/core/` (parser HTTP, confinamento de caminho, assinatura HMAC). O restante
do edge é coberto pelos testes E2E em Python, que não entram nesta medição.
