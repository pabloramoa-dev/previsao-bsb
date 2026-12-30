"""Estúdio BSB: MET Norway -> roteiro -> Kokoro -> HyperFrames original RJ -> MP4."""
import argparse
import json
import os
import re
import subprocess
import sys
import wave
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
HF=ROOT/"hyperframes"
sys.path.insert(0,str(HF))
sys.path.insert(0,str(ROOT))
from compor import APRESENTADOR, compor
from estudio.amplitude import gerar_cues
from boletim import indice_destaque, selecionar_localidades

MET_URL="https://api.met.no/weatherapi/locationforecast/2.0/complete"
MET_UA="PrevisaoBSB/1.0 (https://www.instagram.com/tempobsb/)"
FUSO=ZoneInfo("America/Sao_Paulo")

VOZES={"bira":("pm_alex:0.82+pm_santa:0.18",1.04,0.22),
       "bia":("pf_dora:0.85+af_heart:0.15",1.02,0.24)}
DIAS=("SEGUNDA","TERÇA","QUARTA","QUINTA","SEXTA","SÁBADO","DOMINGO")
MESES=("","JANEIRO","FEVEREIRO","MARÇO","ABRIL","MAIO","JUNHO","JULHO","AGOSTO","SETEMBRO","OUTUBRO","NOVEMBRO","DEZEMBRO")

def run(*args):
    subprocess.run(list(map(str,args)), check=True, cwd=ROOT)

def coletar(dia, data_publicacao, turno):
    """MET Norway locationforecast/complete (gratuita, CC BY 4.0, uso comercial
    permitido com crédito). Agrega as horas locais do dia pedido. A MET não
    fornece probabilidade de chuva nem rajadas para o Brasil: usamos umidade
    máxima e vento máximo (sustentado), sem inventar nenhum número."""
    resultado=[]
    for regiao,(nome,lat,lon) in selecionar_localidades(data_publicacao, turno):
        url=MET_URL+"?"+urlencode({"lat":round(lat,4),"lon":round(lon,4)})
        with urlopen(Request(url,headers={"User-Agent":MET_UA}),timeout=45) as resp:
            serie=json.load(resp)["properties"]["timeseries"]
        horas=[]
        for ponto in serie:
            quando=datetime.fromisoformat(ponto["time"].replace("Z","+00:00")).astimezone(FUSO)
            if quando.date()==dia and "next_1_hours" in ponto["data"]:
                horas.append(ponto["data"])
        if len(horas)<8:
            raise ValueError("Previsão horária incompleta para "+nome)
        det=[h["instant"]["details"] for h in horas]
        temps=[d.get("air_temperature") for d in det]
        if any(not isinstance(t,(int,float)) for t in temps):
            raise ValueError("Temperatura faltando para "+nome)
        a,b=min(temps),max(temps)
        if not -10<=a<=50 or not -10<=b<=50:
            raise ValueError("Temperatura inconsistente para "+nome)
        chuva=sum(h["next_1_hours"]["details"].get("precipitation_amount",0) for h in horas)
        # Boletim útil: hora local da maior chuva (>= 0,5 mm/h), para dizer QUANDO chove.
        pico_h=None
        melhor=0.0
        for ponto in serie:
            q=datetime.fromisoformat(ponto["time"].replace("Z","+00:00")).astimezone(FUSO)
            if q.date()==dia and "next_1_hours" in ponto["data"]:
                v=ponto["data"]["next_1_hours"]["details"].get("precipitation_amount",0) or 0
                if v>=0.5 and v>melhor:
                    melhor,pico_h=v,q.hour
        umidades = [d.get("relative_humidity") for d in det]
        validas = [u for u in umidades if isinstance(u, (int, float)) and not isinstance(u, bool) and 0 <= u <= 100]
        umid = max(validas) if validas else None
        umid_min = min(validas) if len(validas) == len(det) else None
        vento=max(d.get("wind_speed",0) for d in det)*3.6
        nuvens=sum(d.get("cloud_area_fraction",0) for d in det)/len(det)
        resultado.append({"nome":nome,"regiao":regiao,"min":round(a),
            "max":round(b),"chuva_mm":round(chuva,1),"umidade":round(umid) if umid is not None else None,
            "umidade_min":round(umid_min) if umid_min is not None else None,
            "vento_kmh":round(vento),"nuvens":round(nuvens),"horas":len(horas),
            "pico_chuva_h":pico_h,
            # MET complete (10/12/2026): sensação térmica e UV de céu claro
            "sensacao_max":(lambda xs: round(max(xs)) if xs else None)(
                [d.get("apparent_air_temperature") for d in det if isinstance(d.get("apparent_air_temperature"),(int,float))]),
            "uv_max":(lambda xs: round(max(xs),1) if xs else None)(
                [d.get("ultraviolet_index_clear_sky") for d in det if isinstance(d.get("ultraviolet_index_clear_sky"),(int,float))])})
    return resultado

