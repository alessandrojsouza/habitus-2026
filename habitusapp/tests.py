from django.test import TestCase, Client
from django.contrib.auth.models import User, Group
from django.core import mail
from django.urls import reverse
from datetime import date
from habitusapp.models import Aluno, ConfirmacaoSenha, Professor

from django.template.context import BaseContext
def _fixed_base_copy(self):
    duplicate = object.__new__(self.__class__)
    duplicate.__dict__.update(self.__dict__)
    duplicate.dicts = self.dicts[:]
    return duplicate
BaseContext.__copy__ = _fixed_base_copy



class ConfirmacaoSenhaTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            email='testuser@example.com',
            password='oldpassword123'
        )
        self.aluno = Aluno.objects.create(
            user=self.user,
            nome='Test User',
            cpf='12345678901',
            data_nasc='2000-01-01'
        )
        self.client = Client()

    def test_editar_perfil_senha_diferente_confirmacao(self):
        """Testa se lança erro caso nova senha e confirmação não coincidam"""
        self.client.login(username='testuser', password='oldpassword123')
        response = self.client.post(reverse('editar_perfil'), {
            'nome': 'Test User',
            'username': 'testuser',
            'email': 'testuser@example.com',
            'data_nasc': '2000-01-01',
            'new_password': 'newpassword123',
            'confirm_password': 'differentpassword',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'As senhas digitadas não coincidem.')
        self.assertEqual(ConfirmacaoSenha.objects.count(), 0)

    def test_editar_perfil_senha_curta(self):
        """Testa se lança erro caso a nova senha tenha menos de 6 caracteres"""
        self.client.login(username='testuser', password='oldpassword123')
        response = self.client.post(reverse('editar_perfil'), {
            'nome': 'Test User',
            'username': 'testuser',
            'email': 'testuser@example.com',
            'data_nasc': '2000-01-01',
            'new_password': '123',
            'confirm_password': '123',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'A nova senha deve ter no mínimo 6 caracteres.')
        self.assertEqual(ConfirmacaoSenha.objects.count(), 0)

    def test_solicitacao_mudanca_senha_envia_email_e_cria_token(self):
        """Testa envio de email e criação de token ao alterar a senha em editar_perfil"""
        self.client.login(username='testuser', password='oldpassword123')
        response = self.client.post(reverse('editar_perfil'), {
            'nome': 'Test User',
            'username': 'testuser',
            'email': 'testuser@example.com',
            'data_nasc': '2000-01-01',
            'new_password': 'newpassword123',
            'confirm_password': 'newpassword123',
        })
        self.assertRedirects(response, reverse('meus_dados'))

        # Verifica se o token foi criado no banco
        self.assertEqual(ConfirmacaoSenha.objects.filter(user=self.user).count(), 1)
        confirmacao = ConfirmacaoSenha.objects.get(user=self.user)
        self.assertEqual(confirmacao.nova_senha, 'newpassword123')

        # Verifica se a senha original do usuário AINDA NÃO foi alterada
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('oldpassword123'))
        self.assertFalse(self.user.check_password('newpassword123'))

        # Verifica se o email de confirmação foi enviado
        self.assertEqual(len(mail.outbox), 1)
        sent_email = mail.outbox[0]
        self.assertEqual(sent_email.to, ['testuser@example.com'])
        self.assertIn('Confirme a alteração de sua senha', sent_email.subject)
        self.assertIn(confirmacao.token, sent_email.body)

    def test_confirmar_senha_sucesso_usuario_logado(self):
        """Testa confirmação via link quando usuário está logado"""
        self.client.login(username='testuser', password='oldpassword123')
        confirmacao = ConfirmacaoSenha.objects.create(
            user=self.user,
            nova_senha='newpassword123'
        )
        url = reverse('confirmar_senha', args=[confirmacao.token])
        
        response = self.client.get(url)
        self.assertRedirects(response, reverse('meus_dados'))

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('newpassword123'))
        self.assertEqual(ConfirmacaoSenha.objects.filter(user=self.user).count(), 0)

    def test_confirmar_senha_sucesso_deslogado(self):
        """Testa confirmação via link quando usuário abre link sem estar logado"""
        confirmacao = ConfirmacaoSenha.objects.create(
            user=self.user,
            nova_senha='newpassword123'
        )
        url = reverse('confirmar_senha', args=[confirmacao.token])
        
        response = self.client.get(url)
        self.assertRedirects(response, reverse('login'))

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('newpassword123'))
        self.assertEqual(ConfirmacaoSenha.objects.filter(user=self.user).count(), 0)

    def test_confirmar_senha_token_invalido(self):
        """Testa comportamento com token inválido"""
        url = reverse('confirmar_senha', args=['token-inexistente'])
        response = self.client.get(url)
        self.assertRedirects(response, reverse('login'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('oldpassword123'))


from unittest.mock import patch, MagicMock
from habitusapp.suap import autenticar_no_suap, sincronizar_ou_criar_aluno_suap, formatar_cpf


class SuapAuthTestCase(TestCase):
    def setUp(self):
        self.client = Client()

    def test_formatar_cpf(self):
        self.assertEqual(formatar_cpf('12345678901'), '123.456.789-01')
        self.assertEqual(formatar_cpf('123.456.789-01'), '123.456.789-01')
        self.assertEqual(formatar_cpf('', '20231011110020'), 'SUAP2023101111')

    @patch('requests.post')
    @patch('requests.get')
    def test_autenticar_no_suap_sucesso(self, mock_get, mock_post):
        mock_post_resp = MagicMock()
        mock_post_resp.status_code = 200
        mock_post_resp.json.return_value = {
            'access': 'fake_access_token',
            'refresh': 'fake_refresh_token',
            'username': '20231011110020'
        }
        mock_post.return_value = mock_post_resp

        mock_get_resp = MagicMock()
        mock_get_resp.status_code = 200
        mock_get_resp.json.return_value = {
            'identificacao': '20231011110020',
            'nome': 'Aluno Teste SUAP',
            'email': 'aluno@escolar.ifrn.edu.br',
            'cpf': '11122233344',
            'data_de_nascimento': '2002-05-15',
            'foto': None
        }
        mock_get.return_value = mock_get_resp

        sucesso, dados, tokens, erro = autenticar_no_suap('20231011110020', 'senha123')
        self.assertTrue(sucesso)
        self.assertIsNone(erro)
        self.assertEqual(tokens['access'], 'fake_access_token')
        self.assertEqual(dados['identificacao'], '20231011110020')
        self.assertEqual(dados['nome'], 'Aluno Teste SUAP')

    @patch('requests.post')
    def test_autenticar_no_suap_credenciais_invalidas(self, mock_post):
        mock_post_resp = MagicMock()
        mock_post_resp.status_code = 401
        mock_post.return_value = mock_post_resp

        sucesso, dados, tokens, erro = autenticar_no_suap('20231011110020', 'senha_errada')
        self.assertFalse(sucesso)
        self.assertIn('incorretos', erro)

    def test_sincronizar_ou_criar_aluno_suap_cria_novo(self):
        dados_suap = {
            'identificacao': '20231011110020',
            'nome': 'Novo Aluno SUAP',
            'email': 'novoaluno@escolar.ifrn.edu.br',
            'cpf': '99988877766',
            'data_de_nascimento': '2003-04-10',
            'foto': None
        }
        user = sincronizar_ou_criar_aluno_suap(dados_suap)
        self.assertIsNotNone(user)
        self.assertEqual(user.username, '20231011110020')
        self.assertTrue(hasattr(user, 'aluno'))
        self.assertEqual(user.aluno.matricula, '20231011110020')
        self.assertEqual(user.aluno.nome, 'Novo Aluno SUAP')
        self.assertTrue(user.groups.filter(name='Aluno').exists())

    @patch('habitusapp.views.viewsUsuario.autenticar_no_suap')
    def test_login_view_suap_sucesso(self, mock_auth):
        mock_auth.return_value = (
            True,
            {
                'identificacao': '20231011110099',
                'nome': 'Aluno Login View',
                'email': 'alunologin@escolar.ifrn.edu.br',
                'cpf': '55544433322',
                'data_de_nascimento': '2001-01-01',
                'foto': None
            },
            {'access': 'tok_acc', 'refresh': 'tok_ref'},
            None
        )

        response = self.client.post(reverse('login'), {
            'tipo_login': 'suap',
            'email': '20231011110099',
            'senha': 'senha_correta_suap'
        })
        self.assertRedirects(response, reverse('feed'))
        self.assertEqual(self.client.session.get('suap_access_token'), 'tok_acc')

    @patch('habitusapp.views.viewsUsuario.autenticar_no_suap')
    def test_login_view_suap_falha(self, mock_auth):
        mock_auth.return_value = (
            False,
            None,
            None,
            'Matrícula ou senha do SUAP incorretos! Verifique suas credenciais no SUAP.'
        )

        response = self.client.post(reverse('login'), {
            'tipo_login': 'suap',
            'email': '20231011110099',
            'senha': 'senha_incorreta'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'incorretos')

    def test_login_page_renders_only_suap_option_and_matricula(self):
        """Verifica se na página de login os botões convencionais foram removidos e o placeholder é Matrícula"""
        response = self.client.get(reverse('login'))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')
        
        # Placeholder Matrícula presente
        self.assertIn('placeholder="Matrícula"', content)
        # Botão SUAP presente
        self.assertIn('btn-suap', content)
        self.assertIn('Entrar com SUAP', content)
        
        # Botões de entrar convencional e criar conta / cadastrar removidos
        self.assertNotIn('btn-principal', content)
        self.assertNotIn('btn-secundario', content)
        self.assertNotIn('Criar Conta', content)
        self.assertNotIn('class="ou-linha"', content)

    @patch('habitusapp.views.viewsUsuario.autenticar_no_suap')
    def test_login_com_enter_autentica_automaticamente_com_suap(self, mock_auth):
        """Testa se submeter o formulário sem clicar em botão (apenas tecla Enter) autentica pelo SUAP"""
        mock_auth.return_value = (
            True,
            {
                'identificacao': '20231011110088',
                'nome': 'Aluno Enter Test',
                'email': 'alunoenter@escolar.ifrn.edu.br',
                'cpf': '12312312312',
                'data_de_nascimento': '2001-01-01',
                'foto': None
            },
            {'access': 'acc_enter', 'refresh': 'ref_enter'},
            None
        )

        # Ao apertar Enter no input, tipicamente são enviados os campos 'matricula' e 'senha'
        response = self.client.post(reverse('login'), {
            'matricula': '20231011110088',
            'senha': 'senha_suap_enter'
        })
        self.assertRedirects(response, reverse('feed'))
        mock_auth.assert_called_once_with('20231011110088', 'senha_suap_enter')


import datetime
from habitusapp.models import Treino, Progresso, Professor


class ExcluirTreinoProgressoTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username='aluno_teste',
            email='aluno@example.com',
            password='password123'
        )
        self.aluno = Aluno.objects.create(
            user=self.user,
            nome='Aluno Teste',
            cpf='11122233344',
            data_nasc='2000-01-01'
        )

    def test_excluir_treino_unico_zera_contagem_e_concluidos(self):
        """Ao excluir o único treino do usuário, a contagem de sessões e os concluídos associados são zerados."""
        self.client.login(username='aluno_teste', password='password123')

        treino = Treino.objects.create(
            nome='Treino A',
            data_inicio=datetime.date(2026, 10, 1),
            data_fim=datetime.date(2026, 10, 11),  # 10 dias
            usuario=self.user
        )

        progresso = Progresso.objects.create(
            usuario=self.user,
            progresso_valor=10,
            concluidos=3,
            ultimo_treino_id=treino.id,
            dias_treinados=[
                {'date': '2026-10-02', 'treino_id': treino.id, 'nome': treino.nome},
                {'date': '2026-10-03', 'treino_id': treino.id, 'nome': treino.nome},
                {'date': '2026-10-04', 'treino_id': treino.id, 'nome': treino.nome},
            ]
        )

        # Exclui o treino via POST
        response = self.client.post(reverse('excluir_treino', args=[treino.id]))
        self.assertRedirects(response, reverse('treinos'))

        self.assertEqual(Treino.objects.filter(id=treino.id).count(), 0)

        progresso.refresh_from_db()
        self.assertEqual(progresso.progresso_valor, 0)
        self.assertEqual(progresso.concluidos, 0)
        self.assertEqual(progresso.dias_treinados, [])
        self.assertIsNone(progresso.ultimo_treino_id)

        # Verifica na página de treinos o que é mostrado para o usuário
        resp_treinos = self.client.get(reverse('treinos'))
        self.assertContains(resp_treinos, '0 / 0 sessões')

    def test_excluir_treino_multiplo_subtrai_apenas_concluidos_e_sessao_associadas(self):
        """Ao excluir um treino específico entre vários, apenas suas sessões e concluídos são removidos."""
        self.client.login(username='aluno_teste', password='password123')

        treino_a = Treino.objects.create(
            nome='Treino A',
            data_inicio=datetime.date(2026, 10, 1),
            data_fim=datetime.date(2026, 10, 11),  # 10 dias
            usuario=self.user
        )
        treino_b = Treino.objects.create(
            nome='Treino B',
            data_inicio=datetime.date(2026, 10, 1),
            data_fim=datetime.date(2026, 10, 21),  # 20 dias
            usuario=self.user
        )

        progresso = Progresso.objects.create(
            usuario=self.user,
            progresso_valor=15,  # (10 + 20) / 2
            concluidos=3,        # 2 do Treino A e 1 do Treino B
            ultimo_treino_id=treino_a.id,
            dias_treinados=[
                {'date': '2026-10-02', 'treino_id': treino_a.id, 'nome': treino_a.nome},
                {'date': '2026-10-03', 'treino_id': treino_a.id, 'nome': treino_a.nome},
                {'date': '2026-10-04', 'treino_id': treino_b.id, 'nome': treino_b.nome},
            ]
        )

        # Exclui apenas o Treino A
        response = self.client.post(reverse('excluir_treino', args=[treino_a.id]))
        self.assertRedirects(response, reverse('treinos'))

        self.assertEqual(Treino.objects.filter(id=treino_a.id).count(), 0)
        self.assertEqual(Treino.objects.filter(id=treino_b.id).count(), 1)

        progresso.refresh_from_db()
        # Resta apenas o Treino B (20 dias)
        self.assertEqual(progresso.progresso_valor, 20)
        # 3 concluídos - 2 do treino A = 1 concluído
        self.assertEqual(progresso.concluidos, 1)
        self.assertEqual(len(progresso.dias_treinados), 1)
        self.assertEqual(progresso.dias_treinados[0]['treino_id'], treino_b.id)
        self.assertIsNone(progresso.ultimo_treino_id)

        # Verifica na página de treinos o que é mostrado para o usuário
        resp_treinos = self.client.get(reverse('treinos'))
        self.assertContains(resp_treinos, '1 / 20 sessões')

    def test_excluir_treino_professor_atualiza_progresso_do_aluno(self):
        """Ao professor excluir treino de um aluno, o progresso do aluno é devidamente atualizado."""
        user_prof = User.objects.create_user(
            username='prof_teste',
            email='prof@example.com',
            password='password123'
        )
        professor = Professor.objects.create(
            user=user_prof,
            nome='Prof Teste',
            email='prof@example.com',
            cpf='99988877766',
            data_nasc='1980-01-01',
            data_admissao='2020-01-01'
        )

        treino = Treino.objects.create(
            nome='Treino Aluno',
            data_inicio=datetime.date(2026, 10, 1),
            data_fim=datetime.date(2026, 10, 16),  # 15 dias
            usuario=self.user,
            professor=professor
        )

        progresso = Progresso.objects.create(
            usuario=self.user,
            progresso_valor=15,
            concluidos=2,
            dias_treinados=[
                {'date': '2026-10-02', 'treino_id': treino.id, 'nome': treino.nome},
                {'date': '2026-10-03', 'treino_id': treino.id, 'nome': treino.nome},
            ]
        )

        self.client.login(username='prof_teste', password='password123')
        response = self.client.post(
            reverse('excluir_treino_professor', kwargs={'treino_id': treino.id, 'aluno_id': self.aluno.id})
        )
        self.assertRedirects(response, reverse('gerenciar_treinos', kwargs={'aluno_id': self.aluno.id}))

        progresso.refresh_from_db()
        self.assertEqual(progresso.progresso_valor, 0)
        self.assertEqual(progresso.concluidos, 0)
        self.assertEqual(progresso.dias_treinados, [])

    def test_apagar_todos_treinos_zera_progresso(self):
        """Ao apagar todos os treinos em configuracoes, zera sessões e concluídos."""
        self.client.login(username='aluno_teste', password='password123')

        t1 = Treino.objects.create(
            nome='Treino 1',
            data_inicio=datetime.date(2026, 10, 1),
            data_fim=datetime.date(2026, 10, 11),
            usuario=self.user
        )
        progresso = Progresso.objects.create(
            usuario=self.user,
            progresso_valor=10,
            concluidos=2,
            dias_treinados=[{'date': '2026-10-02', 'treino_id': t1.id, 'nome': t1.nome}]
        )

        response = self.client.post(reverse('apagar_todos_treinos'))
        self.assertRedirects(response, reverse('configuracoes'))

        self.assertEqual(Treino.objects.filter(usuario=self.user).count(), 0)
        progresso.refresh_from_db()
        self.assertEqual(progresso.progresso_valor, 0)
        self.assertEqual(progresso.concluidos, 0)
        self.assertEqual(progresso.dias_treinados, [])

    def test_excluir_treino_quando_treino_restante_tem_zero_concluidos(self):
        """Ao excluir um treino concluído, o treino restante com 0 concluídos mantém suas sessões atribuídas e concluídos zerado."""
        self.client.login(username='aluno_teste', password='password123')

        treino_a = Treino.objects.create(
            nome='Treino A',
            data_inicio=datetime.date(2026, 10, 1),
            data_fim=datetime.date(2026, 10, 11),  # 10 dias
            usuario=self.user
        )
        treino_b = Treino.objects.create(
            nome='Treino B',
            data_inicio=datetime.date(2026, 10, 1),
            data_fim=datetime.date(2026, 10, 21),  # 20 dias
            usuario=self.user
        )

        progresso = Progresso.objects.create(
            usuario=self.user,
            progresso_valor=15,  # (10 + 20) / 2
            concluidos=2,        # 2 do Treino A, 0 do Treino B
            ultimo_treino_id=treino_a.id,
            dias_treinados=[
                {'date': '2026-10-02', 'treino_id': treino_a.id, 'nome': treino_a.nome},
                {'date': '2026-10-03', 'treino_id': treino_a.id, 'nome': treino_a.nome},
            ]
        )

        response = self.client.post(reverse('excluir_treino', args=[treino_a.id]))
        self.assertRedirects(response, reverse('treinos'))

        progresso.refresh_from_db()
        self.assertEqual(progresso.progresso_valor, 20)
        self.assertEqual(progresso.concluidos, 0)
        self.assertEqual(progresso.dias_treinados, [])

        resp_treinos = self.client.get(reverse('treinos'))
        self.assertContains(resp_treinos, '0 / 20 sessões')

    def test_finalizar_treino_e_depois_excluir(self):
        """Fluxo completo: finalizar treino registra progresso; ao excluir o treino, todo progresso é apagado."""
        self.client.login(username='aluno_teste', password='password123')

        treino = Treino.objects.create(
            nome='Treino Funcional',
            data_inicio=datetime.date(2026, 10, 1),
            data_fim=datetime.date(2026, 10, 11),  # 10 dias
            usuario=self.user
        )
        progresso = Progresso.objects.create(
            usuario=self.user,
            progresso_valor=10,
            concluidos=0
        )

        # Finaliza o treino 1 vez
        resp_finalizar = self.client.get(reverse('finalizar_treino', args=[treino.id]))
        self.assertRedirects(resp_finalizar, reverse('treinos'))

        progresso.refresh_from_db()
        self.assertEqual(progresso.concluidos, 1)
        self.assertEqual(len(progresso.dias_treinados), 1)
        self.assertEqual(progresso.dias_treinados[0]['treino_id'], treino.id)

        # Exclui o treino
        resp_excluir = self.client.post(reverse('excluir_treino', args=[treino.id]))
        self.assertRedirects(resp_excluir, reverse('treinos'))

        progresso.refresh_from_db()
        self.assertEqual(progresso.progresso_valor, 0)
        self.assertEqual(progresso.concluidos, 0)
        self.assertEqual(progresso.dias_treinados, [])

        resp_treinos = self.client.get(reverse('treinos'))
        self.assertContains(resp_treinos, '0 / 0 sessões')

    def test_excluir_treino_direto_model_delete_dispara_signal(self):
        """Exclusão direta do Treino via model.delete() ativa o signal e ajusta o progresso do usuário."""
        treino = Treino.objects.create(
            nome='Treino Direto',
            data_inicio=datetime.date(2026, 10, 1),
            data_fim=datetime.date(2026, 10, 11),
            usuario=self.user
        )
        progresso = Progresso.objects.create(
            usuario=self.user,
            progresso_valor=10,
            concluidos=2,
            dias_treinados=[
                {'date': '2026-10-02', 'treino_id': treino.id, 'nome': treino.nome},
                {'date': '2026-10-03', 'treino_id': treino.id, 'nome': treino.nome},
            ]
        )

        treino.delete()

        progresso.refresh_from_db()
        self.assertEqual(progresso.progresso_valor, 0)
        self.assertEqual(progresso.concluidos, 0)
        self.assertEqual(progresso.dias_treinados, [])

class PromoverAlunoTestCase(TestCase):
    def setUp(self):
        self.client = Client()

        # Criação dos grupos
        self.grupo_gestor, _ = Group.objects.get_or_create(name='Admin_Gestor')
        self.grupo_aluno, _ = Group.objects.get_or_create(name='Aluno')
        self.grupo_prof, _ = Group.objects.get_or_create(name='Professor')
        self.grupo_admin, _ = Group.objects.get_or_create(name='Admin')

        # Usuário Admin Gestor
        self.user_gestor = User.objects.create_user(
            username='gestor_test',
            email='gestor@example.com',
            password='password123'
        )
        self.user_gestor.groups.add(self.grupo_gestor)

        # Usuário Aluno comum
        self.user_aluno = User.objects.create_user(
            username='aluno_joao',
            email='joao@example.com',
            password='password123'
        )
        self.user_aluno.groups.add(self.grupo_aluno)
        self.aluno_joao = Aluno.objects.create(
            user=self.user_aluno,
            nome='João da Silva',
            matricula='20261001',
            cpf='111.222.333-44',
            data_nasc=date(2002, 5, 10),
            email='joao@example.com',
            telefone='(84) 99999-1111'
        )

        # Segundo Aluno para testes de busca
        self.user_aluno2 = User.objects.create_user(
            username='aluna_maria',
            email='maria@example.com',
            password='password123'
        )
        self.user_aluno2.groups.add(self.grupo_aluno)
        self.aluno_maria = Aluno.objects.create(
            user=self.user_aluno2,
            nome='Maria Oliveira',
            matricula='20261002',
            cpf='555.666.777-88',
            data_nasc=date(2003, 8, 15),
            email='maria@example.com',
            telefone='(84) 99999-2222'
        )

    def test_acesso_anonimo_redireciona(self):
        """Usuário anônimo não pode acessar a tela de promover aluno"""
        response = self.client.get(reverse('promover_aluno'))
        self.assertEqual(response.status_code, 302)

    def test_acesso_aluno_negado(self):
        """Usuário aluno comum não pode acessar promover aluno"""
        self.client.login(username='aluno_joao', password='password123')
        response = self.client.get(reverse('promover_aluno'))
        self.assertEqual(response.status_code, 302)

    def test_acesso_admin_gestor_permitido(self):
        """Usuário admin gestor consegue acessar a tela de promover aluno"""
        self.client.login(username='gestor_test', password='password123')
        response = self.client.get(reverse('promover_aluno'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'PagsAdminGestor/promover_aluno.html')
        self.assertContains(response, 'Promover Aluno')
        self.assertContains(response, 'João da Silva')
        self.assertContains(response, 'Maria Oliveira')

    def test_sidebar_opcao_somente_admin_gestor(self):
        """A aba lateral possui 'Promover Aluno' para Admin Gestor e NÃO para Aluno"""
        # Admin Gestor no Feed
        self.client.login(username='gestor_test', password='password123')
        resp_gestor = self.client.get(reverse('feed'))
        self.assertEqual(resp_gestor.status_code, 200)
        content_gestor = resp_gestor.content.decode('utf-8')
        self.assertIn(reverse('promover_aluno'), content_gestor)
        self.assertIn('Promover Aluno', content_gestor)
        self.assertIn(reverse('cadastrar_professor'), content_gestor)

        # Aluno comum no Feed
        self.client.login(username='aluno_joao', password='password123')
        resp_aluno = self.client.get(reverse('feed'))
        self.assertEqual(resp_aluno.status_code, 200)
        content_aluno = resp_aluno.content.decode('utf-8')
        self.assertNotIn(reverse('promover_aluno'), content_aluno)
        self.assertNotIn('Promover Aluno', content_aluno)

    def test_busca_alunos(self):
        """A barra de pesquisa filtra corretamente os alunos por nome e matrícula"""
        self.client.login(username='gestor_test', password='password123')

        # Busca por nome João
        resp = self.client.get(reverse('promover_aluno'), {'busca': 'João'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'João da Silva')
        self.assertNotContains(resp, 'Maria Oliveira')

        # Busca por matrícula de Maria
        resp_matr = self.client.get(reverse('promover_aluno'), {'busca': '20261002'})
        self.assertEqual(resp_matr.status_code, 200)
        self.assertContains(resp_matr, 'Maria Oliveira')
        self.assertNotContains(resp_matr, 'João da Silva')

        # Busca sem resultados
        resp_vazio = self.client.get(reverse('promover_aluno'), {'busca': 'NenhumNomeExistente'})
        self.assertEqual(resp_vazio.status_code, 200)
        self.assertContains(resp_vazio, 'Nenhum aluno encontrado')

    def test_promover_aluno_sucesso(self):
        """Admin gestor promove aluno: vira Professor, deixa de ser Aluno e atualiza grupos"""
        self.client.login(username='gestor_test', password='password123')

        # Post de promoção para João
        response = self.client.post(reverse('promover_aluno'), {
            'aluno_id': self.aluno_joao.id
        })
        self.assertRedirects(response, reverse('promover_aluno'))

        # Recarrega o usuário do banco
        self.user_aluno.refresh_from_db()

        # O aluno DEIXA de ser Aluno
        self.assertFalse(hasattr(self.user_aluno, 'aluno'))
        self.assertFalse(Aluno.objects.filter(user=self.user_aluno).exists())

        # O aluno AGORA É da classe Professor
        self.assertTrue(hasattr(self.user_aluno, 'professor'))
        self.assertTrue(Professor.objects.filter(user=self.user_aluno).exists())

        professor_criado = self.user_aluno.professor
        self.assertIsInstance(professor_criado, Professor)
        self.assertEqual(professor_criado.nome, 'João da Silva')
        self.assertEqual(professor_criado.matricula, '20261001')
        self.assertEqual(professor_criado.cpf, '111.222.333-44')
        self.assertEqual(professor_criado.email, 'joao@example.com')
        self.assertEqual(professor_criado.telefone, '(84) 99999-1111')
        self.assertTrue(professor_criado.ativo)
        self.assertEqual(professor_criado.tipo_trabalho, Professor.Tipo_Trabalho.PROFESSOR)

        # Grupos de permissão atualizados
        grupos_usuario = list(self.user_aluno.groups.values_list('name', flat=True))
        self.assertIn('Professor', grupos_usuario)
        self.assertNotIn('Aluno', grupos_usuario)

    def test_aluno_promovido_aparece_para_solicitacao_de_treino(self):
        """Aluno promovido via promover_aluno aparece na solicitação de treino e recebe solicitações"""
        from habitusapp.models import SolicitacaoDeTreino

        self.client.login(username='gestor_test', password='password123')
        self.client.post(reverse('promover_aluno'), {'aluno_id': self.aluno_joao.id})

        self.user_aluno.refresh_from_db()
        professor_joao = self.user_aluno.professor

        # Outro aluno (Maria) acessa solicitar_novo_treino e vê João disponível
        self.client.login(username='aluna_maria', password='password123')
        resp_lista = self.client.get(reverse('solicitar_novo_treino'))
        self.assertEqual(resp_lista.status_code, 200)
        self.assertContains(resp_lista, 'João da Silva')
        self.assertContains(resp_lista, reverse('solicitar_treino_professor', args=[professor_joao.id]))

        # Maria envia uma solicitação para o professor promovido
        resp_sol = self.client.post(reverse('solicitar_treino_professor', args=[professor_joao.id]), {
            'descricao': 'Treino de hipertrofia'
        })
        self.assertRedirects(resp_sol, reverse('solicitar_novo_treino'))
        self.assertTrue(
            SolicitacaoDeTreino.objects.filter(usuario=self.user_aluno2, professor=professor_joao).exists()
        )

        # João (agora Professor) visualiza a solicitação recebida
        self.client.login(username='aluno_joao', password='password123')
        resp_prof = self.client.get(reverse('solicitar_novo_treino'), {'aba': 'solicitacoes-alunos'})
        self.assertEqual(resp_prof.status_code, 200)
        self.assertContains(resp_prof, 'Treino de hipertrofia')


class DjangoAdminTrocarClasseTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.grupo_aluno, _ = Group.objects.get_or_create(name='Aluno')
        self.grupo_prof, _ = Group.objects.get_or_create(name='Professor')
        self.grupo_admin, _ = Group.objects.get_or_create(name='Admin')

        self.superuser = User.objects.create_superuser(
            username='superadmin',
            email='superadmin@example.com',
            password='password123'
        )

        self.user_aluno = User.objects.create_user(
            username='aluno_carlos',
            email='carlos@example.com',
            password='password123',
            first_name='Carlos',
            last_name='Souza',
        )
        self.user_aluno.groups.add(self.grupo_aluno)
        self.aluno_carlos = Aluno.objects.create(
            user=self.user_aluno,
            nome='Carlos Souza',
            matricula='20262001',
            cpf='222.333.444-55',
            data_nasc=date(2001, 3, 20),
            email='carlos@example.com',
            telefone='(84) 98888-7777',
        )

        self.user_solicitante = User.objects.create_user(
            username='aluna_ana',
            email='ana@example.com',
            password='password123'
        )
        self.user_solicitante.groups.add(self.grupo_aluno)
        self.aluna_ana = Aluno.objects.create(
            user=self.user_solicitante,
            nome='Ana Lima',
            matricula='20262002',
            cpf='333.444.555-66',
            data_nasc=date(2002, 7, 10),
            email='ana@example.com',
        )

    def _admin_change_user_groups(self, user, group_ids):
        self.client.login(username='superadmin', password='password123')
        url = reverse('admin:auth_user_change', args=[user.id])
        data = {
            'username': user.username,
            'first_name': user.first_name,
            'last_name': user.last_name,
            'email': user.email,
            'is_active': 'on' if user.is_active else '',
            'is_staff': 'on' if user.is_staff else '',
            'is_superuser': 'on' if user.is_superuser else '',
            'groups': [str(gid) for gid in group_ids],
            'date_joined_0': user.date_joined.strftime('%Y-%m-%d'),
            'date_joined_1': user.date_joined.strftime('%H:%M:%S'),
        }
        return self.client.post(url, data)

    def test_admin_trocar_grupo_aluno_para_professor_disponibiliza_para_solicitacao(self):
        """Trocar classe de Aluno para Professor no Django Admin cria Professor e exibe na solicitação de treino"""
        from habitusapp.models import SolicitacaoDeTreino

        response = self._admin_change_user_groups(self.user_aluno, [self.grupo_prof.id])
        self.assertEqual(response.status_code, 302)

        self.user_aluno.refresh_from_db()
        self.assertFalse(Aluno.objects.filter(user=self.user_aluno).exists())
        self.assertTrue(Professor.objects.filter(user=self.user_aluno).exists())

        professor = self.user_aluno.professor
        self.assertEqual(professor.nome, 'Carlos Souza')
        self.assertEqual(professor.matricula, '20262001')
        self.assertEqual(professor.cpf, '222.333.444-55')
        self.assertEqual(professor.email, 'carlos@example.com')
        self.assertTrue(professor.ativo)

        grupos = list(self.user_aluno.groups.values_list('name', flat=True))
        self.assertEqual(grupos, ['Professor'])

        # Outro aluno consegue ver e solicitar treino ao novo professor
        self.client.login(username='aluna_ana', password='password123')
        resp_lista = self.client.get(reverse('solicitar_novo_treino'))
        self.assertEqual(resp_lista.status_code, 200)
        self.assertContains(resp_lista, 'Carlos Souza')
        self.assertContains(resp_lista, reverse('solicitar_treino_professor', args=[professor.id]))

        resp_sol = self.client.post(reverse('solicitar_treino_professor', args=[professor.id]), {
            'descricao': 'Quero treino para resistência'
        })
        self.assertRedirects(resp_sol, reverse('solicitar_novo_treino'))
        self.assertTrue(
            SolicitacaoDeTreino.objects.filter(usuario=self.user_solicitante, professor=professor).exists()
        )

        # O novo professor visualiza a solicitação na aba de solicitações de alunos
        self.client.login(username='aluno_carlos', password='password123')
        resp_prof = self.client.get(reverse('solicitar_novo_treino'), {'aba': 'solicitacoes-alunos'})
        self.assertEqual(resp_prof.status_code, 200)
        self.assertContains(resp_prof, 'Quero treino para resistência')

    def test_admin_adicionar_grupo_professor_sem_remover_aluno_ainda_converte(self):
        """Se o admin marcar Professor mantendo Aluno no Django Admin, converte para Professor e limpa grupo Aluno"""
        response = self._admin_change_user_groups(
            self.user_aluno, [self.grupo_aluno.id, self.grupo_prof.id]
        )
        self.assertEqual(response.status_code, 302)

        self.user_aluno.refresh_from_db()
        self.assertFalse(Aluno.objects.filter(user=self.user_aluno).exists())
        self.assertTrue(Professor.objects.filter(user=self.user_aluno).exists())
        self.assertEqual(list(self.user_aluno.groups.values_list('name', flat=True)), ['Professor'])

    def test_admin_atribuir_grupo_professor_a_usuario_sem_perfil_cria_professor(self):
        """Usuário criado sem perfil que recebe grupo Professor no Django Admin passa a aparecer na solicitação"""
        user_novo = User.objects.create_user(
            username='prof_novo_admin',
            email='profnovo@example.com',
            password='password123',
            first_name='Mariana',
            last_name='Costa',
        )
        response = self._admin_change_user_groups(user_novo, [self.grupo_prof.id])
        self.assertEqual(response.status_code, 302)

        self.assertTrue(Professor.objects.filter(user=user_novo).exists())
        self.assertEqual(user_novo.professor.nome, 'Mariana Costa')

        self.client.login(username='aluna_ana', password='password123')
        resp = self.client.get(reverse('solicitar_novo_treino'))
        self.assertContains(resp, 'Mariana Costa')

    def test_signal_troca_direta_via_orm_converte_aluno_para_professor(self):
        """Troca de grupos diretamente via ORM também sincroniza Aluno -> Professor"""
        self.user_aluno.groups.remove(self.grupo_aluno)
        self.user_aluno.groups.add(self.grupo_prof)

        self.assertFalse(Aluno.objects.filter(user=self.user_aluno).exists())
        self.assertTrue(Professor.objects.filter(user=self.user_aluno).exists())

    def test_admin_reverter_professor_para_aluno_preserva_treinos(self):
        """Reverter de Professor para Aluno no Django Admin remove de Professor sem apagar treinos existentes"""
        self._admin_change_user_groups(self.user_aluno, [self.grupo_prof.id])
        prof = self.user_aluno.professor
        treino = Treino.objects.create(
            nome='Treino Preso',
            data_inicio=date(2026, 11, 1),
            data_fim=date(2026, 11, 30),
            usuario=self.user_solicitante,
            professor=prof,
        )

        self._admin_change_user_groups(self.user_aluno, [self.grupo_aluno.id])
        self.user_aluno.refresh_from_db()
        treino.refresh_from_db()

        self.assertFalse(Professor.objects.filter(user=self.user_aluno).exists())
        self.assertTrue(Aluno.objects.filter(user=self.user_aluno).exists())
        self.assertIsNone(treino.professor)

    def test_cadastro_professor_form_nao_entra_em_conflito_com_signal(self):
        """ProfessorForm adiciona grupo antes de salvar Professor e deve continuar funcionando normalmente"""
        from habitusapp.forms import ProfessorForm

        form = ProfessorForm(data={
            'nome': 'Prof Formulario',
            'username': 'prof_form_test',
            'password': 'password123',
            'email': 'profform@example.com',
            'telefone': '84999990000',
            'data_nasc': '1990-05-10',
            'tipo_trabalho': Professor.Tipo_Trabalho.PROFESSOR,
            'data_admissao': '2026-01-10',
            'inst_formacao': 'UFRN',
            'cpf': '444.555.666-77',
            'matricula': '19901234',
        })
        self.assertTrue(form.is_valid(), form.errors)
        prof = form.save()
        self.assertEqual(prof.cpf, '444.555.666-77')
        self.assertTrue(prof.user.groups.filter(name='Professor').exists())


class InformacoesMedicasAlunoTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.grupo_aluno, _ = Group.objects.get_or_create(name='Aluno')
        self.grupo_prof, _ = Group.objects.get_or_create(name='Professor')

        self.user_aluno = User.objects.create_user(
            username='aluno_med',
            email='alunomed@example.com',
            password='password123',
        )
        self.user_aluno.groups.add(self.grupo_aluno)
        self.aluno = Aluno.objects.create(
            user=self.user_aluno,
            nome='Aluno Medico',
            matricula='20263001',
            cpf='777.888.999-00',
            data_nasc=date(2003, 4, 15),
            email='alunomed@example.com',
        )

        self.user_prof = User.objects.create_user(
            username='prof_med',
            email='profmed@example.com',
            password='password123',
        )
        self.user_prof.groups.add(self.grupo_prof)
        self.professor = Professor.objects.create(
            user=self.user_prof,
            nome='Prof Medico',
            matricula='19950001',
            cpf='888.999.000-11',
            data_nasc=date(1985, 6, 20),
            data_admissao=date(2020, 2, 1),
            email='profmed@example.com',
        )

    def test_aluno_adiciona_e_edita_informacoes_medicas_no_perfil(self):
        """Aluno vê a caixa de texto na aba de perfil e consegue salvar suas informações médicas"""
        self.client.login(username='aluno_med', password='password123')

        resp_get = self.client.get(reverse('perfil'))
        self.assertEqual(resp_get.status_code, 200)
        self.assertContains(resp_get, 'name="informacoes_medicas"')
        self.assertContains(resp_get, 'Informações médicas')

        resp_post = self.client.post(reverse('perfil'), {
            'informacoes_medicas': 'Asma leve e lesão no menisco direito.'
        })
        self.assertRedirects(resp_post, reverse('perfil'))

        self.aluno.refresh_from_db()
        self.assertEqual(self.aluno.informacoes_medicas, 'Asma leve e lesão no menisco direito.')

        resp_dados = self.client.get(reverse('meus_dados'))
        self.assertContains(resp_dados, 'Asma leve e lesão no menisco direito.')

    def test_professor_nao_ve_caixa_de_informacoes_medicas_no_proprio_perfil(self):
        """A caixa de informações médicas no perfil é exibida apenas para alunos"""
        self.client.login(username='prof_med', password='password123')
        resp = self.client.get(reverse('perfil'))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, 'name="informacoes_medicas"')

    def test_professor_ve_informacoes_medicas_ao_receber_solicitacao_de_treino(self):
        """Quando o aluno solicita treino, o professor vê suas informações médicas na aba de solicitações"""
        from habitusapp.models import SolicitacaoDeTreino

        self.client.login(username='aluno_med', password='password123')
        self.client.post(reverse('perfil'), {
            'informacoes_medicas': 'Hipertensão controlada e hérnia de disco L4-L5.'
        })

        resp_sol = self.client.post(reverse('solicitar_treino_professor', args=[self.professor.id]), {
            'descricao': 'Treino adaptado de fortalecimento'
        })
        self.assertRedirects(resp_sol, reverse('solicitar_novo_treino'))

        solicitacao = SolicitacaoDeTreino.objects.get(usuario=self.user_aluno, professor=self.professor)
        self.assertEqual(solicitacao.informacoes_medicas, 'Hipertensão controlada e hérnia de disco L4-L5.')

        # Professor acessa a aba de solicitações de alunos
        self.client.login(username='prof_med', password='password123')
        resp_aba = self.client.get(reverse('solicitar_novo_treino'), {'aba': 'solicitacoes-alunos'})
        self.assertEqual(resp_aba.status_code, 200)
        self.assertContains(resp_aba, 'Informações médicas:')
        self.assertContains(resp_aba, 'Hipertensão controlada e hérnia de disco L4-L5.')

        # Também deve estar presente quando acessa /solicitar_novo_treino/ antes de clicar na aba
        resp_padrao = self.client.get(reverse('solicitar_novo_treino'))
        self.assertEqual(resp_padrao.status_code, 200)
        self.assertContains(resp_padrao, 'Hipertensão controlada e hérnia de disco L4-L5.')

    def test_professor_ve_aviso_quando_aluno_nao_informou_dados_medicos(self):
        """Quando o aluno não preencheu informações médicas, professor vê mensagem padrão"""
        self.client.login(username='aluno_med', password='password123')
        self.client.post(reverse('solicitar_treino_professor', args=[self.professor.id]), {
            'descricao': 'Treino para condicionamento'
        })

        self.client.login(username='prof_med', password='password123')
        resp = self.client.get(reverse('solicitar_novo_treino'), {'aba': 'solicitacoes-alunos'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Nenhuma informação médica informada.')


