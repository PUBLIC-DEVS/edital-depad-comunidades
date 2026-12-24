import datetime

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.accounts.models import User
from apps.editais.models import Edital
from apps.evaluations.services import EvaluationService
from apps.institutions.models import Institution, Municipality
from apps.submissions.models import Submission
from apps.submissions.services.duplicates import DuplicateService
from apps.submissions.services.workflow import WorkflowService


@pytest.mark.django_db
class TestDuplicateBlocksDistributionAndAnalysis:
    @pytest.fixture
    def data(self):
        distributor = User.objects.create_user(
            username="dist_dup", email="dist_dup@mds.gov.br", role=User.Role.DISTRIBUIDOR
        )
        analyst = User.objects.create_user(
            username="an_dup", email="an_dup@mds.gov.br", role=User.Role.ANALISTA
        )
        mun = Municipality.objects.create(ibge_code="3550308", name="São Paulo", state="SP")
        inst = Institution.objects.create(cnpj="11722291000148", name="CT Dup", municipality=mun)
        now = timezone.now()
        edital = Edital.objects.create(
            name="Edital Dup",
            number="77",
            year=2026,
            opens_at=now,
            closes_at=now,
            validation_reference_date=now.date(),
        )
        base = now - datetime.timedelta(days=2)
        first = Submission.objects.create(
            edital=edital,
            institution=inst,
            processo_sei="71000.001/2026",
            received_at=base,
            municipality=mun,
            workflow_status=Submission.WorkflowStatus.RECEIVED,
        )
        second = Submission.objects.create(
            edital=edital,
            institution=inst,
            processo_sei="71000.002/2026",
            received_at=base + datetime.timedelta(hours=3),
            municipality=mun,
            workflow_status=Submission.WorkflowStatus.RECEIVED,
        )
        return {
            "distributor": distributor,
            "analyst": analyst,
            "edital": edital,
            "first": first,
            "second": second,
        }

    def test_helper_identifies_suppressed_duplicate(self, data):
        assert DuplicateService.is_suppressed_duplicate(data["first"]) is False
        assert DuplicateService.is_suppressed_duplicate(data["second"]) is True
        winner = DuplicateService.suppressed_duplicate_winner(data["second"])
        assert winner is not None
        assert winner.pk == data["first"].pk

    def test_distribution_blocked_for_duplicate(self, data):
        # O 1º registro pode ser distribuído.
        WorkflowService.assign_analyst(
            data["first"], data["analyst"], assigned_by=data["distributor"]
        )
        # A duplicata (2º registro) não.
        with pytest.raises(ValidationError) as exc:
            WorkflowService.assign_analyst(
                data["second"], data["analyst"], assigned_by=data["distributor"]
            )
        assert "duplicada" in "; ".join(exc.value.messages).lower()

    def test_analysis_blocked_for_duplicate(self, data):
        second = data["second"]
        second.workflow_status = Submission.WorkflowStatus.ASSIGNED
        second.save(update_fields=["workflow_status"])
        from apps.submissions.models import Assignment

        Assignment.objects.create(
            submission=second,
            analyst=data["analyst"],
            assigned_by=data["distributor"],
            status=Assignment.Status.ACTIVE,
        )
        with pytest.raises(ValidationError) as exc:
            EvaluationService.start_evaluation(second, analyst=data["analyst"])
        assert "duplicada" in "; ".join(exc.value.messages).lower()

    def test_first_record_can_start_analysis(self, data):
        first = data["first"]
        first.workflow_status = Submission.WorkflowStatus.ASSIGNED
        first.save(update_fields=["workflow_status"])
        from apps.submissions.models import Assignment

        Assignment.objects.create(
            submission=first,
            analyst=data["analyst"],
            assigned_by=data["distributor"],
            status=Assignment.Status.ACTIVE,
        )
        ev = EvaluationService.start_evaluation(first, analyst=data["analyst"])
        assert ev.pk

    def test_suppressed_pks_for_edital(self, data):
        pks = DuplicateService.suppressed_pks_for_edital(data["edital"])
        assert pks == {data["second"].pk}

    def test_my_evaluations_hides_suppressed_duplicate(self, client, data):
        from django.urls import reverse

        from apps.submissions.models import Assignment
        from tests.operational_helpers import publish_fixture

        publish_fixture(data["edital"])
        # Mesmo já designados ao analista, a duplicata (2º registro) não deve aparecer.
        for sub in (data["first"], data["second"]):
            sub.workflow_status = Submission.WorkflowStatus.ASSIGNED
            sub.save(update_fields=["workflow_status"])
            Assignment.objects.create(
                submission=sub,
                analyst=data["analyst"],
                assigned_by=data["distributor"],
                status=Assignment.Status.ACTIVE,
            )
        client.force_login(data["analyst"])
        html = client.get(reverse("my-evaluations")).content.decode()
        assert "71000.001/2026" in html  # 1º registro (prevalece) aparece
        assert "71000.002/2026" not in html  # duplicata suprimida fica escondida