def comparar_com_hoje_inmet(hoje, amanha):
    """Vídeo das 18h compara amanhã com hoje (10/12/2026).

    Às 18h a MET só tem as horas que faltam de hoje; a previsão oficial do INMET
    para Brasília (IBGE 5300108) traz o dia inteiro dos dois dias. Sem INMET,
    não compara (nada inventado)."""
    import re, unicodedata
    try:
        with urlopen(Request("https://apiprevmet3.inmet.gov.br/previsao/5300108",
                             headers={"User-Agent": MET_UA}), timeout=20) as resp:
            dados = json.load(resp)
    except Exception as exc:
        print("comparação com hoje indisponível (INMET):", repr(exc))
        return ""
    dias = dados.get("5300108") or {}
    def dia(d):
        bruto = dias.get(d.strftime("%d/%m/%Y")) or {}
        blocos = [bruto[p] for p in ("manha", "tarde", "noite") if isinstance(bruto.get(p), dict)] or (
            [bruto] if "resumo" in bruto else [])
        num = lambda b, k: int(float(b[k])) if str(b.get(k, "")).strip().lstrip("-").isdigit() else None
        maxs = [x for x in (num(b, "temp_max") for b in blocos) if x is not None]
        mins = [x for x in (num(b, "temp_min") for b in blocos) if x is not None]
        txt = " ".join(unicodedata.normalize("NFD", str(b.get("resumo", ""))).lower() for b in blocos)
        return (max(maxs) if maxs else None, min(mins) if mins else None,
                bool(re.search(r"chuv|pancad|trovoad", txt)))
    (hx, hn, hc), (ax, an, ac) = dia(hoje), dia(amanha)
    if hx is None or ax is None:
        return ""
    d = ax - hx
    if d >= 2:
        frase = f"Em relação a hoje, fica mais quente: a máxima sobe cerca de {d} graus."
    elif d <= -2:
        frase = f"Em relação a hoje, fica menos quente: a máxima cai cerca de {abs(d)} graus."
    else:
        frase = "A temperatura fica parecida com a de hoje."
    if hn is not None and an is not None and an - hn <= -3:
        frase += " A madrugada fica mais fria."
    if ac and not hc:
        frase += " E, diferente de hoje, amanhã tem chuva."
    elif hc and not ac:
        frase += " E a chuva de hoje dá uma trégua."
    return frase


def fmt_mm(v):
    # Decimal brasileiro: 31.7 -> "31,7"; 12.0 -> "12"
    s=f"{round(float(v),1):g}"
    return s.replace(".",",")


