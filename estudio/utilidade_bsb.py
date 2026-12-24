"""Quadro diário: fontes públicas, data explícita, sem inventar pautas."""
import os, re, json, sys, subprocess, unicodedata
from pathlib import Path
from datetime import date, datetime, timedelta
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
 ("Semob DF","https://www.semob.df.gov.br/"),
 ("Caesb","https://www.caesb.df.gov.br/"),
 ("Neoenergia Brasília","https://www.neoenergia.com/web/brasilia/home"),
]
# Só utilidade pública do dia a dia de quem vive e circula no DF (pedido do Pablo,
# 08/12/2026): energia, água, trânsito e transporte. Evento, curso, live etc. ficam fora.
CATEGORIAS=[
 (10,r"interdi|bloquei|desvio|trânsito|tráfego|trafego|via (?:fechada|interditada)|faixa exclusiva|pista (?:fechada|interditada)|meia pista|retorno fechado"),
 (10,r"desligamento|falta de (?:água|energia|luz)|sem (?:água|energia|luz)|interrupç|interromp|abastecimento de água|rodízio de água|manutenção (?:na|da) rede|fornecimento de (?:água|energia)"),
 (8,r"ônibus|metrô|\bBRT\b|linhas? de ônibus|tarifa|passe livre|estacionamento|zona azul|transporte público|rodoviária"),
]
# Mesmo com palavra-chave, não é serviço de rua: conteúdo online, palestra, show...
NAO_UTILIDADE=r"youtube|\bonline\b|ao vivo|\blive\b|webinar|videoconfer|palestra|seminário|encontro virtual|transmissão será|\bshows?\b|festival|exposição|concurso|edital|licitação|audiência pública"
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
    if re.search(pat,t,re.I) or re.search(rf"\b{DIAS[d.weekday()]}(?:-feira)?\s*\(\s*{d.day}\s*\)",t,re.I):
        return True
    # Intervalos: "entre os dias 09 e 15 de dezembro", "de 9 a 15 de dezembro", "9 a 15/12".
    for a,b in re.findall(rf"(?<!\d)(\d{{1,2}})\s*(?:e|a|até|ao)\s*(\d{{1,2}})\s+de\s+{mes}\b",t,re.I):
        if int(a)<=d.day<=int(b): return True
    for a,b in re.findall(rf"(?<!\d)(\d{{1,2}})\s*(?:e|a|até|ao)\s*(\d{{1,2}})/0?{d.month}(?![\d])",t,re.I):
        if int(a)<=d.day<=int(b): return True
    return False
def extract(soup,url,fonte,alvo):
    h=soup.select_one("h1")
    if not h: return None
    titulo=norm(h.get_text(" ",strip=True))
    root=soup.select_one("article") or soup.select_one("main") or soup
    paras=[norm(p.get_text(" ",strip=True)) for p in root.select("p,li,h2")]
    text=norm(root.get_text(" ",strip=True))
    meta=soup.select_one('meta[property="article:published_time"]')
    return avaliar(titulo,paras,text,meta.get("content","") if meta else "",url,fonte,alvo)
def data_publicacao(iso,text,janela=3000,alvo=None):
    if iso:
        try: return datetime.fromisoformat(iso.strip().replace("Z","+00:00")).date()
        except ValueError:
            try: return datetime.strptime(iso.strip()[:25],"%a, %d %b %Y %H:%M:%S").date()
            except ValueError: pass
    for s in re.findall(r"(?<!\d)(\d{2}/\d{2}/\d{4})\s*(?:às| - |Atualizado)",text[:janela],re.I)[:1]:
        try: return datetime.strptime(s,"%d/%m/%Y").date()
        except ValueError: pass
    if alvo is None: return None
    # Texto do Tavily (sem HTML): usa a data dd/mm/aaaa mais recente que não seja
    # futura em relação ao dia-alvo — é a data de publicação/atualização da página.
    achadas=[]
    for s in re.findall(r"(?<!\d)(\d{1,2}/\d{1,2}/\d{4})(?![\d/])",text[:janela]):
        try: achadas.append(datetime.strptime(s,"%d/%m/%Y").date())
        except ValueError: pass
    for dd,mm,aa in re.findall(r"(?<!\d)(\d{1,2})\s+de\s+("+"|".join(MESES)+r")\s+de\s+(\d{4})",text[:janela],re.I):
        achadas.append(date(int(aa),MESES.index(mm.lower())+1,int(dd)))
    validas=[x for x in achadas if x<alvo]
    return max(validas) if validas else None
