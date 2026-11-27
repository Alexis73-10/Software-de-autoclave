# Informe final: sonda de interacción con la UI QML (SUI)

25-nov-2026. Prompt `docs/mis_plans/prompt_claude_code_sonda_ui.md`, plan `docs/mis_plans/planeacion_sonda_ui.md`. Rama `sonda-ui` (worktree `.claude/worktrees/sonda-ui`), creada desde `dev` 2cf5c314.

**No se unió a `dev` ni se compiló la entrega.** Cristian Cubides decide tras revisar.

## Qué se hizo

| Etapa | Resultado | Documento |
|---|---|---|
| A | Diseño: puertos, protocolo JSON por líneas con token, referencias `p1e37` con respaldo por ruta de objectName, montaje sin tocar `app.py`, receptor del toque y dos dedos con `QTest.touchEvent`. | `A_diseno.md` |
| B | `tools/sonda_ui/`: `arbol.py` (lógica común movida de `tests/banco/rv_interaccion.py`, que ahora la importa sin cambiar su comportamiento), `limites.py`, `sonda.py`, `lanzador.py`, `despachador.py`, `sesion.py`, `preparar_datos.py`, `procesos.py`, `cli.py`; buzón de archivos SUI-06. | — |
| C | `tools/sonda_ui/mcp_server.py` (SDK `mcp` 2.3, `MCPServer`, stdio), `.mcp.json`, `.claude/skills/sonda-ui/SKILL.md`. | — |
| D | Accesibilidad SUI-A1..A4: rol y nombre en la raíz de los 44 componentes con toques de `Componentes/` y en las zonas táctiles sueltas de 25 pantallas; 31 claves nuevas en la sección `accesible` (es/en). | `claves_G1..G4.json` |
| E | Recorrido en vivo de dos puertas por la CLI y el buzón, con cobertura de accesibilidad por pantalla; hallazgos SUI-H01..H07. | `E_verificacion.md`, `E_recorrido.sh`, `E_salida*.txt`, `sesiones/` |
| F | Un revisor independiente: 1 ALTA, 2 MEDIA y 5 BAJA sobre los límites, todas corregidas; la etapa D y el arnés RV sin cambio de comportamiento. | `F_revision.md` |

### La sonda

- **Sesión** (`sesion.py iniciar|estado|detener`): solo en un worktree; prepara los datos del worktree (copia `data/` e `installation_profile.json` del repositorio principal si faltan, deja impresora y correo sin envío, crea el ingeniero `sondaing` / `sonda1234` solo en la base del worktree); se niega si los puertos 8000, 15020, 18761 o 18762 están ocupados; lanza `tests/banco/rv_backend_simulado.py` (backend real contra el M31 simulado), comprueba que el proceso que escucha en 8000 es el suyo y que `modbus_link.json` apunta a 127.0.0.1, y lanza las dos pantallas, cada una con su sonda. Al detener restaura `modbus_link.json` y los programas y configuraciones que el backend reescribe al cargar.
- **Sonda** (en el proceso de cada pantalla): servidor TCP en 127.0.0.1 con token; las peticiones pasan al hilo de la GUI y se atienden de a una. Operaciones: `ping`, `ventanas`, `instantanea`, `buscar`, `leer`, `tocar`, `tocar_en`, `arrastrar`, `dos_dedos`, `teclear`, `esperar`, `captura`, `avisos_qml` y `cobertura` (apoyo SUI-A3). Solo lee propiedades y genera eventos de QTest.
- **Despachador**: un único camino para CLI, MCP y buzón; atiende `sesion_estado`, `backend_status`, `m31` (DI, AI en µA o kPa, RTD en °C sobre `_rv_m31.json`) y `esperar` con condición de `/status`.

### Límites

