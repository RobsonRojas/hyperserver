"""Document templates for the page that signs its own document (openspec: esign-document-templates-and-automations).

A template is a Word file with {{KEY}} markers and a list of fields. This module only reads and checks; the edge host stores the
result. Commands (JSON on stdin, JSON on stdout):

  check    {"docx_b64": ..., "fields": [...]}   -> {"ok": true, "fields": [...normalised], "placeholders": [...]} or {"ok": false, "errors": [...], "missing": [...]}
  library                                         -> {"templates": [{"key", "name", "description"}]}
  library-get {"key": ...}                        -> {"name", "fields", "docx_b64"}
  fill     {"docx_b64", "values": {KEY: text}, "upper": [KEY]} -> {"docx_b64", "missing": [KEY...]}  (markers swapped for the values)
  wiring   {"site_dir", "templates": [...]}       -> {"pages": {...what each page declares}, "open": [what is still missing]}  (read only)

The Word file is never executed or converted here: it is only opened as a zip, with bounded reads, to find the markers.
"""
import base64
import io
import json
import re
import sys
import zipfile
from xml.sax.saxutils import escape

KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,39}$")
MARK_RE = re.compile(r"\{\{([A-Z][A-Z0-9_]{0,39})\}\}")
TYPES = {"text", "email", "cpf", "cnpj", "cep", "phone", "date", "number", "textarea"}
APPLIES = {"both", "pf", "pj"}
MAX_DOCX = 2 * 1024 * 1024
MAX_UNCOMPRESSED = 20 * 1024 * 1024
MAX_DOCUMENT_XML = 8 * 1024 * 1024
MAX_FIELDS = 60


def _paragraph_texts(xml):
    """The text of each paragraph with its runs joined, so a marker Word split across runs is still found."""
    out = []
    for para in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S):
        out.append("".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", para)))
    return out


def inspect_docx(raw):
    """-> (placeholders, error). Reads only what it needs and refuses anything that looks like a macro file or a zip bomb."""
    if len(raw) > MAX_DOCX:
        return [], "o arquivo Word passa de 2 MB"
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
        infos = z.infolist()
    except (zipfile.BadZipFile, ValueError):
        return [], "o arquivo não é um Word (.docx) válido"
    if len(infos) > 2000 or sum(i.file_size for i in infos) > MAX_UNCOMPRESSED:
        return [], "o arquivo Word é grande demais depois de descompactado"
    names = {i.filename for i in infos}
    if "word/document.xml" not in names or "[Content_Types].xml" not in names:
        return [], "o arquivo não é um Word (.docx) válido"
    if any("vbaproject" in n.lower() for n in names):
        return [], "documentos com macros não são aceitos"
    info = z.getinfo("word/document.xml")
    if info.file_size > MAX_DOCUMENT_XML:
        return [], "o texto do documento é grande demais"
    xml = z.read("word/document.xml").decode("utf-8", "replace")
    found = []
    for text in _paragraph_texts(xml):
        for key in MARK_RE.findall(text):
            if key not in found:
                found.append(key)
    return found, ""


def normalise_fields(fields):
    """-> (fields, errors). Keeps only the known properties, with bounded sizes."""
    if not isinstance(fields, list) or not fields:
        return [], ["a lista de campos é obrigatória"]
    if len(fields) > MAX_FIELDS:
        return [], [f"no máximo {MAX_FIELDS} campos"]
    out, errors, seen = [], [], set()
    for i, f in enumerate(fields):
        if not isinstance(f, dict):
            errors.append(f"campo {i + 1} inválido")
            continue
        key = f.get("key")
        label = f.get("label")
        ftype = f.get("type", "text")
        applies = f.get("applies", "both")
        if not isinstance(key, str) or not KEY_RE.match(key):
            errors.append(f"campo {i + 1}: a chave deve ter letras maiúsculas, números e _ (até 40)")
            continue
        if key in seen:
            errors.append(f"chave repetida: {key}")
            continue
        seen.add(key)
        if not isinstance(label, str) or not label.strip() or len(label) > 80:
            errors.append(f"{key}: o rótulo é obrigatório (até 80 caracteres)")
            continue
        if ftype not in TYPES:
            errors.append(f"{key}: tipo desconhecido")
            continue
        if applies not in APPLIES:
            errors.append(f"{key}: 'applies' deve ser both, pf ou pj")
            continue
        out.append({"key": key, "label": label.strip(), "type": ftype, "required": bool(f.get("required", True)), "applies": applies})
    return out, errors


def check(payload):
    fields, errors = normalise_fields(payload.get("fields"))
    if errors:
        return {"ok": False, "errors": errors, "missing": []}
    b64 = payload.get("docx_b64")
    if not isinstance(b64, str) or not b64:
        return {"ok": False, "errors": ["o arquivo Word é obrigatório"], "missing": []}
    try:
        raw = base64.b64decode(b64, validate=True)
    except ValueError:
        return {"ok": False, "errors": ["o arquivo Word está corrompido"], "missing": []}
    placeholders, err = inspect_docx(raw)
    if err:
        return {"ok": False, "errors": [err], "missing": []}
    keys = {f["key"] for f in fields}
    missing = [k for k in placeholders if k not in keys]
    if missing:
        return {"ok": False, "errors": ["há marcadores {{...}} sem campo correspondente"], "missing": missing}
    return {"ok": True, "fields": fields, "placeholders": placeholders}


# ---------------------------------------------------------------- fill
MAX_VALUE = 4000
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_RUN_RE = re.compile(r"(<w:t(?: [^>]*)?>)([^<]*)(</w:t>)")


def _clean_value(value):
    """A value as it goes inside a w:t: no control characters, XML-escaped, a line break becomes a Word line break."""
    text = _CTRL_RE.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))[:MAX_VALUE]
    return escape(text).replace("\n", '</w:t><w:br/><w:t xml:space="preserve">')


