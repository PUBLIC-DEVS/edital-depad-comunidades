"""Garante o provisionamento nominal da equipe operacional DEPAD/MDS.

Cria (ou atualiza de forma idempotente) o distribuidor, os 12 analistas e os 6 revisores
nominais, já com e-mail institucional (@mds.gov.br), para que apareçam imediatamente nas
listas de distribuição de processos e fila de revisão.

As contas usam senha inutilizável — o acesso ocorre via login Microsoft (Entra ID), e o
adaptador de autenticação vincula o OID à conta pré-provisionada no primeiro acesso
(casando por e-mail/UPN), preservando o papel atribuído aqui.

Uso:
    python manage.py ensure_team
    python manage.py ensure_team --email cleiton.psilva=cleiton.psilva@mds.gov.br
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from apps.accounts.models import User

TEAM_DISTRIBUTORS: tuple[dict[str, str], ...] = (
    {
        "username": "gilson.sousa",
        "first_name": "Gilson",
        "last_name": "Sousa",
        "email": "gilson.sousa@mds.gov.br",
    },
)

TEAM_ANALYSTS: tuple[dict[str, str], ...] = (
    {
        "username": "cleiton.psilva",
        "first_name": "Cleiton",
        "last_name": "",
        "email": "cleiton.psilva@mds.gov.br",
    },
    {
        "username": "wlairton.beserra",
        "first_name": "Wlairton",
        "last_name": "Beserra",
        "email": "wlairton.beserra@mds.gov.br",
    },
    {
        "username": "mathews.jesus",
        "first_name": "Mathews",
        "last_name": "Jesus",
        "email": "mathews.jesus@mds.gov.br",
    },
    {
        "username": "sandra.dutra",
        "first_name": "Sandra",
        "last_name": "Dutra",
        "email": "sandra.dutra@mds.gov.br",
    },
    {
        "username": "elieny.siqueira",
        "first_name": "Elieny",
        "last_name": "Siqueira",
        "email": "elieny.siqueira@mds.gov.br",
    },
    {
        "username": "juliana.santos",
        "first_name": "Juliana",
        "last_name": "Bezerra",
        "email": "juliana.santos@mds.gov.br",
    },
    {
        "username": "juliana.viana",
        "first_name": "Juliana",
        "last_name": "Viana",
        "email": "juliana.viana@mds.gov.br",
    },
    {
        "username": "andre.franzol",
        "first_name": "André",
        "last_name": "Franzol",
        "email": "andre.franzol@mds.gov.br",
    },
    {
        "username": "bruna.souza",
        "first_name": "Bruna",
        "last_name": "Ribeiro",
        "email": "bruna.souza@mds.gov.br",
    },
    {
        "username": "katia.hall",
        "first_name": "Kátia",
        "last_name": "Hall",
        "email": "katia.hall@mds.gov.br",
    },
    {
        "username": "fernanda.ponte",
        "first_name": "Fernanda",
        "last_name": "Ponte",
        "email": "fernanda.ponte@mds.gov.br",
    },
    {
        "username": "leonardo.spereira",
        "first_name": "Leonardo",
        "last_name": "Pereira",
        "email": "leonardo.spereira@mds.gov.br",
    },
    {
        "username": "nathalia.neves",
        "first_name": "Nathalia",
        "last_name": "Neves",
        "email": "nathalia.neves@mds.gov.br",
    },
)

TEAM_REVIEWERS: tuple[dict[str, str], ...] = (
    {
        "username": "heloise.andrade",
        "first_name": "Heloise",
        "last_name": "Andrade",
        "email": "heloise.andrade@mds.gov.br",
    },
    {
        "username": "danielle.oliveira",
        "first_name": "Danielle",
        "last_name": "Oliveira",
        "email": "danielle.oliveira@mds.gov.br",
    },
    {
        "username": "estevao.sousa",
        "first_name": "Estevão",
        "last_name": "Sousa",
        "email": "estevao.sousa@mds.gov.br",
    },
    {
        "username": "viviane.figueiredo",
        "first_name": "Viviane",
        "last_name": "Figueiredo",
        "email": "viviane.figueiredo@mds.gov.br",
    },
    {
        "username": "diego.monte",
        "first_name": "Diego",
        "last_name": "Monte",
        "email": "diego.monte@mds.gov.br",
    },
    {
        "username": "samio.mendes",
        "first_name": "Sâmio",
        "last_name": "Mendes",
        "email": "samio.mendes@mds.gov.br",
    },
)


class Command(BaseCommand):
    help = "Garante que o distribuidor, os 12 analistas e 6 revisores da equipe existam e estejam ativos."

    def add_arguments(self, parser):
        parser.add_argument(
            "--email",
            action="append",
            dest="email_mappings",
            help=(
                "Associa e-mail institucional a um membro da equipe no formato "
                "username=email@mds.gov.br (pode repetir)."
            ),
        )
        parser.add_argument(
            "--password",
            dest="password",
            default="",
            help="Define senha opcional para acesso local antes da vinculação Microsoft.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        email_overrides: dict[str, str] = {}
        for item in options.get("email_mappings") or []:
            if "=" not in item:
                raise CommandError(
                    f"Formato inválido '{item}'. Use --email username=email@mds.gov.br"
                )
            uname, addr = item.split("=", 1)
            uname = uname.strip().lower()
            addr = addr.strip().lower()
            if not uname or "@" not in addr:
                raise CommandError(
                    f"Mapeamento inválido '{item}'. Use --email username=email@mds.gov.br"
                )
            email_overrides[uname] = addr

        password = (options.get("password") or "").strip()

        roster = [
            *[(member, User.Role.DISTRIBUIDOR) for member in TEAM_DISTRIBUTORS],
            *[(member, User.Role.ANALISTA) for member in TEAM_ANALYSTS],
            *[(member, User.Role.REVISOR) for member in TEAM_REVIEWERS],
        ]

        known_usernames = {member["username"].lower() for member, _ in roster}
        unknown = sorted(set(email_overrides) - known_usernames)
        if unknown:
            raise CommandError(f"Usuário(s) desconhecido(s) na equipe: {', '.join(unknown)}")

        for member, role in roster:
            username = member["username"].strip().lower()
            first_name = member["first_name"].strip()
            last_name = member["last_name"].strip()
            email = email_overrides.get(username, member.get("email", "").strip().lower()) or None

            lookup = Q(username__iexact=username)
            if email:
                lookup |= Q(email__iexact=email) | Q(upn__iexact=email)
            user = User.objects.filter(lookup).first()

            if user is None:
                user = User(
                    username=username,
                    first_name=first_name,
                    last_name=last_name,
                    email=email,
                    upn=email,
                    role=role,
                    is_active=True,
                )
                if password:
                    user.set_password(password)
                else:
                    user.set_unusable_password()
                user.save()
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Criado {user.get_role_display()}: {user.get_full_name()} ({username})"
                    )
                )
                continue

            changed: list[str] = []
            if user.role != role:
                user.role = role
                changed.append("role")
            if user.first_name != first_name:
                user.first_name = first_name
                changed.append("first_name")
            if user.last_name != last_name:
                user.last_name = last_name
                changed.append("last_name")
            if email and user.email != email:
                user.email = email
                changed.append("email")
            if email and user.upn != email:
                user.upn = email
                changed.append("upn")
            if not user.is_active:
                user.is_active = True
                changed.append("is_active")
            if password:
                user.set_password(password)
                changed.append("password")

            if changed:
                user.save(update_fields=changed)
                self.stdout.write(
                    self.style.SUCCESS(f"Atualizado {username} ({role}): {', '.join(changed)}")
                )
            else:
                self.stdout.write(f"Sem alterações: {username} ({role})")
