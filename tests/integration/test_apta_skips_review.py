import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.accounts.models import User
from apps.editais.models import Edital, Requirement, RequirementCheck
from apps.evaluations.models import CheckResult, Evaluation
from apps.evaluations.services import EvaluationService
from apps.institutions.models import Institution, Municipality
from apps.reviews.models import Review
from apps.submissions.models import Assignment, Submission


@pytest.mark.django_db
class TestAptaSkipsReview:
    @pytest.fixture
    def env(self):
        analyst = User.objects.create_user(
            username="an_apta", email="an_apta@mds.gov.br", role=User.Role.ANALISTA
        )
        reviewer = User.objects.create_user(
            username="rev_apta", email="rev_apta@mds.gov.br", role=User.Role.REVISOR
        )
        admin = User.objects.create_user(
            username="admin_apta", email="adm_apta@mds.gov.br", role=User.Role.ADMINISTRADOR
        )
        mun = Municipality.objects.create(ibge_code="3550308", name="São Paulo", state="SP")
        now = timezone.now()
        edital = Edital.objects.create(
            name="Edital Apta", number="09", year=2026, opens_at=now, closes_at=now
        )
        req = Requirement.objects.create(edital=edital, code="4.2-I", name="Req", mandatory=True)
        check = RequirementCheck.objects.create(requirement=req, code="4.2-I-01", name="Assinatura")
        return {
            "analyst": analyst,
            "reviewer": reviewer,
            "admin": admin,
            "mun": mun,
            "edital": edital,
            "check": check,
            "now": now,
        }

    def _concluded(self, env, cnpj, sei, *, status):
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
        CheckResult.objects.filter(evaluation=ev).update(status=status)
        EvaluationService.conclude_evaluation(ev, actor=env["analyst"])
        sub.refresh_from_db()
        ev.refresh_from_db()
        return sub, ev

    def test_apta_goes_straight_to_ranking_without_review(self, env):
        sub, ev = self._concluded(
            env, "11444777000161", "71000.1/2026", status=CheckResult.Status.ATENDE
        )
        assert ev.result == Evaluation.Result.APTA
        assert sub.workflow_status == Submission.WorkflowStatus.ELIGIBLE_FOR_RANKING
        assert not Review.objects.filter(submission=sub).exists()

    def test_inapta_still_goes_to_review(self, env):
        sub, ev = self._concluded(
            env, "00000000000191", "71000.2/2026", status=CheckResult.Status.NAO_ATENDE
        )
        assert ev.result == Evaluation.Result.INAPTA
        assert sub.workflow_status == Submission.WorkflowStatus.PENDING_REVIEW
        assert Review.objects.filter(submission=sub, status=Review.Status.PENDING).exists()

    def test_command_advances_stuck_apta_and_skips_claimed(self, env):
        # Apta "presa": simula o estado antigo (PENDING_REVIEW + review pendente sem revisor).
        stuck, ev1 = self._concluded(
            env, "11444777000161", "71000.3/2026", status=CheckResult.Status.ATENDE
        )
        stuck.workflow_status = Submission.WorkflowStatus.PENDING_REVIEW
        stuck.save(update_fields=["workflow_status"])
        r1 = Review.objects.create(
            evaluation=ev1,
            submission=stuck,
            reviewer=None,
            status=Review.Status.PENDING,
            preliminary_result=Review.PreliminaryResult.PENDING_DECISION,
        )

        # Apta presa, mas já com revisor atribuído -> deve ser PULADA.
        claimed, ev2 = self._concluded(
            env, "45960792000184", "71000.4/2026", status=CheckResult.Status.ATENDE
        )
        claimed.workflow_status = Submission.WorkflowStatus.PENDING_REVIEW
        claimed.save(update_fields=["workflow_status"])
        Review.objects.create(
            evaluation=ev2,
            submission=claimed,
            reviewer=env["reviewer"],
            status=Review.Status.PENDING,
            preliminary_result=Review.PreliminaryResult.PENDING_DECISION,
        )

        call_command("advance_apta_to_ranking", actor_username="admin_apta")

        stuck.refresh_from_db()
        claimed.refresh_from_db()
        assert stuck.workflow_status == Submission.WorkflowStatus.ELIGIBLE_FOR_RANKING
        assert not Review.objects.filter(pk=r1.pk).exists()  # tarefa pendente removida
        # A que tinha revisor foi preservada e NÃO avançada.
        assert claimed.workflow_status == Submission.WorkflowStatus.PENDING_REVIEW
        assert Review.objects.filter(submission=claimed).exists()

    def test_command_dry_run_changes_nothing(self, env):
        stuck, ev = self._concluded(
            env, "11444777000161", "71000.5/2026", status=CheckResult.Status.ATENDE
        )
        stuck.workflow_status = Submission.WorkflowStatus.PENDING_REVIEW
        stuck.save(update_fields=["workflow_status"])
        Review.objects.create(
            evaluation=ev,
            submission=stuck,
            reviewer=None,
            status=Review.Status.PENDING,
            preliminary_result=Review.PreliminaryResult.PENDING_DECISION,
        )
        call_command("advance_apta_to_ranking", "--dry-run")
        stuck.refresh_from_db()
        assert stuck.workflow_status == Submission.WorkflowStatus.PENDING_REVIEW
        assert Review.objects.filter(submission=stuck).exists()
