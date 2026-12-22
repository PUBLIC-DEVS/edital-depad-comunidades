import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse

from apps.audit.models import AuditEvent
from apps.evaluations.services import EvaluationService
from apps.reviews.models import Review
from apps.reviews.services import ReviewService

pytestmark = pytest.mark.django_db


def _completed_inapt_review(domain):
    """Cria uma revisão concluída como Pré-Inabilitado (processo INELIGIBLE)."""
    ev = EvaluationService.start_evaluation(domain["sub"], domain["analyst"])
    ev.check_results.update(status="NAO_ATENDE")
    EvaluationService.conclude_evaluation(ev, domain["analyst"])
    review = ReviewService.claim_review(Review.objects.get(evaluation=ev), domain["reviewer"])
    for cr in EvaluationService.blocking_check_results(ev):
        ReviewService.record_item_decision(review, cr.pk, True, actor=domain["reviewer"])
    ReviewService.conclude_review(review, actor=domain["reviewer"])
    review.refresh_from_db()
    domain["sub"].refresh_from_db()
    return ev, review


def test_reopen_returns_review_to_pending_preserving_decisions(domain):
    ev, review = _completed_inapt_review(domain)
    assert review.status == "COMPLETED"
    assert review.preliminary_result == "PRE_INABILITADO"
    assert domain["sub"].workflow_status == "INELIGIBLE"
    decisions_before = review.item_decisions.count()
    assert decisions_before >= 1

    ReviewService.reopen_review(review, domain["coord"])

    review.refresh_from_db()
    domain["sub"].refresh_from_db()
    assert review.status == "PENDING"
    assert review.preliminary_result == "PENDING_DECISION"
    assert review.completed_at is None
    assert review.reviewer_id == domain["reviewer"].id  # titularidade preservada
    assert review.item_decisions.count() == decisions_before  # decisões preservadas
    assert domain["sub"].workflow_status == "PENDING_REVIEW"
    assert AuditEvent.objects.filter(
        entity_type="Review", entity_id=str(review.id), action="REOPEN_REVIEW"
    ).exists()


def test_reopened_review_can_be_concluded_as_apta(domain):
    ev, review = _completed_inapt_review(domain)
    ReviewService.reopen_review(review, domain["coord"])
    review.refresh_from_db()
    # Revisor corrige o item para ATENDE e conclui como apta.
    for cr in EvaluationService.blocking_check_results(ev):
        ReviewService.record_effective_status(
            review, cr.pk, "ATENDE", "Documento conferido na correção.", domain["reviewer"]
        )
    ReviewService.conclude_review(review, actor=domain["reviewer"])
    review.refresh_from_db()
    domain["sub"].refresh_from_db()
    assert review.preliminary_result == "PRE_HABILITADO"
    assert domain["sub"].workflow_status == "ELIGIBLE_FOR_RANKING"


def test_reopen_requires_completed_review(domain):
    ev = EvaluationService.start_evaluation(domain["sub"], domain["analyst"])
    ev.check_results.update(status="NAO_ATENDE")
    EvaluationService.conclude_evaluation(ev, domain["analyst"])
    pending = Review.objects.get(evaluation=ev)  # PENDING, não concluída
    with pytest.raises(ValidationError):
        ReviewService.reopen_review(pending, domain["coord"])


def test_reopen_denied_for_unprivileged_role(domain):
    ev, review = _completed_inapt_review(domain)
    with pytest.raises(PermissionDenied):
        ReviewService.reopen_review(review, domain["consulta"])


def test_reopen_button_visible_to_coord_and_action_works(client, domain):
    ev, review = _completed_inapt_review(domain)
    client.force_login(domain["coord"])
    html = client.get(reverse("review-detail", args=[review.pk])).content.decode()
    assert "Reabrir revisão" in html
    resp = client.post(reverse("review-reopen", args=[review.pk]))
    assert resp.status_code == 302
    review.refresh_from_db()
    domain["sub"].refresh_from_db()
    assert review.status == "PENDING"
    assert domain["sub"].workflow_status == "PENDING_REVIEW"


def test_any_reviewer_can_view_reviews_regardless_of_owner(client, domain):
    ev, review = _completed_inapt_review(domain)
    # Sem atribuição: outro revisor PODE consultar qualquer revisão (concluída...).
    client.force_login(domain["other_reviewer"])
    resp = client.get(reverse("review-detail", args=[review.pk]))
    assert resp.status_code == 200
    # Reabrir é mais restrito: revisor que não concluiu não vê o botão.
    assert "Reabrir revisão" not in resp.content.decode()
    # ... e também uma revisão pendente conduzida/concluída por outro revisor.
    ReviewService.reopen_review(review, domain["coord"])
    resp2 = client.get(reverse("review-detail", args=[review.pk]))
    assert resp2.status_code == 200
