"""Alerta regional diário, 11h BRT. ICON+GFS, INMET CAP, Defesa Civil; falha fechada.
Não confundir previsão de tempo severo com ocorrência confirmada.
"""
import json, math, os, re, unicodedata, xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import requests
from boletim import REGIOES
from politica_alertas import filtrar_oficiais as _pol_oficiais, filtrar_modelos as _pol_modelos

CONFIG = {"uf":"DF","label":"Distrito Federal","handle":"@tempobsb","municipio":"Brasília","defesa_civil":"https://www.ssp.df.gov.br/","cidades":[("Brasília",-15.7801,-47.9292)] + [ra for grupo in REGIOES.values() for ra in grupo]}
TZ = ZoneInfo("America/Sao_Paulo")
INMET = "https://apiprevmet3.inmet.gov.br/avisos/ativos"
IDAP = "https://idapfile.mdr.gov.br/idap/api/rss/cap"
FORECAST = "https://api.open-meteo.com/v1/forecast"
MODELOS = ("icon_seamless", "gfs_seamless")
HOURLY = ("precipitation", "wind_gusts_10m", "weather_code", "temperature_2m")
NS = {"c":"urn:oasis:names:tc:emergency:cap:1.2"}
PRIORIDADE = {"calor":3, "tornado":8, "deslizamento":7, "inundacao":6, "alagamento":6, "enxurrada":6, "ciclone":5, "granizo":4, "temporal":3, "chuva":2, "vento":1}
TIPOS = {"ONDA DE CALOR":"calor", "TEMPESTADE":"temporal", "CHUVAS INTENSAS":"chuva",
         "ACUMULADO DE CHUVA":"chuva", "VENDAVAL":"vento", "GRANIZO":"granizo", "CICLONE":"ciclone", "CICLONE EXTRATROPICAL":"ciclone", "CICLONE SUBTROPICAL":"ciclone", "CICLONE TROPICAL":"ciclone", "TORNADO":"tornado", "ALAGAMENTO":"alagamento", "INUNDAÇÃO":"inundacao", "INUNDACAO":"inundacao", "ENXURRADA":"enxurrada", "DESLIZAMENTO":"deslizamento"}

def normal(s):
    return "".join(c for c in unicodedata.normalize("NFD", s)
                   if not unicodedata.combining(c)).upper().strip()

def fetch(url, params=None):
    import time
    from urllib.parse import urlparse
    for tentativa in range(3):
        try:
            r = requests.get(url, params=params, timeout=(10, 25),
                             headers={"User-Agent":"PrevisaoTempoBrasil/2.0 (avisos meteorologicos publicos)"})
            r.raise_for_status()
            if urlparse(r.url).hostname != urlparse(url).hostname:
                raise RuntimeError("Redirecionamento para domínio inesperado")
            return r
        except requests.RequestException as exc:
            resposta = getattr(exc, "response", None)
            status = resposta.status_code if resposta is not None else None
            transitorio = isinstance(exc, (requests.Timeout, requests.ConnectionError)) or status in (408, 429, 500, 502, 503, 504)
            if not transitorio or tentativa == 2:
                raise
            espera = 2 ** (tentativa + 1)
            if status == 429:
                try: espera = max(espera, min(30, int(resposta.headers.get("Retry-After", "0"))))
                except ValueError: pass
            time.sleep(espera)


def ler_cap(content, agora):
    root=ET.fromstring(content)
    def f(k): return root.findtext("c:"+k,"",NS)
    if f("status")!="Actual" or f("msgType") not in ("Alert","Update") or f("scope")!="Public":
        return []
    if not f("sender").lower().endswith("@inmet.gov.br"):
        return []
    sent=datetime.fromisoformat(f("sent"))
    if sent.tzinfo is None or sent>agora+timedelta(minutes=5):
        return []
    avisos=[]
    for info in root.findall("c:info",NS):
        def v(k): return info.findtext("c:"+k,"",NS)
        if v("language") not in ("pt-BR","pt"): continue
        inicio=datetime.fromisoformat(v("onset") or v("effective"))
        fim=datetime.fromisoformat(v("expires"))
        if inicio.tzinfo is None or fim.tzinfo is None or fim<=agora or inicio>=fim: continue
        if inicio>agora+timedelta(hours=24): continue
        params={p.findtext("c:valueName","",NS):p.findtext("c:value","",NS)
                for p in info.findall("c:parameter",NS)}
        # Preservar todos os municípios oficiais da UF, não apenas a amostra de previsão.
        municipios_oficiais = next((valor for chave, valor in params.items()
                                     if normal(chave) == "MUNICIPIOS"), "")
        locais = re.findall(
            r"(?:^|,)\s*([^,]+?)\s+-\s+"+CONFIG["uf"]+r"\s+\(\d{7}\)",
            municipios_oficiais)
        tipo=TIPOS.get(normal(v("event")))
        if not tipo: continue
        municipios = sorted({n.strip() for n in locais if n.strip()}, key=normal)
        if not municipios: continue
        url=v("web")
        if not url.startswith("https://avisos.inmet.gov.br/"): continue
        avisos.append({"id":f("identifier"),"fonte":"INMET","url":url,
                       "tipo":tipo,"evento":v("event"),"severidade":v("severity"),
                       "cidades":municipios,"inicio":inicio.isoformat(),
                       "fim":fim.isoformat(),"emitido_em":sent.isoformat(),
                       "descricao":v("description"),"instrucoes":v("instruction")})
    return avisos

