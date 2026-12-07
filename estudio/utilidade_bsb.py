"""Quadro diário: fontes públicas, data explícita, sem inventar pautas."""
import re, json, sys, subprocess, unicodedata
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup
from boletim import REGIOES

ROOT=Path(__file__).resolve().parents[1]
TZ=ZoneInfo("America/Sao_Paulo")
MESES="janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()
DIAS="segunda terça quarta quinta sexta sábado domingo".split()
FONTES=[
 ("Agência Brasília","https://www.agenciabrasilia.df.gov.br/noticias"),
 ("GDF","https://www.df.gov.br/"),
 ("Saúde DF","https://www.saude.df.gov.br/noticias"),
 ("Detran DF","https://www.detran.df.gov.br/"),
 ("DER DF","https://www.der.df.gov.br/"),
 ("Cultura DF","https://www.cultura.df.gov.br/"),
 ("Semob DF","https://www.semob.df.gov.br/"),
 ("Caesb","https://www.caesb.df.gov.br/"),
 ("Neoenergia Brasília","https://www.neoenergia.com/web/brasilia/home"),
 ("CCBB Brasília","https://ccbb.com.br/brasilia/"),
]
CATEGORIAS=[
 (10,r"interdi|bloque|desvio|trânsito|trafego|tráfego"),
 (10,r"desligamento|abastecimento|falta de (?:água|energia)|sem água"),
 (9,r"vacina|mutirão|atendimento|saúde|testagem"),
 (8,r"ônibus|metrô|transporte"),
 (7,r"vaga|emprego|inscri|curso|matrícula"),
 (6,r"evento|gratuit|feira|show|festival|lazer|esporte|adoção|castração"),
 (5,r"obra|serviço|benefício|programa"),
]
S=requests.Session()
S.headers["User-Agent"]="TempoBSB/1.0 (boletim de utilidade publica; https://www.instagram.com/tempobsb/)"
def norm(s):
    return " ".join(s.split())
def allowed(u):
    p=urlparse(u); h=p.hostname or ""
    return p.scheme=="https" and (h=="df.gov.br" or h.endswith(".df.gov.br") or h=="neoenergia.com" or h.endswith(".neoenergia.com") or h=="ccbb.com.br" or h=="www.ccbb.com.br")
def get(u):
    if not allowed(u): raise ValueError("fonte fora da lista")
    r=S.get(u,timeout=(8,15))
    r.raise_for_status()
    if not allowed(r.url): raise ValueError("redirecionamento externo")
    return BeautifulSoup(r.text,"html.parser"),r.url
def score(t):
    return max((n for n,p in CATEGORIAS if re.search(p,t,re.I)),default=0)
def date_match(t,d):
    mes=MESES[d.month-1]
    # Datas explícitas; não confundir uma notícia antiga com o dia-alvo.
    pat=rf"(?<!\d){d.day:02d}/{d.month:02d}(?:/{d.year})?(?![/\d])|(?<!\d){d.day}/{d.month}(?:/{d.year})?(?![/\d])|(?<!\d){d.day}\s+de\s+{mes}\b"
    return bool(re.search(pat,t,re.I) or re.search(rf"\b{DIAS[d.weekday()]}(?:-feira)?\s*\(\s*{d.day}\s*\)",t,re.I))
def extract(soup,url,fonte,alvo):
    h=soup.select_one("h1")
    if not h: return None
    titulo=norm(h.get_text(" ",strip=True))
    if not 15<=len(titulo)<=200 or not score(titulo): return None
    root=soup.select_one("article") or soup.select_one("main") or soup
    paras=[norm(p.get_text(" ",strip=True)) for p in root.select("p,li")]
    paras=[p for p in paras if 30<=len(p)<=700]
    # Exige publicação recente com data identificável, não apenas data do evento.
    text=norm(root.get_text(" ",strip=True))
    dates=re.findall(r"(?<!\d)(\d{2}/\d{2}/\d{4})\s*(?:às| - |Atualizado)",text[:3000],re.I)
    meta=soup.select_one('meta[property="article:published_time"]')
    pub=None
    if meta:
        try: pub=datetime.fromisoformat(meta.get("content","").replace("Z","+00:00")).date()
        except ValueError: pass
    if pub is None:
        for s in dates[:1]:
            try: pub=datetime.strptime(s,"%d/%m/%Y").date()
            except ValueError: pass
    if pub is None or not 0 <= (alvo-pub).days <= 10: return None
    # Exige data do serviço/evento, excluindo data de publicação e atualização.
    candidates=[p for p in [titulo]+paras if date_match(p,alvo) and not re.search(r"atualizado em|publicado em|publicação:",p,re.I)]
    if not candidates: return None
    valid=[p for p in candidates if not re.search(r"cancelad|suspens[oa]|adiad|encerrad[oa] no dia anterior",p,re.I)]
    if not valid: return None
    detalhe=next((p for p in valid if p!=titulo),titulo)
    # Use somente título oficial e frase curta comprovada; não recorte no meio.
    frases=re.split(r"(?<=[.!?])\s+",detalhe)
    detalhe=next((p for p in frases if date_match(p,alvo) and len(p)<=220), "")
    if detalhe==titulo: detalhe=""
    if not date_match(titulo,alvo) and not detalhe: return None
    return {"titulo":titulo,"detalhe":detalhe,"fonte":fonte,"url":url,"publicado":str(pub),"data":str(alvo),"score":score(titulo)}
