"""Avança análises APTAS que ficaram presas em "Pendente de Revisão".

Com a regra de que aptas dispensam revisão, processos APTOS concluídos antes da
mudança seguem parados em PENDING_REVIEW com uma tarefa de revisão pendente. Este
comando os encaminha para "Elegível para Ranking" e remove a tarefa de revisão
pendente não atribuída — espelhando o novo fluxo de conclusão de análise.

Segurança:
- Só toca submissões em PENDING_REVIEW cuja análise tenha resultado APTA.
- Pula (e reporta) casos cuja revisão já foi concluída ou já tem revisor atribuído,
  para não descartar trabalho de revisão em andamento.
- Idempotente e auditado. Use --dry-run para só listar.

Uso:
    python manage.py advance_apta_to_ranking --dry-run
    python manage.py advance_apta_to_ranking --actor-username gilson.sousa
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.evaluations.models import Evaluation
from apps.reviews.models import Review
from apps.submissions.models import Submission
from apps.submissions.services.workflow import WorkflowService


class Command(BaseCommand):
    help = "Encaminha análises APTAS presas em revisão para elegibilidade ao ranking."

    def add_arguments(self, parser):
        parser.add_argument(
            "--actor-username",
            help="Usuário a registrar como responsável (padrão: 1º administrador).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Apenas lista o que seria feito, sem alterar nada.",
        )

    def handle(self, *args, **opts):
        actor = self._resolve_actor(opts.get("actor_username"))

        stuck = (
            Submission.objects.filter(
                workflow_status=Submission.WorkflowStatus.PENDING_REVIEW,
                evaluation__result=Evaluation.Result.APTA,
            )
            .select_related("evaluation", "institution")
            .order_by("processo_sei")
        )

        advanced = skipped = 0
        for submission in stuck:
            review = Review.objects.filter(submission=submission).first()
            if review and (
                review.status != Review.Status.PENDING or review.reviewer_id is not None
            ):
                skipped += 1
                self.stdout.write(
                    self.style.WARNING(
                        f"  PULADO {submission.processo_sei}: revisão já atribuída/concluída "
                        f"(status={review.status}, revisor={review.reviewer_id})."
                    )
                )
                continue

            if opts["dry_run"]:
                advanced += 1
                self.stdout.write(f"  [dry-run] avançaria {submission.processo_sei} → ELIGIBLE_FOR_RANKING")
                continue

            self._advance_one(submission, review, actor)
            advanced += 1
            self.stdout.write(
                self.style.SUCCESS(f"  OK {submission.processo_sei} → Elegível para Ranking")
            )

        verb = "avançariam" if opts["dry_run"] else "avançadas"
        self.stdout.write(
            self.style.SUCCESS(
                f"Concluído: {advanced} {verb}, {skipped} puladas "
                f"(de {stuck.count()} aptas em revisão)."
            )
        )

    @transaction.atomic
    def _advance_one(self, submission, review, actor):
        if review is not None:
            review_id = review.id
            review.delete()
            AuditEvent.objects.create(
                actor=actor,
                entity_type="Review",
                entity_id=str(review_id),
                action="CANCEL_REVIEW_TASK",
                metadata={
                    "reason": "Apta dispensada de revisão — encaminhada ao ranking.",
                    "processo_sei": submission.processo_sei,
                },
            )
        WorkflowService.transition(
            submission=submission,
            target_status=Submission.WorkflowStatus.ELIGIBLE_FOR_RANKING,
            actor=actor,
            reason="Apta dispensada de revisão — encaminhada ao ranking (migração de fluxo).",
        )

    @staticmethod
    def _resolve_actor(username):
        if username:
            try:
                return User.objects.get(username=username)
            except User.DoesNotExist as exc:
                raise CommandError(f"Usuário não encontrado: {username}") from exc
        actor = (
            User.objects.filter(role=User.Role.ADMINISTRADOR).order_by("id").first()
            or User.objects.filter(is_superuser=True).order_by("id").first()
        )
        if actor is None:
            raise CommandError(
                "Nenhum administrador/superusuário encontrado; informe --actor-username."
            )
        return actor
