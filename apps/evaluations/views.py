"""Views para o espaço de trabalho da análise documental."""

import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.models import User
from apps.accounts.permissions import (
    RolePermissionPolicy,
    ScopedQuerySetSelector,
    enforce_evaluation_edit_access,
    enforce_submission_access,
    require_role,
)
from apps.editais.operational import operational_edital_required
from apps.evaluations.analysis_guide import guide_for
from apps.evaluations.assessment import definition_rows, is_required, status_rules
from apps.evaluations.forms import CheckResultForm
from apps.evaluations.models import Evaluation
from apps.evaluations.services import EvaluationService, InconsistentEvaluationError
from apps.evaluations.validation_rules import ValidationRuleEvaluator
from apps.numbering import to_roman
from apps.submissions.models import Assignment, Submission
from apps.submissions.services.validation import SubmissionAnomalyDetector


@login_required
@require_role(User.Role.REVISOR, User.Role.COORDENADOR, User.Role.ADMINISTRADOR)
@operational_edital_required
def analysis_overview_view(request: HttpRequest) -> HttpResponse:
    """Acompanhamento das análises do edital (visão de gestão/coordenação).

    Espelha a fila de Revisão, mas para a etapa de análise documental: lista os
    processos distribuídos / em análise, com o analista responsável e a situação
    da avaliação, para a coordenação acompanhar o andamento.
    """
    status_filter = request.GET.get("status", "").strip()
    search = request.GET.get("q", "").strip()

    qs = (
        Submission.objects.filter(
            edital=request.operational_edital,
            workflow_status__in=[
                Submission.WorkflowStatus.ASSIGNED,
                Submission.WorkflowStatus.UNDER_ANALYSIS,
            ],
        )
        .select_related("institution", "target_group_definition")
        .order_by("received_at")
    )
    if search:
        qs = qs.filter(processo_sei__icontains=search)

    submissions = list(qs)
    active_assignments = {
        a.submission_id: a
        for a in Assignment.objects.filter(
            submission__in=submissions, status=Assignment.Status.ACTIVE
        ).select_related("analyst")
    }
    evaluations = {
        e.submission_id: e
        for e in Evaluation.objects.filter(submission__in=submissions).select_related("analyst")
    }

    rows = []
    for submission in submissions:
        assignment = active_assignments.get(submission.id)
        evaluation = evaluations.get(submission.id)
        if evaluation is None:
            situacao = "NOT_STARTED"
        elif evaluation.status == Evaluation.Status.COMPLETED:
            situacao = "COMPLETED"
        else:
            situacao = "IN_PROGRESS"
        if status_filter and status_filter != situacao:
            continue
        rows.append(
            {
                "submission": submission,
                "analyst": assignment.analyst if assignment else None,
                "evaluation": evaluation,
                "situacao": situacao,
            }
        )

    return render(
        request,
        "evaluations/analysis_overview.html",
        {
            "rows": rows,
            "status_filter": status_filter,
            "search": search,
            "total_count": len(rows),
        },
    )


@login_required
@require_role(User.Role.ANALISTA)
@operational_edital_required
def my_evaluations_view(request: HttpRequest) -> HttpResponse:
    """Lista as análises atribuídas ao analista logado."""
    from apps.submissions.services.duplicates import DuplicateService

    # Garante isolamento estrito
    submissions = (
        ScopedQuerySetSelector.for_submissions(request.user)
        .select_related("institution", "municipality", "edital")
        .filter(
            edital=request.operational_edital,
            assignments__analyst=request.user,
            assignments__status="ACTIVE",
        )
        .distinct()
    )

    # Duplicidade por CNPJ: só o 1º registro vale (não aceitamos retificação). As demais
    # inscrições do mesmo CNPJ não devem aparecer para o analista — não podem ser
    # analisadas (o início já é bloqueado) e serão excluídas do ranking.
    suppressed = DuplicateService.suppressed_pks_for_edital(request.operational_edital)
    submissions = [s for s in submissions if s.pk not in suppressed]

    evaluations_by_sub = {
        e.submission_id: e
        for e in Evaluation.objects.filter(submission__in=submissions).prefetch_related(
            "check_results"
        )
    }

    eval_items = []
    for sub in submissions:
        eval_obj = evaluations_by_sub.get(sub.id)
        results = list(eval_obj.check_results.all()) if eval_obj else []
        eval_items.append(
            {
                "submission": sub,
                "evaluation": eval_obj,
                "evaluated": sum(cr.status != "EM_BRANCO" for cr in results),
                "total": len(results),
            }
        )

    completed_items = [
        item
        for item in eval_items
        if item["evaluation"] and item["evaluation"].status == "COMPLETED"
    ]
    active_items = [
        item
        for item in eval_items
        if not item["evaluation"] or item["evaluation"].status != "COMPLETED"
    ]
    show_completed = request.GET.get("status") == "completed"
    return render(
        request,
        "evaluations/my_evaluations.html",
        {
            "eval_items": completed_items if show_completed else active_items,
            "show_completed": show_completed,
            "total_count": len(eval_items),
            "pending_count": sum(not item["evaluation"] for item in eval_items),
            "ongoing_count": sum(
                bool(item["evaluation"] and item["evaluation"].status == "DRAFT")
                for item in eval_items
            ),
            "completed_count": sum(
                bool(item["evaluation"] and item["evaluation"].status == "COMPLETED")
                for item in eval_items
            ),
        },
    )