- SUI-L1: se niega fuera de un worktree real (`gitdir: …/worktrees/…`), con `sys.frozen`, con `AUTOCLAVE_BACKEND_URL` distinto de 127.0.0.1, con `modbus_link.json` en otra IP y con un backend ajeno en 8000. `AUTOCLAVE_REINICIO_PC=0` siempre y sin `AUTOCLAVE_APAGADO_REAL`.
- SUI-L2: no existe operación que fije propiedades o invoque métodos; prueba AST sobre los seis módulos que atienden operaciones.
- SUI-L3: `PROHIBIDOS_SONDA` (la lista RV más impresión, cierre de fábrica, correo, impresora y términos en inglés), comparada sin tildes ni signos contra objectName, texto y nombre accesible del objetivo, del receptor, de 3 ancestros y del texto de la unidad; en `dos_dedos`, los cuatro puntos.
- SUI-L4: solo 127.0.0.1; token de 128 bits por sesión comparado con `hmac.compare_digest`; nunca en bitácoras.
- SUI-L5: bitácora JSONL por sesión en `docs/informes/sonda_ui/sesiones/<AAAAMMDD-HHMMSS>/` (`p1.jsonl`, `p2.jsonl`, `sesion.jsonl`, capturas y registros de procesos); lo tecleado queda como asteriscos.
- SUI-L6: herramienta de desarrollo fuera del producto, no es SOUP: nada de `src/` ni de `packaging/*.spec` la menciona (prueba); `mcp` solo en `tools/sonda_ui/requirements-dev.txt`, fuera de `requirements.lock.txt`, `pyproject.toml` y `docs/riesgos/lista_soup.md`. Si se usa como evidencia de verificación, debe registrarse como herramienta del SGC.

## Cómo usarla

Desde el worktree (nunca en el repositorio principal):

```
python tools/sonda_ui/cli.py iniciar                 # [--visible --escala 0.4]
python tools/sonda_ui/cli.py estado
python tools/sonda_ui/cli.py instantanea puerta=1    # solo interactivos, tope 250
python tools/sonda_ui/cli.py buscar puerta=1 objectName=deslizadorIniciarCiclo
python tools/sonda_ui/cli.py tocar ref=p1e37
python tools/sonda_ui/cli.py arrastrar ref=p1e49 dx=315
python tools/sonda_ui/cli.py dos_dedos ref=p1e60 sep0=100 sep1=400 eje=y
python tools/sonda_ui/cli.py teclear puerta=1 texto=sondaing
python tools/sonda_ui/cli.py esperar campo=machine_state igual=CICLO tope=20
python tools/sonda_ui/cli.py m31 tipo=ai canal=2 kpa=350
python tools/sonda_ui/cli.py cobertura puerta=1
python tools/sonda_ui/cli.py captura puerta=2
python tools/sonda_ui/cli.py detener
```

Con `--buzon` la petición va por `_sonda_buzon/` del repositorio principal (para el chat, que no alcanza 127.0.0.1); el token está en `_sonda_buzon/sesion.json`. Claude Code: servidor `sonda-ui` de `.mcp.json` (mismas herramientas más `sesion_iniciar` y `sesion_detener`) y la skill `sonda-ui`. Dependencia: `pip install -r tools/sonda_ui/requirements-dev.txt`. Ejemplo completo: `docs/informes/sonda_ui/E_recorrido.sh`.

## Hallazgos

- **De la UI** (E_verificacion.md): SUI-H01 aviso `registroCarga` en cada arranque de la puerta 2; SUI-H02 `FT_New_Face failed` en offscreen; SUI-H03 Confirmar en el teclado de la contraseña ya inicia la sesión; **SUI-H04 (por revisar)** el botón de puerta de Preciclo no se ve en las capturas tras volver de Opciones; SUI-H05 sin zoom en X con menos de 2 min de datos (diseño ZOM); SUI-H06 curvas fuera del área de trazado con zoom (artefacto offscreen conocido; verificar en ventana real); SUI-H07 el `Loader` `introArranque` sigue «visible» tras la intro, y la espera de `rv_flujos_base.despertar()` siempre agota sus 60 s.
- **De las herramientas**: `MouseArea.enabled` no es `Item.enabled` (corregido en la sonda; el arnés RV conserva el falso «toque_desviado» hacia una MouseArea apagada); `Accessible.passwordEdit: true` deja vacío el nombre accesible (se retiró de Login y `CampoFormulario`); leer `Accessible.*` con `QQmlProperty` crea el objeto adjunto `Accessible` en los ítems leídos (sin efecto funcional).
- **Accesibilidad en vivo**: tras las correcciones de la etapa E, todas las pantallas recorridas quedan con el 100 % de los ítems interactivos visibles con rol y nombre (Preciclo, selector de programa, ventana de carga, Menú, Login con teclado, Opciones, Ciclo en curso en las dos puertas, fin de ciclo y modal de confirmación).