def avaliar(titulo,paras,text,pub_iso,url,fonte,alvo,janela=3000,motivo=None):
    titulo=norm(titulo)
    def fora(m):
        if motivo is not None: motivo.append(m)
        return None
    if not 15<=len(titulo)<=200: return fora("título")
    paras=[p for p in paras if 30<=len(p)<=700 and p!=titulo]
    # Palavra-chave no título OU no subtítulo/lide: muitas notícias de serviço
    # têm título genérico e o "o quê" aparece só na linha fina.
    lide=" ".join([p for p in paras if not re.search(r"\d{2}/\d{2}/\d{4}",p)][:2])
    nota=score(titulo) or score(lide)
    if not nota: return fora("sem palavra-chave")
    if re.search(NAO_UTILIDADE,titulo+" "+lide,re.I): return fora("não é serviço do dia a dia")
    # Exige publicação recente com data identificável, não apenas data do evento.
    pub=data_publicacao(pub_iso,text,janela,alvo if janela>3000 else None)
    if pub is None: return fora("sem data de publicação")
    if not 0 <= (alvo-pub).days <= 10: return fora("publicada em "+str(pub))
    # Exige data do serviço/evento, excluindo data de publicação e atualização.
    candidates=[p for p in [titulo]+paras if date_match(p,alvo) and not re.search(r"atualizado em|publicado em|publicação:",p,re.I)]
    if not candidates: return fora("não cita "+f"{alvo:%d/%m}")
    valid=[p for p in candidates if not re.search(r"cancelad|suspens[oa]|adiad|encerrad[oa] no dia anterior",p,re.I)]
    if not valid: return fora("cancelado/adiado")
    detalhe=next((p for p in valid if p!=titulo),titulo)
    # Use somente título oficial e frase curta comprovada; não recorte no meio.
    frases=re.split(r"(?<=[.!?;])\s+",detalhe)
    detalhe=next((p for p in frases if date_match(p,alvo) and len(p)<=220), "")
    if detalhe==titulo: detalhe=""
    if not date_match(titulo,alvo) and not detalhe: return fora("data sem frase curta")
    return {"titulo":titulo,"detalhe":detalhe,"fonte":fonte,"url":url,"publicado":str(pub),"data":str(alvo),"score":nota}
TAVILY_DOMINIOS=["df.gov.br","agenciabrasilia.df.gov.br","neoenergia.com"]
def nome_fonte(u):
    h=(urlparse(u).hostname or "").removeprefix("www.")
    mapa={"agenciabrasilia.df.gov.br":"Agência Brasília","saude.df.gov.br":"Saúde DF","detran.df.gov.br":"Detran DF","der.df.gov.br":"DER DF","cultura.df.gov.br":"Cultura DF","semob.df.gov.br":"Semob DF","caesb.df.gov.br":"Caesb","metro.df.gov.br":"Metrô DF","educacao.df.gov.br":"Educação DF","neoenergia.com":"Neoenergia Brasília","ccbb.com.br":"CCBB Brasília"}
    return mapa.get(h,"GDF")
def consultas_tavily(datas):
    a,b=datas[0],datas[-1]
    quando=f"{a.day} de {MESES[a.month-1]}" if a==b else f"de {a.day} de {MESES[a.month-1]} a {b.day} de {MESES[b.month-1]}"
    return [f"desligamento programado energia Neoenergia Brasília DF {quando} {a.year}",
            f"Caesb interrupção abastecimento de água DF {quando} {a.year}",
            f"interdição desvio trânsito Detran DER Brasília DF {quando} {a.year}",
            f"ônibus metrô alteração linhas horário DF {quando} {a.year}"]
CABECALHO_DIA=r"(?:segunda|terça|terca|quarta|quinta|sexta)-feira|sábado|sabado|domingo"
def regiao_titulo(r):
    return " ".join(w if w in ("de","do","da","dos","das") else w.capitalize() for w in r.lower().split()).replace(" Ii"," II").replace(" Iii"," III")