@login_required
@require_GET
def evaluation_workspace_view(request: HttpRequest, submission_id: int) -> HttpResponse:
    """Espaço de trabalho vertical estruturado para conferência de requisitos do edital."""
    submission = enforce_submission_access(request, submission_id)

    evaluation = (
        Evaluation.objects.select_related(
            "submission__institution", "submission__municipality", "submission__edital"
        )
        .filter(submission=submission)
        .first()
    )
    if evaluation is None:
        is_coord_or_admin = request.user.is_superuser or request.user.role in {
            User.Role.ADMINISTRADOR,
            User.Role.COORDENADOR,
        }
        can_start = (
            request.user.role == User.Role.ANALISTA
            and submission.assigned_analyst == request.user
            and submission.workflow_status == Submission.WorkflowStatus.ASSIGNED
        ) or (
            is_coord_or_admin
            and submission.workflow_status
            in {Submission.WorkflowStatus.RECEIVED, Submission.WorkflowStatus.ASSIGNED}
        )
        from apps.submissions.services.duplicates import DuplicateService
        from apps.submissions.services.eligibility import ParticipationEligibilityService

        restrictions = list(
            ParticipationEligibilityService.active_restrictions(
                submission.edital, submission.institution.cnpj
            )
        )
        duplicate_winner = DuplicateService.suppressed_duplicate_winner(submission)
        return render(
            request,
            "evaluations/not_started.html",
            {
                "submission": submission,
                "can_start": can_start and duplicate_winner is None,
                "contract_restricted": bool(restrictions),
                "restriction_reasons": sorted(
                    {r.reason for r in restrictions if r.reason}
                ),
                "duplicate_winner": duplicate_winner,
            },
        )

    context = workspace_context(request, evaluation)
    return render(request, "evaluations/workspace.html", context)


@login_required
@require_POST
def evaluation_start_view(request, submission_id):
    from django.core.exceptions import ValidationError

    submission = enforce_submission_access(request, submission_id)
    try:
        EvaluationService.start_evaluation(submission, request.user)
    except ValidationError as exc:
        messages.warning(request, "; ".join(getattr(exc, "messages", None) or [str(exc)]))
    return redirect("evaluation-workspace", submission_id=submission.pk)


@login_required
@require_POST
def evaluation_inaptar_view(request: HttpRequest, submission_id: int) -> HttpResponse:
    """Inapta o processo por contrato vigente (2024+) antes de iniciar a análise."""
    from django.core.exceptions import PermissionDenied, ValidationError

    submission = enforce_submission_access(request, submission_id)
    try:
        EvaluationService.reject_for_active_contract(submission, request.user)
    except (ValidationError, PermissionDenied) as exc:
        messages.error(request, "; ".join(getattr(exc, "messages", None) or [str(exc)]))
        return redirect("evaluation-workspace", submission_id=submission.pk)
    messages.success(
        request,
        f"Processo {submission.processo_sei} inaptado: contrato de 2024 em diante não aceito.",
    )
    if request.user.role == User.Role.ANALISTA:
        return redirect("my-evaluations")
    return redirect("submission-detail", submission.pk)


