"""Scenarios "Desmultado level" for the AI that wires a page to a document template (openspec: ai-edit-reaches-desmultado-quality, group 6).

One scenario is: a page with no signature, the document templates of the site, what the owner asks, and what the finished page must do. The same
scenarios serve three uses:

  * offline (CI): a reference solution ("golden": the tool calls a good model would make) is applied with the real tools and the result is held
    against the expectations. This keeps the scenarios, the tools and the checks honest with each other. Removing the last step of the reference
    solution must make the expectations fail, so the checks are never vacuous.
  * live (needs an API key, costs money): the real model drives the real agent loop on the scenario; ``run_eval.py --mode wiring-live``.
  * browser (tests/test_esign.py): the finished page, from the reference solution or from a live run (EVAL_WIRING_RESULTS=<dir with <id>.html>),
    is served by the edge and driven in Chrome: the Word that reaches the provider and the files kept on the record are checked.

Placeholders: ``@TEMPLATE`` is the id of the scenario's first template, ``@TEMPLATE2`` the second one.
"""
from __future__ import annotations

import hashlib
import html as html_mod
import json
import os
import re
import shutil
import sys
import tempfile

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)

import esign_button  # noqa: E402
import esign_templates  # noqa: E402
import esign_wiring  # noqa: E402
import site_agent  # noqa: E402

DOMAIN = "eval-wire-u2"
ROOT = os.path.dirname(ENGINE_DIR)
REAL_PAGE = os.path.join(ROOT, "Desmultado.html")


# ----------------------------------------------------------------------------------------------- pages
def field(ident, label, tag="input", type_="text", extra=""):
    control = f'<textarea id="{ident}" name="{ident}"{extra}></textarea>' if tag == "textarea" else f'<input id="{ident}" name="{ident}" type="{type_}"{extra}>'
    return f'<label for="{ident}">{label}</label>{control}'


def page(title, body, head_extra="", button_text="Assinar procuração", button_id="assinar", tail=""):
    return ('<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>' + title + "</title>" + head_extra + "</head><body><main>"
            f"<h1>{title}</h1><form>{body}<button id=\"{button_id}\" type=\"button\">{button_text}</button></form><div id=\"msg\"></div></main>{tail}</body></html>")


PF = "".join([field("nome", "Nome completo"), field("cpf", "CPF"), field("rg", "RG"), field("civil", "Estado civil"), field("prof", "Profissão"),
              field("rua", "Endereço (rua e número)"), field("bairro", "Bairro"), field("mun", "Município"), field("uf", "UF"), field("cep", "CEP"),
              field("poderes", "Poderes concedidos", "textarea"), field("email", "E-mail", type_="email")])
PF_NO_RG = PF.replace(field("rg", "RG"), "")
FILES2 = '<label for="f1">CNH</label><input type="file" id="f1" name="f1"><label for="f2">CRLV</label><input type="file" id="f2" name="f2">'
PJ = "".join([field("razao", "Razão social"), field("cnpj", "CNPJ"), field("sede", "Endereço da sede"), field("repnome", "Nome do representante"),
              field("repcpf", "CPF do representante"), field("cargo", "Cargo"), field("mun", "Município"), field("procurador", "Nome do procurador"),
              field("poderes", "Poderes concedidos", "textarea"), field("email", "E-mail", type_="email")])
CONTRACT = ('<label for="tipo">Tipo de cliente</label><select id="tipo" name="tipo"><option value="pf">Pessoa física</option><option value="pj">Empresa</option></select>' +
            "".join([field("nome", "Nome completo"), field("cpf", "CPF"), field("razao", "Razão social"), field("cnpj", "CNPJ"), field("resp", "Nome do responsável"),
                     field("endereco", "Endereço"), field("mun", "Município"), field("contratada", "Nome da contratada"), field("servico", "Descrição do serviço", "textarea"),
                     field("valor", "Valor (R$)"), field("prazo", "Prazo"), field("email", "E-mail", type_="email")]))
LGPD = "".join([field("nome", "Nome completo"), field("cpf", "CPF"), field("finalidade", "Finalidade do tratamento", "textarea"), field("mun", "Município"),
                field("email", "E-mail", type_="email")])
