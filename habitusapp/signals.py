from contextlib import contextmanager
from datetime import date
import threading

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models.signals import m2m_changed, post_delete
from django.dispatch import receiver

_sync_state = threading.local()


@contextmanager
def suspender_sincronizacao_grupos():
    """Evita execução duplicada do signal m2m_changed dentro do UserAdmin."""
    anterior = getattr(_sync_state, 'suspenso', False)
    _sync_state.suspenso = True
    try:
        yield
    finally:
        _sync_state.suspenso = anterior


def _sincronizacao_suspensa():
    return getattr(_sync_state, 'suspenso', False)


def _gerar_cpf_sintetico_unico(user, model_cls):
    base = f"USR{user.id:011d}"[:14]
    if not model_cls.objects.filter(cpf=base).exists():
        return base
    idx = 1
    while True:
        candidato = f"U{user.id}_{idx}"[:14]
        if not model_cls.objects.filter(cpf=candidato).exists():
            return candidato
        idx += 1


def _obter_email_unico(user, model_cls, email_preferencial=None):
    email = (email_preferencial or user.email or '').strip()
    if not email:
        email = f"{user.username}@habitus.local"
    if not model_cls.objects.filter(email=email).exclude(user=user).exists():
        return email
    local_part, _, domain = email.partition('@')
    domain = domain or 'habitus.local'
    idx = 1
    while True:
        candidato = f"{local_part}+{user.id}_{idx}@{domain}"
        if not model_cls.objects.filter(email=candidato).exclude(user=user).exists():
            return candidato
        idx += 1


def converter_aluno_para_professor(aluno):
    """
    Promove um registro Aluno para Professor dentro de uma transação atômica,
    preservando os dados cadastrais, atualizando os grupos e removendo o Aluno.
    """
    from habitusapp.models import Professor

    usuario = aluno.user
    existente = Professor.objects.filter(user=usuario).first()
    if existente:
        return existente

    if Professor.objects.filter(cpf=aluno.cpf).exclude(user=usuario).exists():
        raise ValidationError(
            f'Não foi possível promover: já existe um professor cadastrado com o CPF {aluno.cpf}.'
        )

    if Professor.objects.filter(email=aluno.email).exclude(user=usuario).exists():
        raise ValidationError(
            f'Não foi possível promover: já existe um professor cadastrado com o e-mail {aluno.email}.'
        )

    with transaction.atomic():
        professor = Professor.objects.create(
            user=usuario,
            matricula=aluno.matricula,
            foto_perfil=aluno.foto_perfil if aluno.foto_perfil else None,
            nome=aluno.nome,
            cpf=aluno.cpf,
            data_nasc=aluno.data_nasc,
            email=aluno.email,
            telefone=aluno.telefone,
            ativo=True,
            data_admissao=date.today(),
            tipo_trabalho=Professor.Tipo_Trabalho.PROFESSOR,
            inst_formacao=None,
        )

        with suspender_sincronizacao_grupos():
            grupo_aluno = Group.objects.filter(name='Aluno').first()
            if grupo_aluno and usuario.groups.filter(pk=grupo_aluno.pk).exists():
                usuario.groups.remove(grupo_aluno)

            grupo_prof, _ = Group.objects.get_or_create(name='Professor')
            if not usuario.groups.filter(pk=grupo_prof.pk).exists():
                usuario.groups.add(grupo_prof)

        aluno.delete()

    return professor


def converter_professor_para_aluno(professor):
    """
    Converte um registro Professor para Aluno, preservando dados cadastrais
    e desvinculando treinos para evitar exclusão em cascata.
    """
    from habitusapp.models import Aluno, Treino

    usuario = professor.user
    existente = Aluno.objects.filter(user=usuario).first()
    if existente:
        return existente

    if Aluno.objects.filter(cpf=professor.cpf).exclude(user=usuario).exists():
        raise ValidationError(
            f'Já existe um aluno cadastrado com o CPF {professor.cpf}.'
        )

    if Aluno.objects.filter(email=professor.email).exclude(user=usuario).exists():
        raise ValidationError(
            f'Já existe um aluno cadastrado com o e-mail {professor.email}.'
        )

    with transaction.atomic():
        aluno = Aluno.objects.create(
            user=usuario,
            matricula=professor.matricula,
            foto_perfil=professor.foto_perfil if professor.foto_perfil else None,
            nome=professor.nome,
            cpf=professor.cpf,
            data_nasc=professor.data_nasc,
            email=professor.email,
            telefone=professor.telefone,
        )

        with suspender_sincronizacao_grupos():
            grupo_prof = Group.objects.filter(name='Professor').first()
            if grupo_prof and usuario.groups.filter(pk=grupo_prof.pk).exists():
                usuario.groups.remove(grupo_prof)

            grupo_aluno, _ = Group.objects.get_or_create(name='Aluno')
            if not usuario.groups.filter(pk=grupo_aluno.pk).exists():
                usuario.groups.add(grupo_aluno)

        Treino.objects.filter(professor=professor).update(professor=None)
        professor.delete()

    return aluno