## DECISIÓN SIN CONFIRMAR

1. Referencias estables mientras el ítem vive (dirección C++), no solo «válidas por instantánea»: una ref vieja no apunta nunca a otro ítem y, si el ítem murió, se intenta la ruta de objectName o se responde `ref_vencida`.
2. Lienzo lógico de 1200 × 1920 (vertical) por defecto en las dos puertas, como el arnés RV; `--ancho --alto` para otra orientación.
3. Cuenta de prueba `sondaing` / `sonda1234` creada directamente en la base del worktree (como `ingrv` de RV): es preparación del entorno, no un escenario de la UI.
4. Copias de `data/` desde el repositorio principal: solo la base (con la API de respaldo de SQLite, en lectura) y los `.json` de configuración; nunca registros ni respaldos.
5. Restaurar al detener los `cycles/user/*.json` y `config/*.json` que el backend reescribe, para no ensuciar el worktree.
6. `PROHIBIDOS_SONDA` más amplio que la lista del plan (correo, impresora, términos en inglés, comparación normalizada); `PROHIBIDOS_RV` del arnés RV sin cambio.
7. El arnés RV no se corrigió (MouseArea apagada): la tanda pedía mover su lógica sin cambiar su comportamiento.
8. Roles elegidos por los subagentes de la etapa D (p. ej. `Slider` para los deslizadores, `Chart` para la gráfica, `AlertMessage`/`ListItem` para las filas de alarma) y nombres de algunos íconos con claves existentes en mayúsculas (`notificaciones.titulo`, `opciones.titulo`, `acciones.cerrar`).
9. Trazabilidad con **REQ-130** y no REQ-124: la rama `composicion-modulos` (sin unir) ya usa REQ-124..REQ-129.

## Pendientes

- Decisiones de Cristian Cubides: las de la lista anterior y SUI-H04 (botón de puerta en Preciclo).
- Probar la sesión `--visible` en el monitor del PC y en la estación (táctiles reales).
- Registrar la sonda como herramienta del SGC si se usa como evidencia de verificación (SUI-L6).
- Las capturas offscreen no recortan `Shape` ni dibujan `MultiEffect`/`IconoColor`: lo visual se confirma en ventana real.

## Suite

Suite completa una vez, al final de la etapa F (`suite_sonda_ui.txt`, `-n 4`, sobre fbb09f5a): **25 failed, 13269 passed, 11 skipped, 15 xfailed, 6 errors**. Base de `dev` (`docs/informes/cierre_limpieza/suite_dev.txt`): 22 failed, 13113 passed, 6 errors. Ninguna regresión de la rama:

- Iguales a la base: `test_c2_programas_persistentes` (1), `test_q1_r1p3_rango_calentamiento` (1), `test_t12_c07_c13_json` (1), `test_t12_v12_ventana_referencia_en_cero` (3), `test_t17_copia_programa` (1), `test_s1_sen01_fuera_de_ciclo` (1), `test_s9_planta_simulada` (4), `test_t29_descompresion_fin_modo_solido` de fábrica (6) y los 6 errores de `test_hor_b_textos_contraste_qml`.
- Nuevas frente a la base, ajenas a la rama: `test_t29_descompresion_fin_modo_solido` de `user/` (6): la migración CRI anota los programas de usuario versionados porque no traen la marca `migrado_cri` (misma causa que los 6 de fábrica; en la corrida de `dev` pasaban porque la propia suite había reescrito antes `cycles/user`); la rama no toca `src/autoclave/cycles/`. `test_t26_arq_retencion::test_main_con_espera_no_arranca_al_escuchar`: intermitente (pasa sola).
- Ya no fallan: `test_t27_sin_esp32` (corregida en `dev` 07ef8b5d después de la base), `test_t28_a14_m3_brecha` (2) y `test_t26_arq_revision` (intermitente).