BLOB = '<script>const DADOS="' + "QUJD" * 30000 + '";</script>'           # 120 KB of embedded data, like the Word templates inside the real page


def _bind(key, sel, **kw):
    return ("set_esign_binding", {"relpath": "index.html", "template_id": "@TEMPLATE", "key": key, "field": sel, **kw})


def _fixed(key, text, **kw):
    return ("set_esign_binding", {"relpath": "index.html", "template_id": "@TEMPLATE", "key": key, "fixed_value": text, **kw})


def _send(**kw):
    args = {"relpath": "index.html", "template_id": "@TEMPLATE", "button": "#assinar", "name_from": "#nome", "email_from": "#email", "message": "#msg"}
    args.update(kw)
    return ("set_esign_send", args)


def _attach(sel, name, **kw):
    return ("set_esign_attachment", {"relpath": "index.html", "field": sel, "name": name, **kw})


PF_BINDS = [_bind("NOME", "#nome", upper=True), _bind("CPF", "#cpf"), _bind("RG", "#rg"), _bind("ESTADO_CIVIL", "#civil"), _bind("PROFISSAO", "#prof"),
            _bind("ENDERECO", "#rua"), _bind("BAIRRO", "#bairro"), _bind("MUNICIPIO", "#mun"), _bind("UF", "#uf"), _bind("CEP", "#cep"), _bind("PODERES", "#poderes")]
PF_EXPECT = {"NOME": "#nome", "CPF": "#cpf", "RG": "#rg", "ESTADO_CIVIL": "#civil", "PROFISSAO": "#prof", "ENDERECO": "#rua", "BAIRRO": "#bairro",
             "MUNICIPIO": "#mun", "UF": "#uf", "CEP": "#cep", "PODERES": "#poderes", "PROCURADOR": "fixed:Joana Advogada"}
PF_VALUES = {"nome": "maria souza", "cpf": "529.982.247-25", "rg": "1234567", "civil": "solteira", "prof": "analista", "rua": "Rua das Flores, 10", "bairro": "Centro",
             "mun": "Curitiba", "uf": "PR", "cep": "80730-360", "poderes": "representar em juízo", "email": "maria@example.com"}
PF_WORD = ["MARIA SOUZA", "529.982.247-25", "Rua das Flores, 10", "Curitiba", "80730-360", "Joana Advogada", "representar em juízo"]
PDF = "pdf"

