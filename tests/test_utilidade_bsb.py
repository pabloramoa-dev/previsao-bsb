"""Filtro de pautas do 'Brasília em 60 segundos' e busca pelo Tavily."""
import os
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bs4 import BeautifulSoup  # noqa: E402

from estudio import utilidade_bsb as u  # noqa: E402

QUARTA = date(2026, 12, 9)


def pagina(titulo, lide, corpo, publicado="08/12/2026 às 11h07"):
    return BeautifulSoup(
        f"<html><body><article><h1>{titulo}</h1><p>{publicado} - Atualizado em {publicado}</p>"
        f"<h2>{lide}</h2><p>{corpo}</p></article></body></html>", "html.parser")


class FiltroTest(unittest.TestCase):
    def test_evento_online_no_youtube_fica_fora(self):
        soup = pagina(
            "Brasil que acolhe: como tornar o turismo mais inclusivo para pessoas neurodivergentes",
            "Encontro online compartilha práticas para qualificar o atendimento no setor turístico; "
            "transmissão será realizada nesta quarta-feira (9) via YouTube",
            "O encontro é gratuito e aberto ao público interessado em acessibilidade.")
        self.assertIsNone(u.extract(soup, "https://www.agenciabrasilia.df.gov.br/w/brasil-que-acolhe", "Agência Brasília", QUARTA))

    def test_falta_de_energia_no_subtitulo_entra(self):
        soup = pagina(
            "Moradores de Sobradinho devem se programar nesta quarta",
            "Neoenergia fará desligamento programado nesta quarta-feira (9), das 9h às 15h, em quadras de Sobradinho",
            "A interrupção é necessária para manutenção na rede elétrica.")
        p = u.extract(soup, "https://www.agenciabrasilia.df.gov.br/w/sobradinho", "Agência Brasília", QUARTA)
        self.assertIsNotNone(p)
        self.assertIn("quarta-feira (9)", p["detalhe"])

    def test_desvio_de_transito_entra(self):
        soup = pagina("DER-DF interdita faixa da EPTG para obras nesta quarta-feira (9)",
                      "Motoristas devem usar desvio pela via marginal entre 22h e 5h",
                      "A interdição vale no sentido Plano Piloto.")
        self.assertIsNotNone(u.extract(soup, "https://www.der.df.gov.br/w/eptg", "DER DF", QUARTA))

    def test_evento_cultural_e_curso_ficam_fora(self):
        for t in ("Escola de Música recebe concerto de ópera gratuito nesta quarta-feira (9)",
                  "Bombeiros oferecem curso gratuito de primeiros socorros nesta quarta-feira (9)"):
            soup = pagina(t, "Inscrições abertas para a comunidade", "x" * 40)
            self.assertIsNone(u.extract(soup, "https://www.agenciabrasilia.df.gov.br/w/z", "Agência Brasília", QUARTA), t)

    def test_sem_data_do_evento_continua_fora(self):
        soup = pagina("DF registra mais de 429 mil atendimentos odontológicos na rede pública",
                      "Dados se referem ao período de abril a outubro deste ano",
                      "SES-DF oferece atendimento em UBSs e centros especializados.")
        self.assertIsNone(u.extract(soup, "https://www.agenciabrasilia.df.gov.br/w/x", "Agência Brasília", QUARTA))

    def test_sem_palavra_chave_continua_fora(self):
        soup = pagina("Definição dos potes da Copa do Mundo Feminina de 2027 marca nova etapa",
                      "Brasília receberá sete partidas; sorteio será realizado nesta quarta-feira (9)",
                      "A cerimônia acontece no Rio de Janeiro.")
        self.assertIsNone(u.extract(soup, "https://www.agenciabrasilia.df.gov.br/w/y", "Agência Brasília", QUARTA))

    def test_noticia_antiga_continua_fora(self):
        soup = pagina("Falta de água atinge Taguatinga no dia 9 de dezembro",
                      "Caesb fará manutenção no dia 9 de dezembro", "Reservatórios.", publicado="10/11/2026 às 10h00")
        self.assertIsNone(u.extract(soup, "https://www.agenciabrasilia.df.gov.br/w/z", "Agência Brasília", QUARTA))

    def test_evento_cancelado_continua_fora(self):
        soup = pagina("Interdição na Esplanada é cancelada",
                      "Bloqueio marcado para quarta-feira (9) foi cancelado pelo Detran", "x" * 40)
        self.assertIsNone(u.extract(soup, "https://www.agenciabrasilia.df.gov.br/w/c", "Agência Brasília", QUARTA))


