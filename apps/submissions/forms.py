"""Formulários de captação e distribuição de processos."""

from datetime import datetime
from zoneinfo import ZoneInfo

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.accounts.models import User
from apps.editais.models import Edital, TargetGroup
from apps.institutions.cnpj import cnpj_validator, normalize_cnpj
from apps.institutions.models import Institution, Municipality
from apps.institutions.postal import normalize_postal_code
from apps.institutions.text import normalize_name
from apps.submissions.models import ParticipationRestriction, Submission
from apps.submissions.services.funding import FundingRuleNotFoundError, FundingService

# Data/hora mínima de encaminhamento aceita no cadastro (início do recebimento).
ENCAMINHAMENTO_MINIMO = datetime(2026, 12, 3, 0, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))


class SubmissionIntakeForm(forms.ModelForm):
    """Formulário para cadastro e edição de inscrições / processos."""

    institution_cnpj = forms.CharField(
        max_length=20,
        label="CNPJ da candidatura / declarado no Anexo I",
        validators=[cnpj_validator],
        widget=forms.TextInput(
            attrs={
                "placeholder": "00.000.000/0000-00",
                "class": "form-input",
                "autocorrect": "off",
                "autocapitalize": "off",
                "spellcheck": "false",
            }
        ),
    )
    institution_name = forms.CharField(
        max_length=255,
        label="Razão Social da Instituição",
        widget=forms.TextInput(attrs={"class": "form-input"}),
    )

    institution_email = forms.EmailField(
        required=False,
        label="E-mail de contato",
        widget=forms.EmailInput(
            attrs={
                "class": "form-input",
                "autocomplete": "email",
                "autocorrect": "off",
                "autocapitalize": "off",
                "spellcheck": "false",
            }
        ),
    )
    institution_phone = forms.CharField(
        required=False,
        max_length=50,
        label="Telefone",
        widget=forms.TextInput(attrs={"class": "form-input", "autocomplete": "tel"}),
    )
    institution_address = forms.CharField(
        required=False,
        max_length=255,
        label="Endereço",
        widget=forms.TextInput(attrs={"class": "form-input", "autocomplete": "street-address"}),
    )
    institution_postal_code = forms.CharField(
        required=False,
        max_length=9,
        label="CEP",
        widget=forms.TextInput(
            attrs={"class": "form-input", "placeholder": "00000-000", "autocomplete": "postal-code"}
        ),
    )
    municipality_name = forms.CharField(
        required=False,
        max_length=150,
        label="Município de Execução",
        widget=forms.TextInput(
            attrs={
                "class": "form-input",
                "placeholder": "Ex.: Brasília",
                "autocomplete": "address-level2",
            }
        ),
    )
    municipality_uf = forms.CharField(
        required=False,
        max_length=2,
        label="UF",
        widget=forms.TextInput(
            attrs={
                "class": "form-input uppercase",
                "placeholder": "Ex.: DF",
                "maxlength": "2",
                "autocapitalize": "characters",
                "autocorrect": "off",
                "spellcheck": "false",
            }
        ),
    )
    received_date = forms.DateField(
        required=False,
        label="Data de Encaminhamento",
        widget=forms.DateInput(
            attrs={"type": "date", "class": "form-input"},
            format="%Y-%m-%d",
        ),
    )
    received_time = forms.TimeField(
        required=False,
        label="Hora de Encaminhamento",
        input_formats=["%H:%M", "%H:%M:%S"],
        widget=forms.TimeInput(
            attrs={"type": "time", "class": "form-input"},
            format="%H:%M",
        ),
    )

    class Meta:
        model = Submission
        fields = [
            "edital",
            "processo_sei",
            "received_at",
            "vagas_femininas",
            "vagas_masculinas",
            "vagas_maes_nutrizes",
            "vagas_solicitadas",
            "capacidade_total",
            "target_group_definition",
        ]
        widgets = {
            "received_at": forms.HiddenInput(),
            "edital": forms.Select(attrs={"class": "form-select"}),
            "vagas_solicitadas": forms.NumberInput(
                attrs={
                    "class": "form-input bg-slate-100 cursor-not-allowed",
                    "readonly": True,
                    "tabindex": "-1",
                    "aria-readonly": "true",
                }
            ),
            "processo_sei": forms.TextInput(
                attrs={
                    "class": "form-input",
                    "autocorrect": "off",
                    "autocapitalize": "off",
                    "spellcheck": "false",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        operational_edital = kwargs.pop("operational_edital", None)
        super().__init__(*args, **kwargs)
        self.fields["received_at"].required = False
        self.fields["received_at"].widget = forms.HiddenInput()
        self.fields["edital"].queryset = Edital.objects.filter(status=Edital.Status.ACTIVE)
        if operational_edital:
            self.initial["edital"] = operational_edital.pk
            self.fields["edital"].disabled = True
            self.fields["edital"].widget = forms.HiddenInput()
        self.fields["target_group_definition"].label = "Grupo (somente para política manual)"
        self.fields["target_group_definition"].required = False
        edital_id = (
            operational_edital.pk
            if operational_edital
            else self.data.get("edital")
            if self.is_bound
            else self.instance.edital_id or self.initial.get("edital")
        )
        self.fields["target_group_definition"].queryset = (
            TargetGroup.objects.filter(edital_id=edital_id, active=True)
            if str(edital_id or "").isdigit()
            else TargetGroup.objects.none()
        )
        if str(edital_id or "").isdigit():
            selected_edital = Edital.objects.filter(pk=edital_id).first()
            if (
                selected_edital
                and getattr(
                    getattr(selected_edital, "classification_policy", None), "policy_type", None
                )
                != "MANUAL_TARGET_POLICY_V1"
            ):
                self.fields["target_group_definition"].disabled = True
                self.fields["target_group_definition"].widget = forms.HiddenInput()
        if self.instance.pk:
            self.fields["edital"].disabled = True
            self.fields["institution_cnpj"].disabled = True
            self.fields["institution_name"].disabled = True
            self.initial.update(
                institution_cnpj=self.instance.institution.cnpj,
                institution_name=self.instance.institution.name,
                institution_email=self.instance.institution.contact_email,
                institution_phone=self.instance.institution.contact_phone,
                institution_address=self.instance.institution.address,
                institution_postal_code=self.instance.institution.postal_code,
                municipality_name=(
                    self.instance.municipality.name if self.instance.municipality_id else ""
                ),
                municipality_uf=(
                    self.instance.municipality.state if self.instance.municipality_id else ""
                ),
                received_date=self.instance.received_date,
                received_time=(
                    self.instance.received_time.strftime("%H:%M")
                    if self.instance.received_time
                    else ""
                ),
            )
            for field in (
                "institution_email",
                "institution_phone",
                "institution_address",
                "institution_postal_code",
            ):
                self.fields[field].disabled = True

    def clean_institution_cnpj(self):
        return normalize_cnpj(self.cleaned_data["institution_cnpj"])

    def clean_institution_postal_code(self):
        return normalize_postal_code(self.cleaned_data.get("institution_postal_code", ""))

    def _resolve_municipality(self, name, uf):
        """Resolve/cria o município pelo nome + UF (sem exigir código IBGE).

        O casamento é tolerante a acento, caixa e pontuação (via nome normalizado),
        de modo que "Sao Goncalo" encontre o "São Gonçalo" já cadastrado em vez de
        criar um município novo — o que faria a entidade escapar do grupo PRONASCI.
        """
        name = (name or "").strip()
        uf = (uf or "").strip().upper()
        if not name or not uf:
            return None
        norm = normalize_name(name)
        municipality = (
            Municipality.objects.filter(normalized_name=norm, state__iexact=uf).first()
            or Municipality.objects.filter(name__iexact=name, state__iexact=uf).first()
        )
        if municipality is None:
            municipality = Municipality.objects.create(name=name, state=uf)
        return municipality

    def clean(self):
        cleaned_data = super().clean()

        muni_name = cleaned_data.get("municipality_name")
        muni_uf = cleaned_data.get("municipality_uf")
        if muni_name and muni_uf:
            self.instance.municipality = self._resolve_municipality(muni_name, muni_uf)
        elif muni_name and not muni_uf:
            self.add_error("municipality_uf", "Informe a UF do município.")
        elif muni_uf and not muni_name:
            self.add_error("municipality_name", "Informe o município.")
        elif not self.instance.pk:
            self.instance.municipality = None

        r_date = cleaned_data.get("received_date")
        r_time = cleaned_data.get("received_time")
        r_at = cleaned_data.get("received_at")

        if r_date is not None and r_time is not None:
            combined = datetime.combine(r_date, r_time)
            if settings.USE_TZ and timezone.is_naive(combined):
                combined = timezone.make_aware(combined, timezone.get_current_timezone())
            cleaned_data["received_at"] = combined
            self.instance.received_at = combined
        elif r_date is not None and r_time is None:
            if "received_time" not in self.errors:
                self.add_error("received_time", "Informe a hora de encaminhamento.")
        elif r_time is not None and r_date is None:
            if "received_date" not in self.errors:
                self.add_error("received_date", "Informe a data de encaminhamento.")
        elif r_at is not None:
            local_dt = timezone.localtime(r_at) if timezone.is_aware(r_at) else r_at
            cleaned_data["received_date"] = local_dt.date()
            cleaned_data["received_time"] = local_dt.time()
            self.instance.received_at = r_at
        else:
            if (
                "received_date" not in self.errors
                and "received_time" not in self.errors
                and "received_at" not in self.errors
            ):
                self.add_error("received_date", "Informe a data de encaminhamento.")
                self.add_error("received_time", "Informe a hora de encaminhamento.")

        fem = cleaned_data.get("vagas_femininas") or 0
        masc = cleaned_data.get("vagas_masculinas") or 0
        mae = cleaned_data.get("vagas_maes_nutrizes") or 0
        solic = fem + masc + mae
        cleaned_data["vagas_solicitadas"] = solic

        if solic > (cleaned_data.get("capacidade_total") or 0):
            self.add_error("capacidade_total", "Capacidade inferior às vagas solicitadas.")
        received_at = cleaned_data.get("received_at")
        if received_at and received_at < ENCAMINHAMENTO_MINIMO:
            self.add_error(
                "received_date",
                "O encaminhamento não pode ser anterior a "
                f"{ENCAMINHAMENTO_MINIMO:%d/%m/%Y %H:%M} "
                "(início do recebimento de propostas).",
            )
        edital = cleaned_data.get("edital")
        group = cleaned_data.get("target_group_definition")
        if edital:
            policy = getattr(edital, "classification_policy", None)
            if not policy:
                self.add_error("edital", "Edital sem política de classificação.")
            elif policy.policy_type == "MANUAL_TARGET_POLICY_V1" and not group:
                self.add_error("target_group_definition", "Selecione o grupo deste edital.")
            elif (
                policy.policy_type != "MANUAL_TARGET_POLICY_V1"
                and group
                and (not self.instance.pk or group.pk != self.instance.target_group_definition_id)
            ):
                self.add_error(
                    "target_group_definition",
                    "Este edital enquadra automaticamente pelas vagas/programa.",
                )
            try:
                temporary = Submission(
                    edital=edital,
                    vagas_femininas=fem,
                    vagas_masculinas=masc,
                    vagas_maes_nutrizes=mae,
                    received_at=cleaned_data.get("received_at"),
                )
                cleaned_data["calculated_funding"] = FundingService.calculate_submission_values(
                    temporary
                )
            except (FundingRuleNotFoundError, ValidationError) as exc:
                self.add_error("edital", str(exc))
        cnpj = cleaned_data.get("institution_cnpj")
        existing = Institution.objects.filter(cnpj=cnpj).first() if cnpj else None
        if existing:
            mapped = {
                "institution_name": existing.name,
                "institution_email": existing.contact_email,
                "institution_phone": existing.contact_phone,
                "institution_address": existing.address,
                "institution_postal_code": normalize_postal_code(existing.postal_code),
            }
            if any(
                cleaned_data.get(field) and cleaned_data[field] != value
                for field, value in mapped.items()
            ):
                self.add_error(
                    "institution_cnpj",
                    "CNPJ já cadastrado com dados diferentes. Atualize a instituição no cadastro antes de reutilizá-la.",
                )
        return cleaned_data

    def save(self, commit=True):
        cnpj = self.cleaned_data["institution_cnpj"]
        name = self.cleaned_data["institution_name"]
        municipality = self.instance.municipality

        institution, _ = Institution.objects.get_or_create(
            cnpj=cnpj,
            defaults={
                "name": name,
                "municipality": municipality,
                "contact_email": self.cleaned_data.get("institution_email", ""),
                "contact_phone": self.cleaned_data.get("institution_phone", ""),
                "address": self.cleaned_data.get("institution_address", ""),
                "postal_code": self.cleaned_data.get("institution_postal_code", ""),
            },
        )
        self.instance.institution = institution
        self.instance.valor_global, self.instance.patrimonio_minimo = self.cleaned_data[
            "calculated_funding"
        ]
        return super().save(commit=commit)


class SingleAssignmentForm(forms.Form):
    """Formulário para atribuição ou redistribuição individual de um processo."""

    analyst = forms.ModelChoiceField(
        queryset=User.objects.filter(role=User.Role.ANALISTA, is_active=True),
        label="Analista Designado",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    reason = forms.CharField(
        max_length=255,
        required=False,
        label="Motivo da Atribuição / Redistribuição",
        widget=forms.TextInput(attrs={"placeholder": "Opcional", "class": "form-input"}),
    )


class BulkAssignmentForm(forms.Form):
    """Formulário para atribuição em lote de múltiplos processos."""

    selected_ids = forms.CharField(widget=forms.HiddenInput())
    analyst = forms.ModelChoiceField(
        queryset=User.objects.filter(role=User.Role.ANALISTA, is_active=True),
        label="Analista para Atribuição em Lote",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    reason = forms.CharField(
        max_length=255,
        required=False,
        label="Motivo",
        widget=forms.TextInput(
            attrs={"placeholder": "Motivo da distribuição em lote", "class": "form-input"}
        ),
    )


class ParticipationRestrictionForm(forms.ModelForm):
    cnpj = forms.CharField(
        max_length=20,
        label="CNPJ impedido",
        validators=[cnpj_validator],
        widget=forms.TextInput(attrs={"placeholder": "00.000.000/0000-00"}),
    )

    class Meta:
        model = ParticipationRestriction
        fields = ["edital", "cnpj", "reason", "source", "reference_period", "active"]
        labels = {
            "edital": "Edital",
            "reason": "Motivo do impedimento",
            "source": "Fonte da informação",
            "reference_period": "Período de referência",
            "active": "Restrição ativa",
        }
        help_texts = {
            "reference_period": "Ex.: contrato vigente em 2024 e 2025.",
            "source": "Ex.: cadastro manual, CSV ou integração futura.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["edital"].queryset = Edital.objects.filter(status=Edital.Status.ACTIVE)
        if self.instance.pk:
            self.fields["edital"].disabled = True
            self.fields["cnpj"].disabled = True

    def clean_cnpj(self):
        return normalize_cnpj(self.cleaned_data["cnpj"])


class SubmissionCnpjCorrectionForm(forms.Form):
    confirm = forms.BooleanField(label="Confirmo a correção formal desta candidatura.")
    cnpj = forms.CharField(
        max_length=20,
        label="CNPJ correto declarado no Anexo I",
        validators=[cnpj_validator],
    )
    reason = forms.CharField(
        label="Justificativa da correção",
        min_length=10,
        widget=forms.Textarea(attrs={"rows": 4}),
    )

    def clean_cnpj(self):
        return normalize_cnpj(self.cleaned_data["cnpj"])
