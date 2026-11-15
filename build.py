"""Genera datos.enc.json (cifrado) a partir de la exportación de Health Connect.

Uso:  python3 build.py <health_connect_export.db> <salida.enc.json>
La clave se lee de la variable de entorno SALUD_CLAVE.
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

# ---------- Caminatas registradas ----------
e = q("select start_time,start_zone_offset off,end_time from exercise_session_record_table where exercise_type=53")
e["d"] = lt(e.start_time, e.off).dt.strftime("%Y-%m-%d")
e["min"] = (e.end_time - e.start_time) / 6e4
cam = e.groupby("d")["min"].agg(["sum", "count"])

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
        "camMin": r(cam["sum"].get(d), 0),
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
}
plano = json.dumps(datos, separators=(",", ":"), ensure_ascii=False).encode()

salt, iv = os.urandom(16), os.urandom(12)
key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITER).derive(CLAVE.encode())
ct = AESGCM(key).encrypt(iv, plano, None)
b64 = lambda x: base64.b64encode(x).decode()
with open(OUT, "w") as f:
    json.dump({"v": 1, "iter": ITER, "salt": b64(salt), "iv": b64(iv), "ct": b64(ct)}, f)
print(f"OK {len(diario)} días, {len(plano)//1024} KB sin cifrar -> {OUT}")