def _migrar_admin_para_classe(admin_obj, target_cls, manter_admin):
    from habitusapp.models import Professor

    usuario = admin_obj.user
    cpf = admin_obj.cpf
    email = admin_obj.email

    if target_cls.objects.filter(cpf=cpf).exclude(user=usuario).exists():
        raise ValidationError(
            f'Já existe um registro em {target_cls.__name__} cadastrado com o CPF {cpf}.'
        )
    if target_cls.objects.filter(email=email).exclude(user=usuario).exists():
        raise ValidationError(
            f'Já existe um registro em {target_cls.__name__} cadastrado com o e-mail {email}.'
        )

    extra = {}
    if target_cls is Professor:
        extra = {
            'ativo': True,
            'data_admissao': date.today(),
            'tipo_trabalho': Professor.Tipo_Trabalho.PROFESSOR,
            'inst_formacao': None,
        }

    with transaction.atomic():
        novo = target_cls.objects.create(
            user=usuario,
            matricula=admin_obj.matricula,
            foto_perfil=admin_obj.foto_perfil if admin_obj.foto_perfil else None,
            nome=admin_obj.nome,
            cpf=cpf,
            data_nasc=admin_obj.data_nasc,
            email=email,
            telefone=admin_obj.telefone,
            **extra,
        )
        if not manter_admin:
            admin_obj.delete()
    return novo


def sincronizar_perfil_por_grupos(user, criar_se_sem_perfil=False):
    """
    Sincroniza a classe de perfil (Professor, Aluno, Admin) do usuário
    de acordo com os grupos atribuídos a ele.
    """
    from habitusapp.models import Admin, Aluno, Professor, Treino

    group_names = set(user.groups.values_list('name', flat=True))

    if 'Professor' in group_names:
        if Professor.objects.filter(user=user).exists():
            return
        aluno = Aluno.objects.filter(user=user).first()
        if aluno:
            converter_aluno_para_professor(aluno)
            return
        admin_obj = Admin.objects.filter(user=user).first()
        if admin_obj:
            _migrar_admin_para_classe(admin_obj, Professor, manter_admin=('Admin' in group_names))
            return
        if criar_se_sem_perfil:
            nome = (user.get_full_name() or '').strip()[:100] or user.username[:100]
            Professor.objects.create(
                user=user,
                nome=nome,
                cpf=_gerar_cpf_sintetico_unico(user, Professor),
                data_nasc=date(2000, 1, 1),
                email=_obter_email_unico(user, Professor),
                ativo=True,
                data_admissao=date.today(),
                tipo_trabalho=Professor.Tipo_Trabalho.PROFESSOR,
            )
        return

    if 'Aluno' in group_names:
        if Aluno.objects.filter(user=user).exists():
            return
        professor = Professor.objects.filter(user=user).first()
        if professor:
            converter_professor_para_aluno(professor)
            return
        admin_obj = Admin.objects.filter(user=user).first()
        if admin_obj:
            _migrar_admin_para_classe(admin_obj, Aluno, manter_admin=('Admin' in group_names))
            return
        if criar_se_sem_perfil:
            nome = (user.get_full_name() or '').strip()[:100] or user.username[:100]
            Aluno.objects.create(
                user=user,
                nome=nome,
                cpf=_gerar_cpf_sintetico_unico(user, Aluno),
                data_nasc=date(2000, 1, 1),
                email=_obter_email_unico(user, Aluno),
            )
        return

    if 'Admin' in group_names:
        if Admin.objects.filter(user=user).exists():
            return
        origem = Aluno.objects.filter(user=user).first() or Professor.objects.filter(user=user).first()
        if origem:
            if Admin.objects.filter(cpf=origem.cpf).exclude(user=user).exists():
                raise ValidationError(
                    f'Já existe um administrador cadastrado com o CPF {origem.cpf}.'
                )
            if Admin.objects.filter(email=origem.email).exclude(user=user).exists():
                raise ValidationError(
                    f'Já existe um administrador cadastrado com o e-mail {origem.email}.'
                )
            with transaction.atomic():
                Admin.objects.create(
                    user=user,
                    matricula=origem.matricula,
                    foto_perfil=origem.foto_perfil if origem.foto_perfil else None,
                    nome=origem.nome,
                    cpf=origem.cpf,
                    data_nasc=origem.data_nasc,
                    email=origem.email,
                    telefone=origem.telefone,
                )
                if isinstance(origem, Professor):
                    Treino.objects.filter(professor=origem).update(professor=None)
                origem.delete()
            return
        if criar_se_sem_perfil:
            nome = (user.get_full_name() or '').strip()[:100] or user.username[:100]
            Admin.objects.create(
                user=user,
                nome=nome,
                cpf=_gerar_cpf_sintetico_unico(user, Admin),
                data_nasc=date(2000, 1, 1),
                email=_obter_email_unico(user, Admin),
            )


