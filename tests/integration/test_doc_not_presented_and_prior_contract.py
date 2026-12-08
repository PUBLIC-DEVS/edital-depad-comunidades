import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.editais.models import Edital, Requirement, RequirementCheck
from apps.evaluations.models import CheckResult, Evaluation
from apps.evaluations.services import EvaluationService
from apps.institutions.models import Institution, Municipality
from apps.submissions.models import Assignment, ParticipationRestriction, Submission


@pytest.mark.django_db
class TestDocNotPresentedAndPriorContract:
    @pytest.fixture
    def setup_data(self):
        analyst = User.objects.create_user(
            username="analyst_dna", email="dna@mds.gov.br", role=User.Role.ANALISTA
        )
        coord = User.objects.create_user(
            username="coord_dna", email="coord_dna@mds.gov.br", role=User.Role.COORDENADOR
        )
        mun = Municipality.objects.create(ibge_code="3550308", name="São Paulo", state="SP")
        inst = Institution.objects.create(
            cnpj="00000000000191", name="OSC Prévia", municipality=mun
        )
        now = timezone.now()
        edital = Edital.objects.create(
            name="Edital DNA",
            number="99",
            year=2026,
            opens_at=now,
            closes_at=now,
            validation_reference_date=now.date(),
        )
        # Requisito obrigatório com um check (permite NAO_ATENDE por padrão).
        req = Requirement.objects.create(
            edital=edital, code="ANEXO_III", name="Experiência Prévia", mandatory=True
        )
        check = RequirementCheck.objects.create(
            requirement=req, code="EXPERIENCIA", name="Anexo III atende?"
        )
        sub = Submission.objects.create(
            edital=edital,
            institution=inst,
            processo_sei="71000.999/2026",
            received_at=now,
            municipality=mun,
            workflow_status=Submission.WorkflowStatus.ASSIGNED,
        )
        Assignment.objects.create(
            submission=sub, analyst=analyst, assigned_by=coord, status=Assignment.Status.ACTIVE
        )
        from tests.operational_helpers import publish_fixture

        publish_fixture(edital)
        return {
            "analyst": analyst,
            "coord": coord,
            "edital": edital,
            "sub": sub,
            "check": check,
            "inst": inst,
        }

    def test_doc_not_presented_blocks_and_clears_evidence(self, client, setup_data):
        analyst = setup_data["analyst"]
        sub = setup_data["sub"]
        check = setup_data["check"]
        client.force_login(analyst)
        eval_obj = EvaluationService.start_evaluation(sub, analyst=analyst)
        url_draft = reverse("evaluation-save-draft", kwargs={"evaluation_id": eval_obj.id})

        # Preenche metadados do documento e marca ATENDE.
        client.post(
            url_draft,
            {
                f"check_{check.id}_status": CheckResult.Status.ATENDE,
                f"check_{check.id}_sei_number": "SEI-123",
            },
            HTTP_HX_REQUEST="true",
        )
        cr = CheckResult.objects.get(evaluation=eval_obj, requirement_check=check)
        assert cr.sei_number == "SEI-123"

        # Marca "Documento não apresentado": limpa metadados no servidor.
        client.post(
            url_draft,
            {f"check_{check.id}_status": "DOC_NAO_APRESENTADO"},
            HTTP_HX_REQUEST="true",
        )
        cr.refresh_from_db()
        assert cr.status == "DOC_NAO_APRESENTADO"
        assert cr.sei_number == ""

        # É decisão terminal impeditiva: concluível e resultado INAPTA.
        assessment = EvaluationService.calculate_assessment(eval_obj)
        assert assessment.is_complete
        assert assessment.result == "INAPTA"

        EvaluationService.conclude_evaluation(eval_obj, actor=analyst)
        eval_obj.refresh_from_db()
        assert eval_obj.status == Evaluation.Status.COMPLETED
        assert eval_obj.result == Evaluation.Result.INAPTA

    def test_prior_contract_advisory_on_experience(self, client, setup_data):
        analyst = setup_data["analyst"]
        coord = setup_data["coord"]
        sub = setup_data["sub"]
        ParticipationRestriction.objects.create(
            edital=setup_data["edital"],
            cnpj=setup_data["inst"].cnpj,
            reason="Contrato vigente",
            source="cruzamento",
            reference_period="2023",
            active=False,
            created_by=coord,
        )
        client.force_login(analyst)
        EvaluationService.start_evaluation(sub, analyst=analyst)
        url_ws = reverse("evaluation-workspace", kwargs={"submission_id": sub.id})
        response = client.get(url_ws)
        assert response.status_code == 200
        body = response.content.decode("utf-8")
        assert "CNPJ já teve contrato com a gente" in body
        assert "2023" in body
        # Popup "O que analisar?" para o Anexo III.
        assert "O que analisar?" in body
        assert "Documento III" in body

    def _active_restriction(self, setup_data):
        return ParticipationRestriction.objects.create(
            edital=setup_data["edital"],
            cnpj=setup_data["inst"].cnpj,
            reason="Contrato vigente (227/2025)",
            source="cruzamento",
            reference_period="227/2025",
            active=True,
            created_by=setup_data["coord"],
        )

    def test_warning_and_start_allowed_despite_restriction(self, client, setup_data):
        analyst = setup_data["analyst"]
        sub = setup_data["sub"]
        self._active_restriction(setup_data)
        client.force_login(analyst)
        resp = client.get(reverse("evaluation-workspace", kwargs={"submission_id": sub.id}))
        body = resp.content.decode("utf-8")
        assert "contrato de 2024 em diante" in body.lower()
        assert reverse("evaluation-inaptar-contract", kwargs={"submission_id": sub.id}) in body
        # Iniciar mesmo assim deve funcionar (restrição virou aviso, não bloqueio).
        ev = EvaluationService.start_evaluation(sub, analyst=analyst)
        assert ev.pk
        sub.refresh_from_db()
        assert sub.workflow_status == Submission.WorkflowStatus.UNDER_ANALYSIS

    def test_start_is_idempotent_when_already_under_analysis(self, client, setup_data):
        analyst = setup_data["analyst"]
        sub = setup_data["sub"]
        client.force_login(analyst)
        first = EvaluationService.start_evaluation(sub, analyst=analyst)
        sub.refresh_from_db()
        assert sub.workflow_status == Submission.WorkflowStatus.UNDER_ANALYSIS

        # Re-chamar (duplo clique / aba antiga) não estoura: devolve a mesma avaliação.
        again = EvaluationService.start_evaluation(sub, analyst=analyst)
        assert again.pk == first.pk

        # E o POST na view redireciona ao workspace em vez de tela 500.
        resp = client.post(reverse("evaluation-start", kwargs={"submission_id": sub.id}))
        assert resp.status_code == 302
        assert resp.url == reverse("evaluation-workspace", kwargs={"submission_id": sub.id})

    def test_inaptar_by_contract(self, client, setup_data):
        from apps.audit.models import AuditEvent

        analyst = setup_data["analyst"]
        sub = setup_data["sub"]
        self._active_restriction(setup_data)
        client.force_login(analyst)
        url = reverse("evaluation-inaptar-contract", kwargs={"submission_id": sub.id})
        resp = client.post(url)
        assert resp.status_code == 302
        sub.refresh_from_db()
        assert sub.workflow_status == Submission.WorkflowStatus.INELIGIBLE
        assert not sub.assignments.filter(status="ACTIVE").exists()
        assert AuditEvent.objects.filter(
            entity_type="Submission", entity_id=str(sub.pk), action="REJECT_ACTIVE_CONTRACT"
        ).exists()
