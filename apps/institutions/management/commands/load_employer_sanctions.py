"""Carrega as listas restritivas federais (lista negra) a partir dos JSON versionados.

Idempotente: insere/atualiza por (lista, documento) e desativa os registros da lista
que não constam mais no arquivo (reflete remoções das atualizações periódicas oficiais).
Não depende de leitura de PDF — roda com segurança em produção.

Uso:
    python manage.py load_employer_sanctions                 # carrega todas as listas versionadas
    python manage.py load_employer_sanctions --list-type CEAC
    python manage.py load_employer_sanctions --file caminho/arquivo.json
"""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.institutions.models import EmployerSanction

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "employer_sanctions"
FILENAMES = {"LISTA_SUJA": "lista_suja.json", "CEAC": "ceac.json"}


class Command(BaseCommand):
    help = "Carrega/atualiza as listas restritivas federais a partir dos JSON versionados."

    def add_arguments(self, parser):
        parser.add_argument(
            "--list-type",
            choices=[c.value for c in EmployerSanction.ListType],
            help="Carrega apenas esta lista (padrão: todas as versionadas).",
        )
        parser.add_argument("--file", help="Caminho de um JSON específico a carregar.")
        parser.add_argument(
            "--no-deactivate",
            action="store_true",
            help="Não desativa registros ausentes no arquivo (apenas insere/atualiza).",
        )

    def handle(self, *args, **opts):
        if opts.get("file"):
            files = [Path(opts["file"]).expanduser()]
        else:
            wanted = [opts["list_type"]] if opts.get("list_type") else list(FILENAMES)
            files = [DATA_DIR / FILENAMES[lt] for lt in wanted]

        total = {"created": 0, "updated": 0, "deactivated": 0}
        for path in files:
            if not path.exists():
                self.stdout.write(self.style.WARNING(f"Arquivo ausente, ignorado: {path}"))
                continue
            result = self._load_file(path, deactivate=not opts["no_deactivate"])
            for k in total:
                total[k] += result[k]
            self.stdout.write(
                f"{path.name}: +{result['created']} novos, "
                f"~{result['updated']} atualizados, -{result['deactivated']} desativados"
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Concluído: {total['created']} novos, {total['updated']} atualizados, "
                f"{total['deactivated']} desativados."
            )
        )

    @transaction.atomic
    def _load_file(self, path: Path, *, deactivate: bool) -> dict:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CommandError(f"Falha ao ler {path}: {exc}") from exc

        list_type = payload.get("list_type")
        if list_type not in dict(EmployerSanction.ListType.choices):
            raise CommandError(f"list_type inválido em {path}: {list_type!r}")
        source_reference = payload.get("source_reference", "")
        entries = payload.get("entries", [])

        created = updated = 0
        seen_documents = set()
        for raw in entries:
            document = (raw.get("document") or "").strip().upper()
            if not document:
                continue
            seen_documents.add(document)
            defaults = {
                "document_type": raw.get("document_type") or "CNPJ",
                "employer_name": (raw.get("employer_name") or "").strip()[:255],
                "uf": (raw.get("uf") or "").strip().upper()[:2],
                "action_year": (raw.get("action_year") or "").strip()[:9],
                "establishment": (raw.get("establishment") or "").strip(),
                "source_reference": source_reference,
                "active": True,
            }
            obj, was_created = EmployerSanction.objects.update_or_create(
                list_type=list_type,
                document=document,
                defaults=defaults,
            )
            # save() recalcula document_root; update_or_create já chama save().
            created += 1 if was_created else 0
            updated += 0 if was_created else 1

        deactivated = 0
        if deactivate:
            deactivated = (
                EmployerSanction.objects.filter(list_type=list_type, active=True)
                .exclude(document__in=seen_documents)
                .update(active=False)
            )

        return {"created": created, "updated": updated, "deactivated": deactivated}
