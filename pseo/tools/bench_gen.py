#!/usr/bin/env python3
"""Synthetic pSEO tenants for the density benchmark (openspec: add-pseo-wasm-platform, 6.1).

Writes N page-set JSON files (one tenant each, 12 neighborhoods) with distinct, deterministic text of realistic size
(about the size of an LLM answer: ~700 character description, 6 FAQs of ~300 characters). Not real content: only for
measuring memory and latency. Usage: bench_gen.py OUT_DIR [N=3000]
"""
import json, os, random, sys

WORDS = ("atendimento rapido servico residencial comercial urgente orcamento garantia equipe tecnica instalacao reparo "
         "manutencao vazamento cano registro caixa agua esgoto bairro cidade regiao centro moradores empresas condominio "
         "prevencao qualidade materiais ferramentas profissional experiencia chamado emergencia horario domingo feriado").split()

def text(rng, n):
    out, size = [], 0
    while size < n:
        w = rng.choice(WORDS); out.append(w); size += len(w) + 1
    return " ".join(out).capitalize() + "."

def main():
    out = sys.argv[1]; n = int(sys.argv[2]) if len(sys.argv) > 2 else 3000
    os.makedirs(out, exist_ok=True)
    for i in range(n):
        rng = random.Random(i)
        slug = f"cidade-{i:05d}"; name = f"Cidade {i:05d}"
        page = {"niche": "encanador", "country": "BR", "state": "PR", "state_name": "Paraná", "city": name, "slug": slug,
                "population": 1000 + i,
                "neighborhoods": [{"name": f"Bairro {j}", "slug": f"bairro-{j}"} for j in range(12)],
                "content": {"description": f"{name}: " + text(rng, 700),
                            "faqs": [{"question": f"{text(rng, 60)[:-1]}?", "answer": text(rng, 300)} for _ in range(6)],
                            "local_facts": [text(rng, 80) for _ in range(3)]}}
        d = os.path.join(out, f"{i:05d}"); os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "page.json"), "w") as f: json.dump(page, f, ensure_ascii=False)

if __name__ == "__main__": main()