def periodo_edicao(hoje):
    alvo=hoje+timedelta(days=1)
    dias=7 if hoje.weekday()==6 else 2 if hoje.weekday()==4 else 1
    return tuple(alvo+timedelta(days=i) for i in range(dias))

def coletar(alvo, fim=None):
    datas=tuple(alvo+timedelta(days=i) for i in range(((fim or alvo)-alvo).days+1))
    links={}; erros=[]
    fontes=list(FONTES)+[(n,"https://www."+h+".df.gov.br/") for n,h in [("Trabalho DF","trabalho"),("Educação DF","educacao"),("Esporte DF","esporte"),("Metrô DF","metro"),("Obras DF","so"),("Desenvolvimento Social DF","sedes")]]
    try:
        soup,base=get(FONTES[0][1])
        for a in soup.select("a[href]"):
            nome=norm(a.get_text(" ",strip=True))
            u=urljoin(base,a["href"])
            if re.search(r"\bRA\s+[IVXLCDM]+\b",nome,re.I) and allowed(u):
                fontes.append((nome,u))
            elif re.fullmatch(r"Página\s+[2-6]",nome,re.I) and allowed(u):
                fontes.append(("Agência Brasília",u))
    except Exception as e: erros.append("Diretório RA: "+type(e).__name__)
    def listar(fonte_url):
        fonte,url=fonte_url
        encontrados=[]
        try:
            soup,base=get(url)
            for a in soup.select("a[href]"):
                u=urljoin(base,a["href"]).split("#")[0]
                txt=norm(a.get_text(" ",strip=True))
                if allowed(u) and 18<=len(txt)<=220 and score(txt) and u!=base:
                    if "/w/" in urlparse(u).path: u=u.split("?")[0]
                    encontrados.append((u,fonte,txt))
        except Exception as e: return [],fonte+": "+type(e).__name__
        return encontrados,None
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=8) as ex:
        for encontrados,erro in ex.map(listar,fontes):
            if erro: erros.append(erro)
            for u,fonte,txt in encontrados: links.setdefault(u,(fonte,txt))
    print("Fontes indisponíveis:",erros,"Candidatos:",len(links),flush=True)
    # Distribui a consulta entre fontes, priorizando avisos de maior impacto.
    por_fonte={}
    for u,(f,t) in links.items(): por_fonte.setdefault(f,[]).append((u,t))
    items=[]
    from concurrent.futures import ThreadPoolExecutor
    tarefas=[(u,f) for f,ls in por_fonte.items() for u,t in sorted(ls,key=lambda x:-score(x[1]))[:(60 if f=="Agência Brasília" else 6)]]
    def read(item):
        u,f=item
        try:
            soup,base=get(u)
            return next((p for d in datas if (p:=extract(soup,base,f,d))),None)
        except Exception: return None
    with ThreadPoolExecutor(max_workers=8) as ex:
        for p in ex.map(read,tarefas):
            if p: items.append(p)
    out=[]; seen=set()
    for p in sorted(items,key=lambda x:-x["score"]):
        key=re.sub(r"\W+","",p["titulo"].lower())
        if key in seen: continue
        seen.add(key); out.append(p)
    if len(datas)>1:
        # Prioriza variedade de datas sem sacrificar os avisos mais importantes.
        por_dia={}
        for p in out: por_dia.setdefault(p["data"],p)
        escolhidos=sorted(por_dia.values(),key=lambda p:(-p["score"],p["data"]))[:5]
        urls={p["url"] for p in escolhidos}
        escolhidos+=( [p for p in out if p["url"] not in urls][:5-len(escolhidos)] )
        return sorted(escolhidos,key=lambda p:(p["data"],-p["score"])),erros
    return out[:5],erros