@login_required
@require_POST
def evaluation_save_draft_view(request: HttpRequest, evaluation_id: int) -> HttpResponse:
    """Salva rascunho de preenchimento via POST normal ou HTMX."""
    evaluation = enforce_evaluation_edit_access(request, evaluation_id)

    forms = {}
    posted_statuses = {}
    payloads = []
    valid = True
    allowed_prefixes = set()
    for result in evaluation.check_results.select_related("requirement_check", "requirement"):
        allowed_prefixes.add(f"{result.input_prefix}status")
        if f"{result.input_prefix}status" not in request.POST:
            continue
        form = CheckResultForm(request.POST, result=result)
        forms[result.pk] = form
        if form.is_valid():
            payload = form.payload()
            posted_statuses[result.pk] = payload.get("status")
            payloads.append(payload)
        else:
            valid = False
    unexpected = [
        key
        for key in request.POST
        if key.startswith(("check_", "requirement_"))
        and key.endswith("_status")
        and key not in allowed_prefixes
    ]
    errors = []
    if unexpected:
        valid = False
        errors.append("Item enviado não pertence à avaliação.")
    if valid:
        from django.core.exceptions import ValidationError

        try:
            EvaluationService.save_draft(
                evaluation, payloads, request.user, request.POST.get("general_notes")
            )
        except ValidationError as exc:
            valid = False
            errors.extend(exc.messages)
    evaluation = (
        Evaluation.objects.select_related(
            "submission__institution", "submission__municipality", "submission__edital"
        )
        .filter(pk=evaluation.pk)
        .first()
    )
    if not valid:
        errors.extend(
            str(error)
            for form in forms.values()
            for values in form.errors.values()
            for error in values
        )
    if request.headers.get("HX-Request"):
        context = workspace_context(request, evaluation)
        oob_items = []
        for section in context["document_sections"]:
            for item in section["checks"]:
                r_pk = item["result"].pk
                if r_pk in forms:
                    item["oob_swap_status"] = (
                        r_pk in posted_statuses and item["result"].status != posted_statuses[r_pk]
                    )
                    oob_items.append(item)
        response = render(
            request,
            "evaluations/partials/summary_update.html",
            {
                **context,
                "draft_saved": valid,
                "validation_errors": errors,
                "oob_items": oob_items,
            },
        )
        response["X-Draft-Saved"] = "true" if valid else "false"
        response["X-Draft-Invalid-Fields"] = json.dumps(
            [
                form.add_prefix(field)
                for form in forms.values()
                for field in form.errors
                if field != "__all__"
            ]
        )
        return response
    if not valid:
        return render(
            request,
            "evaluations/workspace.html",
            {**workspace_context(request, evaluation, forms), "validation_errors": errors},
        )
    messages.success(request, "Rascunho da análise salvo com sucesso.")
    return redirect("evaluation-workspace", submission_id=evaluation.submission_id)


@login_required
@require_POST
def evaluation_reopen_view(request: HttpRequest, evaluation_id: int) -> HttpResponse:
    """Reabre uma análise concluída para edição pelo analista responsável."""
    from django.core.exceptions import PermissionDenied, ValidationError
    from django.shortcuts import get_object_or_404

    evaluation = get_object_or_404(Evaluation, pk=evaluation_id)
    # Garante que o usuário pode acessar o processo antes de qualquer operação.
    enforce_submission_access(request, evaluation.submission_id)
    try:
        EvaluationService.reopen_evaluation(evaluation, request.user)
    except (ValidationError, PermissionDenied) as exc:
        messages.error(request, "; ".join(getattr(exc, "messages", None) or [str(exc)]))
    else:
        messages.success(request, "Análise reaberta para edição com sucesso.")
    return redirect("evaluation-workspace", submission_id=evaluation.submission_id)


@login_required
@require_POST
def evaluation_conclude_view(request: HttpRequest, evaluation_id: int) -> HttpResponse:
    """Conclui a avaliação documental após validação formal de consistência."""
    evaluation = enforce_evaluation_edit_access(request, evaluation_id)

    if request.method == "POST":
        notes = request.POST.get("general_notes", "")
        try:
            EvaluationService.conclude_evaluation(evaluation, actor=request.user, notes=notes)
            messages.success(
                request,
                f"Análise do processo {evaluation.submission.processo_sei} concluída. Parecer: {evaluation.get_result_display()}.",
            )
            redirect_url = (
                reverse("my-evaluations")
                if request.user.role == User.Role.ANALISTA
                else reverse("submission-detail", args=[evaluation.submission_id])
            )
            if request.headers.get("HX-Request"):
                response = HttpResponse()
                response["HX-Redirect"] = redirect_url
                return response
            return redirect(redirect_url)
        except InconsistentEvaluationError as exc:
            if request.headers.get("HX-Request"):
                return render(
                    request,
                    "evaluations/partials/summary_panel.html",
                    {
                        **workspace_context(request, evaluation),
                        "validation_errors": [str(exc)],
                        "oob_footer": True,
                    },
                )
            messages.error(request, str(exc))

    return redirect("evaluation-workspace", submission_id=evaluation.submission_id)


