"""Resumen de la última semana frente a tu nivel habitual, para escribir las recomendaciones.

Uso:  SALUD_CLAVE=... python3 analisis.py datos.enc.json
Imprime en la consola (no guarda nada) los indicadores de los últimos 7 días completos,
la comparación con las 4 semanas previas y con los 90 días previos, y las metas de la
última semana con recomendaciones, con su resultado.
"""
import json, os, sys, base64, statistics as st, datetime as dt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

e = json.load(open(sys.argv[1]))
b = base64.b64decode
k = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=b(e["salt"]), iterations=e["iter"]).derive(os.environ["SALUD_CLAVE"].encode())
d = json.loads(AESGCM(k).decrypt(b(e["iv"]), b(e["ct"]), None))
D = d["diario"]
# Los últimos 7 días completos: terminan el día anterior al último registro (que puede estar incompleto)
fin = len(D) - 2
S, P4, P90 = D[fin - 6:fin + 1], D[fin - 34:fin - 6], D[max(0, fin - 96):fin - 6]
desde, hasta = S[0]["d"], S[-1]["d"]
iso = dt.date.fromisoformat(hasta).isocalendar()


def v(a, key):
    return [x[key] for x in a if x.get(key) is not None]


def m(a, key, n=1):
    x = v(a, key)
    return round(st.mean(x), n) if x else None


def q(a, key):
    x = sorted(v(a, key))
    if len(x) < 8:
        return None
    qs = st.quantiles(x, n=4)
    return [round(qs[0], 1), round(qs[2], 1)]


def reloj(h):
    if h is None:
        return None
    h = h % 24
    return f"{int(h):02d}:{round((h % 1) * 60):02d}"


def ex_en(a):
    dias = {x["d"] for x in a}
    return [x for x in d.get("ejercicios", []) if x["d"] in dias]


def bloque(a):
    ex = ex_en(a)
    su = v(a, "sueno")
    ac = v(a, "acostar")
    km = [x["km"] for x in ex if x.get("km")]
    mins = [x["min"] for x in ex]
    vel = [x["km"] / (x["min"] / 60) for x in ex if x.get("km") and x["min"] >= 5]
    return {
        "pasos_prom": m(a, "pasos", 0),
        "dias_10k": sum(1 for x in v(a, "pasos") if x >= 10000),
        "dias_bajo_5k": sum(1 for x in v(a, "pasos") if x < 5000),
        "caminatas": len(ex),
        "caminatas_min_total": round(sum(mins)),
        "caminatas_km_total": round(sum(km), 1),
        "vel_kmh": round(st.mean(vel), 2) if vel else None,
        "fc_caminata": round(st.mean([x["fcProm"] for x in ex if x.get("fcProm")]), 0) if any(x.get("fcProm") for x in ex) else None,
        "km_dia_telefono": m(a, "km", 1),
        "kcal_activas_dia": m(a, "kcalAct", 0),
        "noches_registradas": len(su),
        "sueno_prom_h": round(st.mean(su), 2) if su else None,
        "noches_bajo_6": sum(1 for x in su if x < 6),
        "noches_7_o_mas": sum(1 for x in su if x >= 7),
        "acostarse_prom": reloj(st.mean(ac)) if ac else None,
        "acostarse_desv_min": round(st.stdev(ac) * 60) if len(ac) > 2 else None,
        "levantarse_prom": reloj(m(a, "levantar", 2)),
        "profundo_min": m(a, "prof", 0),
        "rem_min": m(a, "rem", 0),
        "despierto_min": m(a, "desp", 0),
        "pulso_reposo": m(a, "fcRep", 1),
        "spo2_min_prom": m(a, "spo2Min", 1),
        "spo2_mediana": m(a, "spo2Med", 1),
        "noches_spo2_bajo_90": sum(1 for x in v(a, "spo2Bajo") if x > 0),
    }


sem, p4, p90 = bloque(S), bloque(P4), bloque(P90)
# Las sumas de 4 y 13 semanas se expresan por semana
for blo, n in ((p4, 4), (p90, (len(P90)) / 7)):
    for key in ("dias_10k", "dias_bajo_5k", "caminatas", "caminatas_min_total", "caminatas_km_total",
                "noches_registradas", "noches_bajo_6", "noches_7_o_mas", "noches_spo2_bajo_90"):
        blo[key] = round(blo[key] / n, 1)

print(f"Semana evaluada: {desde} a {hasta}  ·  clave de semana: {iso[0]}-W{iso[1]:02d}")
print(f"{'indicador':24} {'semana':>9} {'4 sem/sem':>10} {'90 d/sem':>9}  rango habitual 90 d (p25–p75 diario)")
rangos = {"pasos_prom": "pasos", "sueno_prom_h": "sueno", "pulso_reposo": "fcRep", "profundo_min": "prof", "spo2_min_prom": "spo2Min"}
for key in sem:
    r = q(P90, rangos[key]) if key in rangos else None
    print(f"{key:24} {str(sem[key]):>9} {str(p4[key]):>10} {str(p90[key]):>9}  {r if r else ''}")

print("\nDía a día (semana evaluada):")
for x in S:
    print(f"  {x['d']}  pasos {x.get('pasos')}  sueño {x.get('sueno')} h  acostarse {reloj(x.get('acostar'))}  pulso rep {x.get('fcRep')}  caminata {x.get('camMin')} min  SpO2 mín {x.get('spo2Min')}")

if d["peso"]:
    u = d["peso"][-1]
    print(f"\nÚltimo peso: {u['kg']} kg ({u['d']}), {len(d['peso'])} registros. Estatura {d['estatura']} m.")
if d["presion"]:
    u = d["presion"][-1]
    print(f"Última presión: {u['sis']}/{u['dia']} ({u['t']}), {len(d['presion'])} registros.")

recos = d.get("recos", [])
if recos:
    ult = recos[-1]
    print(f"\nMetas de la última semana con recomendaciones ({ult['semana']}, {ult['desde']} a {ult['hasta']}):")
    for it in ult["items"]:
        if it.get("meta"):
            print(f"  - [{it.get('area')}] {it['meta']}")
else:
    print("\nNo hay recomendaciones anteriores.")
