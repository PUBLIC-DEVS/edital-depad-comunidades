"""Views para filas de revisão e gestão de diligências."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import User
from apps.accounts.permissions import RolePermissionPolicy, require_role
from apps.editais.operational import operational_edital_required
from apps.evaluations.analysis_guide import guide_for
from apps.evaluations.assessment import blocking_results, definition_rows
from apps.evaluations.models import CheckResult, Evaluation
from apps.evaluations.validation_rules import ValidationRuleEvaluator
from apps.numbering import to_roman
from apps.reviews.forms import DiligenceCreateForm, DiligenceResponseForm, ReviewConcludeForm
from apps.reviews.models import Diligence, Review
from apps.reviews.services import ReviewService
from apps.submissions.models import Submission
from apps.submissions.services.validation import SubmissionAnomalyDetector
from apps.submissions.services.workflow import WorkflowService


@login_required
@require_role(User.Role.REVISOR, User.Role.COORDENADOR, User.Role.ADMINISTRADOR)
@operational_edital_required
def review_list_view(request: HttpRequest) -> HttpResponse:
    """Fila de revisão de processos com parecer emitido pelo analista."""
    status_filter = request.GET.get("status", "PENDING").strip()
    search = request.GET.get("q", "").strip()

    qs = (
        Review.objects.filter(
            submission__edital=request.operational_edital,
            evaluation__result=Evaluation.Result.INAPTA,
        )
        .select_related(
            "submission",
            "submission__institution",
            "evaluation",
            "evaluation__analyst",
            "reviewer",
        )
        .annotate(
            failed_count=Count(
                "evaluation__check_results",
                filter=Q(
                    evaluation__check_results__status__in=[
                        "NAO_ATENDE",
                        "DOC_NAO_APRESENTADO",
                    ]
                ),
            )
        )
        .order_by("created_at")
    )

    # Sem atribuição de revisor: todos os revisores veem a fila inteira e podem pegar
    # qualquer processo. Por isso não há filtro por "dono" da revisão aqui.
    if status_filter:
        qs = qs.filter(status=status_filter)
    if search:
        qs = qs.filter(submission__processo_sei__icontains=search)

    return render(
        request,
        "reviews/list.html",
        {
            "reviews": qs,
            "status_filter": status_filter,
            "search": search,
            "total_count": qs.count(),
        },
    )


@login_required
@require_role(User.Role.REVISOR, User.Role.COORDENADOR, User.Role.ADMINISTRADOR)
def review_detail_view(request: HttpRequest, review_id: int) -> HttpResponse:
    """Tela de conferência de revisão com análise original somente-leitura e decisões item a item."""
    review = get_object_or_404(
        Review.objects.select_related(
            "submission",
            "submission__edital",
            "submission__institution",
            "submission__municipality",
            "evaluation",
            "evaluation__analyst",
        ),
        id=review_id,
    )

    evaluation = review.evaluation
    # Não há atribuição de revisor: qualquer revisor/coordenação/administração (já
    # restritos pelo @require_role) pode ABRIR qualquer revisão. A edição em si continua
    # controlada por can_edit_review/enforce_edit (analista não revisa o próprio processo;
    # revisão concluída é somente leitura).
    decisions_map = {d.check_result_id: d for d in review.item_decisions.all()}
    sections = {}
    rows = definition_rows(evaluation)
    matriz_filial_items = []
    total_checks_count = 0
    attention_checks_count = 0

    for req, definition, result in rows:
        section = sections.setdefault(
            req.pk,
            {
                "requirement": req,
                "number": to_roman(len(sections) + 1),
                "checks": [],
                "has_attention": False,
                "has_matriz_filial": False,
                "guide": guide_for(req.code),
            },
        )
        if result:
            total_checks_count += 1
            decision = decisions_map.get(result.pk)
            effective_status = (
                decision.reviewer_status
                if decision and not decision.agrees_with_analyst
                else result.status
            )
            validations = [
                outcome
                for outcome in ValidationRuleEvaluator.evaluate_result(result)
                if outcome.status != "PASS"
            ]
            cnpj_rel = result.cnpj_relationship
            is_attention = bool(
                result.status in {"NAO_ATENDE", "NAO_ENVIADO", "DOC_NAO_APRESENTADO"}
                or (decision and not decision.agrees_with_analyst)
                or cnpj_rel.get("is_matriz_filial")
            )
            if is_attention:
                attention_checks_count += 1
                section["has_attention"] = True
            if cnpj_rel.get("is_matriz_filial"):
                section["has_matriz_filial"] = True

            check_item = {
                "check": definition,
                "result": result,
                "decision": decision,
                "number": f"{section['number']}.{len(section['checks']) + 1}",
                "effective_status": effective_status,
                "validations": validations,
                "cnpj_rel": cnpj_rel,
                "is_attention": is_attention,
                "needs_attention": is_attention,
                "is_matriz_filial": bool(cnpj_rel.get("is_matriz_filial")),
                "status_choices": [
                    (v, label)
                    for v, label in CheckResult.Status.choices
                    if v in definition.allowed_statuses and v not in {"NAO_ENVIADO", "EM_BRANCO"}
                ],
            }
            section["checks"].append(check_item)
            if cnpj_rel.get("is_matriz_filial"):
                matriz_filial_items.append(
                    {
                        "requirement_name": req.name,
                        "number": check_item["number"],
                        "check_number": check_item["number"],
                        "check": definition,
                        "check_name": definition.name,
                        "result_id": result.pk,
                        "cnpj_rel": cnpj_rel,
                        "relationship": cnpj_rel,
                    }
                )
    req_sections = list(sections.values())

    conclude_form = ReviewConcludeForm(instance=review)
    can_edit = RolePermissionPolicy.can_edit_review(request.user, review)
    blocking_list = blocking_results(evaluation)
    unresolved_checks = [result for result in blocking_list if result.pk not in decisions_map]
    related_root_submissions = list(review.submission.related_root_submissions)
    submission_alerts = SubmissionAnomalyDetector.check_submission(review.submission)

    context = {
        "review": review,
        "submission": review.submission,
        "evaluation": evaluation,
        "req_sections": req_sections,
        "conclude_form": conclude_form,
        "can_edit": can_edit,
        "can_reopen": (
            ReviewService.is_review_reopenable(review)
            and RolePermissionPolicy.can_reopen_review(request.user, review)
        ),
        "blocking_count": len(blocking_list),
        "resolved_blocking_count": len(blocking_list) - len(unresolved_checks),
        "unresolved_checks": unresolved_checks,
        "total_checks_count": total_checks_count,
        "attention_checks_count": attention_checks_count,
        "matriz_filial_items": matriz_filial_items,
        "related_root_submissions": related_root_submissions,
        "submission_alerts": submission_alerts,
        "assessment": ReviewService.effective_assessment(review, rows=rows),
    }
    return render(request, "reviews/detail.html", context)


@login_required
@require_role(User.Role.REVISOR, User.Role.COORDENADOR, User.Role.ADMINISTRADOR)
@require_POST
def review_claim_view(request, review_id):
    review = get_object_or_404(Review, pk=review_id)
    try:
        ReviewService.claim_review(review, request.user)
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    return redirect("review-detail", review_id=review.pk)


@login_required
@require_role(User.Role.REVISOR, User.Role.COORDENADOR, User.Role.ADMINISTRADOR)
@require_POST
def review_reopen_view(request, review_id):
    """Reabre uma revisão concluída para correção (preserva as decisões já tomadas)."""
    review = get_object_or_404(Review, pk=review_id)
    try:
        ReviewService.reopen_review(review, request.user)
        messages.success(
            request,
            "Revisão reaberta para correção. Ajuste os itens e conclua novamente.",
        )
    except (ValidationError, PermissionDenied) as exc:
        messages.error(request, "; ".join(getattr(exc, "messages", [str(exc)])))
    return redirect("review-detail", review_id=review.pk)


def _review_locked_message(review: Review, user: User) -> str:
    """Mensagem amigável quando a revisão não pode mais ser editada/concluída.

    Evita devolver um 403 cru quando o revisor abriu a revisão numa página antiga
    (outra pessoa já concluiu) ou quando é o próprio analista do processo.
    """
    if review.status != Review.Status.PENDING:
        return (
            "Esta revisão já foi concluída e não pode ser alterada. "
            "Se precisar ajustá-la, reabra-a para correção."
        )
    if review.evaluation.analyst_id == user.pk:
        return "Você analisou este processo; a revisão precisa ser conduzida por outra pessoa."
    return "Você não tem permissão para alterar esta revisão."


@login_required
@require_role(User.Role.REVISOR, User.Role.COORDENADOR, User.Role.ADMINISTRADOR)
@require_POST
def review_item_decision_view(
    request: HttpRequest,
    review_id: int,
    check_result_id: int,
) -> HttpResponse:
    """Salva decisão individual de confirmação ou divergência de um item."""
    review = get_object_or_404(Review.objects.select_related("evaluation"), id=review_id)
    try:
        ReviewService.enforce_edit(review, request.user)
    except PermissionDenied:
        messages.warning(request, _review_locked_message(review, request.user))
        return redirect("review-detail", review_id=review.id)

    if request.method == "POST":
        status_revisor = request.POST.get("reviewer_status", "").strip()
        justification = request.POST.get("justification", "").strip()

        try:
            decision = ReviewService.record_effective_status(
                review=review,
                check_result_id=check_result_id,
                status=status_revisor,
                justification=justification,
                actor=request.user,
            )
            messages.success(
                request,
                f"Decisão registrada com sucesso. (item {decision.check_result.definition.code})",
            )
        except ValidationError as exc:
            messages.error(request, str(exc))

    return redirect("review-detail", review_id=review.id)


@login_required
@require_role(User.Role.REVISOR, User.Role.COORDENADOR, User.Role.ADMINISTRADOR)
@require_POST
def review_conclude_view(request: HttpRequest, review_id: int) -> HttpResponse:
    """Conclui a revisão e emite o parecer oficial."""
    review = get_object_or_404(Review.objects.select_related("evaluation"), id=review_id)
    try:
        ReviewService.enforce_edit(review, request.user)
    except PermissionDenied:
        messages.warning(request, _review_locked_message(review, request.user))
        return redirect("review-detail", review_id=review.id)
    if request.method == "POST":
        form = ReviewConcludeForm(request.POST, instance=review)
        if form.is_valid():
            try:
                ReviewService.conclude_review(
                    review=review,
                    decision_notes=form.cleaned_data["decision_notes"],
                    actor=request.user,
                )
            except ValidationError as exc:
                messages.error(request, "; ".join(exc.messages))
            else:
                messages.success(request, "Revisão concluída com sucesso.")
                return redirect("review-list")
        else:
            messages.error(request, "Corrija a observação da revisão.")
    return redirect("review-detail", review_id=review.id)


@login_required
@require_role(User.Role.REVISOR, User.Role.COORDENADOR, User.Role.ADMINISTRADOR)
def diligence_list_view(request: HttpRequest) -> HttpResponse:
    """Fila e acompanhamento de diligências abertas no edital."""
    diligences = (
        Diligence.objects.all()
        .select_related("submission", "submission__institution", "requested_by")
        .order_by("-requested_at")
    )
    if request.user.role == User.Role.REVISOR and not request.user.is_superuser:
        diligences = diligences.filter(submission__reviews__reviewer=request.user).distinct()
    return render(
        request,
        "reviews/diligence_list.html",
        {"diligences": diligences, "total_count": diligences.count()},
    )


@login_required
@require_role(User.Role.REVISOR, User.Role.COORDENADOR, User.Role.ADMINISTRADOR)
def diligence_create_view(request: HttpRequest, submission_id: int) -> HttpResponse:
    """Abertura de diligência para um processo."""
    submission = get_object_or_404(Submission, id=submission_id)
    WorkflowService.enforce_diligence_actor(submission, request.user)

    if request.method == "POST":
        form = DiligenceCreateForm(request.POST, actor=request.user, submission=submission)
        if form.is_valid():
            reason = form.cleaned_data["reason"]
            deadline = form.cleaned_data["deadline"]
            try:
                WorkflowService.open_diligence(
                    submission=submission,
                    requested_by=request.user,
                    reason=reason,
                    deadline=deadline,
                    unsatisfied_return_status=form.cleaned_data.get("unsatisfied_return_status")
                    or None,
                    related_check_result_ids=list(
                        form.cleaned_data["related_check_results"].values_list("pk", flat=True)
                    ),
                )
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                messages.success(
                    request, f"Diligência aberta com sucesso. (processo {submission.processo_sei})"
                )
                return redirect("diligence-list")
    else:
        form = DiligenceCreateForm(actor=request.user, submission=submission)

    return render(
        request,
        "reviews/diligence_create.html",
        {"form": form, "submission": submission},
    )


@login_required
@require_role(User.Role.REVISOR, User.Role.COORDENADOR, User.Role.ADMINISTRADOR)
def diligence_detail_view(request: HttpRequest, diligence_id: int) -> HttpResponse:
    """Registro de resposta e conclusão do julgamento da diligência."""
    diligence = get_object_or_404(
        Diligence.objects.select_related("submission", "submission__institution", "requested_by"),
        id=diligence_id,
    )
    WorkflowService.enforce_diligence_actor(diligence.submission, request.user)

    if request.method == "POST":
        form = DiligenceResponseForm(request.POST, instance=diligence)
        if form.is_valid():
            try:
                WorkflowService.conclude_diligence(
                    diligence=diligence,
                    actor=request.user,
                    result=form.cleaned_data["result"],
                    response_text=form.cleaned_data["response"],
                )
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                messages.success(
                    request,
                    f"Diligência do processo {diligence.submission.processo_sei} concluída com sucesso.",
                )
                return redirect("diligence-list")
    else:
        form = DiligenceResponseForm(instance=diligence)

    return render(
        request,
        "reviews/diligence_detail.html",
        {"diligence": diligence, "form": form},
    )