def ler_idap(content, agora, municipios):
    """CAP oficial IDAP; só aceita localidades do DF identificadas por IBGE ou área textual explícita."""
    raiz=ET.fromstring(content)
    alertas=[raiz] if raiz.tag == "{"+NS["c"]+"}alert" else raiz.findall(".//c:alert",NS)
    if not alertas and raiz.tag.split("}")[-1] not in ("feed","rss"):
        raise ValueError("Resposta IDAP não reconhecida")
    saida=[]
    cancelados=set()
    for a in alertas:
        def f(k): return a.findtext("c:"+k,"",NS)
        if f("status")=="Actual" and f("msgType") in ("Cancel","Update"):
            cancelados.update(x.split(",")[1] for x in f("references").split() if len(x.split(","))==3)
    for a in alertas:
        def f(k): return a.findtext("c:"+k,"",NS)
        if f("status")!="Actual" or f("msgType") not in ("Alert","Update") or f("scope")!="Public":
            continue
        if not f("identifier") or f("identifier") in cancelados or not f("sender"): continue
        try: sent=datetime.fromisoformat(f("sent"))
        except ValueError: continue
        if sent.tzinfo is None or sent>agora+timedelta(minutes=5): continue
        for info in a.findall("c:info",NS):
            def v(k): return info.findtext("c:"+k,"",NS)
            if v("language") and not v("language").lower().startswith("pt"): continue
            evento=normal(v("event"))
            if not evento or re.search(r"\b(TESTE|SIMULADO|DEMONSTRACAO|EXERCICIO)\b",evento+" "+normal(v("headline"))): continue
            tipos=(("TORNADO","tornado"),("DESLIZAMENTO","deslizamento"),("MOVIMENTO DE MASSA","deslizamento"),
                   ("ENXURRADA","enxurrada"),("INUNDAC","inundacao"),("TRANSBORDAMENTO","inundacao"),
                   ("ALAGAMENTO","alagamento"),("CICLONE","ciclone"),("GRANIZO","granizo"),
                   ("TEMPESTADE","temporal"),("TEMPORAL","temporal"),("CHUVA","chuva"),
                   ("VENDAVAL","vento"),("VENTO","vento"))
            tipo=next((t for k,t in tipos if k in evento),None)
            if not tipo: continue
            try:
                inicio=datetime.fromisoformat(v("onset") or v("effective") or f("sent"))
                fim=datetime.fromisoformat(v("expires"))
            except ValueError: continue
            if not inicio.tzinfo or not fim.tzinfo or fim<=agora or inicio>=fim or inicio>agora+timedelta(hours=24): continue
            locais=set()
            for area in info.findall("c:area",NS):
                desc=area.findtext("c:areaDesc","",NS).strip()
                for geo in area.findall("c:geocode",NS):
                    chave=normal(geo.findtext("c:valueName","",NS))
                    cod=geo.findtext("c:value","",NS).strip()
                    if ("IBGE" in chave or "MUNICIP" in chave) and cod in municipios:
                        locais.add(municipios[cod])
                # Sem código, só aceitar municípios explicitamente acompanhados de DF/Distrito Federal.
                for parte in re.split(r"[;\n]",desc):
                    for nome in municipios.values():
                        if re.search(r"(?<!\w)"+re.escape(normal(nome))+r"\s*[-/,()]\s*(?:DF|DISTRITO FEDERAL)\b",normal(parte)):
                            locais.add(nome)
            # O DF tem uma única referência municipal no IBGE. Não transformar
            # um aviso geral em aviso específico para todas as RAs.
            for area in info.findall("c:area",NS):
                desc=normal(area.findtext("c:areaDesc","",NS))
                if desc in ("DF","DISTRITO FEDERAL","BRASILIA","BRASILIA - DF"):
                    locais.add("Distrito Federal" if desc in ("DF","DISTRITO FEDERAL") else "Brasília")
                if locais or re.search(r"\b(?:DF|DISTRITO FEDERAL)\b",desc):
                    for nome, _, _ in CONFIG["cidades"]:
                        if nome == "Brasília": continue
                        if re.search(r"(?<!\w)"+re.escape(normal(nome))+r"(?!\w)",desc):
                            locais.add(nome)
            if not locais: continue
            saida.append({"id":"idap:"+f("identifier"),"fonte":"Defesa Civil","url":"https://idap.mdr.gov.br/",
                "tipo":tipo,"evento":v("event"),"severidade":v("severity"),
                "cidades":sorted(locais,key=normal),"inicio":inicio.isoformat(),"fim":fim.isoformat(),
                "emitido_em":sent.isoformat(),"descricao":v("description"),"instrucoes":v("instruction")})
    return saida