def _fill_paragraph(para, values, upper, missing):
    runs = list(_RUN_RE.finditer(para))
    if not runs:
        return para
    texts = [m.group(2) for m in runs]
    joined = "".join(texts)
    keys = MARK_RE.findall(joined)
    if not keys:
        return para

    def swap(match):
        key = match.group(1)
        value = values.get(key)
        value = value if isinstance(value, str) else ""
        if not value.strip():
            if key not in missing:
                missing.append(key)
            return ""
        return _clean_value(value.upper() if key in upper else value)

    # Every marker whole inside one run: only that run changes, so the run's own formatting survives.
    if sum(len(MARK_RE.findall(t)) for t in texts) == len(keys):
        out, last = [], 0
        for m, text in zip(runs, texts):
            out.append(para[last:m.start()])
            out.append(m.group(1) + MARK_RE.sub(swap, text) + m.group(3))
            last = m.end()
        out.append(para[last:])
        return "".join(out)
    # A marker split across runs (Word does that after an edit): the paragraph's text goes into its first run.
    first = runs[0]
    opener = first.group(1) if "xml:space" in first.group(1) else first.group(1)[:-1] + ' xml:space="preserve">'
    out, last = [], 0
    for index, m in enumerate(runs):
        out.append(para[last:m.start()])
        out.append(opener + MARK_RE.sub(swap, joined) + m.group(3) if index == 0 else m.group(1) + m.group(3))
        last = m.end()
    out.append(para[last:])
    return "".join(out)


def fill_docx(raw, values, upper):
    """-> (docx bytes, missing keys, error). Same bounds as inspect_docx; only word/document.xml changes."""
    _, err = inspect_docx(raw)
    if err:
        return b"", [], err
    src = zipfile.ZipFile(io.BytesIO(raw))
    xml = src.read("word/document.xml").decode("utf-8", "replace")
    missing = []
    xml = re.sub(r"<w:p[ >].*?</w:p>", lambda m: _fill_paragraph(m.group(0), values, upper, missing), xml, flags=re.S)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = xml.encode("utf-8") if info.filename == "word/document.xml" else src.read(info.filename)
            dst.writestr(info.filename, data)
    return buf.getvalue(), missing, ""


