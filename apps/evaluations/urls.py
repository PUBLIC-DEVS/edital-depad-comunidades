from django.urls import path

from . import views

urlpatterns = [
    path("acompanhamento/", views.analysis_overview_view, name="analysis-overview"),
    path(
        "processo/<int:submission_id>/iniciar/",
        views.evaluation_start_view,
        name="evaluation-start",
    ),
    path(
        "processo/<int:submission_id>/inaptar-contrato/",
        views.evaluation_inaptar_view,
        name="evaluation-inaptar-contract",
    ),
    path(
        "processo/<int:submission_id>/",
        views.evaluation_workspace_view,
        name="evaluation-workspace",
    ),
    path(
        "<int:evaluation_id>/salvar-rascunho/",
        views.evaluation_save_draft_view,
        name="evaluation-save-draft",
    ),
    path(
        "<int:evaluation_id>/concluir/", views.evaluation_conclude_view, name="evaluation-conclude"
    ),
    path("<int:evaluation_id>/reabrir/", views.evaluation_reopen_view, name="evaluation-reopen"),
]