def cronograma_neoenergia(texto,alvo,url):
    """Lê o cronograma semanal da Neoenergia ('... entre os dias 08 e 14 de
    dezembro') e devolve a pauta do dia-alvo: regiões, horários e locais.
    Localiza o dia pelo dia da semana + número + ANO (a página de 2025 com o
    mesmo título aparece nas buscas; e a Neoenergia às vezes erra o mês)."""
    t=re.sub(r"[*#_>]+"," ",texto)
    t=re.sub(r"[ \t]+"," ",t)
    dia_sem=DIAS[alvo.weekday()]
    cab=re.compile(rf"\b{dia_sem}(?:-feira)?\s*,\s*0?{alvo.day}\s+de\s+[a-zç]+\s+de\s+{alvo.year}",re.I)
    m=cab.search(t)
    if not m: return None
    resto=t[m.end():]
    prox=re.search(rf"\b(?:{CABECALHO_DIA})\s*,\s*\d{{1,2}}\s+de\s+[a-zç]+\s+de\s+\d{{4}}",resto,re.I)
    secao=resto[:prox.start()] if prox else resto[:3000]
    if "Horário" not in secao: return None   # "Não há desligamentos previstos"
    itens=[]; regiao=None
    for tok in re.finditer(r"([A-ZÁÉÍÓÚÂÊÔÃÕÇ][A-ZÁÉÍÓÚÂÊÔÃÕÇ0-9 \-]{2,40}?)\s*\n?\s*Horário:|Horário:\s*([^\n]+?)\s*\n?\s*Local:\s*([^\n]+?)\s*(?:\n|Serviço:)",secao):
        if tok.group(1): regiao=tok.group(1).strip()
        if tok.group(2): itens.append((regiao or "DF",tok.group(2).strip().rstrip("."),tok.group(3).strip().rstrip(".")))
        elif tok.group(1):
            h=re.match(r"\s*([^\n]+?)\s*\n?\s*Local:\s*([^\n]+?)\s*(?:\n|Serviço:)",secao[tok.end():])
            if h: itens.append((regiao,h.group(1).strip().rstrip("."),h.group(2).strip().rstrip(".")))
    vistos=set(); itens=[x for x in itens if not (x in vistos or vistos.add(x))]
    if not itens: return None
    regioes=list(dict.fromkeys(regiao_titulo(r) for r,_,_ in itens))
    nomes=", ".join(regioes[:-1])+" e "+regioes[-1] if len(regioes)>1 else regioes[0]
    titulo=f"Sem energia na {dia_sem} ({alvo.day}): {nomes}"[:200]
    detalhe="; ".join(f"{regiao_titulo(r)}, {h}, {l}" for r,h,l in itens)
    if len(detalhe)>220: detalhe="; ".join(f"{regiao_titulo(r)}, {h}" for r,h,_ in itens)[:220]
    return {"titulo":titulo,"detalhe":detalhe+".","fonte":"Neoenergia Brasília","url":url,"publicado":"","data":str(alvo),"score":10,"via":"neoenergia"}
NEO_BASE="https://www.neoenergia.com/web/brasilia/w/neoenergia-interrompe-energia-para-manuten%C3%A7%C3%A3o-e-moderniza%C3%A7%C3%A3o-da-rede-el%C3%A9trica-do-df-entre-os-dias-"
def urls_cronograma_neoenergia(alvo):
    """Endereços prováveis do cronograma semanal que cobre o dia-alvo
    (padrão: ...entre-os-dias-08-e-14-de-dezembro). A busca do Tavily demora
    a indexar a semana nova; ler a página direto pelo endereço resolve."""
    from urllib.parse import quote
    urls=[]
    for ini in range(6,-1,-1):
        a=alvo-timedelta(days=ini)
        for dur in (6,5,7):
            b=a+timedelta(days=dur)
            if b<alvo or a.month!=b.month: continue
            urls.append(f"{NEO_BASE}{a.day:02d}-e-{b.day:02d}-de-{quote(MESES[b.month-1])}")
    return list(dict.fromkeys(urls))[:20]