def fill(payload):
    values = payload.get("values")
    upper = payload.get("upper", [])
    b64 = payload.get("docx_b64")
    if not isinstance(values, dict) or len(values) > MAX_FIELDS or not isinstance(upper, list) or not isinstance(b64, str) or not b64:
        return {"error": "invalid input"}
    values = {k: v for k, v in values.items() if isinstance(k, str) and KEY_RE.match(k)}
    try:
        raw = base64.b64decode(b64, validate=True)
    except ValueError:
        return {"error": "the Word file is corrupted"}
    out, missing, err = fill_docx(raw, values, {k for k in upper if isinstance(k, str)})
    if err:
        return {"error": err}
    return {"docx_b64": base64.b64encode(out).decode(), "missing": missing}


# ---------------------------------------------------------------- starter library
_PF = [("NOME", "Nome completo", "text"), ("CPF", "CPF", "cpf"), ("RG", "RG", "text"), ("ESTADO_CIVIL", "Estado civil", "text"),
       ("PROFISSAO", "Profissão", "text"), ("ENDERECO", "Endereço (rua e número)", "text"), ("BAIRRO", "Bairro", "text"),
       ("MUNICIPIO", "Município", "text"), ("UF", "UF", "text"), ("CEP", "CEP", "cep")]
_NOTE = "Modelo inicial editável. Revise o texto com um profissional antes de usar."


def _f(rows, applies="both"):
    return [{"key": k, "label": l, "type": t, "required": True, "applies": applies} for k, l, t in rows]


def _pf_party(prefix_label):
    return (f"{prefix_label} {{{{NOME}}}}, {{{{ESTADO_CIVIL}}}}, {{{{PROFISSAO}}}}, portador(a) do CPF {{{{CPF}}}} e do RG {{{{RG}}}}, "
            "residente em {{ENDERECO}}, {{BAIRRO}}, {{MUNICIPIO}}/{{UF}}, CEP {{CEP}}")


