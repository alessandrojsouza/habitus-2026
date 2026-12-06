from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError

from habitusapp.models import *
from habitusapp.signals import sincronizar_perfil_por_grupos, suspender_sincronizacao_grupos


class CustomUserAdmin(BaseUserAdmin):
    """Sincroniza a classe de perfil do usuário ao alterar seus grupos no Django Admin."""

    def save_related(self, request, form, formsets, change):
        usuario = form.instance
        grupos_anteriores = list(usuario.groups.all())
        with suspender_sincronizacao_grupos():
            super().save_related(request, form, formsets, change)
        try:
            sincronizar_perfil_por_grupos(usuario, criar_se_sem_perfil=True)
        except ValidationError as exc:
            with suspender_sincronizacao_grupos():
                usuario.groups.set(grupos_anteriores)
            mensagem = exc.messages[0] if getattr(exc, 'messages', None) else str(exc)
            self.message_user(request, mensagem, level=messages.ERROR)


if admin.site.is_registered(User):
    admin.site.unregister(User)
admin.site.register(User, CustomUserAdmin)

admin.site.register(Exercicio)
admin.site.register(Treino)
admin.site.register(Aluno)
admin.site.register(Professor)
admin.site.register(Admin)
admin.site.register(Noticia)
admin.site.register(TreinoExercicio)
admin.site.register(Notificacao)
admin.site.register(Progresso)
admin.site.register(SolicitacaoDeTreino)

# Register your models here.