def extrair_cronograma_neoenergia(datas,chave):
    urls=[]
    for d in datas: urls+= [u for u in urls_cronograma_neoenergia(d) if u not in urls]
    achados=[]; erros=[]
    for i in range(0,len(urls),20):
        try:
            r=requests.post("https://api.tavily.com/extract",json={"api_key":chave,"urls":urls[i:i+20],"extract_depth":"basic"},timeout=90)
            r.raise_for_status()
        except Exception as e:
            erros.append("Tavily extract: "+type(e).__name__); continue
        for x in r.json().get("results",[]):
            texto=x.get("raw_content") or ""
            for d in datas:
                c=cronograma_neoenergia(texto,d,x.get("url") or "")
                if c and c["url"] not in {a["url"]+a["data"] for a in achados}: achados.append(c)
    print("Cronograma Neoenergia (leitura direta):",len(urls),"endereços testados,",len(achados),"pautas",flush=True)
    return achados,erros
def buscar_tavily(datas):
    """Busca pelo Tavily (gratuito): os sites do GDF bloqueiam o servidor do
    GitHub, mas o Tavily lê de fora. Só domínios oficiais da lista."""
    chave=os.environ.get("TAVILY_API_KEY","").strip()
    if not chave: return [],["Tavily: sem TAVILY_API_KEY"]
    itens,erros=extrair_cronograma_neoenergia(datas,chave); vistos=set()
    ja={(i["fonte"],i["data"]) for i in itens}
    a=datas[0]
    consultas=[(f"Neoenergia interrompe energia manutenção rede elétrica do DF entre os dias {MESES[a.month-1]} {a.year}",["neoenergia.com"],"week")]
    consultas+=[(q,TAVILY_DOMINIOS,"month") for q in consultas_tavily(datas)]
    for q,dominios,janela_t in consultas:
        try:
            r=requests.post("https://api.tavily.com/search",json={"api_key":chave,"query":q,"max_results":10,
                "include_domains":dominios,"include_raw_content":True,"search_depth":"basic","country":"brazil","time_range":janela_t},timeout=60)
            if r.status_code==400 and "country" in r.text:
                r=requests.post("https://api.tavily.com/search",json={"api_key":chave,"query":q,"max_results":10,
                    "include_domains":dominios,"include_raw_content":True,"search_depth":"basic","time_range":janela_t},timeout=60)
            r.raise_for_status()
        except Exception as e:
            erros.append("Tavily: "+type(e).__name__); continue
        for x in r.json().get("results",[]):
            u=(x.get("url") or "").split("#")[0]
            if not allowed(u) or u in vistos: continue
            vistos.add(u)
            texto=x.get("raw_content") or x.get("content") or ""
            linhas=[norm(re.sub(r"[#*_>\[\]]+"," ",l)) for l in texto.splitlines()]
            titulo=norm(x.get("title") or "").split(" - Agência Brasília")[0].split(" | ")[0]
            if "neoenergia.com" in (urlparse(u).hostname or "") and re.search(r"entre os dias",titulo+" "+texto[:2000],re.I):
                achou=[c for d in datas if (c:=cronograma_neoenergia(texto,d,u))]
                if achou:
                    itens+=[c for c in achou if (c["fonte"],c["data"]) not in ja]; ja|={(c["fonte"],c["data"]) for c in achou}; continue
            motivos=[]
            for d in datas:
                p=avaliar(titulo,linhas,norm(texto),x.get("published_date") or "",u,nome_fonte(u),d,janela=200000,motivo=motivos)
                if p: p["via"]="tavily"; itens.append(p); break
            else:
                print("  Tavily descartou:",titulo[:90],"|",motivos[-1] if motivos else "?","|",u,flush=True)
    print("Tavily:",len(vistos),"páginas oficiais lidas,",len(itens),"pautas com data confirmada",flush=True)
    return itens,erros
