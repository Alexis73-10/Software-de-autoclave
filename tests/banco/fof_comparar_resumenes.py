"""FOF etapa D: compara los resúmenes de capturas con fuentes reales contra los
de la revisión visual (docs/informes/revision_visual/final/).

Uso: python tests/banco/fof_comparar_resumenes.py [--json salida.json]

Por carpeta y tema, lista los escenarios cuyos problemas (textos que no caben),
«fuera» (fuera del lienzo) o solapes cambian, con las entradas nuevas y las que
desaparecen. Un problema se identifica por tipo, texto u objeto (y los objetos
del solape), no por la geometría, que cambia con la letra.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
NUEVO = RAIZ / "docs" / "informes" / "fuentes_offscreen" / "capturas"
BASE = RAIZ / "docs" / "informes" / "revision_visual" / "final"


def _firma(p) -> str:
    if not isinstance(p, dict):
        return json.dumps(p, ensure_ascii=False, sort_keys=True)
    if p.get("tipo") == "solape":
        a, b = sorted([json.dumps(p.get("a"), ensure_ascii=False, sort_keys=True),
                       json.dumps(p.get("b"), ensure_ascii=False, sort_keys=True)])
        return f"solape|{a}|{b}"
    return f'{p.get("tipo")}|{p.get("texto", "")}|{p.get("obj", "")}'


def _claves(r: dict) -> dict:
    if "malos" in r:      # resumen de i4_truncado_banco
        return {"problemas": r.get("malos", []), "solapes": r.get("solapes", [])}
    return {"problemas": r.get("problemas", []), "fuera": r.get("fuera", []),
            "solapes": r.get("solapes", [])}


def comparar(nuevo: Path, base: Path) -> dict:
    salida = {}
    for f in sorted(nuevo.glob("*/resumen_*.json")):
        rel = f.relative_to(nuevo)
        fb = base / rel
        dn = json.loads(f.read_text(encoding="utf-8"))
        db = json.loads(fb.read_text(encoding="utf-8")) if fb.exists() else None
        caso = {"sin_base": db is None, "fuentes_faltantes": dn.get("fuentes_faltantes"),
                "escenarios": {}, "totales": {}}
        tot = {"nuevo": {}, "base": {}}
        for esc, r in dn.items():
            if not isinstance(r, dict):
                continue
            rb = (db or {}).get(esc)
            if "error" in r or (isinstance(rb, dict) and "error" in rb):
                caso["escenarios"][esc] = {"error_nuevo": r.get("error"),
                                           "error_base": (rb or {}).get("error") if isinstance(rb, dict) else None}
                continue
            kn = _claves(r)
            kb = _claves(rb) if isinstance(rb, dict) else {k: [] for k in kn}
            cambios = {}
            for k in kn:
                tot["nuevo"][k] = tot["nuevo"].get(k, 0) + len(kn[k])
                tot["base"][k] = tot["base"].get(k, 0) + len(kb.get(k, []))
                fn = {_firma(p): p for p in kn[k]}
                fb_ = {_firma(p): p for p in kb.get(k, [])}
                nuevos = [fn[s] for s in fn if s not in fb_]
                idos = [fb_[s] for s in fb_ if s not in fn]
                if nuevos or idos:
                    cambios[k] = {"nuevos": nuevos, "desaparecen": idos}
            if rb is None and db is not None:
                cambios["sin_escenario_en_base"] = True
            if cambios:
                caso["escenarios"][esc] = cambios
        caso["totales"] = tot
        salida[str(rel).replace("\\", "/")] = caso
    return salida


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--nuevo", default=str(NUEVO))
    ap.add_argument("--base", default=str(BASE))
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    r = comparar(Path(a.nuevo), Path(a.base))
    for rel, caso in r.items():
        print(f"{rel}: totales nuevo={caso['totales']['nuevo']} base={caso['totales']['base']} "
              f"cambian={len(caso['escenarios'])} faltantes={caso['fuentes_faltantes']}")
        for esc, c in caso["escenarios"].items():
            print("   ", esc, json.dumps(c, ensure_ascii=False)[:400])
    if a.json:
        Path(a.json).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