def main():
    from estudio import gerar_hf_bsb as g
    hoje=datetime.now(TZ).date()
    datas=periodo_edicao(hoje); alvo,fim=datas[0],datas[-1]
    semanal=hoje.weekday()==6
    titulo_edicao="AGENDA DA SEMANA" if semanal else "AGENDA DO FIM DE SEMANA" if len(datas)==2 else "BRASÍLIA EM 60 SEGUNDOS"
    periodo=f"{alvo:%d/%m} a {fim:%d/%m}" if len(datas)>1 else f"{alvo:%d/%m/%Y}"
    out=ROOT/"output"; out.mkdir(exist_ok=True)
    pautas,erros=coletar(alvo,fim)
    (out/"FONTES.json").write_text(json.dumps({"alvo":str(alvo),"fim":str(fim),"tipo":"semanal" if semanal else "fim_de_semana" if len(datas)==2 else "diario","pautas":pautas,"falhas_fontes":erros,"regioes_monitoradas":[x[0] for ls in REGIOES.values() for x in ls]},ensure_ascii=False,indent=2),encoding="utf-8")
    if not pautas:
        print("Sem avisos verificáveis para o período. Não publicar edição vazia.")
        return
    cidades=g.coletar(alvo,hoje,"noite")
    g.coletar=lambda *a:cidades
    original=g.compor
    def card(fala,titulo,detalhe=""):
        return {"fala":fala,"tipo":"alerta","dados":{"titulo":titulo,"detalhe":detalhe,"editorial":True}}
    if len(datas)>1:
        abertura=f"Já se programou para {'a semana' if semanal else 'o fim de semana'} em Brasília? Veja os destaques confirmados, de {alvo.day} de {MESES[alvo.month-1]} a {fim.day} de {MESES[fim.month-1]}."
    else:
        abertura="Vai sair de casa amanhã? Confira os avisos oficiais para "+DIAS[alvo.weekday()]+", dia "+str(alvo.day)+" de "+MESES[alvo.month-1]+"."
    beats=[card(abertura,titulo_edicao,periodo)]
    for p in pautas:
        d=datetime.fromisoformat(p["data"]).date()
        prefixo=f"{DIAS[d.weekday()].capitalize()}, dia {d.day}: " if len(datas)>1 else ""
        fala=prefixo+p["titulo"].rstrip(".")+". "+p["detalhe"]+" Fonte: "+p["fonte"]+"."
        beats.append(card(fala,p["titulo"],f"{d:%d/%m} — "+p["fonte"]))
    beats.append({"fala":f"Para amanhã, nas regiões monitoradas, previsão de {min(c['min'] for c in cidades)} a {max(c['max'] for c in cidades)} graus.","tipo":"resumo","dados":{"titulo":"TEMPO PARA AMANHÃ","cidades":cidades}})
    beats.append({"fala":"Siga o Tempo BSB e compartilhe com quem mora no Distrito Federal. Qual é a sua região? Comente para receber a previsão atualizada.","tipo":"cta","dados":{"chamada":"SIGA O TEMPO BSB","sub":"@tempobsb"}})
    def compor(p):
        for c in p["cenas"]:
            b=p["batidas"][c["batidas"][0]]
            if b["dados"].get("editorial"):
                c["tipo"]="frase"; b["tipo"]="frase"
                # Tela mostra título; legenda sincronizada continua com fala completa.
        p["hora"]="20:00"; p["data_ext"]=periodo if len(datas)>1 else DIAS[alvo.weekday()].upper()+", "+str(alvo.day)+" DE "+MESES[alvo.month-1].upper()
        p["data"]=str(alvo); p["dicas_praticas"]=["MET Norway (CC BY 4.0)"]
        html=original(p)
        return html.replace("PREVISÃO BSB","UTILIDADE BSB").replace(">PREVISÃO<",">AVISOS<")
    g.compor=compor
    split=max(2,(len(beats)+1)//2)
    for personagem,parte in [("bira",beats[:split]),("bia",beats[split:])]:
        g.batidas=lambda *a,parte=parte:parte
        sys.argv=["gerar_hf_bsb.py","--personagem",personagem,"--day-offset","1","--out",str(out/personagem/"REEL_BSB.mp4")]
        g.main()
    (out/"concat.txt").write_text("file 'bira/REEL_BSB.mp4'\nfile 'bia/REEL_BSB.mp4'\n")
    subprocess.run(["ffmpeg","-y","-v","error","-f","concat","-safe","0","-i",str(out/"concat.txt"),"-c:v","libx264","-preset","fast","-crf","21","-pix_fmt","yuv420p","-c:a","aac","-b:a","128k","-ar","48000","-movflags","+faststart",str(out/"BRASILIA_EM_60_SEGUNDOS.mp4")],check=True)
    legenda=f"{titulo_edicao.title()} | Brasília | {periodo}\n"+"\n".join(f"{i+1}. {datetime.fromisoformat(p['data']):%d/%m}: {p['titulo']} — {p['fonte']}\n{p['url']}" for i,p in enumerate(pautas))+"\nSiga @tempobsb e compartilhe. Qual é a sua região?\n#TempoBSB #Brasilia #DF"
    if len(legenda)>2200: raise RuntimeError("Legenda acima do limite; não publicar")
    (out/"LEGENDA.txt").write_text(legenda,encoding="utf-8")
if __name__=="__main__": main()
