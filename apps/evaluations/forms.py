from django import forms

from apps.evaluations.drafts import EVIDENCE_FIELDS
from apps.evaluations.models import CheckResult
from apps.institutions.cnpj import cnpj_validator


class CheckResultForm(forms.Form):
    def __init__(self, *args, result, can_edit=True, **kwargs):
        super().__init__(*args, prefix=result.input_prefix, **kwargs)
        self.result = result
        definition = result.definition
        # "Documento não apresentado" é oferecido sempre que "Não atende" estiver
        # disponível para o item, como decisão terminal de ausência do documento.
        offers_doc_missing = "NAO_ATENDE" in definition.allowed_statuses
        self.fields["status"] = forms.ChoiceField(
            label="Resultado",
            choices=[
                (value, label)
                for value, label in CheckResult.Status.choices
                if (
                    value in {*definition.allowed_statuses, "EM_BRANCO"}
                    or (value == "DOC_NAO_APRESENTADO" and offers_doc_missing)
                )
                and (value != "NAO_ENVIADO" or result.status == "NAO_ENVIADO")
            ],
            initial=result.status,
        )
        constructors = {
            "sei_number": lambda: forms.CharField(
                label="Documento SEI", max_length=100, required=False
            ),
            "pages": lambda: forms.CharField(label="Páginas", max_length=100, required=False),
            "document_cnpj": lambda: forms.CharField(
                label="CNPJ do documento",
                max_length=20,
                required=False,
                validators=[cnpj_validator],
            ),
            "valid_until": lambda: forms.DateField(
                label="Validade",
                required=False,
                widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            ),
            "opened_on": lambda: forms.DateField(
                label="Data de abertura do CNPJ",
                required=False,
                widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            ),
            "cnae": lambda: forms.CharField(label="CNAE informado", max_length=30, required=False),
            "canonical_cnpj_confirmed": lambda: forms.BooleanField(
                label="Confirmo o CNPJ da candidatura declarado no Anexo I",
                required=False,
            ),
            "numeric_value": lambda: forms.DecimalField(
                label="Valor numérico", max_digits=14, decimal_places=2, required=False
            ),
            "notes": lambda: forms.CharField(
                label="Observações", required=False, widget=forms.Textarea(attrs={"rows": 2})
            ),
        }
        for name in definition.evidence_fields:
            self.fields[name] = constructors[name]()
            self.initial[name] = getattr(result, name)
        for field in self.fields.values():
            field.disabled = not can_edit
            field.widget.attrs["class"] = "form-input text-sm"

    def add_prefix(self, field_name):
        return f"{self.prefix}{field_name}"

    def clean(self):
        data = super().clean()
        status = data.get("status") or self.data.get(self.add_prefix("status"))
        if status in {"NAO_ATENDE", "NAO_APLICAVEL", "DOC_NAO_APRESENTADO"}:
            for optional_field in ("document_cnpj", "valid_until", "opened_on", "numeric_value"):
                if optional_field in self._errors:
                    self._errors.pop(optional_field, None)
                    data[optional_field] = getattr(self.result, optional_field)
        for field in EVIDENCE_FIELDS:
            if field not in self.fields and self.data.get(self.add_prefix(field)):
                raise forms.ValidationError("Campo de evidência não configurado para este item.")
        return data

    def payload(self):
        return {"check_result_id": self.result.pk, **self.cleaned_data}