@receiver(m2m_changed, sender=User.groups.through)
def user_groups_changed(sender, instance, action, reverse, pk_set, **kwargs):
    if _sincronizacao_suspensa() or reverse or action != 'post_add' or not pk_set:
        return
    if not isinstance(instance, User):
        return
    if not Group.objects.filter(pk__in=pk_set, name__in=['Professor', 'Aluno', 'Admin']).exists():
        return
    # Converte apenas usuários que já possuem perfil de outra classe;
    # fluxos de cadastro criam o perfil após adicionar o grupo ao User.
    sincronizar_perfil_por_grupos(instance, criar_se_sem_perfil=False)


def ajustar_progresso_ao_excluir_treino(treino_id, usuario_id, treino_nome=None):
    """
    Quando um treino específico é excluído, ajusta o progresso do usuário:
    - Remove os registros em dias_treinados associados a esse treino.
    - Subtrai da contagem de concluídos o número de sessões finalizadas desse treino.
    - Recalcula a contagem total de sessões baseada nos treinos restantes.
    - Se não houver treinos restantes, zera tanto a contagem de sessões quanto os concluídos.
    """
    if not usuario_id:
        return

    from habitusapp.models import Treino, Progresso

    try:
        progresso_objs = list(Progresso.objects.filter(usuario_id=usuario_id))
    except Exception:
        return

    if not progresso_objs:
        return

    treinos_restantes = Treino.objects.filter(usuario_id=usuario_id, arquivado=False).exclude(id=treino_id)
    total_restantes = treinos_restantes.count()

    if total_restantes > 0:
        soma_dias = sum(max(0, (t.data_fim - t.data_inicio).days) for t in treinos_restantes)
        novo_progresso_total = round(soma_dias / total_restantes)
    else:
        novo_progresso_total = 0

    for progresso_obj in progresso_objs:
        raw = progresso_obj.dias_treinados or []
        novos_dias = []
        concluidos_deste_treino = 0

        for e in raw:
            is_match = False
            if isinstance(e, dict):
                entry_id = e.get('treino_id')
                if entry_id is not None and str(entry_id) == str(treino_id):
                    is_match = True
                elif entry_id is None and treino_nome and e.get('nome') == treino_nome:
                    is_match = True

            if is_match:
                concluidos_deste_treino += 1
            else:
                novos_dias.append(e)

        progresso_obj.dias_treinados = novos_dias

        if total_restantes == 0:
            progresso_obj.concluidos = 0
            progresso_obj.progresso_valor = 0
            progresso_obj.dias_treinados = []
        else:
            progresso_obj.progresso_valor = novo_progresso_total
            progresso_obj.concluidos = max(0, (progresso_obj.concluidos or 0) - concluidos_deste_treino)
            if len(novos_dias) == 0:
                progresso_obj.concluidos = 0
            elif novo_progresso_total > 0 and progresso_obj.concluidos > novo_progresso_total:
                progresso_obj.concluidos = novo_progresso_total

        if progresso_obj.ultimo_treino_id and str(progresso_obj.ultimo_treino_id) == str(treino_id):
            progresso_obj.ultimo_treino_id = None

        progresso_obj.save()


@receiver(post_delete, sender='habitusapp.Treino')
def treino_post_delete(sender, instance, **kwargs):
    if instance.usuario_id:
        ajustar_progresso_ao_excluir_treino(
            treino_id=instance.id,
            usuario_id=instance.usuario_id,
            treino_nome=instance.nome
        )
