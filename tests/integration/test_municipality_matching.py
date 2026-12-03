import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.editais.models import Edital, Program, ProgramMunicipality, TargetGroup
from apps.institutions.models import Municipality
from apps.institutions.text import normalize_name
from apps.submissions.forms import SubmissionIntakeForm


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("São Gonçalo", "sao goncalo"),
        ("Sao  Goncalo", "sao goncalo"),
        ("  SÃO GONÇALO ", "sao goncalo"),
        ("Dias d'Ávila", "dias d avila"),
        ("Santo Antônio de Jesus", "santo antonio de jesus"),
    ],
)
def test_normalize_name(raw, expected):
    assert normalize_name(raw) == expected


@pytest.mark.django_db
def test_save_sets_normalized_name():
    m = Municipality.objects.create(name="São Gonçalo", state="RJ")
    m.refresh_from_db()
    assert m.normalized_name == "sao goncalo"


@pytest.mark.django_db
def test_resolve_municipality_is_accent_and_case_insensitive():
    canonical = Municipality.objects.create(name="São Gonçalo", state="RJ")
    form = SubmissionIntakeForm(operational_edital=None)

    # Grafia sem acento e caixa diferente deve reaproveitar o município canônico.
    resolved = form._resolve_municipality("sao goncalo", "rj")
    assert resolved.pk == canonical.pk
    assert Municipality.objects.filter(state="RJ").count() == 1


@pytest.mark.django_db
def test_resolve_municipality_creates_when_truly_new():
    form = SubmissionIntakeForm(operational_edital=None)
    resolved = form._resolve_municipality("Cidade Inexistente", "MG")
    assert resolved.pk is not None
    assert resolved.normalized_name == "cidade inexistente"


@pytest.mark.django_db
def test_municipality_search_flags_pronasci():
    distribuidor = User.objects.create_user(
        username="dist_search", email="d@mds.gov.br", role=User.Role.DISTRIBUIDOR
    )
    m = Municipality.objects.create(name="São Gonçalo", state="RJ")
    now = timezone.now()
    edital = Edital.objects.create(
        name="E", number="X", year=2026, opens_at=now, closes_at=now
    )
    program = Program.objects.create(code="PRONASCI", name="PRONASCI")
    TargetGroup.objects.create(
        edital=edital, code="G2", name="PRONASCI", vacancy_types=["MALE"], program=program
    )
    ProgramMunicipality.objects.create(
        edital=edital, program=program, program_name="PRONASCI", municipality=m
    )

    client_url = reverse("municipality-search")

    from django.test import Client

    client = Client()
    client.force_login(distribuidor)

    # Busca sem edital: encontra, mas sem flag PRONASCI.
    res = client.get(client_url, {"q": "sao gon"})
    assert res.status_code == 200
    data = res.json()["results"]
    assert len(data) == 1
    assert data[0]["name"] == "São Gonçalo"
    assert data[0]["uf"] == "RJ"
    assert data[0]["pronasci"] is False

    # Busca com edital: marca PRONASCI.
    res2 = client.get(client_url, {"q": "goncalo", "edital": edital.id})
    data2 = res2.json()["results"]
    assert data2[0]["pronasci"] is True


@pytest.mark.django_db
def test_municipality_search_requires_min_length():
    distribuidor = User.objects.create_user(
        username="dist_min", email="dm@mds.gov.br", role=User.Role.DISTRIBUIDOR
    )
    client_url = reverse("municipality-search")
    from django.test import Client

    client = Client()
    client.force_login(distribuidor)
    res = client.get(client_url, {"q": "s"})
    assert res.json()["results"] == []