def cartoes_agencia(soup,base,alvo):
    """Lê os cartões da listagem /noticias da Agência Brasília (título, data e
    linha fina já vêm na própria lista, que abre normalmente do GitHub)."""
    links={norm(a.get_text(" ",strip=True)):urljoin(base,a["href"]).split("#")[0] for a in soup.select("a[href]")}
    linhas=[norm(l) for l in soup.get_text("\n").splitlines()]
    linhas=[l for l in linhas if l]
    achados=[]
    for i,l in enumerate(linhas):
        if i==0 or not re.match(r"\d{2}/\d{2}/\d{4}\s+às",l): continue
        titulo=linhas[i-1]; sub=linhas[i+1] if i+1<len(linhas) and not linhas[i+1].lower().startswith("ler mais") else ""
        url=links.get(titulo) or next((u for t,u in links.items() if t.startswith(titulo[:60])),base)
        if "/w/" in urlparse(url).path: url=url.split("?")[0]  # tira ?redirect=/noticias da legenda
        if not allowed(url): continue
        p=avaliar(titulo,[sub] if sub else [],l+" "+sub,"",url,"Agência Brasília",alvo)
        if p: achados.append(p)
    return achados
def periodo_edicao(hoje):
    alvo=hoje+timedelta(days=1)
    dias=7 if hoje.weekday()==6 else 2 if hoje.weekday()==4 else 1
    return tuple(alvo+timedelta(days=i) for i in range(dias))

def coletar(alvo, fim=None):
    datas=tuple(alvo+timedelta(days=i) for i in range(((fim or alvo)-alvo).days+1))
    links={}; erros=[]
    fontes=list(FONTES)+[(n,"https://www."+h+".df.gov.br/") for n,h in [("Metrô DF","metro"),("Obras DF","so")]]
    cartoes=[]; listagens=[FONTES[0][1]]
    try:
        soup,base=get(FONTES[0][1])
        for d in datas: cartoes+=cartoes_agencia(soup,base,d)
        for a in soup.select("a[href]"):
            nome=norm(a.get_text(" ",strip=True))
            u=urljoin(base,a["href"])
            if re.search(r"\bRA\s+[IVXLCDM]+\b",nome,re.I) and allowed(u):
                fontes.append((nome,u))
            elif re.fullmatch(r"Página\s+[2-6]",nome,re.I) and allowed(u):
                fontes.append(("Agência Brasília",u)); listagens.append(u)
    except Exception as e: erros.append("Diretório RA: "+type(e).__name__)
    def listar(fonte_url):
        fonte,url=fonte_url
        encontrados=[]
        try:
            soup,base=get(url)
            if url in listagens[1:]:
                for d in datas: cartoes.extend(cartoes_agencia(soup,base,d))
            for a in soup.select("a[href]"):
                u=urljoin(base,a["href"]).split("#")[0]
                txt=norm(a.get_text(" ",strip=True))
                noticia_ab=fonte=="Agência Brasília" and "/w/" in urlparse(u).path
                if allowed(u) and 18<=len(txt)<=220 and (score(txt) or noticia_ab) and u!=base:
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
    falhas_leitura=[]
    def read(item):
        u,f=item
        try:
            soup,base=get(u)
            return next((p for d in datas if (p:=extract(soup,base,f,d))),None)
        except Exception as e:
            falhas_leitura.append(type(e).__name__); return None
    with ThreadPoolExecutor(max_workers=8) as ex:
        for p in ex.map(read,tarefas):
            if p: items.append(p)
    print("Leitura direta:",len(tarefas),"notícias abertas,",len(falhas_leitura),"com erro",sorted(set(falhas_leitura)),"->",len(items),"pautas",flush=True)
    print("Cartões da Agência Brasília:",len(cartoes),"pautas com data confirmada",flush=True)
    urls={p["url"] for p in items}
    items+=[p for p in cartoes if p["url"] not in urls]
    extra,erros_t=buscar_tavily(datas); erros+=erros_t
    urls={p["url"] for p in items}
    items+=[p for p in extra if p["url"] not in urls]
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
    for i,p in enumerate(pautas,1):
        print(f"PAUTA {i}: [{p['data']}] {p['titulo']} | {p['detalhe']} | {p['fonte']} | {p['url']}",flush=True)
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
    beats.append({"fala":"Siga o Tempo BSB e compartilhe com quem mora no Distrito Federal. Digite o nome da sua cidade aqui embaixo que eu te envio a previsão atualizada.","tipo":"cta","dados":{"chamada":"SIGA O TEMPO BSB","sub":"@tempobsb"}})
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
    print("LEGENDA:\n"+legenda,flush=True)
if __name__=="__main__": main()