def avisos_disponiveis(oficial):
    return [a for fonte in oficial["fontes"].values() if fonte.get("status","ok")=="ok" for a in fonte.get("dados",[])]

def modo_aviso(a):
    return "aviso_oficial_defesa_civil" if a.get("fonte")=="Defesa Civil" else "aviso_oficial_inmet"

def fontes(agora):
    out={}
    try:
        j=fetch(INMET).json()
        if not isinstance(j.get("hoje"),list) or not isinstance(j.get("futuro"),list):
            raise ValueError("Resposta INMET incompleta")
        ids=set()
        for a in j["hoje"]+j["futuro"]:
            area=a.get("municipios","")
            if re.search(r"\s-\s"+CONFIG["uf"]+r"\s+\(\d{7}\)",area):
                ids.add(str(a["id"]))
        avisos=[]
        for identifier in sorted(ids):
            if not identifier.isdigit(): raise ValueError("ID INMET invalido")
            avisos.extend(ler_cap(fetch(
                "https://apiprevmet3.inmet.gov.br/avisos/rss/"+identifier).content,agora))
        # Elimina avisos CAP repetidos na mesma consulta.
        uniq={(a["id"],a["tipo"],a["inicio"]):a for a in avisos}
        out["inmet"]={"status":"ok","url":INMET,"dados":list(uniq.values())}
    except Exception as exc:
        out["inmet"]={"status":"indisponivel","url":INMET,"erro":str(exc)[:200],"dados":[]}
    try:
        dados=ler_idap(fetch(IDAP).content,agora,{"5300108":"Brasília"})
        out["defesa_civil"]={"status":"ok","url":IDAP,"dados":dados}
    except Exception as exc:
        out["defesa_civil"]={"status":"indisponivel","url":IDAP,"erro":str(exc)[:200],"dados":[]}
    return {"fontes":out,"completa":any(f["status"]=="ok" for f in out.values()),
            "observacao":"CAP oficial vigente de Defesa Civil ou INMET valida o risco independentemente."}


def por_hora(payload,agora):
    h=payload["hourly"]
    u=payload["hourly_units"]
    if u["precipitation"]!="mm" or u["wind_gusts_10m"]!="km/h":
        raise ValueError("Unidades de previsao inesperadas")
    inicio=agora.replace(minute=0,second=0,microsecond=0)+timedelta(hours=1)
    arr={}
    for i,st in enumerate(h["time"]):
        t=datetime.fromisoformat(st).replace(tzinfo=TZ)
        if inicio<=t<inicio+timedelta(hours=24):
            row={k:h[k][i] for k in HOURLY}
            if any(v is None or not math.isfinite(float(v)) for v in row.values()):
                raise ValueError("Dados horarios incompletos")
            if any(float(row[k])<0 for k in HOURLY[:3]):
                raise ValueError("Dado meteorologico negativo")
            arr[t]=row
    if len(arr)!=24: raise ValueError("Previsao incompleta nas proximas 24h")
    return arr

