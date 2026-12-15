import json

import pytest
from django.utils import timezone

from apps.accounts.models import User
from apps.editais.models import Edital
from apps.institutions.models import EmployerSanction, Institution, Municipality
from apps.institutions.sanctions import EmployerSanctionService
from apps.submissions.models import Submission
from apps.submissions.services.validation import SubmissionAnomalyDetector


@pytest.mark.django_db
class TestEmployerSanctionsCheck:
    @pytest.fixture
    def base(self):
        mun = Municipality.objects.create(ibge_code="3550308", name="São Paulo", state="SP")
        now = timezone.now()
        edital = Edital.objects.create(
            name="Edital Sanção",
            number="88",
            year=2026,
            opens_at=now,
            closes_at=now,
            validation_reference_date=now.date(),
        )
        User.objects.create_user(
            username="dist_s", email="dist_s@mds.gov.br", role=User.Role.DISTRIBUIDOR
        )
        return {"mun": mun, "edital": edital, "now": now}

    def _submission(self, base, cnpj, sei="71000.900/2026"):
        inst = Institution.objects.create(cnpj=cnpj, name="CT X", municipality=base["mun"])
        return Submission.objects.create(
            edital=base["edital"],
            institution=inst,
            processo_sei=sei,
            received_at=base["now"],
            municipality=base["mun"],
            workflow_status=Submission.WorkflowStatus.RECEIVED,
        )

    def test_exact_cnpj_match(self, base):
        EmployerSanction.objects.create(
            list_type=EmployerSanction.ListType.LISTA_SUJA,
            document="54951803000150",
            document_type=EmployerSanction.DocumentType.CNPJ,
            employer_name="A2 ENGENHARIA LTDA",
            uf="PE",
        )
        result = EmployerSanctionService.check_cnpj("54.951.803/0001-50")
        assert result.has_hits
        assert len(result.exact) == 1
        assert result.exact[0].match_type == "EXACT"
        assert "Lista Suja" in result.list_labels[0]

    def test_root_match_different_branch(self, base):
        # Mesma raiz (matriz/filial), filial diferente.
        EmployerSanction.objects.create(
            list_type=EmployerSanction.ListType.CEAC,
            document="19079237000138",
            document_type=EmployerSanction.DocumentType.CNPJ,
            employer_name="COINBRA",
            uf="PB",
        )
        result = EmployerSanctionService.check_cnpj("19.079.237/0002-19")
        assert result.has_hits
        assert not result.exact
        assert len(result.related) == 1
        assert result.related[0].match_type == "ROOT"

    def test_cpf_entry_does_not_match_institution(self, base):
        EmployerSanction.objects.create(
            list_type=EmployerSanction.ListType.LISTA_SUJA,
            document="46859640120",
            document_type=EmployerSanction.DocumentType.CPF,
            employer_name="ADELSON NERES ALVES",
        )
        # CNPJ legítimo não casa com CPF.
        assert EmployerSanctionService.check_cnpj("45.960.792/0001-84").has_hits is False

    def test_inactive_entry_is_ignored(self, base):
        EmployerSanction.objects.create(
            list_type=EmployerSanction.ListType.LISTA_SUJA,
            document="54951803000150",
            document_type=EmployerSanction.DocumentType.CNPJ,
            employer_name="A2 ENGENHARIA LTDA",
            active=False,
        )
        assert EmployerSanctionService.check_cnpj("54951803000150").has_hits is False

    def test_anomaly_detector_emits_sanction_alert(self, base):
        EmployerSanction.objects.create(
            list_type=EmployerSanction.ListType.LISTA_SUJA,
            document="54951803000150",
            document_type=EmployerSanction.DocumentType.CNPJ,
            employer_name="A2 ENGENHARIA LTDA",
            uf="PE",
        )
        sub = self._submission(base, "54951803000150")
        alerts = SubmissionAnomalyDetector.check_submission(sub)
        sanction = next((a for a in alerts if a.code == "EMPLOYER_SANCTION"), None)
        assert sanction is not None
        assert sanction.severity == "danger"
        assert sanction.details

    def test_clean_cnpj_has_no_sanction_alert(self, base):
        sub = self._submission(base, "45960792000184")
        alerts = SubmissionAnomalyDetector.check_submission(sub)
        assert not any(a.code == "EMPLOYER_SANCTION" for a in alerts)

    def test_loader_is_idempotent_and_deactivates(self, base, tmp_path):
        from django.core.management import call_command

        payload = {
            "list_type": "CEAC",
            "source_reference": "Atualização periódica de teste",
            "entries": [
                {
                    "document": "05078415000100",
                    "document_type": "CNPJ",
                    "employer_name": "AGROPECUARIA RIO ARATAU LTDA.",
                    "uf": "PA",
                },
            ],
        }
        f = tmp_path / "ceac.json"
        f.write_text(json.dumps(payload), encoding="utf-8")

        call_command("load_employer_sanctions", file=str(f))
        call_command("load_employer_sanctions", file=str(f))  # idempotente
        assert EmployerSanction.objects.filter(list_type="CEAC", active=True).count() == 1
        obj = EmployerSanction.objects.get(document="05078415000100")
        assert obj.document_root == "05078415"

        # Documento some do arquivo -> é desativado no reload.
        payload["entries"] = []
        f.write_text(json.dumps(payload), encoding="utf-8")
        call_command("load_employer_sanctions", file=str(f))
        obj.refresh_from_db()
        assert obj.active is False
