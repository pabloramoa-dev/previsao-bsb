"""Testes da trava do monitor: risco real exige evidência, relógio e unidades."""
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from tools.alerta_14h import CONFIG, sinais, validar, por_hora

TZ=ZoneInfo("America/Sao_Paulo")

class Alertas14h(unittest.TestCase):
    def test_cobertura_regional(self):
        self.assertEqual(len(CONFIG["cidades"]),38)
        self.assertEqual(len({r[0] for r in CONFIG["cidades"]}),38)
        nomes = {r[0] for r in CONFIG["cidades"]}
        self.assertIn("26 de Setembro", nomes)
        self.assertIn("Ponte Alta", nomes)

    def test_chuva_e_rajadas(self):
        t=datetime(2026,11,20,15,tzinfo=TZ)
        linhas={t+timedelta(hours=i):{"precipitation":12 if i<3 else 0,
             "wind_gusts_10m":65 if i==0 else 10,
             "weather_code":3,"temperature_2m":26} for i in range(24)}
        eventos=sinais(linhas)
        self.assertTrue(any(e["tipo"]=="vento" for e in eventos))
        self.assertTrue(any(e["tipo"]=="chuva" and e["unidade"]=="mm em 3h" for e in eventos))
        self.assertFalse(any(e["tipo"]=="granizo" for e in eventos))

    def test_granizo_codigo_explicito(self):
        t=datetime(2026,11,20,15,tzinfo=TZ)
        base={"precipitation":0,"wind_gusts_10m":10,"weather_code":95,"temperature_2m":26}
        self.assertFalse(any(e["tipo"]=="granizo" for e in sinais({t:base})))
        self.assertTrue(any(e["tipo"]=="granizo" for e in sinais({t:dict(base,weather_code=96)})))

    def test_previsao_incompleta_bloqueia(self):
        agora=datetime(2026,11,20,14,tzinfo=TZ)
        p={"hourly":{"time":[],"precipitation":[],"wind_gusts_10m":[],
                       "weather_code":[],"temperature_2m":[]},
           "hourly_units":{"precipitation":"mm","wind_gusts_10m":"km/h"}}
        with self.assertRaises(ValueError):por_hora(p,agora)

    def test_relatorio_vencido_bloqueia(self):
        agora=datetime(2026,11,20,18,tzinfo=TZ)
        r={"emitido_em":(agora-timedelta(hours=3)).isoformat(),"publicar":True,
           "oficiais":{"completa":True},
           "eventos":[{"fim":(agora+timedelta(hours=1)).isoformat()}]}
        with self.assertRaises(ValueError):validar(r,agora)

    def test_sem_risco_bloqueia(self):
        agora=datetime(2026,11,20,18,tzinfo=TZ)
        r={"emitido_em":agora.isoformat(),"publicar":False,
           "oficiais":{"completa":True},"eventos":[]}
        with self.assertRaises(ValueError):validar(r,agora)


    def test_aviso_inmet_valido_publica_mesmo_sem_sinal_dos_modelos(self):
        from unittest.mock import patch
        from tools.alerta_14h import verificar
        agora = datetime(2026, 11, 23, 11, tzinfo=TZ)
        cidade = CONFIG["cidades"][0][0]
        aviso = {"id": "123456", "tipo": "temporal", "evento": "Tempestade",
                 "severidade": "Severe", "cidades": [cidade],
                 "inicio": (agora-timedelta(hours=1)).isoformat(),
                 "fim": (agora+timedelta(hours=8)).isoformat()}
        fonte = {"fontes": {"inmet": {"status": "ok", "dados": [aviso]},
                            "defesa_civil": {"status": "indisponivel"}},
                 "completa": True}
        horas = {agora+timedelta(hours=i): {
            "temperature_2m": 24, "precipitation": 0,
            "wind_gusts_10m": 10, "weather_code": 3}
            for i in range(1, 25)}
        with patch("tools.alerta_14h.fontes", return_value=fonte), \
             patch("tools.alerta_14h.fetch") as buscar, \
             patch("tools.alerta_14h.por_hora", return_value=horas):
            buscar.return_value.json.return_value = [{} for _ in CONFIG["cidades"]]
            relatorio = verificar(agora)
        self.assertTrue(relatorio["publicar"])
        self.assertEqual(relatorio["modo"], "aviso_oficial_inmet")
        self.assertEqual(relatorio["eventos"][0]["aviso_id"], "123456")
        validar(relatorio, agora)

    def test_aviso_inmet_vencido_nunca_autoriza_publicacao(self):
        from tools.alerta_14h import aviso_oficial_prioritario
        agora = datetime(2026, 11, 23, 11, tzinfo=TZ)
        aviso = {"id": "antigo", "tipo": "temporal",
                 "cidades": [CONFIG["cidades"][0][0]], "severidade": "Severe",
                 "inicio": (agora-timedelta(hours=8)).isoformat(),
                 "fim": (agora-timedelta(minutes=1)).isoformat()}
        self.assertIsNone(aviso_oficial_prioritario([aviso], agora))

    def test_abertura_plantao_sem_contador_numerico(self):
        from unittest.mock import patch
        from tools.alerta_14h_roteiro import batidas, ROTULOS
        from hyperframes.compor import cena_alerta
        for tipo, rotulo in ROTULOS.items():
            with self.subTest(tipo=tipo):
                rel = {"eventos": [{"tipo": tipo, "local": "Brasília"}],
                       "canal": "@tempobsb"}
                falas = ["Atenção, Brasília!", "Risco previsto.", "Orientações.", "Compartilhe."]
                with patch("tools.alerta_14h_roteiro.montar", return_value=(falas, "")):
                    beats = batidas(rel)
                abertura = beats[0]
                self.assertEqual(abertura["tipo"], "alerta")
                self.assertEqual(abertura["fala"], falas[0])
                self.assertEqual(abertura["dados"]["detalhe"], rotulo.upper())
                self.assertNotIn("numero", abertura["dados"])
                html = cena_alerta({"dur": 20}, {"id": "s0-alerta", "batidas": [0]}, beats)
                self.assertIn("ALERTA DO TEMPO", html)
                self.assertNotIn("nu-dig", html)
                self.assertNotIn("data-alvo", html)
                self.assertNotIn("0!", html)

    def test_defesa_civil_independente_sem_modelos(self):
        from unittest.mock import patch
        from tools.alerta_14h import verificar
        agora = datetime(2026, 11, 29, 11, tzinfo=TZ)
        aviso = {"id": "idap:teste", "fonte": "Defesa Civil", "tipo": "alagamento",
                 "evento": "Alagamento", "severidade": "Severe", "cidades": ["Ceilândia"],
                 "inicio": agora.isoformat(), "fim": (agora+timedelta(hours=4)).isoformat()}
        fonte = {"fontes": {"inmet": {"status": "indisponivel", "dados": []},
                            "defesa_civil": {"status": "ok", "dados": [aviso]}}, "completa": True}
        with patch("tools.alerta_14h.fontes", return_value=fonte), \
             patch("tools.alerta_14h._verificar_modelos", side_effect=ValueError("indisponível")):
            rel = verificar(agora)
        self.assertTrue(rel["publicar"])
        self.assertEqual(rel["modo"], "aviso_oficial_defesa_civil")
        self.assertEqual(rel["eventos"][0]["local"], "Ceilândia")
        self.assertEqual(rel["temperaturas_reais"], {})
        validar(rel, agora)


    def test_modelo_indisponivel_preserva_diagnostico_sem_publicar(self):
        from unittest.mock import patch
        import requests
        from tools.alerta_14h import verificar
        agora=datetime(2026,12,1,12,tzinfo=TZ)
        fontes={"fontes":{"inmet":{"status":"ok","dados":[]},"defesa_civil":{"status":"ok","dados":[]}},"completa":True}
        with patch("tools.alerta_14h.fontes",return_value=fontes), patch("tools.alerta_14h._verificar_modelos",side_effect=requests.ConnectionError("simulado")):
            rel=verificar(agora)
        self.assertFalse(rel["publicar"])
        self.assertEqual(rel["modo"],"consulta_inconclusiva")
        self.assertEqual(rel["oficiais"],fontes)
        self.assertEqual(rel["eventos"],[])

    def test_fetch_repite_http_503(self):
        from unittest.mock import patch, Mock
        import requests
        from tools.alerta_14h import fetch
        falha=Mock(status_code=503)
        falha.raise_for_status.side_effect=requests.HTTPError("503",response=falha)
        ok=Mock(url="https://api.open-meteo.com/v1/forecast")
        with patch("tools.alerta_14h.requests.get",side_effect=[falha,ok]) as get, patch("time.sleep"):
            self.assertIs(fetch(ok.url),ok)
        self.assertEqual(get.call_count,2)

if __name__=="__main__": unittest.main()