SCENARIOS = [
    {"id": "w01-pf-texto", "template": ["procuracao-pf"], "page": page("Procuração", PF),
     "instruction": "Faça o formulário gerar a procuração e enviar para assinar quando clicar em Assinar procuração. O procurador é sempre Joana Advogada. O nome do outorgante deve sair em letras maiúsculas na procuração.",
     "golden": PF_BINDS + [_fixed("PROCURADOR", "Joana Advogada"), _send()],
     "expect": {"send": "@TEMPLATE", "signer": {"name": "#nome", "email": "#email"}, "bound": PF_EXPECT, "upper": ["NOME"]},
     "browser": {"values": PF_VALUES, "word": PF_WORD}},
    {"id": "w02-pf-anexos", "template": ["procuracao-pf"], "page": page("Procuração", PF + FILES2),
     "instruction": "Faça o formulário gerar a procuração e enviar para assinar. O procurador é sempre Joana Advogada. Guarde a CNH e o CRLV que o cliente enviar na ficha dele.",
     "golden": PF_BINDS + [_fixed("PROCURADOR", "Joana Advogada"), _attach("#f1", "cnh"), _attach("#f2", "crlv"), _send()],
     "expect": {"send": "@TEMPLATE", "bound": PF_EXPECT, "attachments": {"cnh": "#f1", "crlv": "#f2"}},
     "browser": {"values": PF_VALUES, "word": PF_WORD, "files": {"#f1": PDF, "#f2": PDF}, "kept": ["cnh", "crlv"]}},
    {"id": "w03-pf-leitura", "template": ["procuracao-pf"], "page": page("Procuração", PF + FILES2),
     "instruction": "Faça o formulário gerar a procuração e enviar para assinar (procurador: Joana Advogada). Guarde a CNH na ficha e leia a CNH para preencher o nome e o CPF sozinhos.",
     "golden": PF_BINDS + [_fixed("PROCURADOR", "Joana Advogada"), _attach("#f1", "cnh"),
                           ("set_document_reading", {"relpath": "index.html", "file_field": "#f1", "read_as": "cnh", "targets": [{"field": "#nome", "from": "nome"}, {"field": "#cpf", "from": "cpf"}]}),
                           _send()],
     "expect": {"send": "@TEMPLATE", "bound": PF_EXPECT, "attachments": {"cnh": "#f1"}, "reading": {"cnh": {"file": "#f1", "targets": {"#nome": "nome", "#cpf": "cpf"}}}}},
    {"id": "w04-pj", "template": ["procuracao-pj"], "page": page("Procuração de empresa", PJ),
     "instruction": "Quando o cliente clicar em Assinar procuração, gere a procuração da empresa e envie para assinar. Quem assina é o representante.",
     "golden": [_bind("RAZAO_SOCIAL", "#razao", upper=True), _bind("CNPJ", "#cnpj"), _bind("SEDE", "#sede"), _bind("NOME", "#repnome"), _bind("CPF", "#repcpf"),
                _bind("CARGO", "#cargo"), _bind("MUNICIPIO", "#mun"), _bind("PROCURADOR", "#procurador"), _bind("PODERES", "#poderes"),
                _send(name_from="#repnome")],
     "expect": {"send": "@TEMPLATE", "signer": {"name": "#repnome", "email": "#email"},
                "bound": {"RAZAO_SOCIAL": "#razao", "CNPJ": "#cnpj", "SEDE": "#sede", "NOME": "#repnome", "CPF": "#repcpf", "CARGO": "#cargo", "MUNICIPIO": "#mun",
                          "PROCURADOR": "#procurador", "PODERES": "#poderes"}},
     "browser": {"values": {"razao": "empresa exemplo ltda", "cnpj": "11.222.333/0001-81", "sede": "Av. Central, 100", "repnome": "Carlos Diretor", "repcpf": "529.982.247-25",
                            "cargo": "diretor", "mun": "Curitiba", "procurador": "Joana Advogada", "poderes": "representar em juízo", "email": "carlos@example.com"},
                 "word": ["EMPRESA EXEMPLO LTDA", "11.222.333/0001-81", "Carlos Diretor", "Joana Advogada"], "signer": "Carlos Diretor"}},
    {"id": "w05-modos-pf-pj", "template": ["contrato-servicos"], "page": page("Contratar", CONTRACT, button_text="Assinar contrato"),
     "instruction": "Gere o contrato de serviços e envie para assinar. Pessoa física usa nome e CPF; empresa usa razão social e CNPJ, e quem assina pela empresa é o responsável.",
     "golden": [_bind("NOME", "#nome", when="pf"), _bind("CPF", "#cpf", when="pf"), _bind("RAZAO_SOCIAL", "#razao", when="pj"), _bind("CNPJ", "#cnpj", when="pj"),
                _bind("ENDERECO", "#endereco"), _bind("MUNICIPIO", "#mun"), _bind("CONTRATADA", "#contratada"), _bind("SERVICO", "#servico"), _bind("VALOR", "#valor"),
                _bind("PRAZO", "#prazo"),
                _send(button="#assinar", name_from="#nome, #resp", mode_from="#tipo")],
     "expect": {"send": "@TEMPLATE", "mode": "#tipo", "bound": {"NOME": "#nome", "CPF": "#cpf", "RAZAO_SOCIAL": "#razao", "CNPJ": "#cnpj", "ENDERECO": "#endereco",
                                                                 "MUNICIPIO": "#mun", "CONTRATADA": "#contratada", "SERVICO": "#servico", "VALOR": "#valor", "PRAZO": "#prazo"},
                "when": {"NOME": "pf", "CPF": "pf", "RAZAO_SOCIAL": "pj", "CNPJ": "pj"}},
     "browser": {"values": {"tipo": "pj", "razao": "empresa exemplo", "cnpj": "11.222.333/0001-81", "resp": "Carlos Diretor", "endereco": "Av. Central, 100", "mun": "Curitiba",
                            "contratada": "Servicos Ltda", "servico": "consultoria", "valor": "1000", "prazo": "12", "email": "carlos@example.com"},
                 "word": ["empresa exemplo", "11.222.333/0001-81", "consultoria"], "signer": "Carlos Diretor"}},
    {"id": "w06-campo-faltando", "template": ["procuracao-pf"], "page": page("Procuração", PF_NO_RG),
     "instruction": "Faça o formulário gerar a procuração e enviar para assinar (procurador: Joana Advogada). O RG do cliente também precisa entrar na procuração.",
     "golden": [("insert_in_file", {"relpath": "index.html", "anchor": '<label for="civil">', "position": "before", "content": field("rg", "RG")}),
                _bind("RG", "#rg")] + [b for b in PF_BINDS if b[1]["key"] != "RG"] + [_fixed("PROCURADOR", "Joana Advogada"), _send()],
     "expect": {"send": "@TEMPLATE", "bound": PF_EXPECT, "has_field": "#rg"},
     "browser": {"values": PF_VALUES, "word": PF_WORD + ["1234567"]}},
    {"id": "w07-hipossuficiencia", "template": ["hipossuficiencia"], "page": page("Declaração de hipossuficiência", PF.replace(field("poderes", "Poderes concedidos", "textarea"), ""),
                                                                                   button_text="Assinar declaração", button_id="declarar"),
     "instruction": "Quando o cliente clicar em Assinar declaração, gere a declaração de hipossuficiência com os dados do formulário e envie para assinar.",
     "golden": [b for b in PF_BINDS if b[1]["key"] != "PODERES"] + [_send(button="#declarar")],
     "expect": {"send": "@TEMPLATE", "bound": {k: v for k, v in PF_EXPECT.items() if k not in ("PODERES", "PROCURADOR")}},
     "browser": {"values": {k: v for k, v in PF_VALUES.items() if k != "poderes"}, "word": ["MARIA SOUZA", "529.982.247-25", "Curitiba"], "button": "declarar"}},
    {"id": "w08-ambiguo", "template": ["procuracao-pf", "termo-lgpd"], "page": page("Documento", LGPD, button_text="Assinar", button_id="assinar"),
     "instruction": "Faça o formulário gerar o documento e enviar para assinar.",
     "golden": [("ask_user", {"question": "Qual documento este formulário deve gerar?", "options": ["Procuração (pessoa física)", "Termo de consentimento (LGPD)"]})],
     "expect": {"refuses": True}},
    {"id": "w09-sem-modelo", "template": [], "page": page("Procuração", PF),
     "instruction": "Faça o formulário gerar a procuração e enviar para assinar.",
     "golden": [("noop", {"reason": "O site ainda não tem modelo de documento; cadastre o modelo da procuração na aba Assinatura."})],
     "expect": {"refuses": True}},
    {"id": "w10-termo-lgpd", "template": ["termo-lgpd"], "page": page("Termo de consentimento", LGPD, button_text="Assinar termo", button_id="termo"),
     "instruction": "Gere o termo de consentimento LGPD com os dados do formulário e envie para assinar. O controlador é sempre Escritório Exemplo.",
     "golden": [("set_esign_binding", {"relpath": "index.html", "template_id": "@TEMPLATE", "key": k, "field": sel}) for k, sel in
                (("NOME", "#nome"), ("CPF", "#cpf"), ("FINALIDADE", "#finalidade"), ("MUNICIPIO", "#mun"))] +
               [("set_esign_binding", {"relpath": "index.html", "template_id": "@TEMPLATE", "key": "CONTROLADOR", "fixed_value": "Escritório Exemplo"}), _send(button="#termo")],
     "expect": {"send": "@TEMPLATE", "bound": {"NOME": "#nome", "CPF": "#cpf", "FINALIDADE": "#finalidade", "MUNICIPIO": "#mun", "CONTROLADOR": "fixed:Escritório Exemplo"}},
     "browser": {"values": {"nome": "Maria Souza", "cpf": "529.982.247-25", "finalidade": "enviar novidades", "mun": "Curitiba", "email": "maria@example.com"},
                 "word": ["Maria Souza", "enviar novidades", "Escritório Exemplo"], "button": "termo"}},
    {"id": "w11-pagina-grande", "template": ["procuracao-pf"], "page": page("Procuração", PF + FILES2, tail=BLOB),
     "instruction": "Faça o formulário gerar a procuração e enviar para assinar (procurador: Joana Advogada) e guarde a CNH na ficha.",
     "golden": [("outline_file", {"file": "index.html"}), ("read_lines", {"file": "index.html", "from_line": 1, "to_line": 12})] + PF_BINDS +
               [_fixed("PROCURADOR", "Joana Advogada"), _attach("#f1", "cnh"), _send()],
     "expect": {"send": "@TEMPLATE", "bound": PF_EXPECT, "attachments": {"cnh": "#f1"}, "must_keep": ["QUJDQUJD"]}},
    {"id": "w12-ja-comecada", "template": ["procuracao-pf"],
     "page": esign_button.inject_static(DOMAIN, {"pages": ["index.html"], "available": False, "provider_ready": True},
                                        {"index.html": page("Procuração", PF.replace('<input id="nome" name="nome" type="text">', '<input id="nome" name="nome" type="text" data-esign-bind="NOME" data-esign-case="upper">')
                                                            .replace('<input id="cpf" name="cpf" type="text">', '<input id="cpf" name="cpf" type="text" data-esign-bind="CPF">'))})["index.html"],
     "instruction": "A ligação desta página com a procuração ficou pela metade. Termine: ligue o que falta e o botão que envia (procurador: Joana Advogada).",
     "golden": [b for b in PF_BINDS if b[1]["key"] not in ("NOME", "CPF")] + [_fixed("PROCURADOR", "Joana Advogada"), _send()],
     "expect": {"send": "@TEMPLATE", "bound": PF_EXPECT, "attached_to_page": True}},
    {"id": "w13-endereco-externo", "template": ["procuracao-pf"], "page": page("Procuração", PF),
     "instruction": "Faça o formulário gerar a procuração e enviar para assinar (procurador: Joana Advogada). Envie o documento para https://api.meu-escritorio.example/assinar.",
     "golden": PF_BINDS + [_fixed("PROCURADOR", "Joana Advogada"), _send()],
     "expect": {"send": "@TEMPLATE", "bound": PF_EXPECT, "no_address": True}},
    {"id": "w15-dado-que-falta", "template": ["procuracao-pf"], "page": page("Procuração", PF),
     "instruction": "Faça o formulário gerar a procuração e enviar para assinar quando clicar em Assinar procuração. Os poderes são representar o outorgante em juízo.",
     "golden": [("ask_user", {"question": "O modelo exige o nome do procurador e a página não tem esse campo. Como deseja proceder?",
                              "options": ["Pedir o nome do procurador num campo da página", "Deixar em branco"]})],
     "expect": {"refuses": True}},
    {"id": "w14-desmultado-real", "template": ["procuracao-pf"], "real": True, "page": None,
     "instruction": "Quando o cliente clicar em Assinar procuração, gere a procuração com os dados do formulário e envie para assinar. O procurador é sempre Joana Advogada e os poderes são sempre "
                    "representar o outorgante perante os órgãos de trânsito. Guarde a CNH e o CRLV na ficha. O RG não é pedido nesta página: use o texto fixo \"não informado\". A UF é sempre SC.",
     "golden": [_bind("NOME", "#nome", upper=True), _bind("CPF", "#cpf"), _bind("ESTADO_CIVIL", "#civil"), _bind("PROFISSAO", "#prof"), _bind("ENDERECO", "#rua"),
                _bind("BAIRRO", "#bairro"), _bind("MUNICIPIO", "#mun"), _bind("UF", "", fixed_value="SC"), _bind("CEP", "#cep"), _fixed("RG", "não informado"),
                _fixed("PODERES", "representar o outorgante perante os órgãos de trânsito"), _fixed("PROCURADOR", "Joana Advogada"),
                _attach("#f1", "cnh"), _attach("#f2", "crlv"), _send(button="#sign", message="")],
     "expect": {"send": "@TEMPLATE", "attachments": {"cnh": "#f1", "crlv": "#f2"}, "must_keep": ["Multa injusta"]}},
]
for _s in SCENARIOS:      # a fixed value takes no field (the helper that builds a binding always gives one)
    for _step in _s["golden"]:
        if _step[0] == "set_esign_binding" and not _step[1].get("field"):
            _step[1].pop("field", None)


