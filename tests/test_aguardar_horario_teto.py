from datetime import timedelta

from publicador import aguardar_horario as H


def test_nunca_acorda_antes_do_alvo():
    ref = H.momento("20:00", H.agora()) - timedelta(seconds=3000, milliseconds=300)
    acorda = ref + timedelta(seconds=H.segundos_de_espera("20:00", referencia=ref))
    assert acorda >= H.momento("20:00", ref)
