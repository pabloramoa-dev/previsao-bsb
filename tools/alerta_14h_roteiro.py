"""Roteiro do plantão com fonte e janela verificadas; jamais afirma ocorrência certa."""
from datetime import datetime
from pathlib import Path
from tools.alerta_14h import validar, TZ

ROTULOS = {"calor":"onda de calor", "granizo":"possibilidade de granizo", "temporal":"risco de temporal",
           "chuva":"chuva intensa", "vento":"ventos fortes", "ciclone":"risco associado a ciclone", "tornado":"risco de tornado", "alagamento":"risco de alagamento", "inundacao":"risco de inundação", "enxurrada":"risco de enxurrada", "deslizamento":"risco de deslizamento"}

def area_oficial(nomes):
    nomes=list(dict.fromkeys(nomes))
    return ", ".join(nomes) if len(nomes)<=10 else f"{len(nomes)} municípios"

def montar(rel):
    validar(rel)
    e=rel["eventos"][0]
    inicio,fim=datetime.fromisoformat(e["inicio"]),datetime.fromisoformat(e["fim"])
    data_alvo=inicio.astimezone(TZ).date()
    quando="hoje" if data_alvo.isoformat()==rel["data"] else "amanhã" if (
        data_alvo-rel_date(rel)).days==1 else data_alvo.strftime("%d/%m")
    local=e["local"]
    tipo=ROTULOS[e["tipo"]]
    oficiais=rel.get("avisos_oficiais_correspondentes") or []
    if rel["modo"] in ("aviso_oficial_inmet","aviso_oficial_defesa_civil"):
        aviso=next((a for a in oficiais if a["id"]==e.get("aviso_id")),None)
        if aviso is None: raise ValueError("Aviso oficial não corresponde ao relatório")
        nivel={"Moderate":"amarelo", "Severe":"laranja", "Extreme":"vermelho"}.get(
            aviso.get("severidade"),"sem grau de severidade informado")
        cidades = aviso.get("cidades") or []
        if not cidades:
            raise ValueError("Aviso sem localidades confirmadas")
        exemplos = area_oficial(cidades)
        fim_local=fim.astimezone(TZ)
        abertura=(f"Atenção, Distrito Federal! {aviso['fonte']} emitiu aviso {nivel} de "
                  f"{aviso['evento'].lower()}, válido até dia {fim_local.day} do {fim_local.month}.")
        detalhe = "Áreas sob aviso: " + exemplos + "."
        if len(cidades)==1 and cidades[0] in ("Brasília","Distrito Federal"):
            detalhe += " O aviso não especifica regiões administrativas ou bairros."
        atrib=f"Fonte: aviso oficial de {aviso['fonte']}."
    else:
        abertura=(f"Atenção, {rel['local']}! A previsão indica {tipo} "
                  f"{quando}, com início previsto por volta das {inicio:%Hh}. "
                  f"Destaque para {local}.")
        unidade=e["unidade"].replace("mm", "milímetros").replace("1h", "uma hora").replace("3h", "três horas").replace("24h", "vinte e quatro horas")
        if e["tipo"]=="vento":
            detalhe=f"Podem ocorrer rajadas de pelo menos {e['valor']:g} quilômetros por hora."
        elif e["tipo"]=="chuva":
            detalhe=f"Pode chover pelo menos {e['valor']:g} {unidade.replace('mm em 1h','milímetros em uma hora').replace('mm em 3h','milímetros em três horas').replace('mm em 24h','milímetros em vinte e quatro horas')}."
        else:
            detalhe="É uma possibilidade, não uma certeza."
        from fontes_reserva import rotulo_modelos
        atrib=rotulo_modelos("Fontes: ICON e GFS via Open-Meteo", "; reserva: MET Norway")+"."
    oficial=""
    if oficiais and rel["modo"] not in ("aviso_oficial_inmet","aviso_oficial_defesa_civil"):
        a=oficiais[0]
        oficial=f" {a['fonte']} também possui aviso de {a['evento'].lower()} para " + area_oficial(a.get("cidades", [])) + ". "
    orientacoes={
        "calor":"Beba água e evite o sol forte. Atenção com idosos e crianças.",
        "alagamento":"Não atravesse ruas alagadas, nem a pé nem de carro.",
        "inundacao":"Afaste-se de rios e áreas inundáveis. Não atravesse água corrente.",
        "enxurrada":"Afaste-se de córregos e vias com água corrente.",
        "deslizamento":"Afaste-se de encostas com sinais de instabilidade.",
        "tornado":"Procure abrigo em local interno resistente, longe de janelas.",
        "granizo":"Procure abrigo coberto e evite permanecer ao ar livre.",
        "vento":"Evite árvores, postes e estruturas frágeis.",
    }
    orientacao=orientacoes.get(e["tipo"],"Procure abrigo seguro e evite áreas alagadas.")
    orientacao += " Acompanhe a Defesa Civil. Emergências: 199 ou 193."
    encerrar=f"Compartilhe com quem mora em {rel['local']}."
    textos=[abertura,detalhe+oficial,orientacao,encerrar]
    cabecalho=f"PLANTÃO DO TEMPO — {rel['local'].upper()} | {rel['data']}"
    legenda=(cabecalho+"\n\n"+"\n\n".join(textos)+
             "\n\n"+atrib+" Consulta: "+rel["emitido_em"]+
             "\nINMET: https://avisos.inmet.gov.br/ "
             "\nDefesa Civil: 199 | Bombeiros: 193 "
             "\n"+rel["canal"]+" #AlertaDoTempo #Tempestade")
    if oficiais:
        a = aviso if rel["modo"] in ("aviso_oficial_inmet","aviso_oficial_defesa_civil") else oficiais[0]
        lista = area_oficial(a.get("cidades") or [])
        url = a.get("url") or "https://avisos.inmet.gov.br/"
        bloco = "\n\nLocalidades sob aviso: " + lista + "\nLista oficial: " + url
        if len(legenda + bloco) > 2200:
            bloco = "\n\nConsulte a lista completa de localidades no aviso oficial: " + url
        legenda += bloco
    return textos, legenda

