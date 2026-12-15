from django.core.exceptions import ValidationError
from django.db import models

from .cnpj import (
    cnpj_branch_label,
    cnpj_validator,
    extract_cnpj_branch,
    extract_cnpj_root,
    format_cnpj,
    format_cnpj_root,
    is_matriz_cnpj,
    normalize_cnpj,
)
from .text import normalize_name


class Municipality(models.Model):
    """Representa um município brasileiro com código oficial do IBGE."""

    ibge_code = models.CharField(
        max_length=7,
        unique=True,
        null=True,
        blank=True,
        db_index=True,
        verbose_name="Código IBGE",
        help_text="Código IBGE oficial de 7 dígitos.",
    )
    name = models.CharField(max_length=150, verbose_name="Nome do Município")
    normalized_name = models.CharField(
        max_length=150,
        blank=True,
        default="",
        db_index=True,
        verbose_name="Nome normalizado",
        help_text="Nome sem acento/caixa/pontuação, usado para casamento tolerante.",
    )
    state = models.CharField(max_length=2, verbose_name="UF", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Município"
        verbose_name_plural = "Municípios"
        ordering = ["state", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["name", "state"],
                condition=models.Q(ibge_code__isnull=True),
                name="unique_unresolved_municipality_name_state",
            ),
        ]

    def save(self, *args, **kwargs):
        self.normalized_name = normalize_name(self.name)
        update_fields = kwargs.get("update_fields")
        if (
            update_fields is not None
            and "name" in update_fields
            and "normalized_name" not in update_fields
        ):
            kwargs["update_fields"] = list(update_fields) + ["normalized_name"]
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name}/{self.state} ({self.ibge_code})"


class Institution(models.Model):
    """Representa a entidade proponente / organização da sociedade civil."""

    cnpj = models.CharField(
        max_length=20,
        unique=True,
        db_index=True,
        validators=[cnpj_validator],
        verbose_name="CNPJ",
        help_text="CNPJ da instituição (normalizado, 14 dígitos numéricos ou padrão alfanumérico).",
    )
    name = models.CharField(max_length=255, verbose_name="Razão Social")
    trade_name = models.CharField(max_length=255, blank=True, verbose_name="Nome Fantasia")
    legal_nature = models.CharField(max_length=100, blank=True, verbose_name="Natureza Jurídica")
    contact_email = models.EmailField(blank=True, verbose_name="E-mail de Contato")
    contact_phone = models.CharField(max_length=50, blank=True, verbose_name="Telefone de Contato")
    address = models.CharField(max_length=255, blank=True, verbose_name="Endereço")
    postal_code = models.CharField(max_length=9, blank=True, verbose_name="CEP")
    municipality = models.ForeignKey(
        Municipality,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="institutions",
        verbose_name="Município Sede",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Instituição"
        verbose_name_plural = "Instituições"
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} - {self.formatted_cnpj}"

    def save(self, *args, **kwargs):
        normalized = normalize_cnpj(self.cnpj)
        if self.pk:
            previous = type(self).objects.get(pk=self.pk)
            if previous.cnpj != normalized and previous.submissions.exists():
                raise ValidationError("CNPJ de instituição com processos registrados é imutável.")
        self.cnpj = normalized
        super().save(*args, **kwargs)

    @property
    def formatted_cnpj(self) -> str:
        return format_cnpj(self.cnpj)

    @property
    def cnpj_root(self) -> str:
        return extract_cnpj_root(self.cnpj)

    @property
    def formatted_cnpj_root(self) -> str:
        return format_cnpj_root(self.cnpj)

    @property
    def cnpj_branch(self) -> str:
        return extract_cnpj_branch(self.cnpj)

    @property
    def is_matriz(self) -> bool:
        return is_matriz_cnpj(self.cnpj)

    @property
    def cnpj_hierarchy_label(self) -> str:
        return cnpj_branch_label(self.cnpj)


class EmployerSanction(models.Model):
    """Registro de CNPJ/CPF constante em listas restritivas federais (lista negra).

    Fontes suportadas:
    - Lista Suja do Trabalho Escravo (Cadastro de Empregadores — Portaria
      Interministerial MTE/MDHC/MIR nº 18/2024).
    - CEAC (Cadastro de Empregadores em Ajustamento de Conduta — mesma Portaria).

    O casamento com os processos do edital é feito pelo CNPJ normalizado; CPFs
    também são armazenados para auditoria, mas não casam com instituições.
    """

    class ListType(models.TextChoices):
        LISTA_SUJA = "LISTA_SUJA", "Lista Suja do Trabalho Escravo"
        CEAC = "CEAC", "Ajustamento de Conduta (CEAC)"

    class DocumentType(models.TextChoices):
        CNPJ = "CNPJ", "CNPJ"
        CPF = "CPF", "CPF"

    list_type = models.CharField(
        max_length=20,
        choices=ListType.choices,
        db_index=True,
        verbose_name="Lista de origem",
    )
    document = models.CharField(
        max_length=14,
        db_index=True,
        verbose_name="Documento (normalizado)",
        help_text="CNPJ (14) ou CPF (11) sem pontuação, em caixa alta.",
    )
    document_root = models.CharField(
        max_length=8,
        blank=True,
        default="",
        db_index=True,
        verbose_name="Raiz do CNPJ",
        help_text="8 primeiros caracteres do CNPJ (matriz/filial). Vazio para CPF.",
    )
    document_type = models.CharField(
        max_length=4,
        choices=DocumentType.choices,
        verbose_name="Tipo de documento",
    )
    employer_name = models.CharField(
        max_length=255, blank=True, default="", verbose_name="Empregador"
    )
    uf = models.CharField(max_length=2, blank=True, default="", verbose_name="UF")
    action_year = models.CharField(
        max_length=9, blank=True, default="", verbose_name="Ano da ação fiscal"
    )
    establishment = models.TextField(blank=True, default="", verbose_name="Estabelecimento")
    source_reference = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Referência da publicação",
        help_text="Ex.: 'Atualização periódica de 06/10/2026'.",
    )
    active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Sanção de empregador (lista restritiva)"
        verbose_name_plural = "Sanções de empregadores (listas restritivas)"
        ordering = ["list_type", "employer_name", "document"]
        constraints = [
            models.UniqueConstraint(
                fields=["list_type", "document"],
                name="uniq_employer_sanction_list_document",
            ),
        ]
        indexes = [
            models.Index(fields=["document", "active"]),
            models.Index(fields=["document_root", "active"]),
        ]

    def save(self, *args, **kwargs):
        self.document = normalize_cnpj(self.document)
        if self.document_type == self.DocumentType.CNPJ:
            self.document_root = extract_cnpj_root(self.document)
        else:
            self.document_root = ""
        super().save(*args, **kwargs)

    @property
    def formatted_document(self) -> str:
        if self.document_type == self.DocumentType.CNPJ:
            return format_cnpj(self.document)
        digits = self.document
        if len(digits) == 11:
            return f"{digits[:3]}.{digits[3:6]}.{digits[6:9]}-{digits[9:]}"
        return digits

    def __str__(self):
        return f"[{self.get_list_type_display()}] {self.employer_name or self.formatted_document}"