LIBRARY = {
    "procuracao-pf": {
        "name": "Procuração (pessoa física)", "description": "Procuração particular de pessoa física para um procurador.",
        "fields": _f(_PF) + _f([("PROCURADOR", "Nome do procurador", "text"), ("PODERES", "Poderes concedidos", "textarea")]),
        "paragraphs": ["PROCURAÇÃO", _pf_party("OUTORGANTE:") + ".", "OUTORGADO: {{PROCURADOR}}.",
                       "PODERES: {{PODERES}}.", "{{MUNICIPIO}}, data da assinatura digital.", _NOTE]},
    "procuracao-pj": {
        "name": "Procuração (pessoa jurídica)", "description": "Procuração de empresa, com seu representante.",
        "fields": _f([("RAZAO_SOCIAL", "Razão social", "text"), ("CNPJ", "CNPJ", "cnpj"), ("SEDE", "Endereço da sede", "text"),
                      ("NOME", "Nome do representante", "text"), ("CPF", "CPF do representante", "cpf"), ("CARGO", "Cargo", "text"),
                      ("MUNICIPIO", "Município", "text"), ("PROCURADOR", "Nome do procurador", "text"), ("PODERES", "Poderes concedidos", "textarea")]),
        "paragraphs": ["PROCURAÇÃO", "OUTORGANTE: {{RAZAO_SOCIAL}}, CNPJ {{CNPJ}}, com sede em {{SEDE}}, representada por {{NOME}}, CPF {{CPF}}, {{CARGO}}.",
                       "OUTORGADO: {{PROCURADOR}}.", "PODERES: {{PODERES}}.", "{{MUNICIPIO}}, data da assinatura digital.", _NOTE]},
    "contrato-servicos": {
        "name": "Contrato de prestação de serviços", "description": "Contrato simples entre contratante (pessoa física ou jurídica) e contratada.",
        "fields": _f([("NOME", "Nome do contratante", "text"), ("CPF", "CPF do contratante", "cpf")], "pf") +
                  _f([("RAZAO_SOCIAL", "Razão social do contratante", "text"), ("CNPJ", "CNPJ do contratante", "cnpj")], "pj") +
                  _f([("ENDERECO", "Endereço do contratante", "text"), ("MUNICIPIO", "Município", "text"), ("CONTRATADA", "Nome da contratada", "text"),
                      ("SERVICO", "Descrição do serviço", "textarea"), ("VALOR", "Valor (R$)", "text"), ("PRAZO", "Prazo", "text")]),
        "paragraphs": ["CONTRATO DE PRESTAÇÃO DE SERVIÇOS", "CONTRATANTE: {{NOME}}{{RAZAO_SOCIAL}}, inscrito(a) sob o nº {{CPF}}{{CNPJ}}, com endereço em {{ENDERECO}}.",
                       "CONTRATADA: {{CONTRATADA}}.", "OBJETO: {{SERVICO}}.", "VALOR: R$ {{VALOR}}. PRAZO: {{PRAZO}}.",
                       "{{MUNICIPIO}}, data da assinatura digital.", _NOTE]},
    "termo-lgpd": {
        "name": "Termo de consentimento (LGPD)", "description": "Consentimento para tratamento de dados pessoais.",
        "fields": _f([("NOME", "Nome completo", "text"), ("CPF", "CPF", "cpf"), ("FINALIDADE", "Finalidade do tratamento", "textarea"),
                      ("CONTROLADOR", "Nome do controlador", "text"), ("MUNICIPIO", "Município", "text")]),
        "paragraphs": ["TERMO DE CONSENTIMENTO PARA TRATAMENTO DE DADOS PESSOAIS",
                       "Eu, {{NOME}}, CPF {{CPF}}, autorizo {{CONTROLADOR}} a tratar meus dados pessoais para a seguinte finalidade: {{FINALIDADE}}.",
                       "Posso revogar este consentimento a qualquer momento, nos termos da Lei nº 13.709/2018.",
                       "{{MUNICIPIO}}, data da assinatura digital.", _NOTE]},
    "uso-de-imagem": {
        "name": "Autorização de uso de imagem", "description": "Autorização para uso de imagem e voz.",
        "fields": _f([("NOME", "Nome completo", "text"), ("CPF", "CPF", "cpf"), ("USO", "Onde a imagem será usada", "textarea"),
                      ("AUTORIZADO", "Quem recebe a autorização", "text"), ("MUNICIPIO", "Município", "text")]),
        "paragraphs": ["AUTORIZAÇÃO DE USO DE IMAGEM", "Eu, {{NOME}}, CPF {{CPF}}, autorizo {{AUTORIZADO}} a usar minha imagem e voz em: {{USO}}.",
                       "A autorização é gratuita e pode ser revogada por escrito.", "{{MUNICIPIO}}, data da assinatura digital.", _NOTE]},
    "hipossuficiencia": {
        "name": "Declaração de hipossuficiência", "description": "Declaração de insuficiência de recursos.",
        "fields": _f(_PF),
        "paragraphs": ["DECLARAÇÃO DE HIPOSSUFICIÊNCIA", _pf_party("Eu,").replace("Eu, ", "Eu, ", 1) + ", declaro, sob as penas da lei, "
                       "não ter condições de arcar com custas e despesas processuais sem prejuízo do meu sustento e de minha família.",
                       "{{MUNICIPIO}}, data da assinatura digital.", _NOTE]},
    "locacao": {
        "name": "Contrato de locação", "description": "Locação de imóvel entre locador e locatário.",
        "fields": _f([("LOCADOR", "Nome do locador", "text"), ("NOME", "Nome do locatário", "text"), ("CPF", "CPF do locatário", "cpf"),
                      ("IMOVEL", "Endereço do imóvel", "text"), ("ALUGUEL", "Aluguel mensal (R$)", "text"), ("PRAZO", "Prazo (meses)", "number"),
                      ("MUNICIPIO", "Município", "text")]),
        "paragraphs": ["CONTRATO DE LOCAÇÃO", "LOCADOR: {{LOCADOR}}. LOCATÁRIO: {{NOME}}, CPF {{CPF}}.",
                       "IMÓVEL: {{IMOVEL}}.", "ALUGUEL: R$ {{ALUGUEL}} por mês, pelo prazo de {{PRAZO}} meses.",
                       "{{MUNICIPIO}}, data da assinatura digital.", _NOTE]},
    "termo-de-adesao": {
        "name": "Termo de adesão", "description": "Adesão a um serviço, associação ou curso.",
        "fields": _f([("NOME", "Nome completo", "text"), ("CPF", "CPF", "cpf"), ("EMAIL", "E-mail", "email"), ("TELEFONE", "Telefone", "phone"),
                      ("SERVICO", "Serviço ou programa", "text"), ("MUNICIPIO", "Município", "text")]),
        "paragraphs": ["TERMO DE ADESÃO", "Eu, {{NOME}}, CPF {{CPF}}, e-mail {{EMAIL}}, telefone {{TELEFONE}}, adiro a {{SERVICO}} e declaro ter lido e aceito as condições.",
                       "{{MUNICIPIO}}, data da assinatura digital.", _NOTE]},
}


