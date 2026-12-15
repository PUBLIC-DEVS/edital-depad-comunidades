"""Converte um PDF de lista restritiva federal (lista negra) em JSON.

Ferramenta de preparação de dados (uso em ambiente de desenvolvimento). Lê o PDF
oficial, extrai as colunas (ID / Ano / UF / Empregador / CNPJ-CPF) via tabela e
grava um JSON em apps/institutions/data/employer_sanctions/, que é versionado no
repositório e carregado em produção por `load_employer_sanctions` (sem dependência
de leitura de PDF em runtime).

Depende de `pdfplumber` (não é dependência de produção; instale apenas no ambiente
onde você roda este parser).

Uso:
    python manage.py parse_sanctions_pdf --pdf ~/Downloads/cadastro_de_empregadores.pdf --list-type LISTA_SUJA
    python manage.py parse_sanctions_pdf --pdf ~/Downloads/2026_0021.pdf --list-type CEAC
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.institutions.cnpj import extract_cnpj_root, normalize_cnpj
from apps.institutions.models import EmployerSanction

DOC_RE = re.compile(r"(\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2})|(\d{3}\.\d{3}\.\d{3}-\d{2})")
# Prefixo de raiz de CNPJ às vezes embutido na coluna "Empregador" (ex.: "41.297.068 NOME")
NAME_ROOT_PREFIX_RE = re.compile(r"^\d{2}\.\d{3}\.\d{3}\s+")
UPDATE_LINE_RE = re.compile(r"Atualiza[çc][ãa]o peri[óo]dica[^\n]*", re.IGNORECASE)

DEFAULT_OUT_DIR = Path("apps/institutions/data/employer_sanctions")
FILENAMES = {"LISTA_SUJA": "lista_suja.json", "CEAC": "ceac.json"}


class Command(BaseCommand):
    help = "Extrai CNPJ/CPF de um PDF de lista restritiva e grava JSON versionável."

    def add_arguments(self, parser):
        parser.add_argument("--pdf", required=True, help="Caminho do PDF oficial.")
        parser.add_argument(
            "--list-type",
            required=True,
            choices=[c.value for c in EmployerSanction.ListType],
            help="Lista de origem.",
        )
        parser.add_argument(
            "--out",
            default=None,
            help="Caminho do JSON de saída (padrão: data/employer_sanctions/<lista>.json).",
        )

    def handle(self, *args, **opts):
        try:
            import pdfplumber
        except ImportError as exc:  # pragma: no cover - ambiente sem pdfplumber
            raise CommandError(
                "pdfplumber não está instalado. Instale-o neste ambiente de preparação "
                "de dados: pip install pdfplumber"
            ) from exc

        pdf_path = Path(opts["pdf"]).expanduser()
        if not pdf_path.exists():
            raise CommandError(f"PDF não encontrado: {pdf_path}")
        list_type = opts["list_type"]
        out_path = (
            Path(opts["out"]).expanduser()
            if opts["out"]
            else DEFAULT_OUT_DIR / FILENAMES[list_type]
        )

        source_reference = ""
        by_document: dict[str, dict] = {}

        with pdfplumber.open(str(pdf_path)) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                if not source_reference:
                    m = UPDATE_LINE_RE.search(text)
                    if m:
                        source_reference = m.group(0).strip()
                for table in page.extract_tables() or []:
                    for row in table:
                        entry = self._row_to_entry(row, list_type)
                        if entry and entry["document"] not in by_document:
                            by_document[entry["document"]] = entry

        entries = sorted(
            by_document.values(), key=lambda e: (e["employer_name"], e["document"])
        )
        payload = {
            "list_type": list_type,
            "list_label": EmployerSanction.ListType(list_type).label,
            "source_reference": source_reference,
            "source_file": pdf_path.name,
            "generated_at": datetime.now(UTC).isoformat(),
            "count": len(entries),
            "entries": entries,
        }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        cnpj = sum(1 for e in entries if e["document_type"] == "CNPJ")
        cpf = len(entries) - cnpj
        self.stdout.write(
            self.style.SUCCESS(
                f"{out_path}: {len(entries)} registros ({cnpj} CNPJ, {cpf} CPF) — {source_reference}"
            )
        )

    @staticmethod
    def _row_to_entry(row, list_type):
        """Converte uma linha de tabela em entrada, ancorando na coluna CNPJ/CPF."""
        cells = [(c or "").replace("\n", " ").strip() for c in row]
        doc_cell = None
        doc_idx = None
        for idx, cell in enumerate(cells):
            m = DOC_RE.fullmatch(cell) or DOC_RE.search(cell)
            if m and (DOC_RE.fullmatch(cell) or len(cell) <= 20):
                doc_cell = m.group(0)
                doc_idx = idx
                break
        if not doc_cell:
            return None
        normalized = normalize_cnpj(doc_cell)
        is_cnpj = "/" in doc_cell or len(normalized) == 14
        document_type = "CNPJ" if is_cnpj else "CPF"

        # Colunas canônicas: 0=ID, 1=Ano, 2=UF, 3=Empregador, 4=CNPJ/CPF
        uf = cells[2] if len(cells) > 2 and len(cells[2]) == 2 else ""
        action_year = cells[1] if len(cells) > 1 and cells[1].isdigit() else ""
        name = cells[3] if len(cells) > 3 else ""
        name = NAME_ROOT_PREFIX_RE.sub("", name).strip()
        establishment = cells[doc_idx + 1] if len(cells) > doc_idx + 1 else ""

        return {
            "document": normalized,
            "document_type": document_type,
            "document_root": extract_cnpj_root(normalized) if is_cnpj else "",
            "employer_name": name,
            "uf": uf.upper(),
            "action_year": action_year,
            "establishment": establishment,
        }
