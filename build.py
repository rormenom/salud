"""Genera datos.enc.json (cifrado) a partir de la exportación de Health Connect.

Uso:  python3 build.py <health_connect_export.db> <salida.enc.json>
La clave se lee de la variable de entorno SALUD_CLAVE.
Opcional: SALUD_RECO=<archivo.json> agrega (o reemplaza) las recomendaciones de una semana.
El historial de recomendaciones se conserva leyendo el datos.enc.json anterior (mismo archivo de salida).
"""
import sqlite3, json, os, sys, base64, datetime as dt
import pandas as pd
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

DB, OUT = sys.argv[1], sys.argv[2]
CLAVE = os.environ["SALUD_CLAVE"]
ITER = 250000

c = sqlite3.connect(DB)
q = lambda s: pd.read_sql(s, c)
lt = lambda ms, off: pd.to_datetime(ms + off * 1000, unit="ms")

# ---------- Pasos (máximo entre fuentes por día, para no duplicar) ----------
s = q("select app_info_id app,start_time,start_zone_offset off,count from steps_record_table")
s["d"] = lt(s.start_time, s.off).dt.strftime("%Y-%m-%d")
pasos = s.groupby(["d", "app"])["count"].sum().unstack().max(axis=1)

# ---------- Frecuencia cardíaca ----------
h = q("""select r.start_zone_offset off,s.beats_per_minute bpm,s.epoch_millis t
         from heart_rate_record_series_table s join heart_rate_record_table r on r.row_id=s.parent_key""")
h["dt"] = lt(h.t, h.off)
h["d"] = h.dt.dt.strftime("%Y-%m-%d")
g = h.groupby("d").bpm
fc = pd.DataFrame({"n": g.size(), "rep": g.quantile(0.05), "prom": g.mean(), "max": g.max()})
fc.loc[fc.n < 50, "rep"] = None

# ---------- Sueño (asignado al día en que despiertas) ----------
sl = q("select row_id,start_time,start_zone_offset off,end_time from sleep_session_record_table")
sl["ini"] = lt(sl.start_time, sl.off)
sl["fin"] = lt(sl.end_time, sl.off)
sl["h"] = (sl.end_time - sl.start_time) / 3.6e6
sl["d"] = ((sl.fin - pd.Timedelta(hours=12)).dt.normalize() + pd.Timedelta(days=1)).dt.strftime("%Y-%m-%d")
sueno = sl.groupby("d").h.sum()
princ = sl.loc[sl.groupby("d").h.idxmax()].set_index("d")
acostar = princ.ini.dt.hour + princ.ini.dt.minute / 60
acostar = acostar.where(acostar > 12, acostar + 24)  # 1:30 -> 25.5
levantar = princ.fin.dt.hour + princ.fin.dt.minute / 60
stg = q("select parent_key,stage_type,stage_end_time-stage_start_time dur from sleep_stages_table")
stg = stg.merge(sl[["row_id", "d"]], left_on="parent_key", right_on="row_id")
fases = stg.pivot_table(index="d", columns="stage_type", values="dur", aggfunc="sum").fillna(0) / 6e4
fases = fases.rename(columns={1: "desp", 4: "lig", 5: "prof", 6: "rem"})

# ---------- SpO2 nocturna ----------
o = q("select time,zone_offset off,percentage p from oxygen_saturation_record_table where percentage>0")
o["d"] = lt(o.time, o.off).dt.strftime("%Y-%m-%d")
spo2 = o.groupby("d").p.agg(["min", "median"])

o["bajo90"] = o.p < 90
spo2["bajo90"] = o.groupby("d").bajo90.sum()
spo2["n"] = o.groupby("d").p.size()

# ---------- Caminatas registradas ----------
e = q("select row_id,start_time,start_zone_offset off,end_time,exercise_type tipo from exercise_session_record_table")
e["ini"] = lt(e.start_time, e.off)
e["d"] = e.ini.dt.strftime("%Y-%m-%d")
e["min"] = (e.end_time - e.start_time) / 6e4
cam = e[e.tipo == 53].groupby("d")["min"].agg(["sum", "count"])

# ---------- Detalle de cada sesión: distancia, calorías y pulso dentro de la sesión ----------
TIPOS = {53: "Caminata", 56: "Carrera", 8: "Bicicleta", 74: "Natación", 79: "Caminata", 37: "Senderismo", 58: "Otro"}
ds = q("select app_info_id app,start_time,end_time,distance from distance_record_table")
kc = q("select start_time,end_time,energy from total_calories_burned_record_table")
import numpy as np
ht = h.sort_values("t"); tt, bb = ht.t.values, ht.bpm.values
ejercicios = []
for x in e.itertuples():
    if x.min < 3:
        continue
    dd = ds[(ds.app == 2) & (ds.start_time >= x.start_time) & (ds.end_time <= x.end_time)].distance.sum() / 1000
    if dd == 0:
        dd = ds[(ds.start_time >= x.start_time) & (ds.end_time <= x.end_time)].distance.sum() / 1000
    k = kc[(kc.start_time >= x.start_time - 60000) & (kc.end_time <= x.end_time + 60000)].energy.sum() / 1000
    i0, i1 = np.searchsorted(tt, x.start_time), np.searchsorted(tt, x.end_time, side="right")
    f = bb[i0:i1]
    ejercicios.append({
        "d": x.d, "ini": x.ini.strftime("%H:%M"), "tipo": TIPOS.get(int(x.tipo), "Otro"),
        "min": round(float(x.min), 0), "km": round(float(dd), 2) if dd else None,
        "kcal": round(float(k)) if k else None,
        "fcProm": round(float(f.mean())) if len(f) >= 5 else None,
        "fcMax": int(f.max()) if len(f) >= 5 else None,
    })