def _prior_contract_advisory(submission):
    """Aviso de experiência prévia: este CNPJ já consta na nossa base de contratos.

    A fonte é a base de cruzamento (ParticipationRestriction) carregada com
    CNPJ + contrato; serve como apoio à conferência do Anexo III (experiência).
    """
    from apps.institutions.cnpj import normalize_cnpj
    from apps.submissions.models import ParticipationRestriction

    cnpj = normalize_cnpj(submission.institution.cnpj or "")
    if not cnpj:
        return None
    records = ParticipationRestriction.objects.filter(
        edital_id=submission.edital_id, cnpj=cnpj
    ).values_list("reference_period", flat=True)
    records = list(records)
    if not records:
        return None
    periods = sorted({period for period in records if period})
    return {"periods": periods, "text": "CNPJ já teve contrato com a gente."}


def workspace_context(request, evaluation, bound_forms=None):
    can_edit = RolePermissionPolicy.can_edit_evaluation(request.user, evaluation)
    can_reopen = RolePermissionPolicy.can_reopen_evaluation(
        request.user, evaluation
    ) and EvaluationService.is_reopenable(evaluation)
    from apps.submissions.services.eligibility import ParticipationEligibilityService

    rows = definition_rows(evaluation)
    prior_contract = _prior_contract_advisory(evaluation.submission)
    active_restrictions = list(
        ParticipationEligibilityService.active_restrictions(
            evaluation.submission.edital, evaluation.submission.institution.cnpj
        )
    )
    sections = {}
    outcomes = []
    pending_items = []
    counts = {
        "ATENDE": 0,
        "NAO_ATENDE": 0,
        "DOC_NAO_APRESENTADO": 0,
        "NAO_APLICAVEL": 0,
        "EM_BRANCO": 0,
        "NAO_ENVIADO": 0,
    }
    for requirement, definition, result in rows:
        section = sections.setdefault(
            requirement.pk,
            {
                "requirement": requirement,
                "number": to_roman(len(sections) + 1),
                "checks": [],
                "guide": guide_for(requirement.code),
            },
        )
        if result:
            item_number = f"{section['number']}.{len(section['checks']) + 1}"
            form = (bound_forms or {}).get(result.pk) or CheckResultForm(
                result=result, can_edit=can_edit
            )
            alerts = [
                outcome
                for outcome in ValidationRuleEvaluator.evaluate_result(result)
                if outcome.status != "PASS"
            ]
            outcomes.extend(alerts)
            counts[result.status] = counts.get(result.status, 0) + 1
            accepted, failures = status_rules(definition)
            if is_required(requirement, definition) and (
                result.status in {"EM_BRANCO", "NAO_ENVIADO"}
                or result.status not in {*accepted, *failures}
            ):
                pending_items.append(
                    {
                        "number": item_number,
                        "requirement_name": requirement.name,
                        "check_name": definition.name,
                        "result_pk": result.pk,
                    }
                )
            section["checks"].append(
                {
                    "check": definition,
                    "result": result,
                    "form": form,
                    "number": item_number,
                    "validations": alerts,
                    "prior_contract": prior_contract
                    if requirement.code == "ANEXO_III"
                    else None,
                    "cnpj_rel": result.cnpj_relationship,
                    "detail_fields": [
                        field for field in form if field.name not in {"status", "notes"}
                    ],
                    "status_choices": [
                        (value, label)
                        for value, label in form.fields["status"].choices
                        if value not in {"EM_BRANCO", "NAO_ENVIADO"}
                    ],
                }
            )
    assessment = EvaluationService.calculate_assessment(evaluation, rows=rows)
    return {
        "submission": evaluation.submission,
        "evaluation": evaluation,
        "document_sections": list(sections.values()),
        "assessment": assessment,
        "can_edit": can_edit,
        "can_reopen": can_reopen,
        "can_conclude": assessment.is_complete,
        "progress_percent": round(assessment.evaluated_checks * 100 / assessment.total_checks)
        if assessment.total_checks
        else 0,
        "counts": counts,
        "pending_items": pending_items,
        "validation_outcomes": outcomes,
        "related_root_submissions": list(evaluation.submission.related_root_submissions),
        "submission_alerts": SubmissionAnomalyDetector.check_submission(evaluation.submission),
        "contract_restricted": bool(active_restrictions),
        "restriction_reasons": sorted({r.reason for r in active_restrictions if r.reason}),
    }