LISTAGEM = """<html><body><main><h2>TODAS AS NOTÍCIAS</h2>
<div class="card"><a href="/w/brasil-que-acolhe"><h3>Brasil que acolhe: como tornar o turismo mais inclusivo para pessoas neurodivergentes</h3></a>
<span>08/12/2026 às 11h07 - Atualizado em 08/12/2026 às 11h07</span>
<p>Encontro online compartilha conhecimentos e práticas para qualificar o atendimento no setor turístico; transmissão será realizada nesta quarta-feira (9) via YouTube</p>
<a href="/w/brasil-que-acolhe">Ler mais...</a></div>
<div class="card"><a href="/w/energia-sobradinho"><h3>Quatro quadras de Sobradinho ficam sem energia nesta quarta-feira (9)</h3></a>
<span>08/12/2026 às 09h00 - Atualizado em 08/12/2026 às 09h00</span>
<p>Desligamento programado da Neoenergia vai das 9h às 15h para manutenção na rede</p>
<a href="/w/energia-sobradinho">Ler mais...</a></div>
<div class="card"><a href="/w/odonto"><h3>DF registra mais de 429 mil atendimentos odontológicos na rede pública de saúde</h3></a>
<span>08/12/2026 às 10h11 - Atualizado em 08/12/2026 às 10h33</span>
<p>Dados se referem ao período de abril a outubro deste ano</p>
<a href="/w/odonto">Ler mais...</a></div>
</main></body></html>"""


class CartoesAgenciaTest(unittest.TestCase):
    def test_le_titulo_data_e_linha_fina_da_listagem(self):
        soup = BeautifulSoup(LISTAGEM, "html.parser")
        achados = u.cartoes_agencia(soup, "https://www.agenciabrasilia.df.gov.br/noticias", QUARTA)
        self.assertEqual(len(achados), 1)
        self.assertTrue(achados[0]["titulo"].startswith("Quatro quadras de Sobradinho"))
        self.assertEqual(achados[0]["url"], "https://www.agenciabrasilia.df.gov.br/w/energia-sobradinho")
        self.assertEqual(achados[0]["publicado"], "2026-12-08")


class TavilyTest(unittest.TestCase):
    def resposta(self, resultados):
        r = mock.Mock(status_code=200, text="")
        r.json.return_value = {"results": resultados}
        r.raise_for_status = mock.Mock()
        return r

    def test_sem_chave_nao_quebra(self):
        with mock.patch.dict(os.environ, {"TAVILY_API_KEY": ""}):
            itens, erros = u.buscar_tavily((QUARTA,))
        self.assertEqual(itens, [])
        self.assertTrue(erros)

    def test_aceita_so_dominio_oficial_com_data(self):
        oficial = {
            "url": "https://www.caesb.df.gov.br/w/interrupcao-ceilandia",
            "title": "Interrupção no abastecimento de água em Ceilândia - Agência Brasília",
            "published_date": "2026-12-07T15:00:00Z",
            "raw_content": "# Interrupção no abastecimento de água em Ceilândia\n"
                           "O abastecimento será interrompido nesta quarta-feira (9), das 8h às 17h, na QNM 5.\n"
                           "A Caesb recomenda economizar água.",
        }
        de_fora = dict(oficial, url="https://www.metropoles.com/df/agua")
        with mock.patch.dict(os.environ, {"TAVILY_API_KEY": "teste"}), \
             mock.patch.object(u.requests, "post", return_value=self.resposta([oficial, de_fora])) as post:
            itens, erros = u.buscar_tavily((QUARTA,))
        self.assertEqual(erros, [])
        self.assertEqual(len(itens), 1)
        self.assertEqual(itens[0]["fonte"], "Caesb")
        self.assertEqual(itens[0]["titulo"], "Interrupção no abastecimento de água em Ceilândia")
        self.assertIn("quarta-feira (9)", itens[0]["detalhe"])
        enviado = post.call_args.kwargs["json"]
        self.assertIn("df.gov.br", enviado["include_domains"])

    def test_intervalo_de_dias_e_data_solta_no_texto(self):
        neo = {
            "url": "https://www.neoenergia.com/web/brasilia/w/neoenergia-realiza-servicos-entre-os-dias-09-e-15-de-dezembro",
            "title": "Neoenergia realiza serviços de melhoria e de modernização na rede elétrica do DF entre os dias 09 e 15 de dezembro",
            "raw_content": "Menu Início Imprensa\n05/12/2026\n"
                           "A Neoenergia Brasília fará desligamentos programados entre os dias 09 e 15 de dezembro "
                           "em Ceilândia, Taguatinga e Sobradinho para manutenção da rede.\n"
                           "Consulte os horários por região no site da distribuidora.",
        }
        with mock.patch.dict(os.environ, {"TAVILY_API_KEY": "teste"}), \
             mock.patch.object(u.requests, "post", return_value=self.resposta([neo])):
            itens, _ = u.buscar_tavily((QUARTA,))
        self.assertEqual(len(itens), 1)
        self.assertEqual(itens[0]["fonte"], "Neoenergia Brasília")
        self.assertEqual(itens[0]["publicado"], "2026-12-05")

    def test_intervalo_que_nao_inclui_o_dia(self):
        self.assertFalse(u.date_match("desligamentos entre os dias 02 e 07 de dezembro", QUARTA))
        self.assertTrue(u.date_match("obras de 8 a 12 de dezembro", QUARTA))

    def test_pagina_antiga_sem_data_recente_fica_fora(self):
        velha = {
            "url": "https://www.agenciabrasilia.df.gov.br/w/quatro-regioes-sem-energia",
            "title": "Quatro regiões do Distrito Federal ficam sem energia nesta quarta-feira (9)",
            "raw_content": "Publicado 08/09/2025\nQuatro regiões ficam sem energia nesta quarta-feira (9).",
        }
        with mock.patch.dict(os.environ, {"TAVILY_API_KEY": "teste"}), \
             mock.patch.object(u.requests, "post", return_value=self.resposta([velha])):
            itens, _ = u.buscar_tavily((QUARTA,))
        self.assertEqual(itens, [])

    def test_falha_do_tavily_vira_aviso(self):
        with mock.patch.dict(os.environ, {"TAVILY_API_KEY": "teste"}), \
             mock.patch.object(u.requests, "post", side_effect=u.requests.ConnectionError()):
            itens, erros = u.buscar_tavily((QUARTA,))
        self.assertEqual(itens, [])
        self.assertTrue(all(e.startswith("Tavily") for e in erros))