def sinais(linhas):
    ev=[]
    for t, row in sorted(linhas.items()):
        def add(tipo,valor,unidade,horas=1):
            ev.append({"tipo":tipo,"inicio":t.isoformat(),
                       "fim":(t+timedelta(hours=horas)).isoformat(),
                       "valor":round(float(valor),1),"unidade":unidade,
                       "temperatura_c":round(float(row["temperature_2m"]),1)})
        code=int(row["weather_code"])
        if code in (95,96,99): add("temporal",code,"WMO")
        if code in (96,99): add("granizo",code,"WMO")
        if row["wind_gusts_10m"]>=60: add("vento",row["wind_gusts_10m"],"km/h")
        if row["precipitation"]>=20: add("chuva",row["precipitation"],"mm em 1h")
        for n,lim in ((3,30),(24,50)):
            win=[linhas.get(t+timedelta(hours=j)) for j in range(n)]
            if all(win) and sum(float(x["precipitation"]) for x in win)>=lim:
                add("chuva",sum(float(x["precipitation"]) for x in win),f"mm em {n}h",n)
    return ev

def aviso_oficial_prioritario(avisos, agora):
    """Escolhe CAP vigente de fonte oficial para cidades atendidas pelo canal."""
    candidatos = [
        a for a in avisos
        if a.get("tipo") in PRIORIDADE and a.get("cidades")
        and a.get("id") and a.get("inicio") and a.get("fim")
        and datetime.fromisoformat(a["fim"]) > agora
        and datetime.fromisoformat(a["inicio"]) <= agora + timedelta(hours=24)
    ]
    niveis = {"Extreme": 3, "Severe": 2, "Moderate": 1}
    candidatos.sort(key=lambda a: (
        -niveis.get(a.get("severidade"), 0),
        -PRIORIDADE[a["tipo"]], a["inicio"]))
    return candidatos[0] if candidatos else None


def verificar(agora=None):
    agora=agora or datetime.now(TZ)
    oficial=fontes(agora)
    avisos=[a for a in avisos_disponiveis(oficial) if a.get("tipo") in PRIORIDADE and a.get("cidades") and a.get("id") and a.get("inicio") and a.get("fim") and datetime.fromisoformat(a["fim"])>agora and datetime.fromisoformat(a["inicio"])<=agora+timedelta(hours=24)]
    avisos,_motivo_politica=_pol_oficiais(avisos,agora)
    aviso=aviso_oficial_prioritario(avisos,agora)
    if aviso:
        avisos=[aviso]+[a for a in avisos if a is not aviso]
        from tools.pico_df import estimar      # opcional: sem ele o alerta sai igual
        avisos=estimar(avisos,agora)
        return {"data":agora.date().isoformat(),"emitido_em":agora.isoformat(),
                "local":CONFIG["label"],"canal":CONFIG["handle"],"uf":CONFIG["uf"],
                "modelos":[],"url_modelos":FORECAST,"eventos":[{"tipo":a["tipo"],
                "local":a["cidades"][0],"inicio":a["inicio"],"fim":a["fim"],"aviso_id":a["id"]} for a in avisos],
                "modo":modo_aviso(aviso),"publicar":True,"temperaturas_reais":{},
                "avisos_oficiais_correspondentes":avisos,"oficiais":oficial,"cidades_consultadas":0}
    try:
        return _verificar_modelos(agora,oficial)
    except (requests.RequestException, ValueError, RuntimeError, KeyError) as exc:
        # A indisponibilidade de modelo não é ausência de risco; preserve o diagnóstico
        # das fontes oficiais e não invente dados nem publique um falso alerta.
        print("::warning::Consulta numérica inconclusiva: " + type(exc).__name__)
        return {"data":agora.date().isoformat(),"emitido_em":agora.isoformat(),
                "local":CONFIG["label"],"canal":CONFIG["handle"],"uf":CONFIG["uf"],
                "modelos":[],"url_modelos":FORECAST,"eventos":[],
                "modo":"consulta_inconclusiva","publicar":False,"temperaturas_reais":{},
                "avisos_oficiais_correspondentes":[],"oficiais":oficial,
                "cidades_consultadas":0,"erro_modelos":type(exc).__name__}