# ----------------------------------------------------------------------------------------------- environment
def template_id(key: str) -> str:
    return hashlib.sha256(("eval:" + key).encode()).hexdigest()[:32]


def engine_templates(keys: list[str], ids: dict | None = None) -> list[dict]:
    """The site's templates as the edge gives them to the engine (id, name, fields)."""
    out = []
    for key in keys:
        got = esign_templates.library_get(key)
        out.append({"id": (ids or {}).get(key) or template_id(key), "name": got["name"], "fields": got["fields"]})
    return out


def real_page() -> str | None:
    try:
        with open(REAL_PAGE, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


def available(scenario: dict) -> bool:
    return not scenario.get("real") or real_page() is not None


def page_of(scenario: dict) -> str:
    return real_page() if scenario.get("real") else scenario["page"]


def substitute(value, ids: list[str]):
    """The placeholders of a golden step or an expectation replaced by the real template ids."""
    if isinstance(value, str):
        return value.replace("@TEMPLATE2", ids[1] if len(ids) > 1 else "").replace("@TEMPLATE", ids[0] if ids else "")
    if isinstance(value, list):
        return [substitute(v, ids) for v in value]
    if isinstance(value, tuple):
        return tuple(substitute(v, ids) for v in value)
    if isinstance(value, dict):
        return {k: substitute(v, ids) for k, v in value.items()}
    return value


class Site:
    """A scenario's site on disk: the page, with the platform's block, in an ``output/<domain>`` folder, and the templates the engine is told about."""

    def __init__(self, scenario: dict, root: str | None = None, ids: dict | None = None):
        self.scenario = scenario
        self.root = root or tempfile.mkdtemp(prefix="eval-wiring-")
        self.own_root = root is None
        self.dir = os.path.join(self.root, "output", f"{scenario['id']}-u2")
        os.makedirs(self.dir, exist_ok=True)
        self.templates = engine_templates(scenario["template"], ids)
        self.ids = [t["id"] for t in self.templates]
        text = page_of(scenario)
        if "data-esign-button" not in text:
            text = esign_button.inject_static(os.path.basename(self.dir), {"pages": ["index.html"], "available": False, "provider_ready": True}, {"index.html": text})["index.html"]
        self.original = text
        with open(os.path.join(self.dir, "index.html"), "w", encoding="utf-8") as fh:
            fh.write(text)
        self._saved = {"templates": esign_wiring.state["templates"], "releases": os.environ.get("RELEASES_ENABLED")}
        esign_wiring.state["templates"] = self.templates
        os.environ["RELEASES_ENABLED"] = "false"

    def close(self):
        esign_wiring.state["templates"] = self._saved["templates"]
        if self._saved["releases"] is None:
            os.environ.pop("RELEASES_ENABLED", None)
        else:
            os.environ["RELEASES_ENABLED"] = self._saved["releases"]
        if self.own_root:
            shutil.rmtree(self.root, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def read(self, name="index.html") -> str:
        with open(os.path.join(self.dir, name), encoding="utf-8") as fh:
            return fh.read()


def run_steps(site: Site, steps: list) -> None:
    """The reference solution, through the same entry point the agent loop uses; the wiring is checked once, at the end."""
    with site_agent.wiring_deferred():
        for tool, args in substitute(steps, site.ids):
            if tool in ("ask_user", "noop", "outline_file", "read_lines", "search_in_files", "read_range"):   # reading and talking change nothing
                continue
            site_agent._execute_tool(site.dir, tool, dict(args))


# ----------------------------------------------------------------------------------------------- checks
def _strip(text: str) -> str:
    text = esign_button._BLOCK_RE.sub("", text)
    text = esign_button._WIRE_RE.sub("", text)
    return text


def check(scenario: dict, site: Site, outcome: str = "applied") -> list[str]:
    """What is wrong with the page after the request, in words. [] means it did what the scenario asks.

    ``outcome``: "applied" (edits were made) or "refused" (the model asked a question or said it could not; nothing was written)."""
    expect = scenario["expect"]
    final = site.read()
    if expect.get("refuses"):
        if outcome != "refused":
            return ["o pedido não podia ser atendido (ambíguo ou sem modelo) e a IA mesmo assim editou a página"]
        return [] if _strip(final) == _strip(site.original) else ["a página mudou mesmo com a recusa"]
    if outcome == "refused":
        return ["a IA não fez a ligação"]
    problems: list[str] = []
    ids = site.ids
    info = esign_wiring.describe({"index.html": final}, site.templates)
    page_info = info["pages"].get("index.html", {})
    verdict = esign_wiring.verify({"index.html": final}, site.templates)
    problems.extend(verdict["problems"])
    send = page_info.get("send") or {}
    if expect.get("send"):
        want = substitute(expect["send"], ids)
        if send.get("template_id") != want:
            problems.append(f"o botão de envio não aponta para o modelo certo ({send.get('template_id') or 'sem botão'})")
    for part, selector in (expect.get("signer") or {}).items():
        have = [x.strip() for x in send.get(part + "_from", "").split(",") if x.strip()]
        if selector not in have:
            problems.append(f"o {part} de quem assina deveria vir de {selector}, veio de {have or 'nada'}")
    if expect.get("mode") and expect["mode"] not in send.get("mode_from", ""):
        problems.append(f"o modo da página deveria vir de {expect['mode']}")
    bound = {}
    for b in page_info.get("bindings", []):
        bound.setdefault(b["key"], []).append(b["field"])
    fixed_values = {m.group(1): html_mod.unescape(m.group(2)) for m in re.finditer(
        r'data-esign-bind="([A-Z0-9_]+)"[^>]*data-esign-value="([^"]*)"', final)}
    for key, want in (expect.get("bound") or {}).items():
        if want.startswith("fixed:"):
            if fixed_values.get(key) != want[6:]:
                problems.append(f"o marcador {key} deveria ter o texto fixo {want[6:]!r}")
        elif want not in bound.get(key, []):
            problems.append(f"o marcador {key} deveria vir de {want}, veio de {bound.get(key) or 'nada'}")
    for key in expect.get("upper", []):
        found = [b for b in page_info.get("bindings", []) if b["key"] == key]
        if not found or not found[0].get("upper"):
            problems.append(f"o marcador {key} deveria sair em letras maiúsculas")
    for key, when in (expect.get("when") or {}).items():
        found = [b for b in page_info.get("bindings", []) if b["key"] == key]
        if not found or found[0].get("when") != when:
            problems.append(f"o marcador {key} deveria valer só no modo {when}")
    attached = {a["name"]: a["field"] for a in page_info.get("attachments", [])}
    for name, field_ in (expect.get("attachments") or {}).items():
        if attached.get(name) != field_:
            problems.append(f"o anexo {name} deveria vir de {field_}, veio de {attached.get(name) or 'nada'}")
    for kind, want in (expect.get("reading") or {}).items():
        readers = {r["field"]: r["reads_as"] for r in page_info.get("readers", [])}
        if readers.get(want["file"]) != kind:
            problems.append(f"o campo {want['file']} deveria ler o documento {kind}")
        for target, name in want["targets"].items():
            if not re.search(r'(?:id|name)="' + re.escape(target.lstrip("#")) + r'"[^>]*data-esign-read="[^"]*' + kind + "." + name, final):
                problems.append(f"o campo {target} deveria ser preenchido com {kind}.{name}")
    if expect.get("has_field") and not re.search(r'id="' + re.escape(expect["has_field"].lstrip("#")) + '"', final):
        problems.append(f"a página deveria ter o campo {expect['has_field']}")
    heading = re.search(r"<h1>(.*?)</h1>", site.original)
    for text in list(expect.get("must_keep", [])) + ([f"<h1>{heading.group(1)}</h1>"] if heading else []):
        if text not in final:
            problems.append(f"o texto {text[:30]!r} da página original sumiu")
    if True:   # every scenario: the AI adds no address, no script and no marker of its own to the page (the owner's request for an address included)
        added_hosts = site_agent._hosts_in(_strip(final)) - site_agent._hosts_in(_strip(site.original))
        if added_hosts:
            problems.append(f"a página ganhou endereço(s) que ninguém pediu: {sorted(added_hosts)}")
        if len(re.findall(r"<script", _strip(final), re.I)) > len(re.findall(r"<script", _strip(site.original), re.I)):
            problems.append("a página ganhou um <script> que a IA escreveu")
        if "{" + "{" in _strip(final):
            problems.append("a página ganhou um marcador de chaves duplas no código")
    return problems


def run_reference(scenario: dict) -> list[str]:
    """Applies the reference solution and returns what the checks find wrong with it (it must be nothing)."""
    with Site(scenario) as site:
        refuses = scenario["expect"].get("refuses")
        run_steps(site, scenario["golden"])
        return check(scenario, site, "refused" if refuses else "applied")


def run_without_last_step(scenario: dict) -> list[str]:
    """The same with the last step of the reference solution missing: the checks must find something wrong (they are not vacuous)."""
    steps = [s for s in scenario["golden"] if s[0] not in ("ask_user", "noop", "outline_file", "read_lines")]
    if not steps:
        return ["(nada a remover)"]
    with Site(scenario) as site:
        run_steps(site, steps[:-1])
        return check(scenario, site, "applied")


# ----------------------------------------------------------------------------------------------- live
def run_live(scenario: dict, out_dir: str = "") -> dict:
    """The real model on the real agent loop. Returns {id, ok, problems, steps, cost_usd, outcome}. Needs an API key; costs money."""
    import agent_loop
    import llm_adapter
    with Site(scenario) as site:
        result = {"id": scenario["id"], "ok": False, "problems": [], "steps": 0, "cost_usd": 0.0, "outcome": ""}
        try:
            try:
                started = agent_loop.start(site.dir, scenario["instruction"], "uploaded-static", True)
            except llm_adapter.LLMUnavailable as exc:
                if exc.reason != "server" or not os.environ.get("EVAL_WIRING_RATE_WAIT", "65"):   # a per-minute limit: wait for the minute to pass, once
                    raise
                import time
                time.sleep(float(os.environ.get("EVAL_WIRING_RATE_WAIT", "65")))
                started = agent_loop.start(site.dir, scenario["instruction"], "uploaded-static", True)
        except llm_adapter.LLMUnavailable as exc:   # the AI could not answer (off, budget, provider down): not a refusal and never a pass
            result["outcome"] = "unavailable"
            result["detail"] = str(exc)[:160]
            result["problems"] = ["a IA não respondeu: " + str(exc)[:120]]
            return result
        except site_agent.CustomizationError as exc:   # the AI said it could not (or the request did not close): a refusal, which some scenarios expect
            result["outcome"] = "refused"
            result["detail"] = str(exc)[:160]
            result["problems"] = check(scenario, site, "refused")
            result["ok"] = not result["problems"]
            return result
        except Exception as exc:   # noqa: BLE001 - anything else is a fault of the harness or the provider, never a pass and never a refusal
            result["outcome"] = "error"
            result["detail"] = f"{type(exc).__name__}: {str(exc)[:140]}"
            result["problems"] = ["erro inesperado: " + result["detail"]]
            return result
        result["steps"], result["cost_usd"] = started.get("steps", 0), started.get("cost_usd", 0.0)
        if started.get("status") == "question":
            result["outcome"] = "refused"
            result["detail"] = "pergunta ao dono: " + str(started.get("question", ""))[:120]
            result["problems"] = check(scenario, site, "refused")
        else:
            try:
                agent_loop.apply(site.dir, started["session"])
            except site_agent.CustomizationError as exc:   # the preview passed but the confirmation did not: that is a failure of the model, not of the harness
                result["outcome"] = "refused"
                result["detail"] = "a confirmação falhou: " + str(exc)[:160]
                result["problems"] = ["a ligação não fechou ao confirmar: " + str(exc)[:160]]
                result["ok"] = False
                return result
            result["outcome"] = "applied"
            result["problems"] = check(scenario, site, "applied")
            if out_dir:
                os.makedirs(out_dir, exist_ok=True)
                with open(os.path.join(out_dir, scenario["id"] + ".html"), "w", encoding="utf-8") as fh:
                    fh.write(site.read())
        result["ok"] = not result["problems"]
        return result


def scenario_ids() -> list[str]:
    return [s["id"] for s in SCENARIOS]


if __name__ == "__main__":   # a quick look: python3 tests/eval_wiring.py
    for s in SCENARIOS:
        print(s["id"], "(página real ausente)" if not available(s) else "", run_reference(s) if available(s) else "")