if __name__ == "__main__":
    unittest.main()


class CronogramaNeoenergiaTest(unittest.TestCase):
    TEXTO = (Path(__file__).parent / "dados" / "neoenergia_08_14_dez_2026.txt").read_text(encoding="utf-8")

    def test_quinta_10_lista_regioes_e_horarios(self):
        p = u.cronograma_neoenergia(self.TEXTO, date(2026, 12, 10), "https://www.neoenergia.com/web/brasilia/w/x")
        self.assertEqual(p["titulo"], "Sem energia na quinta (10): Sobradinho II, Jardim Botânico e Planaltina")
        self.assertIn("Planaltina, 10h às 16h, DF-128, Fazenda Monjolo", p["detalhe"])
        self.assertEqual(p["fonte"], "Neoenergia Brasília")

    def test_mes_errado_no_cabecalho_ainda_acha_o_dia(self):
        p = u.cronograma_neoenergia(self.TEXTO, date(2026, 12, 11), "https://x")
        self.assertEqual(p["titulo"], "Sem energia na sexta (11): Sobradinho II")

    def test_dia_sem_desligamento_e_pagina_de_outro_ano(self):
        self.assertIsNone(u.cronograma_neoenergia(self.TEXTO, date(2026, 12, 12), "https://x"))
        self.assertIsNone(u.cronograma_neoenergia(self.TEXTO.replace("2026", "2025"), date(2026, 12, 10), "https://x"))

    def test_busca_tavily_usa_o_cronograma(self):
        res = mock.Mock(status_code=200, text="")
        res.json.return_value = {"results": [{
            "url": "https://www.neoenergia.com/web/brasilia/w/neoenergia-interrompe-energia-entre-os-dias-08-e-14-de-dezembro",
            "title": "Neoenergia interrompe energia para manutenção e modernização da rede elétrica do DF entre os dias 08 e 14 de dezembro",
            "raw_content": self.TEXTO}]}
        res.raise_for_status = mock.Mock()
        with mock.patch.dict(os.environ, {"TAVILY_API_KEY": "teste"}), \
             mock.patch.object(u.requests, "post", return_value=res):
            itens, _ = u.buscar_tavily((date(2026, 12, 10),))
        self.assertEqual(len(itens), 1)
        self.assertTrue(itens[0]["titulo"].startswith("Sem energia na quinta (10)"))


class ExtracaoDiretaNeoenergiaTest(unittest.TestCase):
    def test_endereco_da_semana_esta_entre_os_testados(self):
        urls = u.urls_cronograma_neoenergia(date(2026, 12, 10))
        self.assertTrue(any(x.endswith("entre-os-dias-08-e-14-de-dezembro") for x in urls))
        self.assertLessEqual(len(urls), 20)

    def test_extract_le_a_pagina_e_acha_o_dia(self):
        texto = CronogramaNeoenergiaTest.TEXTO
        res = mock.Mock(status_code=200, text="")
        res.json.return_value = {"results": [{"url": u.NEO_BASE + "08-e-14-de-dezembro", "raw_content": texto}]}
        res.raise_for_status = mock.Mock()
        with mock.patch.object(u.requests, "post", return_value=res) as post:
            itens, erros = u.extrair_cronograma_neoenergia((date(2026, 12, 10),), "teste")
        self.assertEqual(erros, [])
        self.assertEqual(len(itens), 1)
        self.assertIn("Sobradinho II", itens[0]["titulo"])
        self.assertEqual(post.call_args.args[0], "https://api.tavily.com/extract")
