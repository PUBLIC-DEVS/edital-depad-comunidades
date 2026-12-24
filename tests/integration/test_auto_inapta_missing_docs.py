"""Regra: análise INAPTA com 5+ documentos não apresentados é inaptada direto, sem revisão."""

import pytest
from django.utils import timezone

from apps.accounts.models import User
from apps.editais.models import Edital, Requirement, RequirementCheck
from apps.evaluations.models import CheckResult, Evaluation
from apps.evaluations.services import EvaluationService
from apps.institutions.models import Institution, Municipality
from apps.reviews.models import Review
from apps.submissions.models import Assignment, Submission


@pytest.mark.django_db
class TestAutoInaptaMissingDocs:
    @pytest.fixture
    def env(self):
        analyst = User.objects.create_user(
            username="an_mdoc", email="an_mdoc@mds.gov.br", role=User.Role.ANALISTA
        )
        admin = User.objects.create_user(
            username="adm_mdoc", email="adm_mdoc@mds.gov.br", role=User.Role.ADMINISTRADOR
        )
        mun = Municipality.objects.create(ibge_code="3550308", name="São Paulo", state="SP")
        now = timezone.now()
        edital = Edital.objects.create(
            name="Edital MDoc", number="55", year=2026, opens_at=now, closes_at=now
        )
        # 6 checagens obrigatórias (cada uma representa um documento).
        for i in range(6):
            req = Requirement.objects.create(
                edital=edital, code=f"R-{i}", name=f"Req {i}", mandatory=True
            )
            RequirementCheck.objects.create(requirement=req, code=f"R-{i}-01", name=f"Doc {i}")
        return {"analyst": analyst, "admin": admin, "mun": mun, "edital": edital, "now": now}

    def _concluir(self, env, cnpj, sei, *, missing):
        inst = Institution.objects.create(cnpj=cnpj, name=f"CT {cnpj}", municipality=env["mun"])
        sub = Submission.objects.create(
            edital=env["edital"],
            institution=inst,
            processo_sei=sei,
            received_at=env["now"],
            municipality=env["mun"],
            workflow_status=Submission.WorkflowStatus.ASSIGNED,
        )
        Assignment.objects.create(
            submission=sub,
            analyst=env["analyst"],
            assigned_by=env["admin"],
            status=Assignment.Status.ACTIVE,
        )
        ev = EvaluationService.start_evaluation(sub, analyst=env["analyst"])
        results = list(CheckResult.objects.filter(evaluation=ev).order_by("id"))
        for idx, cr in enumerate(results):
            cr.status = (
                CheckResult.Status.DOC_NAO_APRESENTADO
                if idx < missing
                else CheckResult.Status.ATENDE
            )
            cr.save(update_fields=["status"])
        EvaluationService.conclude_evaluation(ev, actor=env["analyst"])
        sub.refresh_from_db()
        ev.refresh_from_db()
        return sub, ev

    def test_five_missing_docs_auto_ineligible_without_review(self, env):
        sub, ev = self._concluir(env, "11444777000161", "71000.10/2026", missing=5)
        assert ev.result == Evaluation.Result.INAPTA
        assert sub.workflow_status == Submission.WorkflowStatus.INELIGIBLE
        assert not Review.objects.filter(submission=sub).exists()

    def test_six_missing_docs_auto_ineligible_without_review(self, env):
        sub, ev = self._concluir(env, "45960792000184", "71000.12/2026", missing=6)
        assert ev.result == Evaluation.Result.INAPTA
        assert sub.workflow_status == Submission.WorkflowStatus.INELIGIBLE
        assert not Review.objects.filter(submission=sub).exists()

    def test_four_missing_docs_still_goes_to_review(self, env):
        sub, ev = self._concluir(env, "00000000000191", "71000.11/2026", missing=4)
        assert ev.result == Evaluation.Result.INAPTA
        assert sub.workflow_status == Submission.WorkflowStatus.PENDING_REVIEW
        assert Review.objects.filter(submission=sub, status=Review.Status.PENDING).exists()
