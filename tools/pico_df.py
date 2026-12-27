"""Horário provável do pico no DF: usa as regiões administrativas, porque o aviso só cita Brasília."""
from datetime import datetime, timedelta


def estimar(avisos, agora, dia=None):
    """Acrescenta "pico" aos avisos. `dia` (data): só a parte do aviso nesse dia. Falhou, fica sem pico."""
    import alerta_amanha as am
    from boletim import REGIOES
    locais = [{"name": n, "latitude": x, "longitude": y} for grupo in REGIOES.values() for n, x, y in grupo[:2]]
    saida = []
    for a in avisos:
        ini, fim = datetime.fromisoformat(a["inicio"]), datetime.fromisoformat(a["fim"])
        if dia:
            d0 = datetime(dia.year, dia.month, dia.day, tzinfo=am.TZ)
            ini, fim = max(ini, d0), min(fim, d0 + timedelta(days=1))
        recorte = dict(a, cidades=[l["name"] for l in locais], inicio=ini.isoformat(), fim=fim.isoformat())
        pico = am.pico_dos_modelos([recorte], agora, locais)[0].get("pico")
        saida.append(dict(a, pico=pico) if pico else a)
    return saida
