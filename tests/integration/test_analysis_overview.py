import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.editais.models import Edital, Requirement, RequirementCheck
from apps.evaluations.services import EvaluationService
from apps.institutions.models import Institution, Municipality
from apps.submissions.models import Assignment, Submission


@pytest.mark.django_db
class TestAnalysisOverview:
    @pytest.fixture
    def data(self):
        analyst = User.objects.create_user(
            username="an_ov", email="an_ov@mds.gov.br", role=User.Role.ANALISTA
        )
        coord = User.objects.create_user(
            username="co_ov", email="co_ov@mds.gov.br", role=User.Role.COORDENADOR
        )
        mun = Municipality.objects.create(name="São Paulo", state="SP")
        inst = Institution.objects.create(
            cnpj="00000000000191", name="OSC Overview", municipality=mun
        )
        now = timezone.now()
        edital = Edital.objects.create(
            name="E", number="07", year=2024, opens_at=now, closes_at=now
        )
        req = Requirement.objects.create(
            edital=edital, code="4.2-I", name="Requerimento", mandatory=True
        )
        RequirementCheck.objects.create(requirement=req, code="4.2-I-01", name="Assinatura")
        sub = Submission.objects.create(
            edital=edital,
            institution=inst,
            processo_sei="71000.999/2024",
            received_at=now,
            municipality=mun,
            workflow_status=Submission.WorkflowStatus.ASSIGNED,
        )
        Assignment.objects.create(
            submission=sub, analyst=analyst, assigned_by=coord, status=Assignment.Status.ACTIVE
        )
        from tests.operational_helpers import publish_fixture

        publish_fixture(edital)
        return {"analyst": analyst, "coord": coord, "sub": sub}

    def test_lists_assigned_submission_with_analyst(self, client, data):
        client.force_login(data["coord"])
        res = client.get(reverse("analysis-overview"))
        assert res.status_code == 200
        html = res.content.decode("utf-8")
        assert "71000.999/2024" in html
        assert "Não iniciada" in html
        assert "an_ov" in html

    def test_shows_in_progress_when_started(self, client, data):
        EvaluationService.start_evaluation(data["sub"], analyst=data["analyst"])
        client.force_login(data["coord"])
        res = client.get(reverse("analysis-overview"))
        html = res.content.decode("utf-8")
        assert "Em andamento" in html

    def test_forbidden_for_analista(self, client, data):
        client.force_login(data["analyst"])
        res = client.get(reverse("analysis-overview"))
        assert res.status_code == 403
