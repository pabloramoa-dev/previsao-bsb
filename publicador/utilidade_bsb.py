"""Publicação independente com recibos remotos por edição e por formato."""
import base64, json, os, sys, time, subprocess
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from urllib.parse import urlparse
import localizacao_capital
import requests
from publicador.instagram_bsb import cfg, verificar_destino, _req, _norm, ler_estado
from publicador.pausa_migracao import exigir_liberacao

TZ=ZoneInfo("America/Sao_Paulo")
def main():
    agora=datetime.now(TZ); dia=agora.date().isoformat()
    # Domingo: a agenda dos próximos sete dias continua válida até meia-noite.
    # Não altera a janela diária nem remove as travas de identidade e duplicidade.
    limite=24 if agora.weekday()==6 else 22
    if not 20<=agora.hour<limite: raise RuntimeError("Fora da janela de publicação")
    alvo=(agora.date()+timedelta(days=1)).isoformat()
    out=Path("output")
    dados=json.loads((out/"FONTES.json").read_text())
    if dados["alvo"]!=alvo or not dados["pautas"]: raise RuntimeError("Edição vencida ou sem pautas")
    if agora.weekday()==6 and (dados.get("tipo")!="semanal" or dados.get("fim")!=(agora.date()+timedelta(days=7)).isoformat()):
        raise RuntimeError("Domingo exige agenda semanal válida de segunda a domingo")
    c=cfg(); exigir_liberacao(); verificar_destino(c)
    legenda=(out/"LEGENDA.txt").read_text().strip()
    ghbase="https://api.github.com/repos/"+os.environ["GITHUB_REPOSITORY"]+"/contents/data/utilidade_publica/"
    headers={"Authorization":"Bearer "+os.environ["GH_TOKEN"],"Accept":"application/vnd.github+json"}
    def gh(method,url,**kw):
        return requests.request(method,url,headers=headers,timeout=30,**kw)
    def check(r):
        if not r.ok: raise RuntimeError("GitHub/Meta HTTP "+str(r.status_code))
        return r.json()
    def graph(method,path,**kw):
        return _req(method,c["base"]+"/"+path,c,**kw)
    def publish(video,kind,key,caption=None):
        endpoint=ghbase+dia+"-"+key+".json"
        r=gh("GET",endpoint,params={"ref":"main"})
        if r.status_code!=404:
            old=json.loads(base64.b64decode(check(r)["content"]))
            if old.get("status")=="published" and old.get("media_id"):
                print(key,"já publicado:",old["media_id"]); return
            raise RuntimeError(key+": recibo pendente; consultar container antes de repetir")
        if kind=="REELS":
            recentes=graph("GET",c["user"]+"/media",params={"fields":"id,caption,timestamp","limit":25}).get("data",[])
            for m in recentes:
                if _norm(m.get("caption"))==_norm(caption):
                    raise RuntimeError("Legenda idêntica já publicada")
                ts=m.get("timestamp")
                # A Bia publica às 18h e esta edição às 20h: um limite de 2h exatas
                # bloqueava a edição sempre que o Reel da Bia saía um minuto depois.
                if ts and datetime.now(TZ)-datetime.fromisoformat(ts.replace("+0000","+00:00"))<timedelta(minutes=90):
                    raise RuntimeError("Outro Reel publicado há menos de 90 minutos; preservar intervalo")
        state={"status":"reserved","date":dia,"target":alvo,"run":os.environ["GITHUB_RUN_ID"],"kind":kind}
        sha=None
        def save():
            nonlocal sha
            body={"message":"Recibo utilidade BSB "+dia+" "+key+" [skip ci]","branch":"main","content":base64.b64encode(json.dumps(state).encode()).decode()}
            if sha: body["sha"]=sha
            sha=check(gh("PUT",endpoint,json=body))["content"]["sha"]
        save()
        payload={"media_type":kind,"upload_type":"resumable"}
        if kind=="REELS": payload.update(caption=caption,share_to_feed="true",is_ai_generated="true",thumb_offset="2000")
        cont=localizacao_capital.criar(lambda dados: graph("POST",c["user"]+"/media",data=dados),payload)
        cid=str(cont["id"]); uri=cont.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{c['versao']}/{cid}"
        if not cid.isdecimal() or urlparse(uri).scheme!="https" or urlparse(uri).hostname!="rupload.facebook.com":
            raise RuntimeError("Container inválido")
        state.update(status="created",container=cid); save()
        with video.open("rb") as f:
            check(requests.post(uri,headers={"Authorization":"OAuth "+c["token"],"offset":"0","file_size":str(video.stat().st_size),"Content-Type":"application/octet-stream"},data=f,timeout=180,allow_redirects=False))
        for _ in range(50):
            status=graph("GET",cid,params={"fields":"status_code"}).get("status_code")
            if status=="FINISHED": break
            if status in ("ERROR","EXPIRED","PUBLISHED"): raise RuntimeError("Container "+status)
            time.sleep(10)
        else: raise RuntimeError("Container não confirmado")
        verificar_destino(c)
        state.update(status="publishing"); save()
        media_id=str(graph("POST",c["user"]+"/media_publish",data={"creation_id":cid})["id"])
        state.update(status="published",media_id=media_id); save()
        print(key,"publicado:",media_id)
    publish(out/"BRASILIA_EM_60_SEGUNDOS.mp4","REELS","reel",legenda)
    for pessoa in ("bira","bia"):
        video=out/pessoa/"REEL_BSB.mp4"
        dur=float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(video)],text=True))
        if not 3<=dur<=60: raise RuntimeError("Story fora de 3–60s; Reel preservado")
        publish(video,"STORIES","story-"+pessoa)
if __name__=="__main__": main()