def gancho_info(locs, data, quando, *, ancora=None, canal=""):
    """Seleciona fatos por impacto; calendário só varia alternativas igualmente úteis."""
    from datetime import date
    from math import isfinite
    def v(c, *keys):
        return next((c[k] for k in keys if isinstance(c.get(k), (int, float))
                     and not isinstance(c[k], bool) and isfinite(c[k])), None)
    def nome(c):
        return c.get("name") or c.get("nome") or c.get("point")
    def fmt(x):
        return f"{x:g}".replace(".", ",")
    try:
        alvo = date.fromisoformat(str(data)[:10]).toordinal()
        noite = int(quando == "amanhã")
        slot = (alvo - noite) * 2 + noite + sum(map(ord, canal))
    except (TypeError, ValueError):
        slot = 0
    fatos = []
    def add(score, c, texto, numero, tema, sub):
        fatos.append((score, c is ancora, {"fala": texto, "numero": numero,
                      "tema": tema, "sub": sub, "local": nome(c)}))
    for c in locs:
        n = nome(c)
        if not n:
            continue
        mx, mn = v(c, "max_c", "max"), v(c, "min_c", "min")
        mm = v(c, "rain_mm", "chuva_mm")
        prob = v(c, "rain_probability_pct", "rain_pct", "prob_chuva")
        raj = v(c, "wind_gust_max_kmh", "gust_kmh", "wind_gust_kmh", "rajada_kmh")
        um = v(c, "relative_humidity_min", "humidity_min_pct", "relative_humidity_min_pct", "umidade_min")
        # Em SP, volume de chuva comum permanece no final; risco tem prioridade.
        if mm is not None and mm >= 50:
            add(95, c, f"{n}: até {fmt(mm)} milímetros de chuva {quando}.", f"{fmt(mm)} mm", "chuva", "GRANDE VOLUME DE CHUVA")
        if raj is not None and raj >= 60 and canal != "sp":
            add(90, c, f"{n}: rajadas de até {fmt(raj)} quilômetros por hora {quando}.", f"{fmt(raj)} km/h", "vento", "RAJADAS PREVISTAS")
        if mm is not None and 10 < mm < 50 and canal != "sp":
            add(78, c, f"{n}: previsão de {fmt(mm)} milímetros de chuva {quando}.", f"{fmt(mm)} mm", "chuva", "CHUVA PREVISTA")
        if prob is not None and 70 <= prob <= 100 and canal != "sp":
            add(70, c, f"{n}: {fmt(prob)} por cento de chance de chuva {quando}.", f"{fmt(prob)}%", "chuva", "CHANCE DE CHUVA")
        if um is not None and 0 <= um <= 30 and canal != "sp":
            add(80, c, f"{n}: umidade pode cair a {fmt(um)} por cento {quando}.", f"{fmt(um)}%", "umidade", "UMIDADE MÍNIMA")
        if mx is not None and mx >= 35:
            add(75, c, f"{n}: máxima de {round(mx)} graus {quando}.", f"{round(mx)}°", "calor", "CALOR PREVISTO")
        if mn is not None and mn <= 8:
            add(76, c, f"{n}: mínima de {round(mn)} graus {quando}.", f"{round(mn)}°", "frio", "MÍNIMA PREVISTA")
        if mx is not None and mn is not None and mx - mn >= 12:
            lo, hi = round(mn), round(mx)
            faixas = (
                f"{n}: de {lo} a {hi} graus {quando}.",
                f"{n}, espere {lo} a {hi} graus {quando}.",
                f"Planeje {quando}: {n}, de {lo} a {hi} graus.",
                f"{n}, mínima de {lo} e máxima de {hi} graus {quando}.",
                f"{quando.capitalize()}: {n}, entre {lo} e {hi} graus.",
                f"{n}: {hi} graus de máxima {quando}; mínima de {lo}.",
                f"Vai sair em {n}? {lo} a {hi} graus {quando}.",
                f"{n}, faixa de {lo} a {hi} graus {quando}.",
                f"{n}: {lo} graus de mínima, {hi} de máxima {quando}.",
                f"Antes de sair: {n}, {lo} a {hi} graus {quando}.",
                f"{n}, temperatura prevista {quando}: {lo} a {hi} graus.",
                f"{n}: diferença de {hi-lo} graus entre mínima e máxima {quando}.",
                f"Organize {quando}: {n}, {lo} a {hi} graus.",
                f"Confira {n}: de {lo} a {hi} graus {quando}.",
                f"{n}, máxima de {hi} graus e mínima de {lo} {quando}.",
                f"Para {quando}, {n}: {lo} a {hi} graus.",
                f"{n}: temperatura entre {lo} e {hi} graus {quando}.",
                f"{n}, de {lo} graus até {hi} {quando}.",
                f"Em {n}, {quando}: de {lo} a {hi} graus.",
                f"{n}, previsão de {lo} a {hi} graus {quando}.",
            )
            add(65, c, faixas[slot % len(faixas)], f"{hi}°", "temperatura", "MÁXIMA PREVISTA")
        if mx is not None:
            hi = round(mx)
            frases = (
                f"{n}: máxima de {hi} graus {quando}.",
                f"{n}, prepare-se para {hi} graus {quando}.",
                f"Vai sair em {n}? Máxima de {hi} graus {quando}.",
                f"{n}: até {hi} graus {quando}.",
                f"Planeje {quando}: {n}, máxima de {hi} graus.",
                f"{quando.capitalize()}, {n} pode chegar a {hi} graus.",
                f"{n}, previsão de até {hi} graus {quando}.",
                f"Antes de sair: {n}, {hi} graus de máxima {quando}.",
                f"{n}: a máxima chega a {hi} graus {quando}.",
                f"Quanto faz em {n} {quando}? Até {hi} graus.",
                f"{n}, máxima prevista {quando}: {hi} graus.",
                f"Em {n}, {quando}, máxima de {hi} graus.",
                f"{n}: prepare o dia para até {hi} graus {quando}.",
                f"Confira {n}: {hi} graus de máxima {quando}.",
                f"{n}, o termômetro pode chegar a {hi} graus {quando}.",
                f"{n}: temperatura máxima prevista de {hi} graus {quando}.",
                f"Para {quando}, {n}: máxima de {hi} graus.",
                f"{n}, até {hi} graus na previsão de {quando}.",
                f"{n}: o dia pode chegar a {hi} graus {quando}.",
                f"Organize {quando}: {n}, até {hi} graus.",
            )
            add(40, c, frases[slot % len(frases)], f"{round(mx)}°", "temperatura", "MÁXIMA PREVISTA")
    if not fatos:
        return {"fala": f"Confira a previsão {quando}.", "tema": "tempo", "numero": "", "sub": "", "local": ""}
    melhor = max(f[0] for f in fatos)
    empatados = [f for f in fatos if f[0] == melhor]
    preferidos = [f for f in empatados if f[1]]
    escolhido = (preferidos or empatados)[(slot // 3) % len(preferidos or empatados)][2]
    return escolhido


def gancho_rotativo(locs, data, quando, *, ancora=None, canal=""):
    return gancho_info(locs, data, quando, ancora=ancora, canal=canal)["fala"]


def engajamento_rotativo(data, quando, local="", canal=""):
    """Um pedido útil por edição, com rodízio independente do gancho."""
    from datetime import date, timedelta
    try:
        dia = date.fromisoformat(str(data)[:10])
    except (ValueError, TypeError):
        dia = date.today()
    noite = quando == "amanhã"
    # Retenção: um CTA contextual; preserva o pedido de compartilhamento noturno.
    if noite:
        return "Manda pra quem vai sair amanhã."

    pub = dia - timedelta(days=int(noite))
    slot = pub.toordinal() * 2 + int(noite) + sum(ord(ch) for ch in canal)
    familias = (
        ("Envie a previsão a quem vai sair.", "Compartilhe com quem mora na região.", "Manda pra quem precisa dessa previsão.", "Envie para quem vai viajar."),
        ("Qual sua cidade? Comente aqui.", "Como está o tempo aí? Comente.", "De qual bairro você nos acompanha?", "Qual cidade quer ver por aqui?"),
        ("Salve para consultar antes de sair.", "Guarde esta previsão para seu dia.", "Salve o boletim para planejar.", "Salve para conferir mais tarde."),
        ("Siga para acompanhar a previsão diária.", "Siga e acompanhe o tempo na região.", "Acompanhe o perfil para novos boletins.", "Siga para conferir a próxima previsão."),
    )
    if local and slot % len(familias) == 0:
        return (f"Envie a previsão para alguém de {local}.",
                f"Manda pra quem mora em {local} conferir a previsão.",
                f"Compartilhe com quem vai sair em {local}.",
                f"Envie para quem conhece alguém de {local}.")[(slot // len(familias)) % 4]
    return familias[slot % len(familias)][(slot // len(familias)) % 4]


def batidas(cidades,amanha,destaque_indice=0,data_previsao=None):
    quando="amanhã" if amanha else "hoje"
    destaque=cidades[destaque_indice]
    maior_chuva=max(cidades,key=lambda x:x["chuva_mm"])
    info = gancho_info(cidades, data_previsao, quando, ancora=destaque, canal="bsb")
    primeira = {"fala": info["fala"], "tipo": "gancho",
                "dados": {"numero": info["numero"], "sub": info["local"].upper(),
                          "titulo": info["sub"], "tema": info["tema"], "local": info["local"]}}
    # Acumulado previsto >= 50 mm: abertura obrigatória, antes das temperaturas.
    from math import isfinite
    fortes = sorted((c for c in cidades if isinstance(c.get("chuva_mm"), (int, float))
                     and not isinstance(c["chuva_mm"], bool) and isfinite(c["chuva_mm"])
                     and c["chuva_mm"] >= 50), key=lambda c: -c["chuva_mm"])
    if fortes:
        pico = fortes[0]
        nomes = ", ".join(c["nome"] for c in fortes[:3])
        if len(fortes) > 3:
            nomes += " e outras localidades"
        mm = fmt_mm(pico["chuva_mm"])
        primeira = {"fala": (f"Se você mora em {nomes}, preste atenção! Grande volume de chuva "
                            f"previsto {quando}: até {mm} milímetros no dia, com risco de alagamentos."),
                    "tipo": "gancho", "dados": {"numero": f"{mm} mm",
                    "sub": pico["nome"].upper(), "titulo": "GRANDE VOLUME DE CHUVA"}}
    # Narra todas as localidades na mesma ordem e com os mesmos dados do quadro.
    # A cena acompanha o áudio completo, dando tempo para conferir cada linha.
    hi=max(c["max"] for c in cidades)
    resumo=" ".join(
        f"{c['nome']}: mínima de {c['min']} graus e máxima de {c['max']} graus."
        for c in cidades
    )
    quadro={"fala":resumo,
       "tipo":"resumo","dados":{"titulo":"TEMPERATURAS NO DF","cidades":cidades}}
    arr=[primeira]
    NO={"Plano Piloto","Gama","Lago Sul","Lago Norte","Guará","Cruzeiro","Núcleo Bandeirante",
        "Riacho Fundo","Paranoá","Park Way","Sudoeste","Itapoã","Jardim Botânico","Varjão",
        "Sol Nascente","Recanto das Emas","Setor de Indústria"}
    def periodo(h):
        return "de madrugada" if h<6 else "pela manhã" if h<12 else "à tarde" if h<18 else "à noite"
    chuvosas=sorted([c for c in cidades if c["chuva_mm"]>=2],key=lambda c:-c["chuva_mm"])
    picos=sorted(c["pico_chuva_h"] for c in chuvosas if c.get("pico_chuva_h") is not None)
    if chuvosas and not fortes:
        NO={"Plano Piloto","Gama","Lago Sul","Lago Norte","Guará","Cruzeiro","Núcleo Bandeirante",
            "Riacho Fundo","Paranoá","Park Way","Sudoeste","Itapoã","Jardim Botânico","Varjão",
            "Sol Nascente","Recanto das Emas","Setor de Indústria"}
        partes=[]; ant=None
        for n in (c["nome"] for c in chuvosas[:3]):
            prep="no" if n in NO else "em"
            partes.append(n if prep==ant=="em" else f"{prep} {n}"); ant=prep
        onde=(partes[0] if len(partes)==1 else ", ".join(partes[:-1])+" e "+partes[-1])
        if picos and picos[-1]-picos[0]<=6:
            ini,fim=picos[0],min(picos[-1]+1,23)
            fala=f"{onde[0].upper()+onde[1:]}, a chuva é mais provável entre {ini} e {fim} horas."
            numero=f"{ini}h"; titulo="HORA DA CHUVA"
        else:
            fala=f"{onde[0].upper()+onde[1:]}, previsão de até {fmt_mm(maior_chuva['chuva_mm'])} milímetros de chuva."
            numero=f"{fmt_mm(maior_chuva['chuva_mm'])} mm"; titulo="CHUVA PREVISTA"
        if primeira.get("dados",{}).get("tema")=="chuva":
            primeira={**primeira,"fala":fala,"dados":{**primeira["dados"],"numero":numero,"titulo":titulo}}
            arr=[primeira]
        else:
            arr.append({"fala":fala,"tipo":"gancho","dados":{"numero":numero,"sub":chuvosas[0]["nome"].upper(),
                        "titulo":titulo,"tema":"chuva","local":chuvosas[0]["nome"]}})
    # Boletim útil: calor de verdade (sensação) e sol forte (UV), quando a MET traz
    sens=[c["sensacao_max"] for c in cidades if isinstance(c.get("sensacao_max"),(int,float))]
    uvs=[c["uv_max"] for c in cidades if isinstance(c.get("uv_max"),(int,float))]
    uv=max(uvs) if uvs else None
    if sens and max(sens)>=32 and max(sens)-hi>=3:
        quente=max(cidades,key=lambda c:c.get("sensacao_max") or -99)
        fala=f"Sensação de até {max(sens)} graus {'no' if quente['nome'] in NO else 'em'} {quente['nome']}."
        if uv is not None and uv>=8:
            fala+=" Índice ultravioleta "+("extremo." if uv>=11 else "muito alto.")
        arr.append({"fala":fala,"tipo":"gancho","dados":{"numero":f"{max(sens)}°","sub":quente["nome"].upper(),
                    "titulo":"SENSAÇÃO TÉRMICA","tema":"calor","local":quente["nome"]}})
    arr.append(quadro)
    dicas=[]
    if hi>=32 or (sens and max(sens)>=32): dicas.append("beba água")
    if uv is not None and uv>=8: dicas.append("use protetor")
    umin=[c["umidade_min"] for c in cidades if isinstance(c.get("umidade_min"),(int,float))]
    if umin and min(umin)<=30: dicas.append("evite exercício no meio da tarde")
    if chuvosas:
        dicas.append("leve guarda-chuva se for sair "+periodo(picos[0]) if picos else "leve guarda-chuva")
    if dicas:
        dicas=list(dict.fromkeys(d for d in dicas if not (d=="beba água" and any("hidrate" in x for x in dicas))))
        fala=(dicas[0] if len(dicas)==1 else ", ".join(dicas[:-1])+" e "+dicas[-1])+"."
        arr.append({"fala":fala[0].upper()+fala[1:],"tipo":"frase","dados":{}})
    arr.append({"fala":"Digite o nome da sua cidade aqui embaixo que eu te envio a previsão atualizada.",
                "tipo":"cta","dados":{"chamada":"DIGITE SUA CIDADE","sub":"@tempobsb"}})
    return arr

def palavras(text,ini,fim):
    tokens=text.split()
    pesos=[max(1,len(re.findall("[aeiouáéíóúãõâêô]",w.lower()))) for w in tokens]
    total=sum(pesos) or 1
    t=ini
    out=[]
    for w,peso in zip(tokens,pesos):
        end=min(fim,t+(fim-ini)*peso/total)
        out.append({"w":w,"s":round(t,3),"e":round(end,3)})
        t=end
    return out

def audio_cama(dur,sr,path):
    n=int(dur*sr)
    x=np.zeros(n,dtype=np.float32)
    for freq in (146.83,220,329.63):
        t=np.arange(n,dtype=np.float32)/sr
        x+=0.016*np.sin(2*np.pi*freq*t)
    x[:min(12000,n)]*=np.linspace(0,1,min(12000,n))
    x[-min(14000,n):]*=np.linspace(1,0,min(14000,n))
    with wave.open(str(path),"wb") as w:
        w.setnchannels(2);w.setsampwidth(2);w.setframerate(sr)
        stereo=np.stack((x,x),axis=1)
        w.writeframes((stereo*32767).astype(np.int16).tobytes())

def aviso_de_amanha(dia):
    """Aviso do INMET já consultado (alerta_amanha.py). Sem arquivo ou com erro: Reel normal."""
    try:
        dados=json.loads((ROOT/"output"/"alerta_amanha.json").read_text(encoding="utf-8")).get("alerta_amanha") or {}
        if dados.get("data")!=str(dia):
            return None
        from tools.pico_df import estimar
        dados["graves"]=estimar(dados.get("graves") or [],datetime.now(FUSO),dia)
        return {"forecast":{"tomorrow":{"date":str(dia)}},"alerta_amanha":dados}
    except Exception as exc:
        print("[alerta_amanha] Reel sem o bloco de alerta:",repr(exc))
        return None

def abrir_com_aviso(beats,aviso):
    """Reel das 18h: abre com o aviso do INMET para amanhã, se houver."""
    if not aviso:
        return beats
    try:
        from alerta_completo import abrir_noite
        copia=[dict(b,dados=dict(b.get("dados") or {})) for b in beats]
        # O que sai antes se o vídeo passar de 60 s (limite do Story); a abertura fica.
        for i,b in enumerate(copia):
            if b["tipo"] not in ("resumo","cta"):
                b["dados"]["ordem_corte"]=5 if i==0 else 1 if b["tipo"]=="frase" else 3
        return abrir_noite(copia,aviso)
    except Exception as exc:
        print("[alerta_amanha] bloco não aplicado:",repr(exc))
        return beats

def sem_cidades_na_chuva(beats):
    """A hora da chuva vale para o DF; as cidades são faladas só no quadro (a legenda segue completa)."""
    import re
    regra=re.compile(r"^(?:Em|No) [^.:]+?, (?=a chuva é mais provável entre|previsão de até [\d.,]+ milímetros de chuva)")
    return [dict(b,fala=regra.sub("No Distrito Federal, ",b["fala"])) for b in beats]

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--personagem",choices=VOZES,default="bira")
    ap.add_argument("--day-offset",choices=[0,1],type=int,default=0)
    ap.add_argument("--out",default="output/REEL_BSB.mp4")
    ap.add_argument("--so-html",action="store_true")
    ap.add_argument("--alerta",action="store_true",help="Plantão sem exigir dados de temperatura")
    args=ap.parse_args()
    if APRESENTADOR.get("bia", {}).get("nome") != "BIA":
        raise RuntimeError("O nome visual da apresentadora deve ser somente BIA")
    hoje=datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    dia=hoje+timedelta(days=args.day_offset)
    turno='manha' if args.personagem=='bira' else 'noite'
    cidades=coletar(dia,hoje,turno)
    abertura=indice_destaque(hoje,turno,len(cidades))
    beats=batidas(cidades,args.day_offset==1,abertura,dia.isoformat())
    if args.day_offset==1 and not args.alerta:
        comp=comparar_com_hoje_inmet(hoje,dia)
        if comp:
            beats[0]["fala"]=beats[0]["fala"]+" "+comp
    if args.alerta:
        pass  # CTA curto já está no roteiro (10/12/2026)
        beats[-1]["legenda"] = beats[-1]["fala"]
        beats[-1]["dados"]["chamada"] = "COMENTE SUA CIDADE"
    originais=beats           # a legenda e o rodízio continuam com o roteiro da previsão
    aviso=aviso_de_amanha(dia) if args.day_offset==1 and not args.alerta else None
    beats=abrir_com_aviso(beats,aviso)
    com_aviso=len(beats)>len(originais)
    if not args.alerta:            # cada cidade falada uma vez; quadro logo após a abertura
        from direto_ao_quadro import direto
        beats=direto(sem_cidades_na_chuva(beats))
        # O alerta que abriu as 18h aconteceu? Diz logo depois do quadro (previsto_confirmado.py).
        import previsto_confirmado as pc
        confirmacao=pc.tentar(turno)
        beats=pc.inserir(beats,confirmacao)
        for b in beats:            # nesta arte, `sub` é o lugar e `titulo` o rótulo
            if b.get("dados",{}).get("previsto_confirmado") and b["dados"].get("local"):
                b["dados"]["sub"]=b["dados"]["local"]
        registro_previsto=pc.no_registro({},beats,aviso,confirmacao)
    output=Path(args.out).resolve()
    output.parent.mkdir(parents=True,exist_ok=True)
    assets=HF/"assets"/"audio"
    assets.mkdir(parents=True,exist_ok=True)
    work=output.parent/"work_bsb"
    work.mkdir(parents=True,exist_ok=True)
    roteiro=work/"roteiro.txt"
    voz,speed,gap=VOZES[args.personagem]
    raw=work/"raw.wav"
    seg_file=work/"segs.json"
    def narrar(beats):
        roteiro.write_text("\n".join(x["fala"] for x in beats),encoding="utf-8")
        run(sys.executable,ROOT/"estudio"/"kokoro.py",roteiro,
           "--voz",voz,"--speed",str(speed),"--gap",str(gap),
           "--out",raw,"--seg-json",seg_file)
        return json.loads(seg_file.read_text(encoding="utf-8"))
    segs=narrar(beats)
    if com_aviso:      # com aviso: o mesmo vídeo vai para o Story, até 60 s
        from alerta_completo import caber_no_story
        for _ in range(3):             # corta, narra e mede de novo
            beats,mudou=caber_no_story(beats,[s["fim"]-s["ini"] for s in segs])
            if not mudou: break
            print(f"[alerta_amanha] roteiro ajustado para o Story: {len(beats)} batidas")
            segs=narrar(beats)
    audio=assets/"narracao.wav"
    run("ffmpeg","-y","-v","error","-i",raw,"-af",
        "highpass=f=80,acompressor=threshold=-18dB:ratio=2:attack=8:release=180,volume=1.1",
        "-ar","44100","-ac","1",audio)
    with wave.open(str(audio),"rb") as w:
        sr=w.getframerate()
        samples=np.frombuffer(w.readframes(w.getnframes()),dtype=np.int16).astype(np.float32)/32768
    dur=round(segs[-1]["fim"]+0.8,2)
    npad=max(0,int(dur*sr)-len(samples))
    samples=np.pad(samples,(0,npad))
    cues=gerar_cues(samples,sr,fps=30)
    cenas=[]
    tipos={"gancho":"numero","resumo":"quadro","alerta":"alerta","cta":"cta","frase":"frase","nenhum":"frase"}
    cuts=[]
    all_words=[]
    for i,(beat,seg) in enumerate(zip(beats,segs)):
        beat["legenda"]=beat["fala"]
        beat["ini"]=seg["ini"]
        beat["fim"]=seg["fim"]
        all_words.extend([dict(w,b=i) for w in palavras(beat["fala"],seg["ini"],seg["fim"])])
        cenas.append({"id":f"s{i}-{tipos[beat['tipo']]}","tipo":tipos[beat["tipo"]],
                      "ini":beat["ini"],"batidas":[i]})
        if i:cuts.append(max(.1,beat["ini"]-.18))
    data_ext=f"{DIAS[hoje.weekday()]}, {hoje.day} DE {MESES[hoje.month]}"
    if args.alerta:
        ceu = "nublado"
    else:
        clima=max(cidades,key=lambda x:x["chuva_mm"])
        nuvens = [c["nuvens"] for c in cidades if isinstance(c.get("nuvens"), (int,float))]
        ceu = "chuva" if clima["chuva_mm"] >= 2 else ("nublado" if not nuvens or sum(nuvens)/len(nuvens) >= 60 else "sol")
    pacote={"dur":dur,"personagem":args.personagem,"formato":"amanha_no_rio" if args.day_offset else "rio_antes_de_sair",
        "data":str(hoje),"data_ext":data_ext,"data_previsao":str(dia),"hora":"18:00" if args.day_offset else "06:00",
        "ceu":ceu,"alerta":args.alerta,"cidades":cidades,"batidas":beats,"cenas":cenas,"cortes":cuts,
        "rodizio":{"data_publicacao":str(hoje),"turno":turno,
                  "localidade_abertura":originais[0]["dados"].get("local") or cidades[abertura]["nome"],
                  "localidades":[c["nome"] for c in cidades]},
        "transicoes":["whip-pan"]*len(cuts),"palavras":all_words,
        "boca":[[q["start"],q["value"]] for q in cues],"direcao":[],
        "dicas_praticas":["Previsão por região administrativa","Fonte: MET Norway (CC BY 4.0)"]}
    if not args.alerta: pacote["registro_previsto"]=registro_previsto
    (work/"pacote.json").write_text(json.dumps(pacote,ensure_ascii=False,indent=2),encoding="utf-8")
    (HF/"index.html").write_text(compor(pacote),encoding="utf-8")
    if not args.alerta:
        legenda=(
        f"{originais[0]['fala']}\nPrevisão {'de amanhã' if args.day_offset else 'de hoje'} no DF • {dia:%d/%m/%Y}\n"+
        "\n".join(f"{c['nome']}: {c['min']}° a {c['max']}°" for c in cidades)+
        "".join("\n"+b["fala"] for b in originais[1:-1] if b["tipo"] in ("gancho","frase"))+
        "\n\nDigite o nome da sua cidade aqui embaixo que eu te envio a previsão atualizada.\nDados: MET Norway (CC BY 4.0). Não substitui alertas da Defesa Civil.\n#TempoBSB #Brasilia #DF")
        try:   # bloco do aviso no topo da legenda das 18h
            from alerta_completo import legenda_noite
            legenda=legenda_noite(legenda,aviso)
        except Exception as exc:
            print("[alerta_amanha] legenda sem o bloco de alerta:",repr(exc))
        legenda=pc.na_legenda(legenda)
        (output.parent/"LEGENDA.txt").write_text(legenda,encoding="utf-8")
    if args.so_html:
        print("HTML HyperFrames produzido:",HF/"index.html")
        return
    cli=ROOT/"video"/"node_modules"/"hyperframes"/"bin"/"hyperframes.mjs"
    if not cli.is_file():raise FileNotFoundError("Execute npm ci --prefix video antes")
    env=dict(os.environ,HYPERFRAMES_NO_TELEMETRY="1",DO_NOT_TRACK="1")
    def node(*cmd):
        subprocess.run(["node",str(cli),*map(str,cmd)],check=True,cwd=HF,env=env)
    node("lint",HF)
    # Braços de Bia/Bira: auditoria quadro a quadro (só bloqueia com PREVISAO_ANATOMIA_ESTRITA=1)
    subprocess.run(["node",str(ROOT/"video"/"validate-anatomy.mjs"),str(HF)],check=True,cwd=HF,env=env)
    node("render",HF,"--output",output,"--quality","standard","--workers","2")
    run("ffprobe","-v","error","-show_entries","stream=codec_name,width,height",
        "-of","default=noprint_wrappers=1",output)
    if output.stat().st_size < 100000:raise RuntimeError("MP4 pequeno demais")
    primeira_fim = cuts[0] if cuts else dur
    capa_s = min(0.55, max(0.1, primeira_fim * 0.45))
    if cenas[0]["tipo"]=="alerta" and not args.alerta and primeira_fim>2:
        capa_s=1.6           # painel do aviso já inteiro na tela
    run("ffmpeg","-y","-v","error","-ss",str(capa_s),"-i",output,
        "-frames:v","1",output.with_name("CAPA.jpg"))
    print("MP4 HyperFrames pronto:",output)

if __name__=="__main__":
    main()