def rel_date(rel):
    from datetime import date
    return date.fromisoformat(rel["data"])

def painel_oficial(rel):
    from padrao_alertas import montar as padrao
    validar(rel)
    avisos=rel.get("avisos_oficiais_correspondentes") or []
    return padrao(avisos,rel["local"],rel["canal"],datetime.fromisoformat(rel["emitido_em"]),TZ)

def batidas(rel):
    from fala_final import encerrar   # todo vídeo termina com a mesma fala
    return encerrar(_batidas(rel), manter_texto=True)


def _batidas(rel):
    if rel.get('modo','').startswith('aviso_oficial_') and rel.get('avisos_oficiais_correspondentes'):
        return painel_oficial(rel)[0]
    textos, _=montar(rel)
    return [
      {"tipo":"alerta","fala":textos[0],"legenda":textos[0],
       "dados":{"titulo":"ALERTA DO TEMPO",
                "detalhe":ROTULOS[rel["eventos"][0]["tipo"]].upper()}},
      {"tipo":"alerta","fala":textos[1],"legenda":textos[1],
       "dados":{"titulo":"PREVISÃO DE RISCO","detalhe":rel["eventos"][0]["local"]}},
      {"tipo":"frase","fala":textos[2],"legenda":textos[2],"dados":{}},
      {"tipo":"cta","fala":textos[3],"legenda":textos[3],
       "dados":{"chamada":"COMPARTILHE","sub":rel["canal"]}},
    ]

def texto_para_arquivo(rel, path):
    if rel.get('modo','').startswith('aviso_oficial_') and rel.get('avisos_oficiais_correspondentes'):
        _, legenda, lista=painel_oficial(rel)
        Path(path).parent.mkdir(parents=True,exist_ok=True)
        Path(path).with_name('LISTA_COMPLETA.txt').write_text(lista,encoding='utf-8')
    else:
        _, legenda=montar(rel)
    p=Path(path)
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(legenda,encoding="utf-8")
    return legenda