def build_docx(paragraphs):
    body = []
    for i, text in enumerate(paragraphs):
        bold = "<w:rPr><w:b/></w:rPr>" if i == 0 else ""
        body.append(f"<w:p><w:r>{bold}<w:t xml:space=\"preserve\">{escape(text)}</w:t></w:r></w:p>")
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + "".join(body) + "</w:body></w:document>")
    types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
             '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)
    return buf.getvalue()


def library_list():
    return {"templates": [{"key": k, "name": v["name"], "description": v["description"]} for k, v in LIBRARY.items()]}


def library_get(key):
    t = LIBRARY.get(key)
    if not t:
        return {"error": "unknown template"}
    return {"name": t["name"], "fields": t["fields"], "docx_b64": base64.b64encode(build_docx(t["paragraphs"])).decode()}


MAX_WIRING_PAGES = 20
MAX_WIRING_PAGE_BYTES = 2 * 1024 * 1024


def wiring(payload):
    """What the owner's pages declare about the document (bindings, attachments, reading, send button) and what is still open: the panel's
    read-only view of what the AI (or the owner) wired. Reads only the .html files at the top of the site folder, bounded."""
    import os
    site_dir = str(payload.get("site_dir") or "")
    if not site_dir or not os.path.isdir(site_dir):
        return {"error": "no such site"}
    import esign_wiring
    files = {}
    for name in sorted(os.listdir(site_dir)):
        path = os.path.join(site_dir, name)
        if not name.lower().endswith(".html") or not os.path.isfile(path) or os.path.islink(path):
            continue
        if len(files) >= MAX_WIRING_PAGES or os.path.getsize(path) > MAX_WIRING_PAGE_BYTES:
            continue
        with open(path, encoding="utf-8", errors="replace") as fh:
            files[name] = fh.read()
    templates = payload.get("templates") if isinstance(payload.get("templates"), list) else []
    return esign_wiring.describe(files, templates)


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        payload = {}
    if cmd == "check":
        out = check(payload if isinstance(payload, dict) else {})
    elif cmd == "fill":
        out = fill(payload if isinstance(payload, dict) else {})
    elif cmd == "wiring":
        out = wiring(payload if isinstance(payload, dict) else {})
    elif cmd == "library":
        out = library_list()
    elif cmd == "library-get":
        out = library_get(payload.get("key") if isinstance(payload, dict) else "")
    else:
        out = {"error": "unknown command"}
    sys.stdout.write(json.dumps(out, ensure_ascii=False))
    return 0 if "error" not in out else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