def _verificar_modelos(agora, oficial):
    def consultar_lote(model, cidades):
        params={"latitude":",".join(str(v[1]) for v in cidades),
                "longitude":",".join(str(v[2]) for v in cidades),
                "hourly":",".join(HOURLY),"models":model,
                "timezone":"America/Sao_Paulo","forecast_days":3,
                "wind_speed_unit":"kmh","precipitation_unit":"mm"}
        j=fetch(FORECAST,params).json()
        if isinstance(j,dict) and len(cidades)==1: j=[j]
        if not isinstance(j,list) or len(j)!=len(cidades):
            raise ValueError("Cobertura regional incompleta em "+model)
        return j
    respostas=[]
    cidades=CONFIG["cidades"]
    for model in MODELOS:
        # Lotes pequenos reduzem carga e evitam rejeição de consultas longas.
        dados=[]
        for i in range(0,len(cidades),8):
            dados.extend(consultar_lote(model,cidades[i:i+8]))
        respostas.append(dados)
    eventos=[]
    base_temperaturas={}
    for i,(nome,lat,lon) in enumerate(CONFIG["cidades"]):
        a,b=[por_hora(respostas[k][i],agora) for k in (0,1)]
        hoje=[float(v["temperature_2m"]) for t,v in a.items() if t.date()==agora.date()]
        if not hoje: hoje=[float(v["temperature_2m"]) for v in a.values()]
        chuva_hoje=sum(float(v["precipitation"]) for t,v in a.items() if t.date()==agora.date())
        base_temperaturas[nome]={"min":round(min(hoje)),"max":round(max(hoje)),
                               "chuva_mm":round(chuva_hoje,1),
                               "amostra_horaria_c":round(hoje[0],1)}
        aa,bb=sinais(a),sinais(b)
        for e in aa:
            pares=[f for f in bb if f["tipo"]==e["tipo"] and f["unidade"]==e["unidade"]
                   and max(e["inicio"],f["inicio"])<min(e["fim"],f["fim"])]
            if pares:
                f=max(pares,key=lambda x:x["valor"])
                eventos.append(dict(e,local=nome,modelos=list(MODELOS),
                                    valor=min(e["valor"],f["valor"]),evidencias=[e,f]))
    eventos.sort(key=lambda x:(-PRIORIDADE[x["tipo"]],-x["valor"],x["inicio"]))
    eventos=_pol_modelos(eventos,agora)
    modo="dois_modelos"
    avisos,_=_pol_oficiais(avisos_disponiveis(oficial),agora)
    correspondentes=[a for a in avisos if any(e["local"] in a["cidades"] and e["tipo"]==a["tipo"]
                  and max(e["inicio"],a["inicio"]) < min(e["fim"],a["fim"])
                  for e in eventos)]
    aviso = aviso_oficial_prioritario(avisos, agora)
    if aviso:
        # CAP oficial valida o risco por si: ICON/GFS nao precisam concordar.
        # Nao inventar milimetros nem rajadas do boletim meteorologico.
        eventos.insert(0, {
            "tipo": aviso["tipo"], "local": aviso["cidades"][0],
            "inicio": aviso["inicio"], "fim": aviso["fim"],
            "aviso_id": aviso["id"]})
        correspondentes = [aviso] + [a for a in correspondentes if a["id"] != aviso["id"]]
        modo = modo_aviso(aviso)
    return {"data":agora.date().isoformat(),"emitido_em":agora.isoformat(),
            "local":CONFIG["label"],"canal":CONFIG["handle"],"uf":CONFIG["uf"],
            "modelos":list(MODELOS),"url_modelos":FORECAST,"eventos":eventos,
            "modo":modo,"publicar":bool(eventos) and (bool(aviso) or oficial["fontes"]["inmet"]["status"]=="ok"),
            "temperaturas_reais":base_temperaturas,
            "avisos_oficiais_correspondentes":correspondentes,
            "oficiais":oficial,"cidades_consultadas":len(CONFIG["cidades"])}

def validar(r,agora=None):
    agora=agora or datetime.now(TZ)
    emitido=datetime.fromisoformat(r["emitido_em"])
    if not timedelta(0)<=agora-emitido<=timedelta(hours=2):
        raise ValueError("Consulta vencida")
    if not r["oficiais"]["completa"] or not r["publicar"] or not r["eventos"]:
        raise ValueError("Sem condicao segura de publicacao")
    if datetime.fromisoformat(r["eventos"][0]["fim"])<=agora:
        raise ValueError("Evento venceu")
    return r

def main():
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument("--saida",default="output/alertas/consulta.json")
    args=p.parse_args()
    saida=Path(args.saida)
    saida.parent.mkdir(parents=True,exist_ok=True)
    rel=verificar()
    saida.write_text(json.dumps(rel,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"publicar":rel["publicar"],"modo":rel["modo"],
                      "eventos":len(rel["eventos"]),
                      "avisos_inmet":len(rel["oficiais"]["fontes"]["inmet"]["dados"]),
                      "oficiais":{k:v["status"] for k,v in rel["oficiais"]["fontes"].items()}}))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"],"a") as f:
            f.write("publicar="+str(rel["publicar"]).lower()+"\n")
if __name__=="__main__": main()
