import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.editais.models import Edital, FundingRule, ProgramMunicipality, Requirement
from apps.editais.services import EditalConfigurationService
from apps.institutions.models import Institution, Municipality
from apps.ranking.models import RankingSnapshot
from apps.submissions.models import Submission
from tests.group_configuration import configure_example_groups


@pytest.mark.django_db
class TestRankingFlowIntegration:
    @pytest.fixture
    def setup_data(self):
        coord = User.objects.create_user(
            username="coord_rk_flow", email="c_rk@mds.gov.br", role=User.Role.COORDENADOR
        )
        analyst = User.objects.create_user(
            username="analyst_rk_flow", email="a_rk@mds.gov.br", role=User.Role.ANALISTA
        )
        admin = User.objects.create_user(username="admin_rk_flow", role=User.Role.ADMINISTRADOR)

        now = timezone.now()
        edital = Edital.objects.create(
            name="Edital Ranking Flow",
            number="05",
            year=2024,
            opens_at=now,
            closes_at=now + timezone.timedelta(days=30),
            rules_version="1.0",
            tie_breaker_policy="SEI_LEXICOGRAPHIC",
            duplicate_policy=Edital.DuplicatePolicy.KEEP_EARLIEST_SUBMISSION,
        )
        program = configure_example_groups(edital)
        mun_pronasci = Municipality.objects.create(
            ibge_code="3304557", name="Rio de Janeiro", state="RJ"
        )
        mun_normal = Municipality.objects.create(
            ibge_code="3106200", name="Belo Horizonte", state="MG"
        )

        ProgramMunicipality.objects.create(
            edital=edital,
            municipality=mun_pronasci,
            program_name="PRONASCI",
            program=program,
            active=True,
        )
        Requirement.objects.create(
            edital=edital,
            code="DOCUMENTO",
            name="Documento de habilitação",
            failure_behavior="NONE",
            accepted_statuses=["ATENDE"],
            failure_statuses=["NAO_ATENDE"],
        )
        for vacancy_type in FundingRule.VacancyType.values:
            FundingRule.objects.create(
                edital=edital,
                vacancy_type=vacancy_type,
                monthly_value="1000.00",
            )
        EditalConfigurationService.publish(edital, admin)
        edital.refresh_from_db()

        return {
            "coord": coord,
            "analyst": analyst,
            "edital": edital,
            "mun_pronasci": mun_pronasci,
            "mun_normal": mun_normal,
            "now": now,
        }

    def test_complete_ranking_generation_flow(self, client, setup_data):
        edital = setup_data["edital"]
        coord = setup_data["coord"]
        now = setup_data["now"]

        inst1 = Institution.objects.create(
            cnpj="00000000000191", name="OSC 1", municipality=setup_data["mun_normal"]
        )
        inst2 = Institution.objects.create(
            cnpj="00000000000272", name="OSC 2", municipality=setup_data["mun_pronasci"]
        )
        inst3 = Institution.objects.create(
            cnpj="00000000000353", name="OSC 3", municipality=setup_data["mun_normal"]
        )

        # Submissão G1
        sub_g1 = Submission.objects.create(
            edital=edital,
            institution=inst1,
            processo_sei="71000.001",
            received_at=now - timezone.timedelta(hours=5),
            municipality=setup_data["mun_normal"],
            vagas_femininas=10,
            vagas_solicitadas=10,
            workflow_status=Submission.WorkflowStatus.ELIGIBLE_FOR_RANKING,
        )

        # Submissão G2 (PRONASCI)
        sub_g2 = Submission.objects.create(
            edital=edital,
            institution=inst2,
            processo_sei="71000.002",
            received_at=now - timezone.timedelta(hours=4),
            municipality=setup_data["mun_pronasci"],
            vagas_masculinas=20,
            vagas_solicitadas=20,
            workflow_status=Submission.WorkflowStatus.ELIGIBLE_FOR_RANKING,
        )

        # Duas submissões G3 com empate de timestamp para testar desempate determinístico por SEI
        sub_g3_tie1 = Submission.objects.create(
            edital=edital,
            institution=inst3,
            processo_sei="71000.003",
            received_at=now - timezone.timedelta(hours=3),
            municipality=setup_data["mun_normal"],
            vagas_masculinas=15,
            vagas_solicitadas=15,
            workflow_status=Submission.WorkflowStatus.ELIGIBLE_FOR_RANKING,
        )
        inst4 = Institution.objects.create(
            cnpj="00000000000434", name="OSC 4", municipality=setup_data["mun_normal"]
        )
        sub_g3_tie2 = Submission.objects.create(
            edital=edital,
            institution=inst4,
            processo_sei="71000.004",
            received_at=now - timezone.timedelta(hours=3),  # Mesmo timestamp
            municipality=setup_data["mun_normal"],
            vagas_masculinas=15,
            vagas_solicitadas=15,
            workflow_status=Submission.WorkflowStatus.ELIGIBLE_FOR_RANKING,
        )

        # Submissão da OSC 1 duplicada (segunda submissão mais recente)
        sub_dup = Submission.objects.create(
            edital=edital,
            institution=inst1,
            processo_sei="71000.005",
            received_at=now - timezone.timedelta(hours=1),
            municipality=setup_data["mun_normal"],
            vagas_femininas=10,
            vagas_solicitadas=10,
            workflow_status=Submission.WorkflowStatus.ELIGIBLE_FOR_RANKING,
        )

        client.force_login(coord)
        # Dispara geração via view
        res = client.post(
            reverse("ranking-generate-snapshot"),
            {
                "edital_id": edital.id,
                "snapshot_type": RankingSnapshot.SnapshotType.PRELIMINAR,
                "description": "Teste preliminar completo",
            },
        )
        assert res.status_code == 302

        snapshot = RankingSnapshot.objects.filter(edital=edital).latest("created_at")
        assert snapshot.snapshot_type == RankingSnapshot.SnapshotType.PRELIMINAR

        entries_g1 = list(snapshot.entries.filter(target_group="G1").order_by("position"))
        entries_g2 = list(snapshot.entries.filter(target_group="G2").order_by("position"))
        entries_g3 = list(snapshot.entries.filter(target_group="G3").order_by("position"))

        # G1 deve ter sub_g1 na posição 1 (não suprimida) e sub_dup como duplicidade suprimida
        assert len(entries_g1) == 1
        assert entries_g1[0].submission == sub_g1
        assert entries_g1[0].is_duplicate_suppressed is False
        assert snapshot.exclusions.get(submission=sub_dup).reason_code == "DUPLICATE_SUPPRESSED"

        # G2 deve ter sub_g2
        assert len(entries_g2) == 1
        assert entries_g2[0].submission == sub_g2

        # G3 deve desempatar deterministamente pelo SEI
        assert len(entries_g3) == 2
        assert entries_g3[0].submission == sub_g3_tie1
        assert entries_g3[1].submission == sub_g3_tie2

        # Teste da view de ranking
        res_view = client.get(reverse("ranking-index"))
        assert res_view.status_code == 200
        assert "71000.001" in res_view.content.decode("utf-8")

        # Teste de exportação CSV
        url_csv = reverse("ranking-export-csv", kwargs={"snapshot_id": snapshot.id})
        res_csv = client.get(url_csv)
        assert res_csv.status_code == 200
        assert "text/csv" in res_csv["Content-Type"]
        content = res_csv.content.decode("utf-8-sig")
        assert "71000.001" in content
        assert "71000.002" in content

    def test_live_classification_without_snapshot(self, client, setup_data):
        from apps.ranking.services import ClassificationService

        edital = setup_data["edital"]
        coord = setup_data["coord"]
        now = setup_data["now"]

        inst_a = Institution.objects.create(
            cnpj="00000000000191", name="OSC Alpha", municipality=setup_data["mun_normal"]
        )
        inst_b = Institution.objects.create(
            cnpj="00000000000272", name="OSC Beta", municipality=setup_data["mun_normal"]
        )
        inst_c = Institution.objects.create(
            cnpj="00000000000353", name="OSC Gama", municipality=setup_data["mun_normal"]
        )

        s_a = Submission.objects.create(
            edital=edital,
            institution=inst_a,
            processo_sei="71000.101",
            received_at=now - timezone.timedelta(hours=2),
            municipality=setup_data["mun_normal"],
            vagas_masculinas=10,
            vagas_solicitadas=10,
            workflow_status=Submission.WorkflowStatus.ELIGIBLE_FOR_RANKING,
        )
        s_b = Submission.objects.create(
            edital=edital,
            institution=inst_b,
            processo_sei="71000.102",
            received_at=now - timezone.timedelta(hours=1),
            municipality=setup_data["mun_normal"],
            vagas_masculinas=15,
            vagas_solicitadas=15,
            workflow_status=Submission.WorkflowStatus.ELIGIBLE_FOR_RANKING,
        )
        # Duplicata da OSC Alpha (mais recente): deve ser suprimida ao vivo.
        s_dup = Submission.objects.create(
            edital=edital,
            institution=inst_a,
            processo_sei="71000.103",
            received_at=now - timezone.timedelta(minutes=30),
            municipality=setup_data["mun_normal"],
            vagas_masculinas=10,
            vagas_solicitadas=10,
            workflow_status=Submission.WorkflowStatus.ELIGIBLE_FOR_RANKING,
        )
        # Ainda em análise: não entra na classificação.
        s_pending = Submission.objects.create(
            edital=edital,
            institution=inst_c,
            processo_sei="71000.104",
            received_at=now - timezone.timedelta(hours=3),
            municipality=setup_data["mun_normal"],
            vagas_masculinas=5,
            vagas_solicitadas=5,
            workflow_status=Submission.WorkflowStatus.UNDER_ANALYSIS,
        )
        for sub in (s_a, s_b, s_dup, s_pending):
            ClassificationService.classify_and_update(sub)

        client.force_login(coord)
        res = client.get(reverse("ranking-index"))
        assert res.status_code == 200
        assert res.context["live"] is True
        assert res.context["last_updated"] is not None
        assert RankingSnapshot.objects.filter(edital=edital).count() == 0

        body = res.content.decode("utf-8")
        assert "Classificação automática" in body
        assert "71000.101" in body
        assert "71000.102" in body
        assert "71000.104" not in body  # em análise: fora da classificação

        # A duplicata NÃO entra no ranking (entries), mas aparece no registro de duplicidades.
        ranked = {e.submission.processo_sei for e in res.context["entries"]}
        assert "71000.103" not in ranked
        records = res.context["duplicate_records"]
        rec = next(r for r in records if r.duplicate.pk == s_dup.pk)
        assert rec.winner.pk == s_a.pk
        assert "Registro de inscrições duplicadas" in body
        assert "71000.103" in body  # agora consta como registro

        # Exportação CSV ao vivo (sem snapshot).
        res_csv = client.get(reverse("ranking-export-live-csv"))
        assert res_csv.status_code == 200
        assert "text/csv" in res_csv["Content-Type"]
        content = res_csv.content.decode("utf-8-sig")
        assert "71000.101" in content
        assert "71000.103" not in content

    def test_analyst_cannot_generate_snapshot(self, client, setup_data):
        analyst = setup_data["analyst"]
        edital = setup_data["edital"]
        client.force_login(analyst)

        # Analista tentando gerar snapshot recebe 403
        res = client.post(
            reverse("ranking-generate-snapshot"),
            {"edital_id": edital.id, "snapshot_type": "PRELIMINAR"},
        )
        assert res.status_code == 403