# ---------- Distancia y calorías activas por día (teléfono, desde oct 2026) ----------
ds["d"] = pd.to_datetime(ds.start_time, unit="ms").dt.tz_localize("UTC").dt.tz_convert("America/Santiago").dt.strftime("%Y-%m-%d")
kmDia = ds[ds.app == 6].groupby("d").distance.sum() / 1000
ac = q("select start_time,energy from active_calories_burned_record_table")
ac["d"] = pd.to_datetime(ac.start_time, unit="ms").dt.tz_localize("UTC").dt.tz_convert("America/Santiago").dt.strftime("%Y-%m-%d")
kcalAct = ac.groupby("d").energy.sum() / 1000

# ---------- Tabla diaria ----------
dias = sorted(set(pasos.index) | set(fc.index) | set(sueno.index))
def r(v, n=1):
    return None if v is None or pd.isna(v) else round(float(v), n)
diario = []
for d in dias:
    diario.append({
        "d": d,
        "pasos": r(pasos.get(d), 0),
        "sueno": r(sueno.get(d), 2),
        "acostar": r(acostar.get(d), 2),
        "levantar": r(levantar.get(d), 2),
        "prof": r(fases["prof"].get(d) if "prof" in fases else None, 0),
        "rem": r(fases["rem"].get(d) if "rem" in fases else None, 0),
        "lig": r(fases["lig"].get(d) if "lig" in fases else None, 0),
        "desp": r(fases["desp"].get(d) if "desp" in fases else None, 0),
        "fcRep": r(fc["rep"].get(d), 1),
        "fcProm": r(fc["prom"].get(d), 1),
        "fcMax": r(fc["max"].get(d), 0),
        "spo2Min": r(spo2["min"].get(d), 0),
        "spo2Med": r(spo2["median"].get(d), 1),
        "spo2Bajo": r(spo2["bajo90"].get(d), 0),
        "camMin": r(cam["sum"].get(d), 0),
        "km": r(kmDia.get(d), 2),
        "kcalAct": r(kcalAct.get(d), 0),
    })

# Pasos por hora (distribución, fuente del teléfono con detalle horario)
s5 = s[s.app == s.groupby("app")["count"].count().idxmax()].copy()
s5["h"] = lt(s5.start_time, s5.off).dt.hour
porHora = (s5.groupby("h")["count"].sum() / s5["count"].sum() * 100).reindex(range(24), fill_value=0).round(1).tolist()
fcHora = h.groupby(h.dt.dt.hour).bpm.median().reindex(range(24)).round(0).tolist()

w = q("select time,zone_offset off,weight from weight_record_table order by time")
peso = [{"d": lt(a, b).strftime("%Y-%m-%d"), "kg": round(k / 1000, 1)} for a, b, k in zip(w.time, w.off, w.weight)]
estatura = q("select height from height_record_table order by time desc limit 1").height.iloc[0]
bp = q("select time,zone_offset off,systolic,diastolic from blood_pressure_record_table order by time")
presion = [{"t": lt(a, b).strftime("%Y-%m-%d %H:%M"), "sis": int(x), "dia": int(y)}
           for a, b, x, y in zip(bp.time, bp.off, bp.systolic, bp.diastolic)]
gl = q("select time,zone_offset off,level,relation_to_meal rel from blood_glucose_record_table order by time")
glucosa = [{"t": lt(a, b).strftime("%Y-%m-%d %H:%M"), "mgdl": round(l * 18.016), "ayunas": int(rel) == 2}
           for a, b, l, rel in zip(gl.time, gl.off, gl.level, gl.rel)]

datos = {
    "generado": dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).strftime("%Y-%m-%d %H:%M"),
    "estatura": round(float(estatura), 2),
    "diario": diario, "peso": peso, "presion": presion, "glucosa": glucosa,
    "pasosPorHora": porHora, "fcPorHora": fcHora,
    "ejercicios": ejercicios,
}

# ---------- Recomendaciones semanales (historial dentro del archivo cifrado) ----------
def _b64d(x):
    return base64.b64decode(x)
recos = []
if os.path.exists(OUT):
    try:
        old = json.load(open(OUT))
        k0 = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=_b64d(old["salt"]), iterations=old["iter"]).derive(CLAVE.encode())
        recos = json.loads(AESGCM(k0).decrypt(_b64d(old["iv"]), _b64d(old["ct"]), None)).get("recos", [])
    except Exception as ex:
        print("Aviso: no pude leer las recomendaciones anteriores:", ex)
if os.environ.get("SALUD_RECO"):
    nueva = json.load(open(os.environ["SALUD_RECO"]))
    for campo in ("semana", "desde", "hasta", "titulo", "items"):
        assert campo in nueva, f"Falta el campo {campo} en SALUD_RECO"
    recos = [x for x in recos if x.get("semana") != nueva["semana"]] + [nueva]
recos = sorted(recos, key=lambda x: x["semana"])[-60:]
datos["recos"] = recos
plano = json.dumps(datos, separators=(",", ":"), ensure_ascii=False).encode()

salt, iv = os.urandom(16), os.urandom(12)
key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITER).derive(CLAVE.encode())
ct = AESGCM(key).encrypt(iv, plano, None)
b64 = lambda x: base64.b64encode(x).decode()
with open(OUT, "w") as f:
    json.dump({"v": 1, "iter": ITER, "salt": b64(salt), "iv": b64(iv), "ct": b64(ct)}, f)
print(f"OK {len(diario)} días, {len(ejercicios)} sesiones, {len(recos)} semanas con recomendaciones, {len(plano)//1024} KB sin cifrar -> {OUT}")
