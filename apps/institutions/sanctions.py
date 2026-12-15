"""Checagem de CNPJ contra listas restritivas federais (lista negra).

Usado em tempo real na recepção/distribuição de processos para sinalizar
instituições cujo CNPJ consta na Lista Suja do Trabalho Escravo ou no CEAC.
"""

from dataclasses import dataclass

from .cnpj import extract_cnpj_root, normalize_cnpj
from .models import EmployerSanction


@dataclass(frozen=True)
class SanctionMatch:
    sanction: EmployerSanction
    match_type: str  # "EXACT" (mesmo CNPJ) ou "ROOT" (mesma raiz — matriz/filial)


@dataclass(frozen=True)
class SanctionCheckResult:
    exact: tuple[SanctionMatch, ...]
    related: tuple[SanctionMatch, ...]

    @property
    def has_hits(self) -> bool:
        return bool(self.exact or self.related)

    @property
    def all_matches(self) -> tuple[SanctionMatch, ...]:
        return self.exact + self.related

    @property
    def list_labels(self) -> list[str]:
        """Rótulos das listas atingidas, sem repetição, priorizando casamento exato."""
        labels: list[str] = []
        for match in self.all_matches:
            label = match.sanction.get_list_type_display()
            if label not in labels:
                labels.append(label)
        return labels


class EmployerSanctionService:
    """Consulta de CNPJ nas listas restritivas ativas."""

    @staticmethod
    def check_cnpj(cnpj) -> SanctionCheckResult:
        normalized = normalize_cnpj(cnpj or "")
        if not normalized:
            return SanctionCheckResult(exact=(), related=())

        exact = [
            SanctionMatch(sanction=s, match_type="EXACT")
            for s in EmployerSanction.objects.filter(
                active=True,
                document_type=EmployerSanction.DocumentType.CNPJ,
                document=normalized,
            ).order_by("list_type", "employer_name")
        ]

        related: list[SanctionMatch] = []
        root = extract_cnpj_root(normalized)
        if len(root) == 8:
            exact_ids = {m.sanction.pk for m in exact}
            for s in (
                EmployerSanction.objects.filter(
                    active=True,
                    document_type=EmployerSanction.DocumentType.CNPJ,
                    document_root=root,
                )
                .exclude(document=normalized)
                .order_by("list_type", "employer_name")
            ):
                if s.pk not in exact_ids:
                    related.append(SanctionMatch(sanction=s, match_type="ROOT"))

        return SanctionCheckResult(exact=tuple(exact), related=tuple(related))

    @classmethod
    def is_sanctioned(cls, cnpj) -> bool:
        return cls.check_cnpj(cnpj).has_hits
