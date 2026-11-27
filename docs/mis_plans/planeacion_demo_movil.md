# Planeación: demo móvil del Software de Autoclave para exposición (PWA offline)

Fecha: 22-nov-2026. Rama de referencia: `dev` (554cfebc, la misma de la entrega 1.0.0-beta.5).

La demo se construye **fuera del repositorio**, en `C:\Users\tecni\Documents\autoclave-demo`, y se publicará en GitHub Pages (repo público `autoclave-demo`, subruta `/autoclave-demo/`). Este documento es lo único que la tanda escribe dentro del repositorio. No hay commits ni push.

Contenido: (1) resumen del inventario, (2) mapeo de pantallas QML → web, (3) arquitectura, (4) modelo de simulación por fase, (5) qué se simplifica y por qué, (6) seguridad, (7) verificación, (8) **PREGUNTAS ABIERTAS**. Los anexos A1 a A4 son el inventario completo (etapa A), con archivo y línea de cada dato.

## 1. Inventario (resumen; detalle en los anexos)

- **UI** (`src/autoclave/ui_qml/qml/`): 27 pantallas en `Pantallas/`, 67 componentes en `Componentes/`, tema en `Tema/` (Colores, Escala, Tipografia, Movimiento, Capas, Teclado). Navegación en `Main.qml`: una pila (StackView) con Reposo como inicial; `irAPrincipal()` va a Ciclo en curso si la máquina está en CICLO y si no a Preciclo; standby a los 10 min fuera de CICLO/FALLA; avatar/engranaje → Login u Opciones. Anexo A1 §1–2.
- **Sistema visual:** lienzo vertical 1200×1920 (principal) y horizontal 1920×1200 (desde el 9-nov); 150 colores en claro y oscuro en `Colores.qml`; 21 estilos tipográficos en Montserrat (SIL OFL 1.1); reloj en Tahoma y mono en Consolas (fuentes de Windows); 106 SVG de iconos (`iconos/color` y `iconos/mono`), logo SVG, 3 fondos PNG. Anexo A1 §3–4.
- **Programas de fábrica** (`src/autoclave/cycles/factory/*.json`): 1 Bowie & Dick (134 °C, 3,5 min, prevacío 4 pulsos 50/160 kPa), 2 Instrumental 134°C (134 °C, 3,5 min, 4 pulsos 30/80), 3 Instrumental 121°C (121 °C, 15 min), 4 Líquidos (121 °C, 15 min, sin prevacío ni secado, descompresión modo 4 con enfriamiento con contrapresión a 300 kPa hasta 80 °C), 5 Textiles (121 °C, 30 min), 6 Prion 134°C (134 °C, 30 min, secado 30 min, **deshabilitado de fábrica**). F0 apagado y apertura automática apagada en todos. Anexo A2 §1.
- **"Test":** no existe un programa "Test" ni una prueba de vacío o fugas en el código. El programa de prueba es **Bowie & Dick** (nº 1). La prueba de vacío solo aparece como idea futura en `docs/mis_plans/planeacion_mejora_secado.md:88`. Anexo A2 §2.
- **Fases y estados:** máquina PREPARACION / PREPARADO / CICLO / FALLA; secuencia PRECALENTAMIENTO → PRE_VACIO → CALENTAMIENTO (RAMPA + ESTABLE_PREESTERILIZACION) → ESTERILIZACION (RECUPERACION ↔ PWM) → DESCOMPRESION (modos 0–5) → SECADO; precalentamiento con tiempo 0 en los 6 programas (se salta). Resultado COMPLETADO / FALLO / CANCELADO, luego entrega de la cámara (presión en banda atmosférica y ≤ 80 °C, 3 tramas) y CONFIRMAR. Anexo A2 §3.
- **Fórmulas:** Psat/Tsat IAPWS-IF97 región 4 (Psat(121) = 205,04 kPa, Psat(134) = 304,20 kPa); atmósfera por defecto 75 kPa; F0 = 10^((T−121,1)/10)·dt_min con la sonda Principal, solo en CALENTAMIENTO y ESTERILIZACION con F0 activo. Anexo A2 §4.
- **Textos:** `src/autoclave/i18n/es.json` y `en.json` (61 secciones, ~2444 claves); español por defecto, inglés seleccionable. Anexo A3 §1.
- **Fallos:** catálogo `state_machine/alarms/` con CIC-01..25, SEN, SUM, PUE, COM, SIS, PRE y TARJETA_* (mostrados como MODULO_ES_*); prioridades IEC alta `#EE0000`, media `#FFCC00`, baja `#00CCFF`; acción del operador y estado de la carga en `docs/mis_plans/inventario_fallos_ciclo.md`. Sonido: zumbador físico (no hay archivos de audio en `dev`). Anexo A3 §2–5.
- **Tirilla:** 24 columnas (arranque 48, mantenimiento 32), cabecera, filas de lecturas con código de fase (PH, PV, H, S, E, F), marca «E» de espera de entrega, pie con resultado, F0 si aplica y CARGA NO ESTÉRIL; sin línea de empresa. Reportes: indicadores, periodos día/semana/mes/año, calendario por programa con 8 estados y leyenda fija (sin «conforme» ni «apto»). Anexo A4 §1–2.
- **Roles:** admin, ingeniero, técnico (`auth/roles.py`), con la matriz de secciones de Opciones de `ui_qml/domain/permisos_opciones.py`; cuentas del sistema por defecto: Admin e Ingeniero. Opciones: 12 secciones. Anexo A4 §3–5.

## 2. Mapeo pantalla QML → pantalla web

| QML | Web (`autoclave-demo/js/ui/pantallas/`) | Notas |
|---|---|---|
| `Main.qml` (pila, capas, standby) | `js/app.js` + `js/core/router.js` | Misma lógica de `irAPrincipal`, standby y cambio automático a/desde CICLO |
| `IntroArranque.qml` | `intro.js` | Animación de 3,5 s; la barra de progreso es decorativa (no hay backend) |
| `Reposo.qml` | `reposo.js` | Logo, reloj, fecha; tocar → principal |
| `Login.qml` | `login.js` | Usuarios de demostración con PIN 1234 visible |
| `CambioClave.qml` | `cambio_clave.js` | No guarda contraseñas |
| `PantallaPreciclo.qml` | `preciclo.js` | Selector de programa, estado, puertas, alarmas, carga, deslizador INICIAR |
| `PantallaCicloEnCurso.qml` | `ciclo_en_curso.js` | Barra de fases con llenado, vapor y burbujas; gráfica P/T con zoom; fin de ciclo; entrega y CONFIRMAR |
| (ticket impreso) | `tirilla.js` | La tirilla se muestra en pantalla como papel térmico |
| `MenuPrincipal.qml` | `menu_principal.js` | Tarjetas y ventanas flotantes con historial |
| `Reportes.qml` | `reportes.js` | Dashboard completo calculado sobre el historial de la demo |
| `Opciones.qml` + 12 secciones | `opciones.js` + `opciones/*.js` | Cajón filtrado por rol con la matriz real |
| `NuevoUsuario.qml` | `nuevo_usuario.js` | Sin contraseñas |
| `Instalacion.qml`, `ReposoInstalacionVentana.qml`, `NuevoUsuarioHost.qml` | — | Fuera de alcance: asistente de instalación con activación y licencia (ver §6) |
| (no existe) | `componentes/panel_demo.js` | Panel oculto de la demo: pulsación larga de 3 s sobre el logo |

## 3. Arquitectura de la demo

- HTML + CSS + JavaScript puro (ES modules), sin framework, sin compilación, sin CDN; todo local y con rutas relativas.
- `css/tema.css` se **genera** desde `Tema/Colores.qml` (`herramientas/generar_tema.py`): cada color pasa a una variable CSS en claro y oscuro. `i18n/es.js` y `en.js` se **generan** desde los JSON de i18n (`herramientas/generar_i18n.py`), sin las secciones `instalacion` y `configurar_modulo` (esta trae la IP del módulo); el generador falla si encuentra una IP o un correo real.
- Lienzo fijo de diseño 1200×1920 escalado con `transform: scale()` y franjas (letterbox), respetando `env(safe-area-inset-*)`.
- Simulador en `js/sim/` (motor, IAPWS-IF97, programas, fallos, tirilla, historial) con una API que imita `/status` y `/cycle/current/progress` del backend. Contrato completo en `autoclave-demo/DESARROLLO.md`.
- PWA: `manifest.webmanifest` (orientación vertical, colores de la paleta, íconos 192/512/maskable, apple-touch 180), `sw.js` cache-first generado con la lista completa de archivos y la versión de la demo (`herramientas/generar_sw.py`), aviso «Actualización disponible — tocar para recargar».
- Persistencia en `localStorage` con try/catch (parámetros, usuarios de demo, historial, idioma, tema); sin almacenamiento la demo sigue funcionando en memoria.

## 4. Modelo de simulación por fase

Presión en kPa absolutos, atmósfera 75 kPa. Valores REALES (umbrales, consignas, tiempos de exposición y secado, presiones de pulso) salen de los programas y del código; los tiempos de rampa marcados PROPUESTO no los trae el repositorio (anexo A2 §5).

| Fase | Modelo | Fin de fase |
|---|---|---|
| PREPARACION → PREPARADO | Chaqueta sube a 300 ± 50 kPa en pocos segundos | Chaqueta en banda y puertas cerradas → `listo` |
| PRECALENTAMIENTO | Tiempo 0 en los 6 programas: se salta (se muestra como en el real) | Inmediato |
| PRE_VACIO | Por pulso: VACIO_BAJO (decaimiento exponencial hacia la presión baja del programa, bomba y vacío ON), VAPOR_ALTO (vapor ON hasta la presión alta); T = Tsat(P); progreso «A n/4» | Último pulso |
| CALENTAMIENTO | RAMPA limitada por `tasa_presion` (100 kPa/min; líquidos 10) hacia Psat(T_obj) (+15 kPa de empuje en líquidos), luego ESTABLE_PREESTERILIZACION (`tiempo_estable_preesterilizacion`) | T ≥ T_obj sostenida y P en banda |
| ESTERILIZACION | Vapor saturado con PWM en la banda [P_sp−2, P_sp+1], P_sp = Psat(T_est+0,3+0,3); T ≈ Tsat(P) + ruido ±0,1 °C; exposición = `tiempo_esterilizacion`; F0 solo con F0 activo | Fin de la exposición |
| DESCOMPRESION | Modo 1: escape rápido, decaimiento exponencial hasta atm+10. Modo 4 (líquidos): aire de contrapresión a 300 kPa, chaqueta despresurizada, agua de chaqueta, enfriamiento de 121 a 80 °C con P ≥ Psat(T)+30, luego descompresión | Presión de fin |
| SECADO | Bomba y vacío hacia 20–30 kPa durante `tiempo_secado`; aire atmosférico al final | Tiempo de secado |
| Entrega | Presión en la banda atmosférica y T ≤ 80 °C durante 3 tramas → CONFIRMAR | Confirmación del operador |

Tiempo: el reloj de la barra es la hora real; los tiempos del ciclo son simulados. La velocidad es la duración nominal del programa dividida entre 180 s, así que cada ciclo dura unos 3 minutos. El parámetro de URL `?vel=N` (solo pruebas, no aparece en la interfaz) la multiplica.

Fallos provocables desde el panel oculto: los del catálogo real con su texto, nivel, efecto (FALLO del ciclo con protocolo de fallo y CARGA NO ESTÉRIL, aviso no bloqueante o bloqueante con despeje manual) y acción del operador (anexo A3 §2 y §5).

## 5. Qué se simplifica y por qué

1. **Solo disposición vertical** (1200×1920). El equipo real admite también la horizontal (1920×1200, desde el 9-nov), pero la demo usa una sola disposición para mantener la fidelidad en todas las pantallas; en una tableta horizontal se ve el lienzo vertical con franjas. El manifest pide orientación vertical.
2. **Lienzo fijo con franjas** en lugar del lienzo flexible del real (tanda responsive): el real reparte el espacio sobrante y la demo deja franjas, para verse igual en cualquier celular o tableta.
3. **Sin backend, sin módulo E/S, sin Modbus, sin impresora ni correo:** el simulador publica los mismos datos que la pantalla recibe del backend; imprimir, enviar correo, exportar PDF y respaldar muestran «No disponible en la demo» o se simulan.
4. **Física de planta simplificada:** cámara siempre en saturación durante calentamiento y esterilización, rampas exponenciales; no se reproduce el lazo de control fino (cascada de chaqueta, VCH-AIS, PAM). Los tiempos de rampa son PROPUESTOS.
5. **Ciclo acelerado** a unos 3 minutos; las duraciones mostradas son las simuladas.
6. **Sin asistente de instalación ni activación:** contiene códigos de activación y la licencia (ver §6).
7. **Usuarios de demostración** (Admin demo, Ingeniero demo, Técnico demo, PIN 1234) en lugar de las cuentas reales; sin bloqueo por intentos, sin reautenticación real (se acepta el PIN).
8. **Sonido:** el real es un zumbador físico; la demo lo imita con WebAudio y solo suena tras el primer toque.
9. **Tahoma y Consolas** no se redistribuyen: se piden al sistema y, si no existen (Android, iOS), se usa Montserrat o la mono del sistema.
10. **Hardware simulado navegable:** calibración, Entradas/Salidas, modo prueba, mantenimiento y reasignación muestran valores simulados y no persisten nada peligroso.

## 6. Seguridad (el repositorio de la demo será público)

No se copian contraseñas, hashes ni cuentas semilla reales; ni claves o algoritmos de licencia y activación (`installation/`, `K_t`, códigos v1/v2), ni el generador de códigos, ni tokens del backend, ni direcciones IP o registros Modbus (`config/modbus_link.json`, mapa de registros), ni configuración de correo. Ningún `.py`, `.db`, `.json` de configuración ni log del repositorio original queda en la demo: los programas se transcriben a un módulo `.js` y los textos se generan sin las secciones con datos de red. Los scripts de `herramientas/` son propios de la demo.

## 7. Verificación (etapa D)

Playwright headless: capturas de cada pantalla a 390×844, 820×1180 y 1280×800 en claro y oscuro; ciclo completo de Bowie & Dick, Instrumental 134, Instrumental 121 y Líquidos con `?vel=50` (termina, genera tirilla, aparece en reportes); al menos 3 fallos con texto y acción; prueba sin red (cargar, cortar la red, recargar y navegar todo, cero errores de consola); criterios de instalabilidad de Chrome; comparación con las capturas reales de `docs/informes/revision_visual/final/`.

## 8. PREGUNTAS ABIERTAS

1. **Programa «Test» y prueba de vacío/fugas:** no existen en el código. La demo usa Bowie & Dick como programa de prueba y **no inventa** una prueba de vacío. Si se quiere mostrar, hace falta definirla (la idea está en `planeacion_mejora_secado.md:88`, criterio EN 285 ≤ 0,13 kPa/min).
2. **Licencia de los iconos y del fondo de arranque:** los 106 SVG de `assets/iconos/` los entregó el diseñador sin licencia declarada, y `fondo-arranque.png` tiene origen sin confirmar. La demo los usa por ser material propio de Especifika para su propio producto (opción más fiel); **hay que confirmar** que el contrato con el diseñador permite publicarlos en un repositorio público. Si no, se reemplazan por un juego libre.
3. **Orientación:** ~~la demo es solo vertical~~. Resuelta el 22-nov (v1.1): composición adaptable vertical y horizontal sin franjas; ver §9.
4. **Prion:** sale deshabilitado de fábrica como en el real; se puede habilitar en Opciones › Parámetros del ciclo. ¿Mostrarlo habilitado de entrada en la exposición?
5. **Serie y modelo del equipo de la demo:** se usa una serie ficticia (SN260000) y el modelo de un equipo de piso de 2 puertas. Confirmar qué modelo conviene mostrar.
6. **Tiempos de rampa** (prevacío, calentamiento, descompresión, enfriamiento de líquidos) no están en el repositorio: son PROPUESTOS. Sirve cualquier registro real de un ciclo para ajustarlos.
7. **F0:** apagado en los 6 programas de fábrica y solo disponible con sensor de líquido. ¿Mostrar un programa con F0 activo en la demo?
8. **Textos de CIC-05/06** («CARGA NO ESTÉRIL» frente al texto propuesto en el inventario de fallos): la demo usa el texto vigente del código, que sigue pendiente de decisión de Cristian Cubides.

## 9. Composición horizontal (v1.1, 22-nov)

Referencia para un futuro modelo horizontal del software real. La demo dejó el lienzo fijo de 1200×1920 escalado con franjas y pasó a una interfaz adaptable, de 320×568 a 1024×1366, en las dos orientaciones. La vertical sigue siendo la réplica del QML con layout fluido; la horizontal es un diseño propio con el mismo sistema visual (paleta de `Colores.qml`, Montserrat, iconos, componentes y modo oscuro). La estación real ya tiene capturas en 1920×1200 (`docs/informes/revision_visual/final/1920x1200_es`), y se usaron como inspiración donde existían.

### Reglas comunes
- **Orientación por proporción:** ancho/alto ≥ 1,05 da horizontal, con histéresis; no se decide por ancho.
- **Clase de tamaño** por la dimensión menor: celular < 480 px, celular grande o tableta pequeña < 740, tableta ≥ 740. La letra base vale 15, 16 y 18 px.
- **Mínimos:** textos ≥ 12 px reales y toques ≥ 44×44 px. Las excepciones son las teclas y los días del calendario en celular, que miden 44 px de alto pero pueden ser más angostos.
- **Zonas seguras:** se respetan (notch, isla, barra de inicio) y el fondo llega a los bordes.
- **Desplazamiento:** la página nunca se desplaza. Si una pantalla no cabe en celular horizontal, se desplaza solo su panel de contenido. Los botones de acción y las alarmas quedan siempre visibles.
- **Giro sin recrear:** girar no recrea la pantalla, el cambio de composición es solo CSS. Gráficas, círculos y barras se redibujan al nuevo tamaño con los mismos datos, y un ciclo en curso sigue sin perder la gráfica ni el zoom.

### Por pantalla
- **Reposo:**
  - Logo a la izquierda, separador vertical fino y, a la derecha, el reloj grande con la fecha.
  - En vertical, la columna centrada del QML.
- **Intro (arranque):**
  - Cada cuadro mide la ventana real. El logo ocupa el 25 % del ancho en horizontal (como la intro real de 1920×1200) y el 40 % en vertical, con tope por alto.
  - El riel y la barra de progreso escalan con el logo, y el logo no se recorta nunca. Se adapta si se gira durante la animación.
- **Login y Cambio de contraseña:**
  - Identidad (título, avatar y subtítulo) a la izquierda en un 40 %, formulario a la derecha con un ancho máximo cómodo.
  - En celular horizontal, con el teclado abierto, se ocultan las barras superior e inferior para que el campo quepa sobre el teclado.
- **Menú principal:**
  - El resumen del sistema va en un panel lateral (30 %) con filas compactas (aro, rótulo, valor y subrótulo; último ciclo con fecha, programa y resultado).
  - Las tarjetas van en 4 columnas en tableta y en 2×2 en celular horizontal, con el aro al lado del título.
- **Preciclo:** sigue el criterio de la estación real.
  - A la izquierda (62 %), la tarjeta del ciclo y los parámetros, con las acciones debajo siempre visibles: abrir puerta, Carga y el deslizador INICIAR o RECONOCER FALLA.
  - A la derecha (38 %), «Alarmas y avisos» a toda la altura.
  - En celular horizontal, la tarjeta del ciclo va a todo el ancho, los parámetros en 3×2 y las acciones en una fila.
- **Ciclo en curso:**
  - A la izquierda (46 %), la tarjeta del ciclo, la barra de fases con sus círculos, los parámetros (temperatura, presión, F0 cuando aplica) y, abajo, el transcurrido, el progreso de la fase y la barra de progreso.
  - A la derecha (54 %), la gráfica P/T a toda la altura. El panel de fin de ciclo y la tarjeta de paro ocupan esa misma ranura.
  - CANCELAR, CONFIRMAR y «Terminando» siguen en la barra inferior, siempre visibles.
- **Gráfica del ciclo:**
  - Se dibuja en px reales del contenedor.
  - Título y botones (Tiempos y pantalla completa) en una fila y la leyenda debajo, abreviada si falta ancho.
  - Las etiquetas de los ejes se alternan si no caben, pero la cuadrícula se conserva.
  - El zoom de dos dedos, el cursor, la lupa y el restablecimiento a los 20 s no cambian.
- **Tirilla:** el papel de 24 columnas va centrado, con la letra ajustada al ancho en vertical y al alto en horizontal. Solo se desplaza el rollo.
- **Reportes:**
  - A la izquierda, el selector de periodo y la lista «Historial» de ciclos del periodo. A la derecha, el dashboard en rejilla.
  - Al elegir un ciclo, su detalle (campos, Ver tirilla y gráfica) cubre el lado derecho con «Volver al resumen», y la fila queda resaltada.
  - En vertical, el detalle es un panel que cubre el dashboard.
- **Opciones:**
  - Menú de secciones lateral fijo (11,5–17,5 rem, con icono y nombre) y la sección a la derecha con su título. Atrás sube un subnivel.
  - En vertical se mantiene la navegación del real: hamburguesa, riel de iconos y cajón.
  - Las tablas (Catálogo, Reasignación, Bitácora) son tarjetas de dos líneas cuando falta ancho y tabla real cuando hay espacio.
  - La ventana de ajuste de un parámetro pone los datos a la izquierda y el campo y los botones a la derecha. El calendario pone el mes a la izquierda y los días a la derecha.
- **Nuevo usuario:** la cabecera (Atrás y título) y el avatar en la columna izquierda, el formulario a la derecha.
- **Teclado en pantalla:**
  - Ancho de la ventana (en tableta horizontal, hasta el 80 %), con teclas ≥ 44 px de alto y versión compacta con alto < 520 px.
  - Nunca tapa el campo: lo lleva al centro de la zona visible por encima del teclado, desplazando solo el panel que lo contiene.
- **Modales y paneles:** centrados, nunca más grandes que la ventana menos márgenes y zonas seguras, con el contenido largo desplazable dentro. Con el teclado abierto, se centran en el espacio que queda encima.

### Para el software real
- El modelo horizontal de la estación puede tomar estas distribuciones como punto de partida.
- **Lo que pide validación de Cristian Cubides:**
  - Las proporciones 62/38 (Preciclo) y 46/54 (Ciclo en curso).
  - El menú lateral de Opciones.
  - Las abreviaturas de fase que inventó la demo («Precal., Calent., Ester., Descom.»), que el software no tiene.

---

# Anexos: inventario completo (etapa A)

## Anexo A1

### A1 · Inventario visual de la UI QML del Autoclave (para réplica web)

Fuente: `src/autoclave/ui_qml/qml/` (rama `dev`, solo lectura) y `src/autoclave/ui_qml/assets/`. Se ignoran `qml/Pruebas` y `_prueba_*`. Todo lo de abajo sale del QML; lo que no pude confirmar se marca **(sin confirmar)**.

#### 0. Convenciones de medida (leer primero)

- Unidad = "px de diseño". Lienzo **vertical 1200 x 1920**, **horizontal 1920 x 1200**. Qt escala con un factor único (`factor = min(ancho/anchoDiseno, alto/altoDiseno)`), así que en web basta `--u = ancho_real / 1200` (o 1920 en horizontal) y `px = v * --u`.
- Casi todas las pantallas grandes (Preciclo, Ciclo en curso, Menú, Reportes, Opciones, Login) no usan px del lienzo sino **px del "mockup" de 1196 x 1917** (unidades "u"). Ahí `m(v) = v * (1200/1196)` = `v * 1.003344` px de diseño (también en horizontal: `_escalaHz = 1200/1196`). Los números de esas pantallas están **en u**; la diferencia con px de diseño es 0,3 % y se puede ignorar (u = px).
- Ancho del marco: vertical `anchoMarco = 1196 + dx` (crece si la pantalla es más ancha que 5:8); horizontal `anchoMarco = 1920/1.003344 = 1913,6 u`, alto útil `1196 u`.
- Texto: "Montserrat" por defecto; **números grandes de sensores y relojes de ciclo en "Arial" Bold** (`fuenteNumeros`); reloj del encabezado en **Tahoma**. Ver 3.2.
- Lienzo flexible: si la pantalla real no es 5:8 (vertical) u 8:5 (horizontal) el lienzo crece (alto o ancho) y las pantallas reparten el sobrante; no hay franjas.

#### 1. Pantallas

Navegación global (Main.qml): un `StackView` (`pila`) dentro del lienzo + `PanelTeclado` encima + capas (intro, barra de reinicio de backend, alarma de arranque). Pantalla inicial = Reposo. `irAPrincipal()` empuja **PantallaCicloEnCurso** si el estado de máquina es `CICLO`, si no **PantallaPreciclo**. Standby (inactividad `tiempo_standby`, defecto 10 min, nunca en CICLO/FALLA) hace `pop` a Reposo desde cualquier pantalla y cierra sesión; tocar cualquier punto en Reposo despierta y va a la principal. Sesión: el avatar o el engranaje llaman `abrirConfiguracion()`: sin sesión -> Login; con cambio de clave pendiente -> CambioClave; si no -> Opciones.

| Pantalla | Archivo | Propósito | Cómo se llega | Componentes que usa |
|---|---|---|---|---|
| Reposo (pantalla 06) | `Pantallas/Reposo.qml` | Logo + reloj gigante + fecha; standby. Con `aviso` (instalación en pantalla 1) y `tactil:false` en la 2ª pantalla | Inicial de la pila; standby desde cualquier pantalla | `FondoGradiente` (solo oscuro), logo SVG |
| Intro de arranque | `Pantallas/IntroArranque.qml` | Animación de 3,5 s "del vapor a la precisión" que acaba como splash con barra de progreso real | Capa `Loader` sobre la pila al arrancar (mientras hay `progresoArranque` y no terminó); ver sec. 6 | `FondoGradiente`, `halo_arranque.png`, `voluta_vapor.png`, logo |
| Preciclo (listo para iniciar) | `Pantallas/PantallaPreciclo.qml` | Parámetros del programa, estado, alarmas, abrir/cerrar puerta, carga y deslizador INICIAR | Principal por defecto (`machineState != CICLO`); también al terminar el ciclo | `BarraInferiorMenu` (personalizada), `DeslizadorInicio`, `IndicadorPuerta`, `PanelNotificaciones`, `PanelEquipo`, `VentanaDetalleAlarma`, `VentanaCarga`, `ModalOperador`, `ModalConfirmacion`, `TextoAjustable`, `SeccionEstadoSeguro`/`FilaAlarma`, `VentanaFlotante` (selector de programa) |
| Ciclo en curso | `Pantallas/PantallaCicloEnCurso.qml` | Fases, sensores, gráfica, reloj, progreso, cancelar/confirmar | Principal cuando `machineState == CICLO` (cambio automático) | `BarraFases` (`CirculoFaseLiquido`, `ConectorFase`), `GraficaCiclo`, `PanelFinCiclo`, `PildoraFinCiclo`, `RegresoPanel`, `DeslizadorInicio` (variante cancelar), `ModalConfirmacion`, `PanelNotificaciones`, `PanelEquipo`, `PanelModal`, `IconoEjecucion` (en `src/autoclave/images/`) |
| Menú principal | `Pantallas/MenuPrincipal.qml` | 4 tarjetas de acción + 4 de resumen del sistema | Engranaje de la barra superior de Preciclo/Ciclo (`ajustesPulsado -> push(menuComp)`); en Opciones, engranaje del encabezado | `EncabezadoMenu`, `TarjetaMenu`, `TarjetaResumen`, `BarraInferiorMenu`, `VentanaFlotante` x4 (Último ciclo, Mantenimiento, Ciclos hoy, Historial), `DetalleUltimoCiclo`, `DetalleCiclo`, `ListaCiclos`, `PanelEquipo`, `PanelNotificaciones` |
| Reportes (dashboard) | `Pantallas/Reportes.qml` | Dashboard solo lectura: periodo, indicadores, dona, serie, programas, calendario, causas, mantenimiento, alarmas, operadores, acciones | Menú > tarjeta REPORTES (`push(reportesComp)`); Inicio = atrás, Salir = principal | `EncabezadoMenu`, `SelectorPeriodo`, `TarjetaIndicador`, `GraficaDona`, `GraficaArea`, `ListaProgramasReporte`, `CalendarioEjecucion` (`MesMiniatura`), `PanelDiaCalendario`, `AnilloProgreso`, `ListaAlarmasPeriodo`, `ListaOperadores`, `ListaCiclos`, `DetalleCiclo`, `SelectorDestino`, `AvisoAccion`, `BotonPildora`, `BarraInferiorMenu` |
| Login (pantalla 03) | `Pantallas/Login.qml` | Usuario/contraseña con teclado en pantalla | Avatar de Preciclo/Ciclo o tarjeta INICIAR SESIÓN del Menú, sin sesión | `FondoApp`, `BarraSuperior`, `TarjetaContenido`, `BarraInferiorMenu`, `IconoColor`, `PanelTeclado` |
| Cambio de contraseña | `Pantallas/CambioClave.qml` | Cambio obligatorio (tras login) o voluntario | Login con `cambioClaveRequerido`; "Cambiar mi contraseña" en Opciones > Usuarios | como Login + 3 campos contraseña |
| Nuevo usuario | `Pantallas/NuevoUsuario.qml` | Alta de usuario (nombre, usuario, contraseña x2, rol, estado, código) | Opciones > Usuarios > "+ Nuevo usuario" | `CampoFormulario`, `BotonFormulario`, `FilaInterruptor`, `Desplegable`, `TarjetaContenido`, `BarraInferiorMenu` |
| Opciones (marco) | `Pantallas/Opciones.qml` | Marco: "cajón" lateral de secciones + contenido + barra inferior | Login válido -> `irAOpciones`; engranaje de Preciclo/Ciclo con sesión activa | `EncabezadoMenu`, `CargadorSeccion` x12, `BarraInferiorMenu`, `DialogoConfirmacion` x2, `PanelNotificaciones` |
| Opciones › Parámetros del ciclo | `Pantallas/OpcionesParametrosCiclo.qml` | Editar parámetros por programa y fase (vistas: programa/secciones, parámetros de una fase, sensores) | Cajón > "Parámetros del ciclo" (técnico/ingeniero) | `SelectorPrograma`, `SelectorSegmentos`, `BotonFormulario`, `VentanaFlotante` (ajuste), `TecladoNumerico` |
| Opciones › Parámetros del equipo | `Pantallas/OpcionesParametrosEquipo.qml` | Tarjetas de submenú (Puerta, Cámara segura, Impresión, Drenaje, Empaque, Chaqueta, Sistema) + Configuración de la máquina (idioma, tema, unidades) | Cajón > "Parámetros del equipo" | `SelectorSegmentos`, interruptores, ventana de ajuste |
| Opciones › Entradas / Salidas | `Pantallas/OpcionesEntradasSalidas.qml` | 4 segmentos Entradas/Salidas/Temperatura/Presión, modo prueba, calibración | Cajón > "Entradas / Salidas" | `SelectorSegmentos`, `OpcionesCalibracionSensor` |
| Opciones › Calibración de sensor | `Pantallas/OpcionesCalibracionSensor.qml` | Calibración de 2 puntos | Desde Entradas/Salidas > Temperatura o Presión | teclado numérico |
| Opciones › Mantenimiento | `Pantallas/OpcionesMantenimiento.qml` | Próximo vencimiento, registrar mantenimiento, intervalos | Cajón > "Mantenimiento" | `BotonFormulario` |
| Opciones › Calibración presión atm. | `Pantallas/OpcionesCalibracionAtm.qml` | Calibración de presión atmosférica (2 min, criterios) | Desde Mantenimiento | barra de progreso |
| Opciones › Opciones avanzadas | `Pantallas/OpcionesAvanzadas.qml` | Contenedor: Manejo de ciclos + Reasignación E/S (solo ingeniero) | Cajón > "Opciones avanzadas" | `SelectorSegmentos` |
| Opciones › Manejo de ciclos | `Pantallas/OpcionesManejoCiclos.qml` | Gestión avanzada de ciclos | Dentro de Opciones avanzadas | tarjetas, `BotonFormulario` |
| Opciones › Reasignación E/S | `Pantallas/OpcionesReasignacion.qml` | Reasignar entradas/salidas | Dentro de Opciones avanzadas (ingeniero) | tarjetas, barra flotante |
| Opciones › Usuarios | `Pantallas/OpcionesUsuarios.qml` | Pestañas Usuarios/Operadores; restablecer, desactivar, cambiar rol | Cajón > "Usuarios" (aterrizaje del admin) | `BotonFormulario`, `ModalConfirmacion` |
| Opciones › Conectividad | `Pantallas/OpcionesConectividad.qml` | Red (solo lectura) + correo de ciclos y destinatarios | Cajón > "Conectividad" | `FilaInterruptor`, `BotonFormulario` |
| Opciones › Fecha y hora | `Pantallas/OpcionesFechaHora.qml` | Hora grande, fecha, zona (solo lectura) | Cajón > "Fecha y hora" | — |
| Opciones › Información del sistema | `Pantallas/OpcionesInfoSistema.qml` | Grupos clave-valor (equipo, software, uso, configuración) | Cajón > "Información del sistema" | — |
| Opciones › Bitácora | `Pantallas/OpcionesBitacora.qml` | Auditoría con filtros (usuario, tipo, desde-hasta) y paginación | Cajón > "Bitácora de auditoría" | `Desplegable`, `Calendario` |
| Opciones › Respaldo | `Pantallas/OpcionesRespaldo.qml` | Exportar a USB / restaurar | Cajón > "Respaldo" | `BotonFormulario`, chips |
| Opciones › Catálogo de carga | `Pantallas/OpcionesCatalogoCarga.qml` | Catálogo de la carga con lector y búsqueda | Cajón > "Catálogo de carga" (ingeniero/admin) | teclado alfanumérico, `lupa.svg` |
| Instalación (asistente) | `Pantallas/Instalacion.qml` + ventana `InstalacionVentana.qml` | Asistente: activación, tipo de equipo, puertas, cámara, enfriamiento, fuente de vapor, datos, contraseñas Admin/Ingeniero, resumen y resultado | Solo si falta o es inválido el perfil de instalación (puerta 1); reemplaza a `Main.qml` | `IndicadorPasos`, `OpcionTarjeta`, `CampoFormulario`, `BotonFormulario`, `PanelTeclado` |
| Reposo de instalación | `ReposoInstalacionVentana.qml` | Reposo con aviso "Instalación en curso en la pantalla 1" (pantalla 2) | Ventana de la puerta 2 mientras la 1 instala | `Reposo` (`aviso`, `tactil:false`), `IntroArranque` |
| Raíz principal | `Main.qml` | Ventana raíz: escala, tema, pila, capas, teclado | Arranque normal | todo lo anterior |
| Host Nuevo usuario | `NuevoUsuarioHost.qml` | Item raíz que aloja NuevoUsuario dentro de la UI PySide (fuera de alcance web) | UI PySide | — |

Secciones del cajón de Opciones (orden y rol, `domain/permisos_opciones.py`; icono mono usado): parametros_ciclo (`reloj.svg`), parametros_sistema (`engranaje.svg`), entradas_salidas (`sensor_temperatura.svg`), mantenimiento (`mantenimiento.svg`), opciones_avanzadas (`programas.svg`), usuarios (`usuarios.svg`), conectividad (`conectividad.svg`), fecha_hora (`reloj.svg`), info_sistema (`informacion.svg`), bitacora (`historial.svg`), respaldo (`carpeta.svg`), catalogo_carga (`programas.svg`). La visibilidad por rol (técnico/ingeniero/admin) está en `permisos_opciones.py`. Textos: Parámetros del ciclo, Parámetros del equipo, Entradas / Salidas, Mantenimiento, Opciones avanzadas, Usuarios, Conectividad, Fecha y hora, Información del sistema, Bitácora de auditoría, Respaldo, Catálogo de carga.

#### 2. Diálogos, teclados y componentes reutilizables

##### 2.1 Diálogos / modales / ventanas emergentes
| Componente | Archivo | Propósito |
|---|---|---|
| ModalConfirmacion | `Componentes/ModalConfirmacion.qml` | Confirmación (CONFIRMAR ciclo, estado seguro, iniciar sin registro): título 36, divisor, cuerpo 28, nota ámbar, 2 botones. Tarjeta radio 28; ancho `W-160` (vertical) / `min(W-160, 1300)` (horizontal) |
| ModalOperador | `Componentes/ModalOperador.qml` | Elegir operador obligatorio al iniciar sin sesión |
| PanelModal | `Componentes/PanelModal.qml` | Modal genérico provisional: título, divisor, contenido, botón Cerrar (alto 88, radio 6) |
| DialogoConfirmacion | `Componentes/DialogoConfirmacion.qml` | Diálogo de 2 botones (salir de Opciones, cambiar sección con cambios) |
| VentanaFlotante | `Componentes/VentanaFlotante.qml` | Ventana flotante de solo lectura (Menú: Último ciclo, Ciclos hoy, Historial, Mantenimiento; selector de programa). Velo, tarjeta radio 26, botón cerrar "hamburguesa" 88 |
| VentanaDetalleAlarma | `Componentes/VentanaDetalleAlarma.qml` | Detalle de alarma/alerta/fallo (ancho `min(W-80, 1000)` vertical / 1400 horizontal, radio 24) |
| PanelNotificaciones | `Componentes/PanelNotificaciones.qml` | Cuadro de la campana: grupos Alarmas/Alertas/Avisos con contador, acordeón; incluye `SeccionEstadoSeguro` |
| PanelEquipo | `Componentes/PanelEquipo.qml` | Información del equipo (2 columnas en horizontal), botón Apagar |
| VentanaCarga | `Componentes/VentanaCarga.qml` | "Carga del ciclo" (registro con lector) en Preciclo |
| Desplegable | `Componentes/Desplegable.qml` | Botón con opción vigente; la lista abre sobre toda la ventana (velo, tarjeta radio 20, ancho 400-980) |
| Calendario | `Componentes/Calendario.qml` | Selector de fecha táctil (tarjeta radio 24, ancho 560-860, celdas 84) |
| SelectorDestino | `Componentes/SelectorDestino.qml` | Elegir destino de un envío por correo |
| BarraReinicioBackend | `Componentes/BarraReinicioBackend.qml` | Barra "Reconectando con el control del equipo" |
| AvisoAccion | `Componentes/AvisoAccion.qml` | Mensaje de imprimir/enviar (trabajando / verde / rojo) |
| ElementoCompartido | `Componentes/ElementoCompartido.qml` | Transición "container transform": rectángulo fantasma de la tarjeta de origen al destino (320 ms) |

##### 2.2 Teclados en pantalla
| Componente | Archivo | Propósito |
|---|---|---|
| PanelTeclado | `Componentes/PanelTeclado.qml` | Contenedor único por ventana; sube desde abajo (400 ms), fondo `fondoTarjeta` con filete superior 2 px `bordeCampo`, alto máx. 45 % de la ventana, botón ocultar 64x64 arriba a la derecha (`ocultar_teclado.svg` 48). Modo "en vivo" (cada tecla asigna) o "acción" (solo al Confirmar). `posicion`: "pie" o "superior" |
| TecladoAlfanumerico | `Componentes/TecladoAlfanumerico.qml` | QWERTY español sin tildes, con ñ |
| TecladoNumerico | `Componentes/TecladoNumerico.qml` | Numérico con signo, punto, rango y unidad |
| Tecla | `Componentes/Tecla.qml` | Tecla: normal/presionada (sin hover ni deshabilitado), variantes normal/confirmar/borrar/cancelar |

Medidas (`Tema/Teclado.qml` + `TecladoProvisional.qml`, px de diseño): tecla ancho 96, radio 12, borde 2, separación 14; presionado visible >= 90 ms. Alfanumérico: alto de tecla 120, texto 28 (letras 34), SemiBold; fila 2 desplazada 22; BORRAR 206 de ancho; fila 4 = `?123` 110 | CANCELAR 190 | espacio (resto) | CONFIRMAR 220. Numérico: teclas 206x120, 4 columnas (la 4ª = acciones CANCELAR/CONFIRMAR de 206). Encabezado: título 26 Bold (`tarjeta_titulo`), valor 46 Bold tabular (`kpi_valor`), unidad 26, rango 22 (rojo `peligroTexto` si fuera de rango). Colores: normal fondo `fondoTarjeta`/borde `bordeCampo`/texto `textoPrimario`; presionada fondo `accionFondoTenue`/borde `accionPrimario`/texto `accionPrimarioTexto`; confirmar fondo y borde `accionPrimario`, texto `textoSobreAccion`; borrar `advertenciaFondo`/`advertencia`/`advertenciaTexto`; cancelar `peligroFondo`/`peligroTexto`/`peligroTexto`. Acciones en MAYÚSCULAS.
Capas: letras `qwertyuiop / asdfghjklñ / zxcvbnm` (Aa a la izquierda de la fila 3, BORRAR a la derecha); `?123`: `1234567890 / @._-+*/=() / ¿?¡!:"'`. Numérico: `789 / 456 / 123 / - 0 .`. Aa = mayúscula de un solo uso (se ve presionada mientras está armada). Campos de contraseña muestran "•". Cada tecla escribe en vivo; Confirmar pasa al campo siguiente o cierra.

##### 2.3 Componentes reutilizables (resto)
| Componente | Propósito |
|---|---|
| FondoApp | Fondo común: `fondo-arranque.png` (claro, `PreserveAspectCrop`) o gradiente radial (oscuro) |
| FondoGradiente | Gradiente radial elíptico (equivale a CSS `radial-gradient`) |
| AreaFija | Contenedor `clip` de pantallas de alto fijo |
| BarraSuperior | Barra superior transparente, alto 176: logo 245 de ancho, reloj, (campana + engranaje si `mostrarIconos`). La usan Login y similares |
| EncabezadoMenu | Encabezado de Menú/Reportes/Opciones: logo, reloj/fecha centrados, campana con insignia, engranaje opcional |
| BarraInferiorMenu | Barra inferior 1128x139 u: Atrás / (Cerrar sesión) / Inicio |
| TarjetaContenido | Tarjeta blanca radio 28 con pie opcional de 168 |
| TarjetaMenu / TarjetaResumen | Tarjetas del Menú (acción / resumen) |
| TarjetaIndicador | KPI de Reportes (300x190 por defecto, radio 16) |
| InsigniaCampana | Contador de la campana (parpadea) |
| IconoColor | SVG pintado de un color exacto: en web `mask-image` + `background-color` |
| TextoAjustable | Texto completo, o abreviado solo si el completo no cabe; nunca recorta |
| BotonFormulario | Alto 97, radio 8; primario `accionPrimario` + texto blanco, o secundario `fondoTarjeta` + borde `bordeDivisor`; texto 26 SemiBold |
| BotonPildora | Botón píldora de las ventanas del Menú |
| CampoFormulario | Etiqueta 22 Medium + recuadro 82 (radio 6, borde 1 px; 2 px azul activo / rojo error) + error 20 rojo; alto total 125 |
| FilaInterruptor | Fila 88 con interruptor 73x39 (pomo blanco; on `accionPrimario`, off `bordeCampo`) |
| SelectorSegmentos | Segmentos iguales, alto 88, radio 8, activo `accionPrimario` |
| SelectorPrograma / SelectorPeriodo | Selector de programa desplegable; filtros Diario/Semanal/Mensual(+Año) en píldoras 200x60, radio 30 |
| OpcionTarjeta / IndicadorPasos | Opción de selección única; pasos numerados del asistente (hecho azul, actual aro azul, pendiente gris) |
| FilaAlarma / FilaAcordeon / SeccionEstadoSeguro | Fila de alarma (barra de color 12 px por prioridad + texto 24, alto 72); acordeón del fin de ciclo; avisos de seguridad |
| DeslizadorInicio | Deslizador "holográfico" verde (INICIAR) o rojo (CANCELAR) |
| BarraFases / CirculoFaseLiquido / ConectorFase | Barra de fases con llenado líquido |
| GraficaCiclo (+ `grafica_ejes.mjs`) | Gráfica temperatura/presión con zoom |
| PanelFinCiclo / PildoraFinCiclo / RegresoPanel | Panel de fin de ciclo no exitoso, píldora, regreso automático (30 s) |
| GraficaDona / GraficaArea / AnilloProgreso | Gráficas de Reportes |
| CalendarioEjecucion / MesMiniatura / PanelDiaCalendario | Calendario por programa de Reportes |
| ListaCiclos / ListaProgramasReporte / ListaAlarmasPeriodo / ListaOperadores / ResumenPeriodo / DetalleCiclo / DetalleUltimoCiclo | Listas y detalles de Menú/Reportes |
| IndicadorPuerta | Indicador de puerta sin actuador (caja 298x110 u) |
| CargadorSeccion | `Loader` con crossfade de 220 ms entre secciones de Opciones |

#### 3. Sistema visual

##### 3.1 Escala (`Tema/Escala.qml`)
- `anchoVertical 1200`, `altoVertical 1920`; `anchoHorizontal 1920`, `altoHorizontal 1200`. Orientación: `horizontal = ancho >= alto` de la ventana (`esHorizontal`). Mismos px, letras, botones y colores en ambas: solo cambia la disposición.
- `factor = min(ancho/anchoDiseno, alto/altoDiseno)` con el lienzo de esa orientación; `anchoLienzo = max(anchoDiseno, ancho/factor)`, `altoLienzo = max(altoDiseno, alto/factor)` (lienzo flexible, sin franjas). Tamaño inválido -> factor 1.
- `px(v) = v*factor`; `fuente(v) = max(1, round(v*factor))`; `fuenteMinima = round(14*factor)` (un texto que no cabe baja hasta 14 px de diseño; nunca se recorta con elipsis).
- Tamaño mínimo soportado: escala física 0,5 (1024x600 horizontal / 600x1024 vertical). Zona táctil mínima 44 px físicos (margen invisible).

##### 3.2 Tipografía (`Tema/Tipografia.qml`)
Familias: `Montserrat` (texto; `.otf` Light/Regular/Medium/SemiBold/Bold), `Tahoma` (relojes; fuente de sistema de Windows, no se redistribuye), `Consolas` (códigos del lector). Números grandes de Preciclo/Ciclo: `Arial` Bold (declarado en las pantallas, no en Tipografia). Pesos: Light 300, Regular 400, Medium 500, SemiBold 600, Bold 700. Estilos (tamaño px / interlineado px / peso / tracking % del tamaño / cifras tabulares):

| Estilo | Tam | Interlín. | Peso | Tracking | tnum | Familia |
|---|---|---|---|---|---|---|
| reloj_display | 158 | 158 | Light | -2 | no | Tahoma |
| reloj_barra | 54 | 54 | SemiBold | 0 | no | Tahoma |
| reloj_fecha | 20 | 26 | Medium | 6 | no | Tahoma |
| titulo_pantalla | 36 | 44 | Bold | 5 | no | Montserrat |
| titulo_seccion | 24 | 30 | Bold | 8 | no | Montserrat |
| tarjeta_titulo | 26 | 32 | Bold | 3 | no | Montserrat |
| tarjeta_descripcion | 21 | 28 | Regular | 0 | no | Montserrat |
| cuerpo | 26 | 38 | Regular | 0 | no | Montserrat |
| campo_etiqueta | 22 | 28 | Medium | 1 | no | Montserrat |
| campo_valor | 26 | 34 | Regular | 0 | no | Montserrat |
| campo_placeholder | 26 | 34 | Regular | 0 | no | Montserrat |
| boton_etiqueta | 26 | 32 | SemiBold | 1 | no | Montserrat |
| sensor_valor | 54 | 58 | Bold | -1 | sí | Montserrat |
| sensor_etiqueta | 19 | 24 | SemiBold | 2 | no | Montserrat |
| sensor_unidad | 21 | 26 | Regular | 2 | no | Montserrat |
| kpi_valor | 46 | 50 | Bold | 0 | sí | Montserrat |
| temporizador | 78 | 78 | SemiBold | 1 | sí | Montserrat |
| chip_etiqueta | 19 | 24 | Bold | 7 | no | Montserrat |
| pie_nota | 18 | 24 | Regular | 1 | no | Montserrat |
| grafica_eje | 18 | 22 | Medium | 2 | sí | Montserrat |
| meta_version | 16 | 20 | Medium | 4 | no | Montserrat |

Constantes: `relojDisplayTam 158`, `relojBarraTam 54`, `relojFechaTam 20`, `tituloPantallaTam 36`, `campoEtiquetaTam 22`, `campoValorTam 26`, `botonEtiquetaTam 26`. Muchas pantallas fijan tamaños propios en u de mockup (ver sec. 5); no todo pasa por estos estilos. Tahoma solo tiene Regular y Bold (Light/Medium se ven Regular, SemiBold se ve Bold); en web sustituir por una sans de ancho de dígito fijo.

##### 3.3 Movimiento (`Tema/Movimiento.qml`, `Tema/Capas.qml`)
- `crossfadeMs 220` (entre secciones de Opciones), `compartidoMs 320` (tarjeta -> ventana, `ElementoCompartido`), `fondoMs 200` (cambios de color de fondo). `instantaneo` = true en plataforma offscreen (sin animación).
- `registrarOrigen/tomarOrigen`: la última tarjeta tocada (caduca a 1 s) es el origen de la transición.
- Otros tiempos: cajón de Opciones 180 ms OutCubic (ancho) y su velo 180 ms; teclado 400 ms; insignia de campana parpadea 450 ms (1 -> 0,15 -> 1).
- `Capas.qml`: señal `cierreSolicitado()`; con paro/estado seguro urgente se cierran Desplegable, Calendario y VentanaDetalleAlarma (z 1000) y el teclado.

##### 3.4 Radios / márgenes / medidas que se repiten (px de diseño o u de mockup)
| Elemento | Medida |
|---|---|
| Tarjeta grande de pantalla (Preciclo/Ciclo/Opciones) | x 19, y 177, radio 30; borde `bordeTarjeta` 2 en las de Preciclo |
| Tarjeta de menú / resumen / sección de Reportes | radio 26 / 24 / 24 (borde 2 `bordeDivisor`) |
| Modal / `TarjetaContenido` / ModalConfirmacion / PanelModal | radio 28; margen interno 48; título en y 40; divisor 2 |
| Campos de formulario | recuadro alto 82-88, radio 6; botón de formulario alto 97 (88 en Login), radio 6-8 |
| Píldoras/chips | radio = alto/2 (alto 56-72) |
| Margen lateral | Login y Nuevo usuario: tarjeta ancho W-48 (24 por lado); Menú/Reportes/Opciones 54 u; modales 48 |
| Barra superior / encabezado | 176-177 u de alto; barra inferior 139 u de alto, 1128 u de ancho, y = 1746 u en el marco de 1917 |
| Iconos | iconos atrás/inicio de la barra inferior 70 u; resto en la caja nativa 48x48 (viewBox 48) |
| Sombras | botones con degradado: `sombra` (#40000000), offset Y 3, blur 0,4 |

##### 3.5 Paleta literal (`Tema/Colores.qml`)
Cada propiedad es `oscuro ? <oscuro> : <claro>`; sin par = mismo valor en ambos temas. Tema por defecto claro (lo fija `GET /theme`). Las alarmas IEC 60601-1-8 (`alarmaAlta/Media/Baja`) valen igual en ambos. Colores con 8 dígitos son `#AARRGGBB` (alfa primero, formato QML; en CSS pasar a `#RRGGBBAA`). Las 3 magnitudes no color (`fondoGradiente` = oscuro; `deslizadorBordeAlfa` 0,45/0,3; `deslizadorSombraOpacidad` 0,2/0,4; `deslizadorTextoAcento` 0/0,85) están en la tabla con su valor claro y oscuro.

Fondo: en claro la imagen `fondo-arranque.png` (1200x1920, `PreserveAspectCrop`); en oscuro, gradiente radial elíptico. FondoApp: centro (0,70 W; 0,0), radio (1,20 W; 0,60 H), paradas `fondoBarraSuperior` 0 -> `fondoAzulMedio` 0,45 -> `fondoMarinoOscuro` 1. Reposo/Intro: centro (0,50; 0,42), radio (0,70 W; 0,45 H), `fondoCieloNucleo` -> `fondoAzulMedio` 0,55 -> `fondoReposoBorde`.

| Propiedad | Claro | Oscuro |
|---|---|---|
| `fondoMarinoOscuro` | #1B222A | #090E14 |
| `fondoBarraSuperior` | #2C4B70 | #1A3150 |
| `fondoAzulMedio` | #2E597C | #0F1B2A |
| `fondoCieloNucleo` | #5C97DB | #1B3352 |
| `fondoCieloClaro` | #99C5E2 | #8FB2E0 |
| `textoFechaReposo` | #C7DCFD | #8FB2E0 |
| `fondoReposoBorde` | #070B10 | #070B10 |
| `accionPrimario` | #1168F6 | #4A8CFF |
| `accionPrimarioTexto` | #0D53C4 | #6EA4FF |
| `accionFondoTenue` | #E2ECFD | #16305E |
| `peligroFondo` | #FFECEC | #3A1416 |
| `peligroTexto` | #D00000 | #FF6B6B |
| `advertenciaFondo` | #FFF4E6 | #3A2610 |
| `advertencia` | #FF9933 | #FF9F3A |
| `advertenciaTexto` | #B35A00 | #FFAE5C |
| `alarmaAlta` | #EE0000 | #EE0000 |
| `alarmaMedia` | #FFCC00 | #FFCC00 |
| `alarmaBaja` | #00CCFF | #00CCFF |
| `menuVerde` | #009535 | #34C46A |
| `menuVerdeTexto` | #0D8C2C | #4FD27F |
| `menuAzul` | #0361EC | #4A8CFF |
| `menuNaranja` | #FF9720 | #FF9F3A |
| `menuNaranjaTexto` | #F26500 | #FFAE5C |
| `menuMorado` | #9827D1 | #B46CF2 |
| `bordeDivisor` | #E6E6E6 | #2A3746 |
| `textoPrimario` | #031225 | #E9EEF4 |
| `textoSecundario` | #4D4D4D | #A7B3C1 |
| `textoGuia` | #808080 | #8C98A7 |
| `bordeCampo` | #CCCCCC | #33445A |
| `fondoSutil` | #F6F6F6 | #18222F |
| `fondoTarjeta` | #FFFFFF | #152130 |
| `fondoCampo` | #FFFFFF | #1E2A38 |
| `iconoCampo` | #CCCCCC | #8C98A7 |
| `iconoBarraInferior` | #333333 | #E9EEF4 |
| `fondoPanel` | #FFFFFF | #131C27 |
| `fondoElevado` | #FFFFFF | #1E2A38 |
| `fondoPista` | #DEE4EC | #243242 |
| `bordeTarjeta` | #E5E5E5 | #263445 |
| `avatarFondo` | #E6E6E6 | #1E2A38 |
| `estadoEjecucion` | #25BA9E | #2BD3A8 |
| `estadoEjecucionCirculo` | #25BA9E | #1B9C7E |
| `faseCompletadaInicio` | #0B7A80 | #1E5FD9 |
| `faseCompletadaFin` | #003A9C | #0E7A9A |
| `faseActiva` | #0B7A80 | #1E5FD9 |
| `faseActivaFin` | #003A9C | #1E5FD9 |
| `faseActivaAro` | #00000000 | #5933B4F5 |
| `fasePendienteFondo` | #CCCCCC | #222E3C |
| `fasePendienteBorde` | #00000000 | #33445A |
| `fasePendienteIcono` | #FFFFFF | #6B7889 |
| `fasePendienteEtiqueta` | #3C3C3C | #7F8B99 |
| `faseEtiqueta` | #3C3C3C | #C9D2DC |
| `faseEtiquetaActiva` | #3C3C3C | #6EC8FF |
| `faseVapor` | #42FFFFFF | #42DCF0FF |
| `faseVaporFondo` | #8CF6FBFF | #42DCF0FF |
| `faseBurbujaBorde` | #8CFFFFFF | #8CDCF0FF |
| `faseBurbujaRelleno` | #24FFFFFF | #24DCF0FF |
| `conectorInicio` | #003B9B | #1E5FD9 |
| `conectorFin` | #07BDFF | #33B4F5 |
| `conectorPendiente` | #CCCCCC | #2A3746 |
| `progresoInicio` | #04439B | #1E5FD9 |
| `progresoFin` | #0BB8FA | #33B4F5 |
| `serieGrafica1` | #6599FC | #5B9BFF |
| `serieGrafica2` | #9732DA | #B06BF0 |
| `serieGrafica3` | #00CCB0 | #22D3B0 |
| `graficaCuadricula` | #D4D4D4 | #2A3746 |
| `graficaEje` | #DADADA | #3A4A5E |
| `graficaTextoEje` | #000000 | #8C98A7 |
| `graficaCursorFondo` | #FFFFFF | #0F1721 |
| `graficaCursorBorde` | #E5E5E5 | #33445A |
| `graficaCursor` | #3A3A3A | #8C98A7 |
| `graficaBorde` | #E5E5E5 | #263445 |
| `graficaTitulo` | #010006 | #E9EEF4 |
| `graficaTexto` | #1A1A1A | #E9EEF4 |
| `graficaSeparador` | #D8D8D8 | #2A3746 |
| `graficaDivisorFase` | #BCBCBC | #3A4A5E |
| `graficaIconoFase` | #505050 | #8C98A7 |
| `graficaTituloEje` | #333333 | #A7B3C1 |
| `graficaBordeBoton` | #C8C8C8 | #33445A |
| `graficaZoomIcono` | #3A6FD8 | #5B9BFF |
| `valorTempCamara` | #000000 | #8AB6FF |
| `valorTempReferencia` | #000000 | #CFA2F7 |
| `valorPresion` | #000000 | #5EE3C2 |
| `deslizadorPista` | #E9F8EE | #12301F |
| `deslizadorPistaListo` | #D3F1DD | #18402A |
| `deslizadorAcento` | #2DBE66 | #2DBE66 |
| `deslizadorAcentoListo` | #5ED68C | #5ED68C |
| `deslizadorBrillo` | #BDEBCB | #732DBE66 |
| `deslizadorBrilloListo` | #DDF7E5 | #735ED68C |
| `deslizadorTexto` | #007A29 | #5ED68C |
| `deslizadorSombraInterior` | #007A29 | #1F000000 |
| `deslizadorNucleo` | #009933 | #2DBE66 |
| `deslizadorManija` | #009933 | #12301F |
| `deslizadorManijaListo` | #009933 | #18402A |
| `deslizadorBordeAlfa` | 0.45 | 0.3 |
| `deslizadorSombraOpacidad` | 0.2 | 0.4 |
| `deslizadorTextoAcento` | 0 | 0.85 |
| `deslizadorCancelarPista` | #FBEAEA | #301212 |
| `deslizadorCancelarPistaListo` | #F5D0D0 | #401818 |
| `deslizadorCancelarAcento` | #E03A3A | #E04848 |
| `deslizadorCancelarAcentoListo` | #F26060 | #FF6B6B |
| `deslizadorCancelarBrillo` | #F2BFBF | #73E04848 |
| `deslizadorCancelarBrilloListo` | #F9DADA | #73FF6B6B |
| `deslizadorCancelarTexto` | #B00010 | #FF8A8A |
| `deslizadorCancelarSombraInterior` | #B00010 | #1F000000 |
| `deslizadorCancelarNucleo` | #D10A0A | #D94040 |
| `deslizadorCancelarManija` | #D10A0A | #301212 |
| `deslizadorCancelarManijaListo` | #D10A0A | #401818 |
| `exitoFondo` | #E9F8EE | #12301F |
| `abrirPuertaArriba` | #2F58FB | #16305E |
| `abrirPuertaAbajo` | #000049 | #16305E |
| `abrirPuertaBorde` | #00000000 | #3B6FD8 |
| `abrirPuertaTexto` | #FFFFFF | #E9EEF4 |
| `cancelarArriba` | #F40000 | #D71A1A |
| `cancelarAbajo` | #870004 | #A30F0F |
| `cancelarBorde` | #00000000 | #FF5A5A |
| `confirmarArriba` | #08AA41 | #08AA41 |
| `confirmarAbajo` | #01501E | #01501E |
| `botonNaranjaArriba` | #E67814 | #E67814 |
| `botonNaranjaAbajo` | #783200 | #783200 |
| `textoSobreAccion` | #FFFFFF | #FFFFFF |
| `textoSobreAlarmaMedia` | #031225 | #031225 |
| `velo` | #99000000 | #99000000 |
| `veloSuave` | #80000000 | #80000000 |
| `veloFuerte` | #CC000000 | #CC000000 |
| `sombra` | #40000000 | #40000000 |
| `sombraSuave` | #30000000 | #30000000 |
| `textoNegro` | #000000 | #E9EEF4 |
| `textoPrograma` | #000209 | #E9EEF4 |
| `textoTitulo` | #010006 | #E9EEF4 |
| `textoEtiqueta` | #393939 | #A7B3C1 |
| `textoUnidad` | #424242 | #A7B3C1 |
| `textoPie` | #3B3B3B | #A7B3C1 |
| `textoVersion` | #8F8F8F | #8C98A7 |
| `textoReloj` | #383838 | #E9EEF4 |
| `rotuloReloj` | #3E3E3E | #A7B3C1 |
| `textoVacio` | #969BA0 | #8C98A7 |
| `bordeSuave` | #F5F5F5 | #263445 |
| `divisorCiclo` | #C0C0C0 | #2A3746 |
| `divisorParam` | #C3C3C3 | #2A3746 |
| `divisorPie` | #BEBEBE | #2A3746 |
| `lineaAlarmas` | #D7D7D7 | #2A3746 |
| `insignia` | #08C9F9 | #00CCFF |
| `textoInsignia` | #FFFFFF | #031225 |
| `iconoBarraMenu` | #231F20 | #E9EEF4 |
| `seleccionSutil` | #E8F0FE | #16305E |
| `puertaCerradaFondo` | #EAF1F8 | #1E2A38 |
| `puertaCerradaBorde` | #2C4B70 | #3B6FD8 |
| `puertaCerradaTexto` | #2C4B70 | #6EA4FF |
| `fondoSeccion` | #F2F2F2 | #18222F |
| `peligroFuerte` | #B71C1C | #B71C1C |
| `naranjaTexto` | #EC9233 | #FFAE5C |
| `naranjaEstado` | #FF962B | #FF9F3A |

#### 4. Assets (`src/autoclave/ui_qml/assets/`)

Uso obtenido buscando el nombre del archivo en QML y en los controladores/dominio Python (los `*.svg` de iconos existen en `color/` y en `mono/`; la carpeta que usa cada pantalla se indica cuando la leí; si no, "ambas" = nombre coincide en el código). Los iconos son SVG Tiny 1.2 de viewBox 48x48 (`width/height 48`), solo `path`, atributos de presentación en línea: aptos para `<img>`, CSS `mask-image` o `<svg>` en línea. Los `mono/` son un único trazo que `IconoColor` repinta con un color de `Colores`; los `color/` traen sus colores propios (mayoría blancos/oscuros según el icono).

##### 4.1 Fondos, logo y fuentes
| Archivo | Tamaño | Usado por |
|---|---|---|
| `fondos/fondo-arranque.png` | 1200x1920 RGB, 2,2 MB | `FondoApp` (fondo de casi todas las pantallas, tema claro), `Reposo`, `IntroArranque` |
| `fondos/halo_arranque.png` | 512x512 RGBA | `IntroArranque` (halo; el núcleo visible ocupa 1/4 del lado) |
| `fondos/voluta_vapor.png` | 256x512 RGBA | `IntroArranque` (3 volutas de vapor, opacidad máx. 0,06) |
| `logo/logo-especifika-blanco.svg` | viewBox 1666x446 (proporción 446/1666), CorelDRAW 2021 | `BarraSuperior` (245 ancho), `EncabezadoMenu` (267 u), `PantallaPreciclo`/`PantallaCicloEnCurso` (267 u), `Reposo` (345), `IntroArranque` (480) |
| `fuentes/Montserrat-{Light,Regular,Medium,SemiBold,Bold}.otf` + `OFL.txt` | ~320 KB c/u | Tipografía general (cargadas por el arranque Python; no se referencian en el QML) |

##### 4.2 Iconos (`iconos/color/` 56 archivos, `iconos/mono/` 50; mismos nombres salvo los 6 solo-color marcados `*`)
| Icono (`.svg`) | Pantalla / componente que lo usa |
|---|---|
| `campana`, `engranaje` | Encabezado de Preciclo, Ciclo, `BarraSuperior`, `EncabezadoMenu` (variante color/blanca); engranaje también icono de la sección Parámetros del equipo |
| `back_icon`*, `home_icon`*, `logout_icon`* | `BarraInferiorMenu` (Atrás/Inicio/Cerrar sesión, 70 u), Reportes (Inicio/Salir) |
| `icono_autoclave`* | Pie izquierdo de Preciclo y Ciclo (94x62 u) |
| `usuario`, `usuarios` | Login (campo, avatar, botón), CambioClave, NuevoUsuario, avatar de Preciclo/Ciclo (color, 44 u), tarjeta INICIAR SESIÓN (mono 87 u), sección Usuarios |
| `candado`, `ojo_mostrar`, `ojo_ocultar`, `casilla_marcada` | Login, CambioClave, NuevoUsuario, `CampoFormulario`, `FilaInterruptor`, Instalación |
| `chevron_derecha` | `TarjetaMenu` (24 u), listas, selector de periodo, resumen |
| `chevron_abajo`, `chevron_arriba`, `chevron_izquierda` | `GraficaCiclo` (Tiempos), NuevoUsuario (desplegable) |
| `confirmar`, `guardar` | Check de estado (Preciclo/Ciclo, blanco), botón CONFIRMAR, Instalación, NuevoUsuario |
| `detener` | Deslizador de cancelar (Ciclo en curso) |
| `fase_precalentamiento`, `fase_vacio`, `fase_calentamiento`, `fase_esterilizacion`, `fase_descompresion`, `fase_secado` | `CirculoFaseLiquido` (48 u, blanco) y cabecera de fases de `GraficaCiclo` (52 u, gris `graficaIconoFase`) |
| `sensor_temperatura`, `sensor_temperatura_2`, `sensor_presion`, `sensor_tiempo`, `sensor_tiempo_secado` | Tarjeta de sensores de Preciclo/Ciclo; `sensor_temperatura` también sección Entradas/Salidas |
| `ciclos_totales`, `historial`, `reportes`, `informacion`, `mantenimiento`, `reloj`, `reproducir` | Tarjetas del Menú principal (mono, repintadas con `menuAzul/menuNaranja/menuMorado/menuVerde`); varios son también iconos de sección de Opciones |
| `pantalla_completa`, `lupa`* | `GraficaCiclo` (botón pantalla completa; lupa de zoom), `OpcionesCatalogoCarga` (lupa) |
| `borrar`, `ocultar_teclado`* | Teclas del teclado en pantalla (borrar 48), botón ocultar del `PanelTeclado` |
| `carpeta`, `conectividad`, `programas`, `mas` | Iconos de sección de Opciones (Respaldo, Conectividad, Opciones avanzadas/Catálogo) |
| `alerta`, `campana_alerta`, `casa`, `flecha_atras`, `impresion`, `impresora_estado`, `iniciar_ciclo`, `mas_circulo`, `menos`, `pausa`, `salir_sesion` | No se encontró referencia directa en QML/Python (posibles usos por nombre dinámico en controladores o sin usar) **(sin confirmar)** |

Imágenes fuera de `assets/` pero usadas por la UI (`src/autoclave/images/`): `open_door_1.png`, `open_door_2.png`, `close_door_1.png`, `close_door_2.png` (icono de puerta dentro del botón ABRIR/CERRAR PUERTA, recorte `sourceClipRect`, tintado blanco por `MultiEffect brightness 1`, alto 42 u, proporción 607/992), `IconoEjecucion.qml` + `flechas.svg` + `engranaje.svg` (icono animado de "En ejecución", ver sec. 6).

##### 4.3 Licencias
- **Fuentes Montserrat:** `assets/fuentes/OFL.txt` = "Copyright 2024 The Montserrat.Git Project Authors (https://github.com/JulietaUla/Montserrat.git). Licensed under the SIL Open Font License, Version 1.1" (texto completo de la OFL 1.1 incluido). Se puede redistribuir y empaquetar (web `@font-face`) conservando el aviso y la licencia; no se puede vender sola ni usar el Reserved Font Name en derivados. Tahoma y Arial son fuentes de sistema de Windows (licencia de Microsoft): **no copiar a la web**; usar alternativas de la pila CSS.
- **Iconos:** sin licencia declarada en el repositorio. Los SVG no traen metadatos ni comentarios de librería pública (solo 4 con comentario/doctype: `back_icon`, `home_icon`, `icono_autoclave`, `logout_icon`). La documentación (`docs/mis_plans/planeacion_menu_principal_ui_qml.md` MP-08, `docs/informes/fase1_menu_principal.md`) dice: "47 SVG Tiny 1.2 ya están en el repo" entregados por el diseñador (paquete `02_COLOR` del diseñador; la nota del tema dice "tokens.css y paleta.csv del diseñador"), más `ciclos_totales.svg` creado como **provisional** por el equipo. Búsqueda de Phosphor, Material, Lucide, Feather, FontAwesome, Heroicons, Tabler, Iconify, Flaticon en `docs/`: sin coincidencias relevantes. Conclusión: iconos propietarios del diseñador/Especifika; **no hay base para suponer licencia abierta**. Uso interno de la demo: pedir confirmación.
- **Logo:** SVG de Especifika S.A.S. exportado de CorelDRAW 2021; marca registrada de la empresa (sin cabecera de licencia).
- **Imágenes de fondo** (`fondo-arranque.png`, `halo_arranque.png`, `voluta_vapor.png`): el halo y las volutas se generan con `tools/generar_assets_arranque.py` (propias); el fondo viene del diseñador **(origen sin confirmar)**.

#### 5. Disposición de las pantallas clave (vertical 1200x1920; unidades u del marco 1196x1917 salvo que se diga px)

Rotulado general de textos: es/en en `src/autoclave/i18n/{es,en}.json` (`I18n.t("grupo.clave")`). Los textos de las pantallas están en esos JSON (`sesion`, `menu`, `ciclo`, `modulos`, `acciones`, `fases`, `formulario`, `reportes`, `opciones`, ...).

##### 5.0 Barras comunes
- **Encabezado "de ciclo/menú"** (`EncabezadoMenu`, también dibujado a mano en Preciclo y Ciclo), sobre el fondo `FondoApp`, alto 177: logo blanco en x 73, y 57, ancho 267; hora "HH:MM" en Tahoma Bold 97 centrada (x 597,5, línea base y 108, color `textoSobreAccion`); fecha "d mes  -  aaaa" Tahoma 26 centrada (x 598, línea base 141; en el reposo y la barra de Login usa `textoFechaReposo`); campana caja [888, 64, 51, 57] con insignia circular 26x25 en (922, 50) (`insignia` #08C9F9; roja `alarmaAlta` con paro/estado seguro; ámbar `alarmaMedia` con aviso en curso, parpadeando); engranaje caja [1043, 64, 57, 58] (solo donde `conEngranaje`; en Preciclo/Ciclo abre Opciones/Menú). El reloj se actualiza cada 1 s con la hora local. En horizontal las posiciones de la derecha se desplazan `dxDerecha` y el reloj queda centrado en el marco.
- **`BarraSuperior`** (Login, CambioClave, NuevoUsuario): alto 176 transparente, logo 245 ancho a la izquierda (margen 24), reloj Tahoma 54 SemiBold y fecha 20 a la derecha (margen 24). Sin campana ni engranaje (`sinCampana`).
- **Barra inferior** (`BarraInferiorMenu`): rectángulo 1128 x 139 u, radio 26, `fondoTarjeta`, borde 2 `bordeSuave`, y = H - (1917-1746) = 171 u sobre el borde inferior, x = 54 (Menú/Reportes/Opciones) o x de la tarjeta. Tres celdas separadas por divisores 2 x 106 (`divisorPie`, y 19) en x 313 y 800: [0-313] Atrás (`back_icon` 70 u, `iconoBarraMenu`), [313-800] Cerrar sesión (`logout_icon`, visible solo si `cerrarSesionVisible`) y [800-1128] Inicio (`home_icon`). En Preciclo/Ciclo es "personalizada": izquierda = `icono_autoclave` 94x62 + "Modelo: ..." (17 SemiBold, línea base 1838) y "Serie: ..." (1862), derecha = avatar de usuario (círculo 88 `avatarFondo` + `usuario.svg` 44).
- **Campana/notificaciones:** tocar la campana abre `PanelNotificaciones` (ventana flotante: altura 1400, grupos Alarmas/Alertas/Avisos con contador; filas con barra de color 12 px por prioridad `alarmaAlta/Media/Baja`).

##### 5.1 Reposo
Fondo `fondo-arranque.png` (o gradiente oscuro). Columna centrada (spacing 24): logo 345 de ancho; reloj "HH:MM" Tahoma Light 158 con **contorno blanco y relleno transparente** (`Text.Outline`, `styleColor textoSobreAccion`); fecha "d mes  -  aaaa" Tahoma Medium 20 `textoFechaReposo`; si hay `aviso`, texto 26 Medium blanco centrado (ancho W-120, 40 de relleno superior). Cualquier toque despierta.

##### 5.2 Login (vertical)
`FondoApp` + `BarraSuperior`. Tarjeta (`TarjetaContenido`): x 24, y 176, ancho W-48, alto = H - 176 - 201; radio 28 `fondoTarjeta`; contenido con margen 24 y 60 de espacio superior. Columna centrada (spacing 28): título "INICIO DE SESIÓN" 36 Bold `textoPrimario`; avatar círculo 336 `avatarFondo` con `usuario.svg` 168 `textoGuia`; subtítulo "Inicie sesión para continuar" 26 `textoSecundario`. Luego bloque de 756 de ancho (spacing 28): campo usuario y campo contraseña de 88 de alto, radio 6, fondo `fondoCampo`, borde 1 `bordeCampo` (2 `accionPrimario` si está activo), icono izquierdo 24 a 16 del borde, texto 26 (placeholder `textoGuia`), ojo mostrar/ocultar a la derecha 24 (contraseña, `textoSecundario`); casilla "Recordar usuario" (ancho 625, caja 24 radio 4, texto 22 Medium); botón INICIAR SESIÓN 625x88 radio 6 `accionPrimario` con icono usuario mono 32 blanco + texto 26 SemiBold blanco (opacidad 0,5 si ocupado); mensaje de error 22 Medium `peligroTexto`; enlace "¿Olvidó su contraseña?" 22 `accionPrimarioTexto` que despliega ayuda. Barra inferior debajo de la tarjeta (x/ancho de la tarjeta). **Horizontal:** `GridLayout` de 2 columnas: izquierda (título/avatar/subtítulo), derecha el bloque de 756 centrado en su mitad; espacios 40 superior y spacing 20. Al tocar un campo sube el teclado alfanumérico; "siguiente" encadena usuario -> contraseña; Confirmar en contraseña inicia sesión.

##### 5.3 Menú principal (vertical)
`FondoApp` + `EncabezadoMenu` (con campana). Icono casa dibujado con trazos blancos 57x57 en (567, 262). Título "MENÚ PRINCIPAL" 39 SemiBold blanco, centrado x 596,5, línea base 390. Fila 1 (y 499, alto 320): **INICIAR SESIÓN** x 54 ancho 716 (borde 4 `menuVerde`, aro 4 `menuVerde`, icono `usuario` mono 87 `menuVerde`, título `menuVerdeTexto`; "Ingrese con su usuario\ny contraseña") y **HISTORIAL** x 789 ancho 350 (icono color con aro incluido, aro gris). Fila 2 (y 843, alto 320, título 25, descripción 21): **REPORTES** x 54 ancho 533 (`reportes` mono 85 `menuNaranja`, aro 2 `bordeDivisor`) e **INFORMACIÓN** x 606 ancho 533 (`informacion` mono con aro incluido, `menuAzul`, aro 4). Cada `TarjetaMenu`: radio 26 `fondoTarjeta`; aro de 117 de diámetro centrado en (84, 82); título 28,75 Bold (25 en fila 2) y descripción 24 Regular (21), interlineado 33/28, ancladas abajo a 29 del borde izquierdo, línea base de la descripción a 32 del borde inferior; flecha `chevron_derecha` 24 u abajo a la derecha (a 30 del borde); pulsada = velo `textoNegro` 8 %. Título "RESUMEN DEL SISTEMA" 39, línea base 1244. Fila de resumen (y 1295, alto 330): **CICLOS TOTALES** x 54 ancho 230 (`menuAzul`), **PRÓXIMO MANTENIMIENTO** x 300 ancho 293 (`menuNaranja`; "VENCIDO" si vence), **CICLOS HOY** x 609 ancho 206 (`menuMorado`), **ÚLTIMO CICLO** x 831 ancho 308 (`menuAzul`, contenido propio: fecha/hora 19 Bold, "Programa:" y "Resultado:" 17 con valor coloreado). `TarjetaResumen`: radio 24; aro de 106 con borde 5 del color de acento centrado arriba (y 26); rótulo 20 Bold centrado (línea base 186); valor 46 Bold (258); subrótulo 19 Regular (303). Barra inferior en x 54, ancho 1085. Toques: tarjetas Historial/Último ciclo/Ciclos hoy/Mantenimiento abren `VentanaFlotante` (radio 26, x 34, alto máx 1500, título 32, divisor en y 124); Información abre `PanelEquipo`. **Horizontal:** columna izquierda con las 4 tarjetas de acción (fila 1 en y 290, fila 2 en y 644, mismos anchos de columna 716/350 y 533/533 sin escalar), columna derecha desde x 1158 hasta marco-54 con "RESUMEN DEL SISTEMA" en una rejilla 2x2 (y 290 + fila x 344, alto 330, ancho (anchoDer-19)/2); títulos en línea base 238.

##### 5.4 Preciclo (vertical)
Encabezado (5.0, con campana y engranaje). Tarjeta principal x 19, y 177, ancho 1159, alto hasta (barra inferior - 10), radio 30 `fondoTarjeta`. Línea separadora y 404 (h 2 `bordeTarjeta`). **Cabecera** (y 219-384, divisores 2 px `divisorCiclo` en x 351 y 839): bloque CICLO ACTIVO (cx 199: rótulo 17 Medium línea base 229; número 103 **Arial Bold** línea base 333), bloque PROGRAMA (cx 599,5: rótulo 17; nombre 36 Bold línea base 308, si no cabe en 464 de ancho va en 2 líneas con ajuste; leyenda "toque para cambiar" 16 `textoGuia` línea base 352; tocar abre selector de programa en `VentanaFlotante` con filas de 124 de alto), bloque ESTADO (cx 1011: rótulo 17; círculo 78 en (972, 256), verde `estadoEjecucion` con check blanco 62 si está listo o naranja `naranjaEstado` con "!" Arial Bold 56; texto 22 SemiBold línea base 375 verde/`naranjaTexto`). **Tarjeta de sensores** x 34, y 425, 1129 x 208, radio 30, borde 2 `bordeSuave`, divisores 2 px (`divisorParam`, y 452-604) en x 222,2 / 410,3 / 598,5 / 786,7 / 974,8: 6 celdas — Temperatura de esterilización (icono `sensor_temperatura` caja [59,1; 448; 20; 33]; etiqueta 12 SemiBold `textoEtiqueta` desde x 115,1 línea base 469; valor 55 Arial Bold centrado x 128,1 línea base 554; unidad 27 Arial Bold `textoUnidad` línea base 606), Tiempo de esterilización (`sensor_tiempo`, cx 316,2), Tiempo de secado (`sensor_tiempo_secado` gris, cx 504,4) y las 3 entradas elegidas (c0 = 598,5 / 786,7 / 974,8; valor cx c0+94,1 con colores `valorTempCamara`, `valorTempReferencia`, `valorPresion`; icono temperatura [c0+26,6; 448; 20; 33] o presión [c0+31,6; 450; 37; 31]). Sin datos vigentes los valores salen en `textoGuia` ("—"). **Tarjeta de alarmas** x 34, y 655, 1130 x 944 (+extra si la pantalla es más alta), radio 30, borde 2 `bordeTarjeta`; título "ALARMAS Y AVISOS" `textoTitulo`; línea y 737; lista desde y 739: filas de alto mínimo 72 con barra vertical 12 px (radio 3) del color de prioridad y texto 24; vacío "Sin alarmas ni avisos activos" 28 `textoVacio` centrado. **Fila de acciones** (y 1615, alto 110): ABRIR/CERRAR PUERTA x 41 ancho 298 (degradado vertical `abrirPuertaArriba`->`abrirPuertaAbajo`, radio 14, sombra Y 3; círculo 84 con borde 4 blanco en x 64 con el icono de puerta png; texto 17 Medium blanco desde x 172, línea base 1676) o `IndicadorPuerta` si la puerta no tiene actuador; botón CARGA x 365 hasta 790 (radio 14, borde 2, icono de código de barras de 4 barras + "CARGA" 22 + resumen 18; fondo `advertenciaFondo`/`advertencia` si es requerida, si no `puertaCerradaFondo`/`puertaCerradaBorde`); **`DeslizadorInicio`** x 815, y 1616, 332 x 110 ("INICIAR", al completar "INICIANDO"); en falla, botón **RECONOCER FALLA** x 845 ancho 302 (degradado naranja `botonNaranjaArriba`->`botonNaranjaAbajo`, círculo con "!" 40). **Horizontal** (marco 1913,6 x 1196): la cabecera y la tarjeta de sensores quedan a la izquierda (0-1196), la **tarjeta de alarmas pasa a la derecha** (x 1178, y 192, ancho marco-19-15-1178 ~ 702, alto 1196-171-10-15-192 ~ 808) y la fila de acciones sube a y = 1615 - 721 = 894 (botón CARGA hasta x 720, RECONOCER FALLA 402 ancho en x 745).

##### 5.5 Ciclo en curso (vertical)
Mismo encabezado, tarjeta principal y cabecera que Preciclo (CICLO ACTIVO / PROGRAMA / ESTADO), con estas diferencias: en marcha el estado muestra círculo 80 en (970, 254) `estadoEjecucion` con **`IconoEjecucion`** 72 (anillo de flechas girando 6 s/vuelta horario + engranaje 4 s/vuelta antihorario, ambos blancos) y "EN EJECUCIÓN" verde; terminado muestra check/"!" (`estadoEjecucion` si exitoso, `naranjaEstado` si no) y el resultado. **Barra de fases** (`BarraFases`, sobre y 480): n círculos (6 posibles: precalentamiento, vacío, calentamiento, esterilización, descompresión, secado; según el programa) de diámetro 85 con centros repartidos entre x 128 y x 1068; conector de 7 de alto (y 477) entre círculos; etiqueta de la fase 13,5 SemiBold centrada con línea base 550 (colores `faseEtiqueta` / `faseEtiquetaActiva` / `fasePendienteEtiqueta`). **Tarjeta de sensores** desplazada +151 (x 34, y 576, mismas celdas y números que Preciclo). **Gráfica** (`GraficaCiclo`): x 33, y 804, ancho 1129, alto 794 (se estira con el alto extra). **Reloj/progreso** (parte baja, línea base 1656+extra): "Tiempo transcurrido" Arial Bold 48 centrado en x 426,5 con rótulo 19 (línea base 1681) y, a la derecha (x 740, ancho 440), el progreso de la fase activa en Arial Bold 40 con rótulo "PROGRESO DE FASE" 19 centrado en x 960; **barra de progreso** en x 39, y 1691+extra, ancho 1118, alto 32, radio 16, pista `fondoPista`, relleno degradado horizontal `progresoInicio`->`progresoFin`. **Barra inferior personalizada** (y 1746+extra): celda izquierda equipo (Modelo/Serie), celda central avatar de usuario (88), celda derecha: `DeslizadorInicio` variante cancelar 235 x 88 en x 812 (y 22), con icono `detener`; al terminar el ciclo se reemplaza por el botón CONFIRMAR 235 x 88 (degradado `confirmarArriba` #08AA41 -> `confirmarAbajo` #01501E, radio 14, círculo 65 borde 2 blanco con check 48, texto "CONFIRMAR" 13 Medium desde x 95) o, mientras la cámara no es segura, el indicador ámbar "Terminando"/"Esperando condiciones de apertura: m:ss" (celda derecha completa, margen 12, alto 100, radio 14, `advertenciaFondo`/`advertencia`, texto 16). **Fin de ciclo no exitoso:** `PanelFinCiclo` sustituye a la gráfica (misma caja y radio 30, borde `graficaBorde`): título 36 Bold (`peligroTexto`, o `advertenciaTexto` para observaciones) en (48, 36); botón "Ver gráfica" (alto 66, radio 8, borde 2 `accionPrimario`, texto 24 SemiBold) a la derecha; divisor 2; acordeón de alarmas (rótulo 19 Bold con tracking 1,5, filas, "Sin alarmas…" 24); `PildoraFinCiclo` (alto 58, radio 29, rojo `peligroFondo`/`peligroTexto` o ámbar; punto 14; texto 22 SemiBold con cuenta regresiva de 30 s) cuando se ve la gráfica y regreso automático al panel tras 30 s sin toques. **Barras de aviso:** "Sin conexión" `fondoSutil` y tarjeta de seguridad (borde 1,5 `alarmaAlta`) sobre la gráfica en y 170, ancho 960 (hz: min(960, W-140)). **Pantalla completa de la gráfica:** capa `FondoApp` + `GraficaCiclo` en x 33, y 40, ancho 1129, alto H-80 con botón CERRAR. **Horizontal:** la gráfica pasa a la derecha (x 1192, y 192, ancho marco-19-16-1192 ~ 686, alto hasta y ~ 1001) y la tarjeta de sensores/fases queda a la izquierda; el reloj de progreso y la barra se anclan abajo; el botón cancelar/confirmar se centra en la celda derecha de la barra inferior.

##### 5.6 Barra de fases (`BarraFases`, `CirculoFaseLiquido`, `ConectorFase`)
- **Círculo** (diámetro 85 u): estado `pendiente` (relleno `fasePendienteFondo`, borde 1 `fasePendienteBorde`, icono `fasePendienteIcono`), `activa` (aro 2 `faseActivaAro`, líquido degradado horizontal `faseActiva`->`faseActivaFin`), `completada` (lleno con degradado `faseCompletadaInicio`->`faseCompletadaFin`), `fallida` (relleno `alarmaAlta`) o `interrumpida` (`advertencia`), transición de color 200 ms. Icono `fase_<nombre>.svg` 48 centrado, siempre encima. El **líquido** es un polígono (36 pasos) recortado al círculo con superficie ondulada: `nivel` (0..1) con tope 0,90 mientras la fase está activa; `y_sup = ancho*(1-nivel) + amplitud*onda(x)`; amplitud 2 u solo en la activa con datos vigentes (animación 300 ms), onda = `(sin(2πx/λ + φ) + 0,35 sin(2π·1,7x/λ − 1,3φ))/1,35` con λ = 0,85 ancho y φ avanzando 0→2π cada 2500 ms. Sin fracción (null) el nivel indeterminado es 0,25.
- **Conector** (alto 7 u): pista `conectorPendiente`; relleno de izquierda a derecha con degradado horizontal `conectorInicio`->`conectorFin`; ancho del conector = distancia entre círculos - 85 + 2.
- **Vapor y burbujas** (sec. 6.3).

##### 5.7 Gráfica del ciclo (`GraficaCiclo`)
Tarjeta (ancho 1129 u base, alto 794 u, radio 30, `fondoTarjeta`, borde 2 `graficaBorde`). Cabecera: título "GRÁFICA DEL CICLO" 26 Bold `graficaTitulo` (x 48, línea base 62); leyenda en fila (x 88, y 92, spacing 28): punto 20 de color de la serie + nombre 21 (`graficaTexto`); series por defecto temperatura de cámara (`serieGrafica1`, eje izquierdo), temperatura de referencia (`serieGrafica2`, izquierdo), presión (`serieGrafica3`, eje derecho); botón "Tiempos" (x 856, y 43, 154 x 58, radio 6, borde 1,5 `graficaBordeBoton`, texto 20, chevron 14) que abre un desplegable con las fases; botón pantalla completa (x 1037, y 43, 58 x 58, icono 40); en pantalla completa se reemplaza por CERRAR (x 885, 210 x 58). Separador y 146 (2 px `graficaSeparador`). Área de trazado: x de 93 a 1035, y de 279 a 709 (base); cuadrícula horizontal `graficaCuadricula` (1,2 px, la de abajo `graficaEje`), etiquetas de eje Y izquierdo a la izquierda (x 55 alineadas a la derecha) y derecho (x 1075), 20 px `graficaTextoEje`; título de unidad sobre cada eje; marcas del eje X con tick de 6 px y etiquetas bajo el eje (línea base 741), título "Tiempo (min)" 20 `graficaTituloEje` centrado (línea base 779). Eje X: paso elegido entre [1, 2, 5, 10, 15, 30, 60] min tal que haya como máximo 8 intervalos; eje Y: 5 divisiones, máximo = dato*1,05 redondeado con mantisas [1, 2, 2,5, 3, 4, 5, 6, 8] x 10^n. Fases: línea discontinua vertical (`graficaDivisorFase`, 1,5 px, patrón 4-3) desde y 164 hasta el eje en el inicio de cada fase; icono de fase 52 (`graficaIconoFase`) centrado en y 205 si el tramo mide más de 40 de ancho. Curvas: `Shape` con trazo 3 px, uniones y remates redondos. **Cursor:** tocar/arrastrar un dedo mueve la línea vertical (`graficaCursor`) y un globo (`graficaCursorFondo`, borde `graficaCursorBorde`) con hora mm:ss y los valores de cada serie; se oculta a los 5 s sin toques. **Zoom** (dos dedos, X/Y/diagonal, o rueda = X y Ctrl+rueda = Y, factor 1,25): ventana mínima 2 min en X y 10 % de la escala en Y, vuelve a la vista completa a los 20 s sin toques con transición de 300 ms; lupa (56 x 56, `graficaZoomIcono`) indica zoom activo y al tocarla restablece. **Horizontal:** `dw = ancho/escala - 1129` estira el área de trazado a lo ancho; si el ancho es < 1129, la cabecera se compacta (leyenda en y 108).

##### 5.8 Deslizadores (`DeslizadorInicio`, variante "inicio" verde / "cancelar" rojo)
Pista de alto H (110 en Preciclo, 88 en cancelar) y ancho W (332 / 235), radio H/2, `u = H/60`; manija circular de diámetro 54u con margen 3u que se arrastra de izquierda a derecha (completa al llegar al final y entonces emite `completado`; si no, regresa); la pista cambia de color por mezcla `colorPista`->`colorPistaListo` según el progreso (0..1) y el acento `deslizadorAcento`->`deslizadorAcentoListo` (rojo: `deslizadorCancelar*`); texto de reposo (12u Medium, se desvanece con el progreso) con flecha parpadeante a la derecha (10u, opacidad 0,5<->1 cada 1 s) y texto "INICIANDO"/"Cancelando…" al completar; efectos "holográficos": estela (cola de longitud proporcional a la velocidad), manija con anillos giratorios (3 s/vuelta, alfa 0,5/0,3), barrido vertical (2 s), 5 partículas ascendentes (3 s), carril de rayas (2 s). Deshabilitado = opacidad 0,4. En web basta una versión simplificada con las mismas dimensiones y colores.

##### 5.9 Reportes (dashboard, solo lectura, sin sesión)
`FondoApp` + `EncabezadoMenu` (con campana, sin engranaje) + título "REPORTES" 39 SemiBold blanco centrado (y 188) + `Flickable` vertical en x 54, y 262, ancho 1085, alto hasta (barra - 16), `clip`, scroll sin rebote. Barra inferior con dos celdas: Inicio (`home_icon` + "Inicio" 26) y Salir (`logout_icon` + "Salir" 26). Contenido (cada bloque = `Seccion`: radio 24, `fondoTarjeta`, borde 2 `bordeDivisor`, título 30 Bold, margen 24, separación 24): arriba `SelectorPeriodo` (filtros píldora 200x60 radio 30: Diario/Semanal/Mensual/Año, activo `accionPrimario` con texto blanco, inactivo `fondoSutil` con borde 2 `bordeDivisor`; debajo flechas circulares 72 `fondoSutil` y el periodo en 28 Bold) y subtítulo de rango 22 `textoSecundario`; luego **Indicadores** (rejilla 2 columnas, tarjetas ~(ancho-16)/2 x 200, radio 16, borde 1 `bordeDivisor`: título 20, valor 52 Bold, comparación con flecha 16x14 y texto 20 coloreado), **Resultado** (`GraficaDona`: dona con trazo en colores de porción, centro con total 44 Bold, leyenda a la derecha 280), **Ciclos por día** (`GraficaArea` alto 380: área total y fallos), **Por programa** (`ListaProgramasReporte`), **Calendario de ejecución** (`CalendarioEjecucion`: meses en miniatura, estados `futuro/en_curso/sin_operacion/exito/exito_fallo_previo/sin_exito/falto/no_ejecutado`, panel del día 560 de alto con ciclos del día), **Causas de fallo** (filas 24 con contador 28 `peligroTexto` y "›" 36), **Mantenimiento** (`AnilloProgreso` + 3 líneas 20), **Alarmas del periodo** (máx. 8) y **Por operador**; al final los botones Imprimir/Enviar resumen/Enviar consolidado (`BotonPildora`) y una nota 22. En **horizontal** el cuerpo es una rejilla de 2 columnas (spacing 24): izquierda Indicadores, Resultado, Ciclos por día, Por programa; derecha Calendario, Causas, Mantenimiento, Alarmas, Operadores; en vertical una sola columna con el mismo orden. Tocar una causa abre el listado de ciclos con fallo (tarjeta a pantalla casi completa radio 24 con paginación) y tocar un ciclo abre su detalle (`DetalleCiclo`) con Imprimir/Enviar.

##### 5.10 Opciones (marco, cajón de secciones)
`FondoApp` + `EncabezadoMenu` (con campana y engranaje -> Menú). Tarjeta `tarjetaOpciones`: x 19, y 177, ancho 1159, alto hasta (barra - 10), radio 30 `fondoTarjeta`. Hamburguesa (3 trazos 48 x 3,3, spacing 10,5, `textoPrimario`) en (79, 253) con zona táctil 108x100 en (49, 219); título de la sección activa en MAYÚSCULAS 36 Bold con tracking 5 % `textoPrimario`, x 160, línea base y 282 (vertical) / 250 (horizontal). **Cajón/riel** (`marcoRiel`, x 54, y 330 vertical / 297 horizontal): plegado = riel de iconos de 96 de ancho (en horizontal 2 columnas: 96*2+8), abierto = 560 de ancho con fondo `fondoTarjeta`, borde 2 `bordeDivisor`, radio 18 y velo `velo` sobre el resto (animación 180 ms OutCubic); cada entrada `icono` de alto >= 88, icono mono 54 (`textoPrimario`, `accionPrimario` si activa), texto 27 (visible solo con el cajón abierto) y, si activa, fondo `accionFondoTenue` radio 18 con barra izquierda 6 `accionPrimario`; separación 14 (filas) / 8 (columnas). Divisor vertical 2 px `bordeDivisor` en x 54 + riel + 14. **Zona de contenido** `contenidoOpciones`: x 54 + riel + 30, y 330 / 297, ancho 1088 - riel - 30 (horizontal: marco-108 - riel - 30), alto hasta (barra - 30); una `CargadorSeccion` por sección (crossfade 220 ms; las no activas siguen cargadas); banda ámbar de 72 "edición bloqueada" (`advertenciaFondo`, texto 23 `advertenciaTexto`) si el rol/estado no permite editar; barra inferior estándar (Atrás sube un nivel dentro de la sección; Inicio sale conservando la sesión; Cerrar sesión visible) y `DialogoConfirmacion` al salir con cambios sin guardar.

##### 5.11 Una Opciones típica de parámetros (Parámetros del ciclo / del equipo)
- **Parámetros del equipo — entrada:** texto guía y rejilla de **tarjetas de submenú** (2 columnas en vertical, 4 en horizontal, spacing 20): cada tarjeta alto 200, radio 18, `fondoTarjeta`, borde 1, título + descripción (columna a 24 del borde) y "›" a la derecha; luego "Configuración de la máquina" a lo ancho con selectores de segmentos (alto 88: idioma, tema claro/oscuro, unidad de temperatura, unidad de presión) y filas de solo lectura (alto 84: serie, modelo). **Submenú:** encabezado con "‹" volver + nombre; lista de filas de alto 112 (nombre + subtítulo rango/defecto a la izquierda, valor actual con unidad a la derecha, "›"; divisor 1 px `bordeDivisor`), en horizontal 2 columnas (spacing 40); tocar una fila abre la **ventana de ajuste** (`VentanaFlotante`): actual, por defecto, mínimo y máximo, teclado numérico (o interruptor 112x60 para booleanos, opciones para enumerados) y Guardar.
- **Parámetros del ciclo:** vista "programa": `SelectorPrograma` (desplegable) + rejilla de secciones/fases del programa (filas de alto 92: nombre `titulo` con " *" si difiere del defecto, valor en negrita + detalle gris `#808080` a la derecha, "›"; 2 columnas en horizontal con columnSpacing 40), línea 2 px `bordeCampo`, fila de sensores; vista "seccion": cabecera "‹ NOMBRE DE LA FASE" + rejilla de filas de 92 de alto (`GridView`, 2 columnas en horizontal) y leyenda del asterisco; vista "sensores": tarjetas de 170 de alto (radio 14, borde 2) con `SelectorSegmentos` Principal / Referencia / No en uso y botón Guardar (320 de ancho). Banda de error 72 (radio 12) y banda de aviso con botón Cerrar en la parte superior.

#### 6. Animaciones notables

##### 6.1 Intro de arranque (`IntroArranque`, 3,5 s, no se puede saltar)
Un único reloj `t` (0 -> 3,5 s lineal; `duration 3500 ms`) y, en la salida, `s` (0 -> 1 en 1 s). Curvas: `tramo(a,b) = clamp((t-a)/(b-a))`; `outCubic(x) = 1-(1-x)^3`; `inOutQuad(x) = x<0.5 ? 2x² : 1-(-2x+2)²/2`. Fases: `pHalo = outCubic(tramo(0, 0.6))`, `pRevela = inOutQuad(tramo(0.6, 1.4))`, `pDibujo = outCubic(tramo(1.4, 2.2))`, `pBaja = inOutQuad(tramo(2.2, 2.65))`, `pRiel = inOutQuad(tramo(2.6, 3.0))`, `pEslogan1 = outCubic(tramo(2.55, 3.05))`, `pEslogan2 = outCubic(tramo(2.75, 3.25))`, `pTextos = inOutQuad(tramo(3.0, 3.5))`. Capas (de abajo a arriba): (1) fondo (imagen o gradiente) ; (2) tapa `fondoMarinoOscuro` con opacidad `1 - pRevela`; (3) halo (`halo_arranque.png`): radio = ancho*(0,10*pHalo + 1,0*pRevela), tamaño 4*radio, centrado en el logo, opacidad `pHalo*(1-pRevela)`; (4) 3 volutas (`voluta_vapor.png`, ancho 0,14 W, alto x2, x = 0,40/0,52/0,62 W, aparecen a 0,6/0,7/0,8 s, suben 0,07 H, opacidad `0,06*sin(π p)`); (5) logo blanco de 480 de ancho que se "dibuja" abriendo su ancho de 0 a 480 (`pDibujo`) y centrado en y = 0,38 H; (6) línea blanca (alto 3 -> 14, ancho 0,56 -> 0,72 del ancho de referencia, opacidad 0,95 -> 0,25) bajo el logo que baja a y = 0,665 H (`pBaja`) y se convierte en el **riel** de la barra de progreso; (7) barra blanca (alto 14, radio 7, ancho 0,72 * fracción mostrada, opacidad 0,9), visible solo tras la intro, con la fracción del arranque real suavizada 250 ms OutQuad; (8) 2 eslóganes blancos 46 Regular ("Tecnología para esterilizar." y "Ingeniería para responder.", y = 0,475 H y 0,515 H, suben 10 al aparecer, opacidad 0,95*p); (9) nombre del proceso en curso (36 Medium blanco, `arranque.<proceso>`, opacidad 0,90*`pTextos`) 34 bajo la barra; (10) pie "Software v{version}" 30 Medium `textoFechaReposo` en y = 0,935 H. Salida (cuando el backend terminó): todo se desvanece con `visibleSalida = 1 - inOutQuad(clamp((s-0,4)/0,6))` y el último cuadro es el Reposo. Fallo bloqueante: congela `t` y `s` y muestra una tarjeta de alarma (radio 16, `fondoTarjeta`, `FilaAlarma` roja). Sin progreso durante 20 s = fallo. Sin parpadeos ni pulsos repetidos; todo ocurre una sola vez. **Horizontal:** logo en y = H/2 - 270 y proporciones de la banda calculadas sobre el ancho de referencia 1200.

##### 6.2 Llenado de fases (`BarraFases` + `CirculoFaseLiquido` + `ConectorFase`)
Cada cambio del arreglo `fases` (`{fase, estado, fraccion}`) se compara con el anterior y elige un modo por círculo: `fijar` (sin animar; en la primera carga, 2 s tras mostrar la pantalla, cambio de ciclo o de lista), `fraccion` (el nivel sube linealmente 950 ms o baja 1200 ms OutCubic hacia `min(fraccion, 0,90)`), `cierre` (una fase pasa a completada: sube a 1,0 en 300 ms OutCubic y 300 ms después el **conector** siguiente se llena 600 ms InOutQuad; la siguiente fase activa entra con retardo 300+600 ms y sube 700 ms OutCubic), `salto` (varias completadas a la vez: 400 ms OutQuad) y `terminacion` (fallida/interrumpida: nivel a 0 y color de aviso en 200 ms). La fracción por fase la calcula el backend (`GET /cycle/current/progress`); la UI solo dibuja. Mientras el ciclo corre el nivel de la fase activa nunca pasa de 0,90.

##### 6.3 Vapor y burbujas decorativas (solo `Rectangle` redondos sobre un `FrameAnimation`, sin canvas ni partículas)
Se vacían al instante si no hay datos vigentes, si el círculo no es visible o si pasa a pendiente/fallida/interrumpida. Tres conjuntos de partículas (círculos con `radius = rv`, `opacity = a`, recortados dentro del círculo de la fase):
- **Vapor del tubo** (tope 90; solo en la fase activa y si el conector anterior está lleno): una partícula cada 0,03 s desde el borde izquierdo (x 1 u, y centro ± 0,25*7 u), velocidad 60 u/s * [0,85-1,15] con ángulo ±13°, vida 2,2-2,8 s, amortiguación `v *= (1 - 2,4 dt)`, giro horario de hasta 48 u/s que ramp en 0,625 s, atraída a un radio objetivo `rt0 - 3*edad` (rt0 = R - 5..10 u) con factor `min(1, 3 dt)`, radio `(2 + 5,5*edad)` u, alfa = pico 0,77 con rampa de entrada del 15 % y salida lineal. Color `faseVaporFondo` por encima de la superficie del líquido y `faseVapor` dentro.
- **Bocanadas** (tope 12; toda fase activa): cada 0,2 s desde la superficie del líquido (x 15-85 % del ancho), `vy = -(14..24) u/s` con aceleración -16 u/s², vx ± 3, vida 1,3-1,8 s, radio `(3 + 4*edad)` u, alfa pico 1,0; mismos colores.
- **Burbujas** (tope 20; solo la última fase completada mientras exista una activa, `burbujasHabilitadas`): cada 0,12 s desde el fondo (x 12,5-87,5 % del ancho, y = fondo - 5 u), suben 18-34 u/s con temblor ±0,25 u por cuadro, radio `r0 (1,8-3,6 u) + 0,6*edad`, alfa fijo 1; relleno `faseBurbujaRelleno`, borde 1,1 u `faseBurbujaBorde`; desaparecen al salir del círculo (rv < 1 tras 0,15 s).
- Paso máx. por cuadro 0,05 s. Estas animaciones solo corren si `_hayAnimacion` (visible, no instantáneo, con alguna partícula o habilitada).

##### 6.4 Otras animaciones
- **Transiciones de contenedor** (`ElementoCompartido`, 320 ms): al tocar una tarjeta (`Movimiento.registrarOrigen`) una "tarjeta fantasma" interpola posición/tamaño/radio/color desde la tarjeta hasta la ventana flotante (`VentanaFlotante`, `PanelModal`, `PanelEquipo`, `VentanaDetalleAlarma`), mientras el velo `velo` aparece (`opacidadFondo`) y el contenido hace fade-in (`opacidadContenido`).
- **Crossfade de secciones de Opciones:** 220 ms (la saliente sigue cargada hasta terminar).
- **Cajón de Opciones:** ancho 96 -> 560 en 180 ms OutCubic y velo 180 ms.
- **Teclado en pantalla:** sube/baja 400 ms (`y` de `parent.height` a `parent.height - altura`; "superior" entra desde arriba).
- **Insignia de campana:** parpadeo 450 ms 1 -> 0,15 -> 1 (infinito) con paro o confirmación de estado seguro pendiente.
- **Icono "En ejecución":** anillo de flechas gira 360° cada 6 s (horario) y el engranaje -360° cada 4 s (antihorario), infinito, solo con la pantalla visible.
- **Deslizador:** parpadeo de la flecha 1 s, anillos 3 s, barrido 2 s, rayas 2 s, partículas 3 s (ver 5.8).
- **Aviso "En espera de cámara segura":** texto con cuenta m:ss (cifras tabulares).
- **Relojes:** actualizan cada 1 s (`Timer 1000`) con la hora del dispositivo.
- **Cursor de la gráfica:** se oculta a los 5 s; zoom se restablece a los 20 s (300 ms InOutQuad).
- **Standby -> Reposo:** corte directo (sin animación propia): `pop` de toda la pila.

#### 7. Orientación principal y cambio en horizontal

- **Principal: vertical 1200 x 1920 (5:8)**, el panel real del equipo (la ventana de prueba de `Main.qml` es 600x960). La orientación horizontal (1920 x 1200, 8:5) se añadió en una tanda posterior (9-nov): el equipo admite las dos según el monitor, decidido por `ancho >= alto` de la ventana (si Windows gira el monitor, la disposición cambia sola). Mismos px, letras, colores, botones y márgenes; solo cambia la disposición.
- **Qué cambia en horizontal (resumen):** (a) el marco útil es ~1913 u de ancho x 1196 u de alto en vez de 1196 x 1917; (b) Menú principal: acciones a la izquierda y resumen en rejilla 2x2 a la derecha; (c) Preciclo: la tarjeta de alarmas pasa a una columna derecha (x 1178, ~702 de ancho) y la fila de acciones sube a y~894; (d) Ciclo en curso: la gráfica pasa a la derecha (x 1192, ~686 de ancho), el resto a la izquierda; (e) Reportes y Opciones: contenido a 2 columnas (Reportes: rejilla de 2 columnas de secciones; Opciones: tarjetas de submenú 4 por fila, listas de parámetros en 2 columnas) y riel del cajón plegado en 2 columnas de iconos; (f) Login/Nuevo usuario/CambioClave: 2 columnas (identidad a la izquierda, formulario a la derecha); (g) modales y paneles limitan su ancho (p. ej. 1300 u en `ModalConfirmacion`, 1400 en `VentanaDetalleAlarma`, 1824 en `PanelEquipo`, 1500 en `PanelModal`) y se centran; (h) el teclado en pantalla pasa su encabezado a un lateral (`encabezadoLateral`) y el panel usa un margen vertical distinto; (i) la intro recalcula las posiciones sobre el ancho de referencia 1200.
- **Regla de proyección:** un único `factor`; el lienzo es flexible en ambos ejes y las pantallas con anclajes y `Layout` reparten el sobrante (sin franjas), por lo que en web conviene un contenedor con `--u` y `grid`/`flex` en vez de posiciones absolutas, reservando las absolutas (en u) para las zonas de maqueta fija (cabecera/sensores de Preciclo y Ciclo, tarjetas del Menú).

*Fin del inventario. La tabla de paleta (sec. 3.5) está generada automáticamente de `Tema/Colores.qml`.*


## Anexo A2

### A2 - Programas de fábrica y máquina de estados del ciclo (inventario para el simulador JS)

Solo lectura sobre `C:\Users\tecni\Documents\codigo_autoclave` (rama dev). Rutas relativas a `src/autoclave/` salvo que se indique. Donde digo "PROPUESTO" no hay dato en el repo: es una estimación mía para la demo. "REAL" = sale del código o de los JSON.

Aviso: `cycles/user/*.json` (copias de usuario) en este árbol difieren de las de fábrica (11 a 23 claves por programa; `liquidos` solo difiere en `nombre_clave`); el hospital las edita y la suite las reescribe. Todo lo de abajo sale de `cycles/factory/*.json`, que es lo que se siembra en un equipo nuevo (`utils/resources.py:141-160`). Hay 6 programas de fábrica (1..6). El programa por defecto al arrancar es `bowe_dick` (`backend/context.py:183`).

#### 1. Tabla por programa de fábrica

Rutas JSON en `cycles/factory/<archivo>`; abreviaturas: bd = bowe_dick.json, i134 = instrumental_134.json, i121 = instrumental_121.json, liq = liquidos.json, tex = textiles.json, prion = prion.json. Textos i18n: `i18n/es.json:1828-1848` y `i18n/en.json:1828-1848` (clave `ciclos_fabrica.<id>.nombre`; `nombre_clave` está en la línea 5 del JSON, prion línea 6).

| Nº | cycle_id (archivo:3) | nombre_clave | Texto es | Texto en |
|---|---|---|---|---|
| 1 | `bowe_dick` | `ciclos_fabrica.bowe_dick.nombre` | Bowie & Dick | Bowie & Dick |
| 2 | `134_instrumental` | `ciclos_fabrica.134_instrumental.nombre` | Instrumental 134°C | Instruments 134°C |
| 3 | `instrumental_121` | `ciclos_fabrica.instrumental_121.nombre` | Instrumental 121°C | Instruments 121°C |
| 4 | `liquidos` | `ciclos_fabrica.liquidos.nombre` | Líquidos | Liquids |
| 5 | `textiles` | `ciclos_fabrica.textiles.nombre` | Textiles | Textiles |
| 6 | `prion` | `ciclos_fabrica.prion.nombre` | Prion 134°C | Prion 134°C |

Parámetros de fábrica (archivo:línea de la clave; en los JSON largos el valor está en la línea siguiente):

| Parámetro | 1 Bowie&Dick | 2 Instr.134 | 3 Instr.121 | 4 Líquidos | 5 Textiles | 6 Prion |
|---|---|---|---|---|---|---|
| `globals.tipo_carga` | sólido (bd:21) | sólido (i134:21) | sólido (i121:61) | **líquido** (liq:61) | sólido (tex:61) | sólido (prion:22) |
| `habilitado` | ausente = true | ausente = true | ausente = true | ausente = true | ausente = true | **false** (prion:5; lo habilita un técnico) |
| Temp. esterilización °C | 134 (bd:89) | 134 (i134:88) | 121 (i121:422) | 121 (liq:422) | 121 (tex:422) | 134 (prion:89) |
| Tiempo esterilización min | **3,5** (bd:90) | 3,5 (i134:89) | **15** (i121:430) | 15 (liq:430) | **30** (tex:430) | **30** (prion:90) |
| `calentamiento.temperatura_calentamiento` | 134 (bd:63) | 134 (i134:63) | 121 (i121:257) | 121 (liq:257) | 121 (tex:257) | 134 (prion:64) |
| `presion_add_esterilizacion` kPa | 15 (bd:92) | 15 (i134:91) | 11 (i121:444) | 15 (liq:444) | 11 (tex:444) | 15 (prion:92) |
| Precalentamiento `tiempo_precalentamiento` min | 0 = saltado (bd:26) | 0 (i134:26) | 0 (i121:74) | 0 (liq:74) | 0 (tex:74) | 0 (prion:27) |
| `presion_precalentamiento` kPa | 350 (bd:27) | 200 (i134:27) | 200 (i121:81) | 200 | 200 | 200 (prion:28) |
| Prevacío tipo A: `conteo_pulso_a` | 4 (bd:31) | 4 (i134:31) | 4 (i121:98) | **0 = sin prevacío** (liq:98) | 4 (tex:98) | 4 (prion:32) |
| Prevacío A: presión alta / baja kPa abs | **160 / 50** (bd:32, bd:34) | 80 / 30 (i134:32, 34) | 80 / 30 (i121:104, 117) | 80 / 30 (sin uso) | 80 / 30 | 80 / 30 (prion:33, 35) |
| Prevacío A: hold alto / bajo (s) | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Prevacío B, C, D | conteo 0 (se saltan) | idem | idem | idem | idem | idem |
| Prevacío timeouts / inicio | `timeout_bajo` 10 min, `timeout_alto` 10 min, `presion_inicio_vacio` 10 kPa sobre atm, `timeout_descompresion` 5 min (bd:56-59) | igual | igual | igual | igual | igual |
| Secado `modo` (1..3) | 1 (bd:107) | 1 (i134:105) | 1 (i121:538) | 1 | 1 | 1 (prion:106) |
| Secado `tiempo_secado` min | **2** (bd:108) | 2 (i134:106) | 2 (i121:545) | **0 = saltado** (liq:545) | 2 (tex:545) | **30** (prion:107) |
| Secado otros | `presion_chaqueta_secado` 200, `rango_chaqueta_secado` 30, `presion_baja_secado` 20, `presion_alta_secado` 80, `timeout_pulso` 10 s | igual | igual | igual | igual | igual |
| Descompresión `modo` (0..5) | 1 (bd:116) | 1 (i134:114) | 1 (i121:593) | **4** (liq:593) | 1 (tex:593) | 1 (prion:115) |
| `presion_fin_descompresion` (kPa sobre atm) | 10 | 10 | 10 | 10 | 10 | 10 |
| Modo 4 (solo líquidos) | no usado | no usado | no usado | `presion_camara_enfriamiento` **300** kPa abs, `temperatura_enfriamiento` 80 °C, `presion_despresurizacion_chaqueta` 20 (sobre atm), `timeout_despresurizacion_chaqueta` 3 min, `timeout_presurizacion_enfriamiento` 3 min, `margen_fallo_contrapresion` 10, `timeout` 120 min (liq:664+) | no usado | no usado |
| `globals.F0` / `F0_objetivo` | false / 12 (bd:14-15) | false / 12 (i134:14-15) | false / 12 (i121:14, 18) | false / 12 (liq:14, 18) | false / 12 (tex:14, 18) | false / 12 (prion:15-16) |
| `finalizacion.apertura_automatica` | false (bd:174) | false (i134:172) | false (i121:811) | false (liq:811) | false (tex:811) | false (prion:173) |
| `finalizacion` otros | `tiempo_espera_apertura` 60 s, `temp_max_apertura` 80 °C, `timeout_temperatura` 30 min | igual | igual | igual | igual | igual |
| `impresion_carga` | "ninguna" (bd:23; `core/managers/catalogo_parametros.py:109-121`) | lote_elementos | lote_elementos | lote_elementos | lote_elementos | lote_elementos |

Otros parámetros relevantes (iguales en los 6 salvo lo indicado; ejemplo `instrumental_134.json`):
- `calentamiento` (i134:62-81): `presion_add_calentamiento` 11, `presion_add_liquido_calentamiento` 15 (solo carga líquida), `histeresis_cierre_camara` 3, `timeout_calentamiento` 60 min, `factor_calentamiento` 50 %, `rango_calentamiento_temp/pres` 2, `tasa_calentamiento` 50 °C/min, **`tasa_presion` 100 kPa/min (liquidos: 10)**, `tiempo_estable_preesterilizacion` 3 s (**liquidos: 10 s**), `intervalo_segmentos_calor` 2 s, escape lento 1/0 s y rápido 0/10 s, `rango_temp_estabilizacion` 1,0 °C, `timeout_recuperacion_estabilizacion` 5 min.
- `esterilizacion` (i134:83-103): `factor_esterilizacion` 70 %, `margen_chaqueta_est` 8, `intervalo_segmentos_ester` 3 s, `rango_temperatura_ester` 3 °C, `rango_presion_ester` 30 kPa, `brecha_segura_temperatura` 0,3, `brecha_error_temperatura` 0,1, `brecha_segura_presion` 1,5, `brecha_error_presion` 2, escape lento 1/0 s (enclavado abierto), rápido 0/400 s (enclavado cerrado), `timeout_excursion_referencia` 5 min, `max_reinicios_exposicion` 3.
- `globals`: `presion_chaqueta` 300 / `rango_presion_chaqueta` 50 (PREPARADO/PREPARACION), `delta_temp_chaqueta` 1,5, `margen_flujo_chaqueta` 15, `ciclos_multiples` true (sin efecto), sensores `temp_camara` = principal, el resto "no_en_uso" (bd:7-11).
- Reglas: sólidos solo modos de descompresión 0-3 (T29-05, `core/managers/catalogo_parametros.py:349`); F0 solo con `cap.has_liquid_sensor` (equipos de laboratorio): `state_machine/cycle_phases/esterilizacion.py:870`, `services/domain/loop/control_loop.py:1457`.

#### 2. ¿Cuál es el programa "Test"?

- **No existe ningún programa o tipo "Test".** Búsqueda en `src/` (json, py, qml), `docs/mis_plans`, `docs/referencia`, `docs/arquitectura` de "vacuum test", "test de vacío", "prueba de vacío", "prueba/test de fugas", "leak", "helix": sin coincidencias como funcionalidad. "Bowie/bowe" solo aparece en el programa de fábrica `bowe_dick`, en `catalogo_parametros.py:109-121` (su `impresion_carga` por defecto "ninguna"), en `backend/context.py:183` (programa por defecto) y en un texto de alarma (`state_machine/alarms/catalogo.py:376`: "revise la eliminación de aire (prevacío, prueba de Bowie & Dick)").
- **El que corresponde a "Test" es Bowie & Dick (nº 1, `bowe_dick.json`)**: ciclo sólido a **134 °C, 3,5 min**, prevacío 4 pulsos **vacío 50 kPa abs / vapor 160 kPa abs** (alta 160 frente a 80 de los instrumentales), secado 2 min, descompresión modo 1, `impresion_carga` "ninguna". Es el único cuyo propósito es una prueba y no una carga.
- **Prueba de vacío / fugas: no está implementada.** Solo aparece como idea futura en `docs/mis_plans/planeacion_mejora_secado.md:88` ("M5. Vacío final con la cámara vacía y fría y prueba de fugas (vacío sostenido; criterio EN 285: 0,13 kPa/min como máximo)") y `:228` ("Bowie & Dick y prueba de fugas sin precalentamiento de carga", cambios de software futuros). Para la demo habría que inventarla (sección 5.10).
- En la UI el programa se llama "Bowie & Dick" en ambos idiomas; no hay etiqueta "Test".

#### 3. Estados de la máquina y secuencia de fases

##### 3.1 Estados globales (`state_machine/machine/enum_global.py:3-10`, orquestación `state_machine/state_machine.py:136-260`)
`PREPARACION`, `PREPARADO`, `CICLO`, `FALLA` (EMERGENCIA/HIBERNACION retirados; el paro es la bandera `PARO_EMERGENCIA`).
- PREPARACION -> PREPARADO cuando `preparacion.run()` devuelve True (chaqueta y drenaje en banda; avisos PRE-01..06; `state_machine.py:165-169`).
- PREPARADO -> CICLO si el equipo está listo y el operador pulsó iniciar (`START_CICLO` tras `POST /cycle/start`); entrada inmediata (`state_machine.py:175-198`). En PREPARADO la chaqueta se mantiene a `presion_chaqueta` ± `rango` (`states/preparado.py`, `control_banda.py`).
- CICLO -> resultado: `COMPLETADO` -> PREPARADO; `FALLO` -> FALLA; `CANCELADO` -> PREPARADO (`state_machine.py:217-238`). FALLA -> PREPARACION con el reconocimiento (`/fault/reset`). Tick del lazo de control 0,5 s (`services/domain/loop/control_loop.py:93-99`).
- Tras COMPLETADO de líquidos 4/5 queda el aviso "abrir la puerta de descarga" (`vaciado_chaqueta` PENDIENTE/EN_CURSO/HECHO; 30 s al abrir la puerta).

##### 3.2 Pipeline de fases (`state_machine/states/ciclo.py:205-212`; `run()` 1171-1475)
Siempre existen las 6 instancias; una fase "saltada" devuelve COMPLETADO en su primer `update()`. `fase_ciclo` que publica el backend: `PRECALENTAMIENTO, PRE_VACIO, CALENTAMIENTO, ESTERILIZACION, DESCOMPRESION, SECADO`, luego `COMPLETADO`, o `FALLO_<FASE>`, `CANCELADO`, `EMERGENCIA`, `SENSOR_AUSENTE`, `FALLO_SUMINISTRO`, `FALLO_CONEXION` (`ciclo.py:98-99`, `core/runtime/progreso_ciclo.py:15-37`). Códigos del ticket: PH, PV, H, S, E (fin), F (fallo) (`services/domain/logging/cycle_logger.py:62-71`).

Fases que aplican al programa (`progreso_ciclo.fases_aplicables`): precalentamiento si `tiempo_precalentamiento != 0`; vacío si hay bomba y algún conteo de pulso > 0; calentamiento, esterilización y descompresión siempre; secado si hay bomba y `tiempo_secado != 0`. Con los valores de fábrica: Líquidos = calentamiento, esterilización, descompresión (3 fases); los otros cinco = vacío, calentamiento, esterilización, descompresión, secado (5 fases).

##### 3.3 Fase por fase

**PRECALENTAMIENTO** (`cycle_phases/precalentamiento.py`): sostiene la chaqueta. `tiempo_precalentamiento == 0` -> COMPLETADO inmediato (l.46-48); de fábrica siempre saltada. Si no: vapor_chaqueta ON hasta `pres_chaqueta >= presion_precalentamiento` (l.84-94), luego bang-bang sosteniendo `tiempo_precalentamiento` min (l.96-112); timeout `timeout_precalentamiento` (10 min) -> FALLO.

**PRE_VACIO** (`cycle_phases/prevacio.py`; sin bomba o todos los conteos 0 -> saltada, l.100-102, 128-129). Tipos A, B, C, D en orden (solo A activo de fábrica). Por pulso, sub-estados publicados en `sub_estado_ciclo` (l.53-58, 135-249):
1. `DECOMPRESION`: descompresión rápida ON si `P > atm + presion_inicio_vacio` (10 kPa) hasta bajar a ese valor; timeout `timeout_descompresion` 5 min -> FALLO CIC-20.
2. `VACIO_BAJO`: bomba_vacio + vacio_camara ON hasta `P <= presion_baja_pulso_x`; timeout `timeout_bajo` 10 min -> FALLO.
3. `HOLD_BAJO`: mantiene `tiempo_adicional_bajo_x` s (0).
4. `APAGANDO_VACIO`: apaga la bomba y 0,15 s después el vacío (`_STAGGER_APAGADO_VACIO`, l.67).
5. `VAPOR_ALTO`: vapor_camara + descompresión lenta ON hasta `P >= presion_alta_pulso_x`; timeout `timeout_alto` 10 min -> FALLO.
6. `HOLD_ALTO`: `tiempo_adicional_alto_x` s (0). Cierra vapor y lenta; siguiente pulso o tipo.
`estado.prevacio_progreso` = "A  2/4" (l.340-345).

**CALENTAMIENTO** (`cycle_phases/calentamiento.py`, `update()` l.637-1085): dos tramos sin retroceso.
- **RAMPA**: `vapor_camara` en PWM de duty continuo (`intervalo_segmentos_calor` 2 s) = min(duty_tasa [limita `tasa_calentamiento` °C/min y `tasa_presion` kPa/min, medidos en ventana de 10 s], duty_proximidad [aproximación a t_obj/p_obj con piso `1 - factor_calentamiento/100`], duty_calidad_vapor [corta a 0 si T > t_obj-3 K pero P < Psat(T)-2]); duty 0 si `P >= Psat(t_obj) + presion_add_calentamiento` (techo; 315,2 kPa a 134 °C). p_obj = Psat(t_obj). Escapes lento (1 s on / 0 off = abierto fijo) y rápido (0 on = cerrado) en paralelo.
- **Enclave de t_obj** (PAM-01/02): T >= t_obj sostenida 5 s (`_ENCLAVE_T_OBJ_SOSTENIDO_S`, l.189) -> fija `P_trabajo = clamp(P, Psat(t_obj), tope)` y `d = P_trabajo - Psat` (publica `estado.presion_trabajo`/`desfase_trabajo`).
- **ESTABLE_PREESTERILIZACION**: entrada con `T >= t_obj` y `Psat(t_obj)-2 <= P <= P_trabajo+1` (l.1013-1025). Banda: `t_obj <= T <= t_obj + rango_temp_estabilizacion (1 °C)` y `Psat-2 <= P <= Psat + presion_add_calentamiento`; en sólidos además coherencia T-P (|Tsat(P)-T| <= 1 K y exceso de aire <= `min(presion_add, Psat(T+2)-Psat(T))`). Ventana continua `tiempo_estable_preesterilizacion` (3 s; líquidos 10 s) -> COMPLETADO. Timeout de fase `timeout_calentamiento` 60 min -> FALLO; si no converge en `timeout_recuperacion_estabilizacion` 5 min -> FALLO.
- **Líquidos** (`presion_add_liquido_calentamiento` 15): la rampa apunta a `Psat + 15` hasta enclavar T_obj (empuje), luego baja a `Psat(t_obj)+1`.
- **Modo chaqueta** (solo equipos con `has_full_jacket` y `vapor_chaqueta`/`pres_chaqueta`; si no, modo cámara; `installation/profile.py`, `modo_vapor`): `vapor_camara` abierta fija y el PWM va a `vapor_chaqueta`; aislamiento VCH-AIS (`aislamiento_camara.py`); en ESTABLE y líquidos la chaqueta la decide la **cascada** (`cascada_chaqueta.py`: niveles baja/banda/alta, `KI_CRI` 0,15, histéresis 3 kPa, tope baja = min(375-10, 350) = 350 kPa).

**ESTERILIZACION** (`cycle_phases/esterilizacion.py`, `update()` l.852-1117): al entrar arranca el conteo `tiempo_esterilizacion * 60` s (`_timer_fin`); no hay tramo de aproximación. Sub-estados:
- `RECUPERACION`: vapor_camara ON continuo hasta `P_control_max = Psat(T_est) + presion_add_esterilizacion` (134 °C: 319,2; 121 °C con add 11: 216,0; liquidos add 15: 220,0), con histéresis de 2 kPa. Entra si `T < T_est + brecha_segura_temperatura (0,3)` o `P < Psat(T_est) + brecha_segura_presion (1,5)`; sale con T >= T_est + 0,6 y P >= Psat + 2,5 (l.1017-1030; `_HIST_RECUP_*` l.157-158).
- `PWM_ACTIVO`: vapor_camara en PWM (`factor_esterilizacion` 70 % off sobre `intervalo_segmentos_ester` 3 s) dentro de la banda `[P_sp-2, P_sp+1]`, con `P_sp = Psat(T_est + 0,3 + 0,3)` (A14-M1; 134 °C = 309,57 kPa; 121 °C = 208,94) o la heredada de PAM-04 (`Psat(T_est) + d`); techo `P_control_max` (l.754-818).
- En modo chaqueta el PWM se reemplaza por la cascada (CAS-02; `factor_esterilizacion` e `intervalo` no se usan).
- Escapes en paralelo: lenta enclavada abierta, rápida cerrada.
- Fallas (debounce acumulado 5 s dentro de 10 s, `debounce_acumulado.py`; siempre contra T_est fija): T > T_est + `rango_temperatura_ester` (3), T < T_est - `brecha_error_temperatura` (0,1), P > Psat + `rango_presion_ester` (30), P < Psat - `brecha_error_presion` (2); en sólidos aire (CIC-12) y sobrecalentado (CIC-13, dT < -2 K); Referencias (C-13): una excursión detiene y **reinicia** el conteo; CIC-14, CIC-17.
- COMPLETADO: sin F0 cuando `now >= _timer_fin` y sin Referencia fuera de banda ni falla en conteo (l.1079-1098). Con F0: además `f0_acumulado >= F0_objetivo` (12 min); timeout `2 * tiempo_esterilizacion` -> FALLO (l.1100-1116).
- Publica `estado.exposicion_restante_s` y `exposicion_total_s`.

**DESCOMPRESION** (`cycle_phases/descompresion.py`): primero `tiempo_pre_despresurizacion` s (0). Luego por `descompresion.modo` (timeout `modo_N.timeout` -> FALLO):
- Fin de los modos 1..5: `P <= atm + presion_fin_descompresion` (10 kPa; T29-03); modo 0: `P <= atm + rango_presion_atm`. `_finalizar()`: si P < atm - rango abre aire atmosférico; si no deja abierta la válvula de reposo del modo (`valvula_reposo.py`).
- Modo 0: espera pasiva. Modo 1: `descompresion_rapida` ON (timeout 10 min). Modo 2: `descompresion_lenta` (pulsada con `escape_lento_on/off`; 1/0 = continua; timeout 30). Modo 3: lenta hasta `P <= presion_cambio` (150 kPa abs) y luego rápida (timeout 30).
- **Modos 4 y 5 (líquidos con contrapresión; `_tick_sub_enfriamiento`, `enfriamiento_contrapresion.py`)**, sub-etapa "enfriamiento": `aire_comprimido_camara` reafirmado cada 3 s mientras `P < max(presion_camara_enfriamiento, P_min + 2)`; `descompresion_chaqueta` abierta fija; el modo 5 además `descompresion_lenta`; condiciones enclavadas (a) `P >= presion_camara_enfriamiento` (300 kPa abs en líquidos) y (b) chaqueta <= atm + `presion_despresurizacion_chaqueta` (20); con (a) y (b) abre `agua_chaqueta`. P_min = Psat(T_Principal) + 30 kPa (`MARGEN_CONTRAPRESION_LIQUIDO`, `catalogo_parametros.py:451`): 10 s bajo -> aviso CIC-25, 60 s -> FALLO CIC-24; topes CIC-22 (chaqueta no despresuriza en 3 min) y CIC-23 (cámara no presuriza en 3 min). Pasa a la sub-etapa "descompresion" cuando el Principal <= `temperatura_enfriamiento` (80 °C) en 3 lecturas seguidas: cierra aire y agua, abre `descompresion_chaqueta` y `descompresion_rapida` (modo 5 con `descompresion_lenta_rapida` true: primero lenta hasta `presion_cambio`), hasta `P <= atm + 10`.
- Publica `estado.descompresion_enfriando` (True mientras enfría).

**SECADO** (`cycle_phases/secado.py`): sin bomba o `tiempo_secado == 0` -> saltada (l.39-46). Al empezar cierra las válvulas de descompresión (l.58-62); `_timer_fin = now + tiempo_secado*60`. Mantiene la chaqueta en `presion_chaqueta_secado ± rango` (200 ± 30). Modo 1: bomba_vacio + vacio_camara ON todo el tiempo; **exige `P < atm - rango_presion_atm` dentro de `timeout_pulso` (10 s)** o FALLO; una pérdida sostenida de vacío (3 lecturas) también falla. Modo 2: igual + aire atmosférico. Modo 3: pulsos VACIO_BAJO (P <= `presion_baja_secado` 20) / AIRE_ALTO (P >= `presion_alta_secado` 80), cada uno con `timeout_pulso`. Publica `secado_transcurrido_s`/`secado_total_s`. Al terminar: bomba/vacío/aire OFF -> COMPLETADO.

##### 3.4 Resultado y entrega de la cámara (tanda 31)
- Tras la última fase: `fase_ciclo = "COMPLETADO"`, resultado pendiente, `run()` devuelve `ESPERANDO_CONFIRMACION` hasta `/cycle/acknowledge` (`ciclo.py:1380-1395`). Mientras tanto `_mantener_valvula_reposo` (`ciclo.py:834-862`): si `P < atm - rango` cierra la descompresión y abre aire atmosférico; con las puertas cerradas el aire de reposo queda abierto salvo sobrepresión; si no, deja la válvula del modo.
- **Entrega** (`states/entrega_camara.py`): "entregada" cuando `camara_segura.evaluar` no da motivos (presión de cámara en `[atm - rango_presion_atm, atm + rango_presion_atm]` = 75 ± 5 kPa y Principal <= `temp_max_apertura` 80 °C; `core/runtime/camara_segura.py:1-8`), con datos vigentes, sin sellado y **3 tramas AI distintas seguidas** (`LECTURAS_ENTREGA = 3`, l.27). Tras COMPLETADO espera además `tiempo_espera_apertura` (60 s) solo si `apertura_automatica` es true (de fábrica false => 0 s; `ciclo.py:1080-1100`). Pasado `timeout_temperatura` (30 min) activa CIC-07 y sigue esperando. Una vez entregada no se retira.
- `/cycle/acknowledge` sin entrega -> 409 `camara_no_entregada`; `forzar: true` solo ingeniero con contraseña (`backend/rutas/ciclo.py:703+`).
- **FALLO**: protocolo de fallo (`protocolo_fallo.py`), `fase_ciclo = "FALLO_<FASE>"`, `ESPERANDO_CONFIRMACION`; al confirmar -> FALLA -> (reconocer) PREPARACION. **CANCELADO** (`CICLO_CANCELADO` por `POST /cycle/abort`; el operador desliza "cancelar"): `fase_ciclo = "CANCELADO"`, protocolo, confirmar -> PREPARADO.

#### 4. Fórmulas

##### 4.1 Saturación IAPWS-IF97 región 4 (`core/runtime/steam.py:1-75`), T en °C y P en kPa absolutos
Constantes n1..n10 (tabla 34, `steam.py:14-25`):
```
n = [ 0.11670521452767e4, -0.72421316703206e6, -0.17073846940092e2,  0.12020824702470e5, -0.32325550322333e7,
      0.14915108613530e2, -0.48232657361591e4,  0.40511340542057e6, -0.23855557567849,    0.65017534844798e3 ]
```
Psat(T) (ec. 30; T en K = °C + 273.15; resultado en MPa, x1000 = kPa):
```
v = T + n[8] / (T - n[9])
A = v^2 + n[0]*v + n[1]
B = n[2]*v^2 + n[3]*v + n[4]
C = n[5]*v^2 + n[6]*v + n[7]
Ps[MPa] = ( 2*C / ( -B + sqrt(B^2 - 4*A*C) ) )^4
```
Tsat(P) (ec. 31; P en MPa = kPa/1000):
```
b = P^0.25
E = b^2 + n[2]*b + n[5]
F = n[0]*b^2 + n[3]*b + n[6]
G = n[1]*b^2 + n[4]*b + n[7]
D = 2*G / ( -F - sqrt(F^2 - 4*E*G) )
Ts[K] = ( n[9] + D - sqrt( (n[9]+D)^2 - 4*(n[8] + n[9]*D) ) ) / 2        ; T_C = Ts - 273.15
```
Validez 0,01 a 373,946 °C (0,611657 a 22064 kPa); fuera de rango, P <= 0 o no finito -> ValueError.

Puntos de control, calculados ejecutando ese código (coinciden con CLAUDE.md): Psat(121) = 205,04; Psat(121,1) = 205,69; Psat(134) = 304,20; Psat(100) = 101,42; Psat(105) = 120,9; Psat(110) = 143,38; Psat(115) = 169,18; Psat(125) = 232,22; Psat(130) = 270,26; Psat(135) = 313,2; Psat(80) = 47,41; Psat(134,6) = 309,57; Psat(121,6) = 208,94. Tsat(30) = 69,10; Tsat(50) = 81,32; Tsat(75) = 91,76; Tsat(80) = 93,49; Tsat(85) = 95,13; Tsat(100) = 99,61; Tsat(150) = 111,35; Tsat(160) = 113,30; Tsat(200) = 120,21; Tsat(300) = 133,53; Tsat(310) = 134,65.

##### 4.2 Presión atmosférica por defecto
- Valor de equipo `presion_atmosferica` = **75 kPa** (absoluto, rango 50-110, solo lectura, calibrable en sitio): `config/global_params.json:25`; el código la lee con el nombre `"presion_admosferica"` (alias, `core/managers/config_manager.py:32`). Es la de Bogotá.
- Si la config no responde el código cae a **101,3 kPa** (`cycle_phases/base_fase.py:96-97`, `ciclo.py:848`).
- `rango_presion_atm` = 5 kPa (`global_params.json:4`; el código cae a 20 solo si falta). Otros del equipo: `presion_alivio_camara`/`presion_alivio_chaqueta` 385, `presion_suministro_vapor` 350, `presion_fondo_escala` 400, `presion_max_chaqueta_control` 375, `temp_max_apertura` 80, `timeout_aislamiento_camara` 3 min (`global_params.json:2-26`).
- Para la demo usar atm = 75 kPa abs: "atm + 10" = 85, banda de cámara segura = 70..80.

##### 4.3 F0 (`core/runtime/letalidad.py:1-11`)
```
F0_incremento[min] = 10 ** ((T_ref - 121.1) / 10) * dt_min       // z = 10 °C y T_ref = 121.1 °C fijos
```
- Temperatura usada: solo el sensor **Principal** del programa (`control_loop.py:1495`).
- Acumula en `estado.f0_acumulado` mientras `machine_state == CICLO`, `fase_ciclo` en {CALENTAMIENTO, ESTABILIZACION, ESTERILIZACION} (`control_loop.py:36`), `globals.F0` true y equipo con `has_liquid_sensor`; `dt_min` es el tiempo monotonic real entre ticks (un hueco mayor de 2 intervalos no cuenta; sin datos vigentes no cuenta). Se pone en 0 al iniciar el ciclo (`CicloState.reset`).
- Con F0 la esterilización exige tiempo y `F0 >= F0_objetivo` (12 min). Tasa a 134 °C = 19,50 min por min; a 121 °C = 0,977. De fábrica F0 está apagado en los 6 programas.

#### 5. Modelo de simulación propuesto (PROPUESTO salvo lo marcado REAL)

Tick de control real 0,5 s. Para una demo de ~3 min, definir el modelo en tiempo real (min) y comprimir por fase con una tabla de "tiempo de demo". Presiones en kPa absolutos, atm = 75.

##### 5.1 Magnitudes comunes
- REAL: cámara en vapor saturado, `T_camara = Tsat(P_camara)` (con ruido de ±0,1 °C; el sensor llega redondeado a 0,1 °C, `calentamiento.py:148-156`).
- REAL: chaqueta ~300 kPa (`presion_chaqueta` 300 ± 50 en PREPARADO; en CICLO modo chaqueta la consigna es max(Psat(T_est+1,5), Psat(T_est)+add+15) ≈ 328,2 kPa a 134 °C, CLAUDE.md "Chaqueta en ciclo"). T de chaqueta ≈ Tsat(P_chaqueta): 300 kPa -> 133,5 °C. En equipos de mesa (modo cámara) no hay lazo de chaqueta de ciclo: usar 300 kPa estables.
- PROPUESTO: cámara fría inicial ≈ 25-30 °C, 75 kPa (no hay dato real).

##### 5.2 Precalentamiento
Saltado (tiempo 0) en los 6 programas. Si se quisiera mostrar: chaqueta sube de ~250 a `presion_precalentamiento` y sostiene.

##### 5.3 PRE_VACIO (progreso "A n/4")
Por pulso (4 pulsos en Instr./Textiles/Prion; B&D 4 pulsos 160/50):
- DECOMPRESION: P baja a atm+10 = 85 solo si estaba sobre 85 (el primer pulso parte de ~75 y pasa directo).
- VACIO_BAJO: P decae exponencialmente de 85 hacia 30 kPa (Instr.) o 50 (B&D); T = Tsat(P) (≈69 °C a 30 kPa). Duración PROPUESTA 60-90 s por pulso.
- VAPOR_ALTO: vapor_camara + lenta ON, P sube de 30 a 80 kPa (Instr.) o de 50 a 160 kPa (B&D). PROPUESTO 25-40 s (80) y 60-80 s (160).
- Holds 0 s. `detalle_fase.nivel`: "bajo" en DECOMPRESION/VACIO_BAJO/HOLD_BAJO/APAGANDO_VACIO, "alto" en VAPOR_ALTO/HOLD_ALTO (`progreso_ciclo.py`, `_NIVEL_BAJO`).
- Total PROPUESTO de la fase: ~6-8 min reales (4 pulsos x ~1,7 min).

##### 5.4 CALENTAMIENTO (progreso por temperatura; luego "estabilizando")
- Inicio (REAL): P ≈ 80 kPa (Tsat 93,5 °C), el `presion_alta_pulso_a`; B&D 160 kPa (113,3 °C).
- RAMPA: límites REALES `tasa_presion` 100 kPa/min (líquidos 10) y `tasa_calentamiento` 50 °C/min; manda la presión: de 80 a 304,2 kPa son 224 kPa => >= 2,2 min a 100 kPa/min (la proximidad de `factor_calentamiento` 50 % frena cerca del objetivo). PROPUESTO ~3-4 min a 134 °C y ~2 min a 121 °C (125 kPa => >= 1,25 min). Líquidos a 10 kPa/min desde ~75 hasta ~220 (empuje +15): >= 14,5 min reales (derivado de parámetros REALES).
- Enclave: T >= t_obj sostenida 5 s; entra a ESTABLE con T >= t_obj y P en [Psat-2, P_trabajo+1] (~302-311 kPa a 134 °C); estabilización `tiempo_estable_preesterilizacion` 3 s (líquidos 10 s); `detalle_fase` "estabilizando" transcurrido/total.
- Valores en ESTABLE: 134,0-135,0 °C y 304-311 kPa (techo 315,2); a 121 °C: 121,0-122,0 °C y 203-216 kPa.
- Chaqueta (modo chaqueta): sube de 300 a ~328 kPa (cascada en "banda").

##### 5.5 ESTERILIZACION
- Duración REAL: `tiempo_esterilizacion` min (3,5 / 3,5 / 15 / 15 / 30 / 30 según programa); el conteo corre con T >= T_est - 0,1 (si cae falla; si una Referencia sale de banda se reinicia).
- Valores: 134 °C -> cámara oscilando 305-311 kPa (banda [P_sp-2, P_sp+1] = 307,6-310,6, P_sp = 309,57), T 134,3-134,9 °C; 121 °C -> P_sp = 208,94 (banda 206,9-209,9), T 121,3-121,7 °C; líquidos 121 °C igual con add 15 (techo 220). Chaqueta ≈ 328 kPa (134) o ~226 kPa (121, consigna max(Psat(122,5), Psat(121)+11+15)); PROPUESTO para 121.
- PWM visible (modo cámara): vapor_camara 30 % ON / 70 % OFF cada 3 s dentro de banda (REAL: `factor_esterilizacion` 70, `intervalo_segmentos_ester` 3).
- F0 (solo si se activa en la demo): +19,5 min por min a 134 °C; con F0_objetivo 12 se cumple a los ~0,6 min, así que manda el tiempo. Publicar `exposicion_total_s = tiempo*60` y `exposicion_restante_s` decreciente.

##### 5.6 DESCOMPRESION
- Modo 1 (Instr. 134/121, B&D, Textiles, Prion): rápida ON, P baja de ~310 (o ~209) a 85 kPa. PROPUESTO 60-120 s (exponencial; T cae con Tsat(P) de 134 a ~95 °C y luego enfría lento). Timeout REAL 10 min.
- Líquidos (modo 4): REAL en umbrales, PROPUESTO en tiempos (~20-30 min reales en total). Sub-etapa enfriamiento: aire comprimido lleva la cámara a 300 kPa mientras la chaqueta se despresuriza a <= 95 kPa (atm+20) y se abre `agua_chaqueta`; la carga baja de 121 a 80 °C con P >= Psat(T)+30 (a 121 °C: 235 kPa; con 300 fijos sobra). A T <= 80 °C en 3 lecturas: aire y agua OFF, `descompresion_chaqueta` + rápida ON hasta 85 kPa (1-2 min). `detalle_fase` por temperatura (121 -> 80 °C) mientras `descompresion_enfriando`.
- Al final: aire atmosférico si P < atm-5, o válvula de reposo del modo.

##### 5.7 SECADO (B&D, 2, 3, 5 y 6; líquidos saltado)
- Bomba + vacío ON; P baja desde ~85 a < 70 kPa (REAL: debe cruzar atm-5 = 70 dentro de `timeout_pulso` 10 s) y puede profundizar hacia 20-30 kPa (PROPUESTO). Duración REAL `tiempo_secado`: 2 min (B&D, Instr. 134/121, Textiles) o 30 min (Prion). T de cámara cae a 60-80 °C por evaporación (PROPUESTO).
- Chaqueta 170-230 kPa (200 ± 30, REAL).
- Al terminar: bomba/vacío OFF -> COMPLETADO; con el resultado pendiente `_mantener_valvula_reposo` abre aire atmosférico (P < 70) y P sube a ~75 kPa.

##### 5.8 Entrega y confirmación
- P en 70-80 kPa y T <= 80 °C -> hacen falta 3 tramas AI distintas (3 x ~0,2-0,5 s en demo) -> `entrega.entregada = true` y aparece CONFIRMAR. Si T > 80 al terminar, modelar espera con motivo "Temperatura X °C, máximo 80 °C" (`motivos_detalle`); solo hay espera fija de 60 s si `apertura_automatica` true.

##### 5.9 Perfil temporal sugerido para ~3 min de demo (Instrumental 134)
Tiempos reales nominales: prevacío 7 min (PROPUESTO), calentamiento 3,5 min (PROPUESTO), estabilización 3 s, esterilización 3,5 min (REAL), descompresión 1,5 min (PROPUESTO), secado 2 min (REAL) => ~17,5 min; a x6 caben en 3 min. Para programas largos (Textiles 30 min, Prion 30+30 min, Líquidos ≈15 + ~15 de calentamiento + ~25 de enfriamiento) escalar por fase respetando la proporción relativa de `tiempo_esterilizacion`.

##### 5.10 Test de vacío (no existe en el repo)
No hay parámetros reales. Propuesta coherente con la idea de `docs/mis_plans/planeacion_mejora_secado.md:88`: cámara vacía y fría, bomba hasta ~7-10 kPa abs, cerrar el vacío y medir la subida en un periodo de espera; criterio EN 285 <= 0,13 kPa/min. Debe mostrarse como PROPUESTO, no real.

#### 6. Lo que publica el backend durante el ciclo

Rutas FastAPI sin prefijo (`backend/rutas/`). La pantalla sondea `/status` (~200 ms), `/cycle/current/progress` (separado de `/status` a propósito, `rutas/ciclo.py:150-155`) y `/cycle/current/graph`. Ya existe un **backend simulado** que reproduce estas formas desde un ciclo guardado: `simulador/servidor.py` y `simulador/repeticion.py` (referencia de campos mínimos).

##### 6.1 `GET /cycle/current/progress` (`backend/rutas/ciclo.py:150-203`, `core/runtime/progreso_ciclo.py`)
Sin ciclo: `{"activo": false}`. Con ciclo:
```
{
 "activo": true,
 "ciclo_db_id": 123,
 "fase_ciclo": "ESTERILIZACION",          // o COMPLETADO / FALLO_<FASE> / CANCELADO / EMERGENCIA / SENSOR_AUSENTE ...
 "fase_activa": "esterilizacion",         // fase UI: precalentamiento|vacio|calentamiento|esterilizacion|descompresion|secado; null si terminó
 "resultado": null | "exitoso" | "cancelado" | "fallo",
 "fase_terminacion": null | "<fase UI>",
 "fases": [                               // solo las fases que aplican al programa, en orden
   {"fase": "vacio", "estado": "completada"|"activa"|"pendiente"|"fallida"|"interrumpida",
    "duracion_s": 412.0|null,             // completada: duración real; activa: transcurrido; pendiente: null
    "fraccion": 0..1|null,                // llenado del círculo; tope 0.90 mientras no está completada
    "referencia_s": 300.0|null }          // esterilización activa: total de exposición; otras: duración de referencia (último COMPLETADO del programa)
 ],
 "transcurrido_s": 905.2,
 "restante_s": 600.0|null,                // 0 si COMPLETADO; null si cancelado/fallo o sin referencias
 "detalle_fase": null | {...},
 // solo con resultado != null:
 "terminacion": {"tipo": "exitoso|fallo|emergencia|cancelado", "codigo": "CIC-04"|null, "valores": {}, "motivo": str|null,
                 "fase": "<fase UI>"|null, "hora_fin": "ISO"|null, "cancelado_por": str|null,
                 "observaciones": [{"sensor","hora","fase"}]},
 "alarmas_ciclo": [{"codigo","nivel","titulo","descripcion","valores","aparecida","resuelta"}],
 "entrega": {"entregada": bool, "motivos": [str], "motivos_detalle": [...], "espera_restante_s": int|null, "forzable": bool}
}
```
`detalle_fase` según la fase activa (`progreso_ciclo.detalle_fase`, T30-02):
- precalentamiento: `{"tipo":"presion","actual":pres_chaqueta,"objetivo":presion_precalentamiento}`
- vacio: `{"tipo":"prevacio","pulso":n,"total":N,"nivel":"bajo"|"alto"}` (total = suma de conteos A+B+C+D)
- calentamiento: `{"tipo":"temperatura","actual":temp_camara,"objetivo":temperatura_calentamiento}`; en la ventana de estabilidad `{"tipo":"estabilizando","transcurrido_s","total_s"}`
- esterilizacion: `{"tipo":"exposicion","transcurrido_s","total_s","f0":null,"f0_objetivo":null}` (f0 con F0 activo)
- descompresion: `{"tipo":"presion","actual":pres_camara,"objetivo":atm+presion_fin_descompresion}`; modos 4/5 enfriando `{"tipo":"temperatura","actual":..,"objetivo":temperatura_enfriamiento}`
- secado: `{"tipo":"tiempo","transcurrido_s","total_s"}`
Mapeo fase backend -> UI: PRECALENTAMIENTO->precalentamiento, PRE_VACIO->vacio, CALENTAMIENTO->calentamiento, ESTERILIZACION->esterilizacion, DESCOMPRESION->descompresion, SECADO->secado (`progreso_ciclo.py:15-37`). En esterilización activa la `fraccion` sale de `1 - exposicion_restante/exposicion_total`.

##### 6.2 `GET /cycle/current/graph?desde_id=` (`rutas/ciclo.py:206-230`)
`{"ciclo_db_id", "lecturas":[{"id","t_s","fase","fase_ui","temp_camara"/otras sondas,"temp_ref","pres_camara"}]}`; ~1 muestra por segundo; sin `desde_id` devuelve todo.

##### 6.3 `GET /status` (`backend/rutas/sistema.py:576-640`)
Campos que usa la pantalla de ciclo:
```
machine_state: "PREPARACION"|"PREPARADO"|"CICLO"|"FALLA"
fase_ciclo, fase_en_sostenimiento (bool), prevacio_progreso ("A  2/4")
camara_segura (bool), no_abrir, camara_segura_motivo (+_codigo, _valores, _textos), camara_segura_limites
estado_seguro {activo:false, requiere_confirmacion, causa, ...}
card_connected, estado_modulo_es, modulo_es, comunicacion, test_mode_active, avisos_corte_prueba, ui_inactividad_s
doors: {"Puerta 1": "CERRADA|ABIERTA|ABRIENDO|..."}, puertas_con_actuador
vaciado_chaqueta: "INACTIVO"|"PENDIENTE"|"EN_CURSO"|"HECHO"
sensors: {
  temperature: {camara, camara_2, ref, drenaje}, principal: {...},
  pressure: {camara, chaqueta, empaque_1, empaque_2},
  digital_inputs: {...}, digital_outputs: {salidas por nombre: vapor_camara, vapor_chaqueta, bomba_vacio, vacio_camara,
     descompresion_rapida/lenta/chaqueta, aire_admosferico_camara, aire_comprimido_camara, agua_chaqueta, ...},
  flags: {LISTO_PARA_CICLO, START_CICLO, PARO_EMERGENCIA, CICLO_CANCELADO, CICLO_CONFIRMADO, ...} }
alarms: [DTO de alarma activa], alarmas_sin_reconocer, eventos_recientes, entradas_no_monitoreadas, sondas_no_vigiladas
```
No transcribo direcciones ni registros del módulo E/S, como se pidió. El simulador existente publica el subconjunto mínimo: `machine_state, fase_ciclo, fase_en_sostenimiento, prevacio_progreso, card_connected, estado_modulo_es "ok", test_mode_active, ui_inactividad_s, doors, sensors{temperature{camara,camara_2,ref,drenaje}, pressure{camara,chaqueta,empaque_1,empaque_2}, digital_inputs, digital_outputs, flags{LISTO_PARA_CICLO}}, alarms[], entradas_no_monitoreadas[], sondas_no_vigiladas[]` (`simulador/servidor.py:114-139`).

##### 6.4 Rutas de mando del ciclo (`backend/rutas/ciclo.py`)
`GET /cycle`, `POST /cycle/select`, `GET /programas`, `POST /cycle/start` (exige PREPARADO listo, 409 si no; con operadores activos y sin sesión pide `operador_id`), `POST /cycle/abort` (token opcional, `cancelado_por`), `POST /cycle/acknowledge` (cuerpo opcional `{forzar, clave}`), `POST /fault/reset`, `POST /safe-state/confirm`. Mientras el arranque no esté liberado las rutas actuadoras responden 409 `arranque_retenido`.

#### Fuentes leídas
`CLAUDE.md`; `cycles/factory/*.json`; `i18n/es.json`, `i18n/en.json`; `state_machine/state_machine.py`, `states/ciclo.py`, `states/entrega_camara.py`, `cycle_phases/{precalentamiento,prevacio,calentamiento,esterilizacion,descompresion,secado,enfriamiento_contrapresion,cascada_chaqueta,valvula_reposo,base_fase}.py`; `core/runtime/{steam,letalidad,progreso_ciclo,camara_segura}.py`; `services/domain/loop/control_loop.py` (F0); `backend/rutas/{ciclo,sistema,programas}.py`; `config/global_params.json`; `simulador/{servidor,repeticion}.py`; `tests/helpers/planta_vapor.py` (planta provisional con DT 0,5 s, útil como base física).

## Anexo A3

### A3 — Textos y catálogo de fallos reales (para la demo web)

Fuente: repositorio `C:\Users\tecni\Documents\codigo_autoclave`, rama `dev` (solo lectura). Todo lo de abajo sale del código o de los JSON; lo que no se encontró se dice explícitamente.

#### 0. Archivos i18n y cómo se cargan

- Rutas: `src/autoclave/i18n/es.json` (194 KB) y `src/autoclave/i18n/en.json` (171 KB). Cargador: `src/autoclave/i18n/__init__.py` (`cargar()`, `t(clave, idioma, **params)`, `valor()`, `existe()`; ruta vía `resource_path("autoclave/i18n/<idioma>.json")`).
- Formato: JSON anidado (61 secciones de primer nivel, ~2444 hojas por idioma; la clave plana es `seccion.sub.clave`). Parámetros `{nombre}` se sustituyen con `sustituir()`. Es español con `ñ`/tildes en UTF-8.
- QML: singleton `Autoclave.I18n` (`src/autoclave/ui_qml/bridge/i18n_qml.py`); uso `I18n.t("ciclo.confirmar", I18n.lang)`. El idioma sigue a `GET /language` del backend (sondeo cada 3 s).
- Secciones relevantes (nº de claves): `ciclo` (101), `alarmas` (234), `fases` (6), `estados` (6), `motivos_fase` (27), `progreso_fase` (8), `sistema` (17), `aviso_detalle` (34), `alarma_detalle` (17), `ticket_ciclo` (86), `descompresion_modos` (12), `modos_programa` (21), `estado_seguro_motivos` (5), `abrev` (18), `sensores_ciclo` (6), `ciclos_fabrica` (6), `operacion` (4).
- Los códigos de alarma son claves en `alarmas.<CODIGO>.{titulo,descripcion,accion,plantilla}`. `titulo`/`accion` son texto fijo; `plantilla` es la descripción con `{valores}` (para CIC-01..06 la descripción es el motivo de `motivos_fase.*`).

#### 1. Textos de fases, estados y pantalla de ciclo

##### 1.1 Fases (barra de fases) — `fases.*`
| clave | es | en |
|---|---|---|
| fases.precalentamiento | Precalentamiento | Preheating |
| fases.vacio (PRE_VACIO) | Vacío | Vacuum |
| fases.calentamiento | Calentamiento | Heating |
| fases.esterilizacion | Esterilización | Sterilization |
| fases.descompresion | Descompresión | Exhaust |
| fases.secado | Secado | Drying |

Secuencia real: PRECALENTAMIENTO → PRE_VACIO → CALENTAMIENTO (incluye internamente ESTABLE_PREESTERILIZACION) → ESTERILIZACION → DESCOMPRESION → SECADO (CLAUDE.md, «Máquina de estados del ciclo»; PURGA eliminada). Nombres largos de fase en tickets: `ticket_ciclo.fase.*` (PRECALENTAMIENTO / PREVACUUM / HEATING / STERILIZATION / EXHAUST / DRYING; también CONEXION, E/S, SUMINISTRO).
Progreso de la fase activa (`progreso_fase.*`): `{actual} / {objetivo} {unidad}`; prevacío `{pulso}/{total} {nivel}` con Bajo/Alto (Low/High); `Estabilizando {actual} / {total}` (Stabilizing); `{actual} / {total} {unidad}`; `F0 {actual} / {objetivo} {unidad}`; rótulo «Progreso de la fase» (Phase progress).

##### 1.2 Estados de la máquina y de la pantalla
Estados internos del backend (`/status`, `machine_state`): `PREPARACION`, `PREPARADO`, `CICLO`, `FALLA` (más `DESCONOCIDO` en la UI, `ui_bridge.py`). No existe un estado «LISTO» en la máquina: «Listo» es la etiqueta de PREPARADO con `listo` verdadero. Mapeo UI (`ui_bridge.estado_equipo`): CICLO→`ejecutando`; FALLA→`fallo`; PREPARADO y listo→`listo`; resto→`no_preparado`.

| clave | es | en |
|---|---|---|
| estados.no_preparado (PREPARACION / PREPARADO no listo) | No preparado | Not ready |
| estados.listo | Listo | Ready |
| estados.ejecutando (CICLO) | En ejecución | Running |
| estados.exitoso | Exitoso | Successful |
| estados.cancelado | Cancelado | Cancelled |
| estados.fallo (FALLA) | Fallo | Failed |

Resultados del ciclo (ticket/historial, `ticket_ciclo.resultado.*`): COMPLETADO/COMPLETED, CANCELADO/CANCELLED, INTERRUMPIDO/INTERRUPTED, EMERGENCIA/EMERGENCY, FALLO/FAILED, SENSOR_AUSENTE/SENSOR MISSING. Formato `{resultado}_{fase}` (es) o `{resultado} ({fase})` (en).

##### 1.3 Pantalla de ciclo en curso — `ciclo.*`
| clave | es | en |
|---|---|---|
| ciclo.activo | CICLO ACTIVO | ACTIVE CYCLE |
| ciclo.programa | PROGRAMA | PROGRAM |
| ciclo.estado | ESTADO | STATUS |
| ciclo.grafica | GRÁFICA DEL CICLO | CYCLE CHART |
| ciclo.tiempo_transcurrido / tiempo_restante | Tiempo transcurrido / Tiempo restante | Elapsed time / Remaining time |
| ciclo.temp_ester / tiempo_est / tiempo_sec | Temperatura de esterilización / Tiempo de esterilización / Tiempo de secado | Sterilization temperature / time / Drying time |
| ciclo.temp_camara / temp_referencia / presion | Temperatura de cámara / Temperatura de referencia / Presión | Chamber temperature / Reference temperature / Pressure |
| ciclo.alarmas_titulo | ALARMAS Y AVISOS | ALARMS AND NOTICES |
| ciclo.sin_alarmas | Sin alarmas ni avisos activos | No active alarms or notices |
| ciclo.cancelar | CANCELAR CICLO (deslizador, sin modal) | CANCEL CYCLE |
| ciclo.cancelando | Cancelando… | Cancelling… |
| ciclo.confirmar | CONFIRMAR | CONFIRM |
| ciclo.entrega_sin_motivo | Esperando cámara segura | Waiting for safe chamber |
| ciclo.entrega_motivo | Esperando cámara segura: {motivo} | Waiting for safe chamber: {motivo} |
| ciclo.entrega_espera | Esperando condiciones de apertura: {tiempo} | Waiting for opening conditions: {tiempo} |
| ciclo.terminando | Terminando | Finishing |
| ciclo.confirmar_forzado | Confirmar sin condiciones seguras | Confirm without safe conditions |
| ciclo.abrir_puerta / cerrar_puerta | ABRIR PUERTA / CERRAR PUERTA | OPEN DOOR / CLOSE DOOR |
| ciclo.puerta_cerrada_estado / abierta | PUERTA CERRADA / PUERTA ABIERTA | DOOR CLOSED / DOOR OPEN |
| ciclo.carga_no_esteril | CARGA NO ESTÉRIL | LOAD NOT STERILE |
| ciclo.fin_titulo_observaciones | OBSERVACIONES DEL CICLO | CYCLE OBSERVATIONS |
| ciclo.fin_ver_grafica | Ver gráfica | View chart |
| ciclo.fin_alarmas_rotulo(_n) | ALARMAS Y AVISOS DEL CICLO ({n}) | CYCLE ALARMS AND WARNINGS ({n}) |
| ciclo.fin_que_hacer | QUÉ HACER | WHAT TO DO |
| ciclo.fin_causa_generica | Fallo del ciclo | Cycle failure |
| ciclo.fin_causa_fallo_fase | Fallo en {fase} | Failure in {fase} |
| ciclo.fin_causa_emergencia | Paro de emergencia | Emergency stop |
| ciclo.fin_causa_emergencia_sub | Activado en la fase {fase} | Activated in the {fase} phase |
| ciclo.fin_causa_emergencia_accion | La carga NO está estéril. Antes de confirmar, verifique que no hay fugas de vapor ni de agua. | The load is NOT sterile. Before confirming, check that there are no steam or water leaks. |
| ciclo.fin_causa_cancelado | Ciclo cancelado por el operador | Cycle cancelled by the operator |
| ciclo.fin_causa_cancelado_sub_usuario | Cancelado por {usuario} en la fase {fase} | Cancelled by {usuario} in the {fase} phase |
| ciclo.fin_causa_cancelado_accion | La carga NO está estéril. Reprocésela con un ciclo completo. | The load is NOT sterile. Reprocess it with a complete cycle. |
| ciclo.fin_meta_causa | Fase: {fase} · {fecha} · Código {codigo} | Phase: {fase} · {fecha} · Code {codigo} |
| ciclo.fin_meta_alarma_resuelta | {hora} · Código {codigo} · Se despejó a las {resuelta} | {hora} · Code {codigo} · Cleared at {resuelta} |
| ciclo.fin_meta_alarma_activa | {hora} · Código {codigo} · Sigue activa | {hora} · Code {codigo} · Still active |
| ciclo.fin_subtitulo_fallo | Ciclo {n} terminó en FALLO a las {hora} | Cycle {n} ended in FAILURE at {hora} |
| ciclo.fin_subtitulo_cancelado | Ciclo {n} cancelado a las {hora} | Cycle {n} cancelled at {hora} |
| ciclo.fin_subtitulo_emergencia | Ciclo {n} abortado por paro de emergencia a las {hora} | Cycle {n} aborted by emergency stop at {hora} |
| ciclo.fin_subtitulo_observaciones | Ciclo {n} terminó con éxito a las {hora} | Cycle {n} ended successfully at {hora} |
| ciclo.modal_confirmar_titulo | Confirmar ciclo | Confirm cycle |
| ciclo.modal_confirmar_cuerpo_exitoso | El ciclo {n} terminó con éxito. Al confirmar se registra el resultado y la pantalla vuelve al menú. | Cycle {n} ended successfully. Confirming records the result and the screen returns to the menu. |
| ciclo.modal_confirmar_resultado_titulo | Confirmar resultado del ciclo | Confirm cycle result |
| ciclo.modal_confirmar_cuerpo_fallo | El ciclo {n} terminó en FALLO. La carga NO está estéril y debe reprocesarse. Al confirmar se registra el resultado y la pantalla vuelve al menú. | Cycle {n} ended in FAILURE. The load is NOT sterile and must be reprocessed. Confirming records the result and the screen returns to the menu. |
| ciclo.modal_confirmar_cuerpo_cancelado | El ciclo {n} fue cancelado. La carga NO está estéril y debe reprocesarse. … | Cycle {n} was cancelled. The load is NOT sterile and must be reprocessed. … |
| ciclo.modal_estado_seguro_titulo / cuerpo / nota (paro) | Confirmar paro / El paro de emergencia se liberó. La carga NO está estéril. / Verifique que no hay fugas de vapor ni de agua antes de confirmar. | Confirm stop / The emergency stop was released. The load is NOT sterile. / Check that there are no steam or water leaks before confirming. |
| ciclo.modal_nota_observacion | Observación: {sensor} sin lectura desde las {hora} (fase {fase}). | Observation: {sensor} without reading since {hora} ({fase} phase). |
| ciclo.pildora_alarmas / observaciones | Alarmas ({n}) · {s} s / Observaciones ({n}) | Alarms ({n}) · {s} s / Observations ({n}) |
| ciclo.principal_sin_lectura | Sonda principal sin lectura: llame a servicio | Main probe without reading: call service |
| ciclo.presion_camara_sin_lectura | Sensor de presión de cámara sin lectura: llame a servicio | Chamber pressure sensor without reading: call service |
| ciclo.cancelar_error / confirmar_error | No se pudo cancelar/confirmar … Verifique la conexión con el módulo E/S… | The cycle could not be cancelled/confirmed … |

Sistema (fuera de ciclo, barra/tarjeta de estado) — `sistema.*`: `no_abrir` «NO ABRIR» / «DO NOT OPEN»; `paro_no_abrir` «PARO DE EMERGENCIA — NO ABRIR» / «EMERGENCY STOP — DO NOT OPEN»; `paro_liberado` «Paro liberado. Verifique que no haya fuga antes de continuar.» / «Emergency stop released. Check that there is no leak before continuing.»; `confirmar_estado_seguro` «Confirmar paro» / «Confirm stop»; `estado_seguro_pendiente` «Paro de emergencia liberado — estado seguro pendiente»; `paro_suelte` «Desenclave el pulsador de paro de emergencia para continuar. Hasta entonces no hay acciones disponibles.»; `modo_prueba` «MODO PRUEBA ACTIVO — los ciclos no son válidos para carga estéril» / «TEST MODE ACTIVE — cycles are not valid for sterile loads»; `modulo_es_desconectada` «Módulo E/S desconectado: no se puede verificar el paro ni la cámara. NO ABRIR.».
Textos de detalle de «NO ABRIR» por motivo: `aviso_detalle.no_abrir_motivos.{temp_alta,sobrepresion,vacio,sin_presion_camara,sin_temp_camara,sin_datos_vigentes,secando_vapor_residual}.{descripcion,accion}`; del paro: `aviso_detalle.paro.*` y `estado_seguro_pendiente.*`. Ventana de detalle de alarma: `alarma_detalle.*` (Nombre/Name, Nivel/Level, Código/Code, Hora de activación, Descripción, «Causa o acción» / «Cause or action», Estado; niveles Emergencia/Emergency, Alarma/Alarm, Aviso/Warning).

Motivos de fallo de fase (descripción de CIC-01..06) — `motivos_fase.*` (es / en):
- cal_tiempo_limite: «Tiempo límite de calentamiento: no se alcanzó el objetivo en {minutos} min» / «Heating time limit: the target was not reached in {minutos} min»
- cal_no_sostuvo: «No se logró sostener condición estable en {minutos} min»
- est_temp_alta: «Temperatura alta: {temp} > {temp_limite}» / «High temperature: …»; est_temp_baja «Temperatura baja: {temp} < {temp_limite}»; est_pres_alta «Presión alta: {pres} > {pres_limite}»; est_pres_baja «Presión baja: {pres} < {pres_limite}»
- est_timeout_f0: «ESTERILIZACION_TIMEOUT_F0: F0 no alcanzado tras {minutos} min (F0={f0}/{f0_objetivo} min)»
- est_comunicacion: «Comunicación inestable: {segundos} s de pausa sin datos del módulo E/S (máximo {maximo} s)»
- est_aire / est_aire_kpa / est_sobrecalentado / est_excursion_referencia / est_tope_reinicios / ais_sostenida / ais_recurrente (ver tabla 2)
- desc_tiempo_limite: «Tiempo límite de {etapa} del modo {modo} (T={temp}, P={pres})» (etapas: enfriamiento, despresurización final, descompresión lenta, descompresión rápida, descompresión)
- sec_vacio_perdido «Secado modo {modo}: se perdió el vacío ({pres} ≥ {pres_umbral})»; sec_sin_vacio «…sin vacío real (la presión no bajó de {pres_umbral} a tiempo); revise la bomba de vacío»; sec_termino_sin_vacio «…terminó sin alcanzar vacío real»; sec_modo3_vacio_bajo «Secado modo 3: no se alcanzó la presión baja de vacío a tiempo»; sec_modo3_aire_alto «Secado modo 3: no se alcanzó la presión alta de aire a tiempo»
- Fallos sin motivo propio (prevacío por timeout y precalentamiento): hoy salen con el texto genérico «La fase terminó en fallo; el motivo detallado aún no se registra.» (inventario FAL-04; clave no localizada por mí en el dump de `motivos_fase`; confirmar antes de usarla).

Programas de fábrica: `ciclos_fabrica.*` (6 claves; incluye «Prion 134°C»). Modos: `descompresion_modos.0..5`, `modos_programa.*` (Natural, Rápida, Lenta, Lenta y rápida, Con enfriamiento, Con enfriamiento y escape lento; secado: Vacío continuo, Vacío con entrada de aire, Pulsos de vacío y aire).

#### 2. Fallos provocables durante un CICLO

Notas de lectura:
- Fuente: `src/autoclave/state_machine/alarms/catalogo.py` (nivel, bloqueo, despeje), `i18n/{es,en}.json` (`alarmas.<código>`), `docs/mis_plans/inventario_fallos_ciclo.md` y CLAUDE.md (fases, protocolo).
- Niveles (`Nivel`): INFORMATIVO, AVISO (compat «ALERTA», prioridad IEC baja), ALARMA (compat «FALLA», media), FALLO_CRITICO (compat «EMERGENCIA», alta). Requieren reconocimiento ALARMA y FALLO_CRITICO.
- «Despeje»: AUTOMATICO se retira sola al desaparecer la causa; MANUAL exige reconocimiento/despeje (en los fallos de ciclo, con el botón CONFIRMAR / `/fault/reset`).
- Todos los «El ciclo se abortó» entran al `ProtocoloFallo` de `CicloState` (válvulas a estado seguro, espera de cámara segura, luego CONFIRMAR → FALLA). Resultado `FALLO` salvo SIS-01/SEN-02/COM-02/SUM-01 (ver columna Efecto). Todo resultado distinto de COMPLETADO imprime «*** CARGA NO ESTÉRIL ***» (`ticket_ciclo.no_esteril`), y la pantalla muestra «CARGA NO ESTÉRIL». Pendiente de decisión de Cristian Cubides (inventario FAL-02/05): hoy un fallo de SECADO (CIC-06) también dice «NO ESTÉRIL»; se propone «EXPOSICIÓN COMPLETA — SECADO INCOMPLETO», NO implementado.
- Texto es / en: título; la descripción es plantilla con valores (se da la forma de `catalogo.py`; en en usa `alarmas.<cod>.plantilla`, no leída completa aquí).
- Abreviaturas: **FALLO** = aborta el ciclo y corre protocolo de fallo; **BLOQ** = bloqueante; **AUTO/MAN** = despeje.

##### 2.1 CIC-xx (fallos de fase y fallos específicos de ciclo)

| Código | Título es | Title en | Fase(s) | Nivel / efecto | Despeje | Acción (es, texto de la alarma) | Carga |
|---|---|---|---|---|---|---|---|
| CIC-01 | Fallo en precalentamiento | Preheating failure | PRECALENTAMIENTO | ALARMA, FALLO con protocolo, BLOQ | MAN | Revise el suministro de vapor de la chaqueta. | No estéril (exposición no empezó) |
| CIC-02 | Fallo en prevacío | Prevacuum failure | PRE_VACIO | ALARMA, FALLO, BLOQ | MAN | Revise la bomba de vacío y su agua de sello. | No estéril |
| CIC-03 | Fallo en calentamiento | Heating failure | CALENTAMIENTO (rampa / ESTABLE) | ALARMA, FALLO, BLOQ | MAN | Revise el suministro de vapor y la presión del generador. | No estéril |
| CIC-04 | Fallo en esterilización | Sterilization failure | ESTERILIZACION | ALARMA, FALLO, BLOQ | MAN | La carga NO está estéril. Revise el suministro de vapor y repita el ciclo. | No estéril |
| CIC-05 | Fallo en descompresión | Depressurization failure | DESCOMPRESION | ALARMA, FALLO, BLOQ | MAN | No abra la puerta hasta confirmar presión atmosférica. Revise las válvulas de escape. | Hoy «no estéril» (pendiente decisión) |
| CIC-06 | Fallo en secado | Drying failure | SECADO | ALARMA, FALLO, BLOQ | MAN | Revise la bomba de vacío. La carga puede salir húmeda. | Hoy «no estéril» (pendiente decisión) |
| CIC-07 | Enfriamiento demorado | Delayed cooling | tras COMPLETADO, espera apertura | AVISO, NO bloqueante | AUTO | Espere. La puerta se abrirá sola al enfriar. | Sin cambio |
| CIC-08 | Apertura automática denegada | Automatic opening denied | tras COMPLETADO (apertura automática) | AVISO, no bloq. | AUTO | Verifique el bloqueo mecánico de la puerta. | Sin cambio |
| CIC-09 | Uniformidad térmica fuera de rango | Thermal uniformity out of range | ESTERILIZACION | AVISO, no bloq. (el ciclo sigue, línea en ticket) | AUTO | Revise la carga y la ubicación de la sonda de referencia. | Ciclo puede completar |
| CIC-10 | Estado seguro detenido | Safe state halted | — | Retirado (hotfix ES): ya no se emite; catálogo conservado para historial | AUTO | — | — |
| CIC-11 | Comunicación inestable en esterilización | Unstable communication during sterilization | ESTERILIZACION | ALARMA, FALLO, BLOQ | MAN | La carga NO está estéril. Revise el cable de red y la alimentación del módulo E/S y repita el ciclo. | No estéril |
| CIC-12 | Aire o gases no condensables en la cámara | Air or non-condensable gases in the chamber | ESTERILIZACION (solo sólidos) | ALARMA, FALLO, BLOQ | MAN | La carga NO está estéril. Revise la eliminación de aire (prevacío, prueba de Bowie & Dick y fugas de la cámara) y repita el ciclo. | No estéril |
| CIC-13 | Vapor sobrecalentado o falla de la sonda | Superheated steam or probe failure | ESTERILIZACION (solo sólidos) | ALARMA, FALLO, BLOQ | MAN | La carga NO está estéril. Revise la sonda Principal y el sensor de presión de cámara (calibración) y el vapor de alimentación, y repita el ciclo. | No estéril |
| CIC-14 | Referencia fuera de banda en esterilización | Reference out of band during sterilization | ESTERILIZACION | ALARMA, FALLO, BLOQ | MAN | La carga NO está estéril. Revise la carga, su ubicación y la sonda de referencia, y repita el ciclo. | No estéril |
| CIC-15 | Sobrepresión de cámara sostenida | Sustained chamber overpressure | CALENTAMIENTO / ESTERILIZACION (modo chaqueta) | ALARMA, FALLO, BLOQ | MAN | La carga NO está estéril. Revise la válvula de vapor de cámara (puede estar pegada abierta), los escapes y el sensor de presión de cámara. Llame a servicio técnico. | No estéril |
| CIC-16 | Sobrepresión de cámara recurrente | Recurrent chamber overpressure | CALENTAMIENTO / ESTERILIZACION (modo chaqueta) | ALARMA, FALLO, BLOQ | MAN | La carga NO está estéril. Revise el techo de presión del programa y la regulación del vapor de chaqueta. Si se repite, llame a servicio técnico. | No estéril |
| CIC-17 | Exposición reiniciada demasiadas veces | Exposure restarted too many times | ESTERILIZACION | ALARMA, FALLO, BLOQ | MAN | La carga NO está estéril. Revise la carga, su ubicación y la sonda de referencia, y repita el ciclo. | No estéril |
| CIC-18 | Presión de chaqueta en el límite de control | Jacket pressure at the control limit | CALENTAMIENTO / ESTERILIZACION (modo chaqueta) | AVISO, no bloq. (el ciclo sigue) | AUTO | Revise el regulador del vapor de suministro. El ciclo sigue. | Sin cambio |
| CIC-19 | Sonda de referencia sin lectura — No abrir la puerta | Reference probe without reading — Do not open the door | ESTERILIZACION (carga líquida) | ALARMA, FALLO, BLOQ | MAN | La carga NO está estéril. Revise la conexión de la sonda y repita el ciclo. | No estéril |
| CIC-20 | Descompresión del prevacío sin terminar | Pre-vacuum decompression not completed | PRE_VACIO (descompresión de un pulso) | ALARMA, FALLO, BLOQ | MAN | La carga NO está estéril. Revise la válvula de descompresión rápida, el escape y el sensor de presión de cámara (calibración), y el valor «Presión para iniciar el vacío» del programa. Repita el ciclo. | No estéril |
| CIC-21 | Secado tras fallo sin vacío | Drying after failure without vacuum | protocolo de fallo (secado corto, sólidos) | AVISO, no bloq. | MAN | Abra la puerta con precaución: puede salir vapor caliente. Revise la bomba de vacío, su agua de sello y la válvula de vacío. | — |
| CIC-22 | Chaqueta sin despresurizar en el enfriamiento | Jacket not depressurized during cooling | DESCOMPRESION modos 4/5 (líquidos) | ALARMA, FALLO, BLOQ | MAN | No abra la puerta: la carga líquida puede seguir caliente. Revise la válvula de descompresión de chaqueta, el escape de la chaqueta y el sensor de presión de chaqueta (calibración). | No estéril |
| CIC-23 | Cámara sin presurizar en el enfriamiento | Chamber not pressurized during cooling | DESCOMPRESION modos 4/5 | ALARMA, FALLO, BLOQ | MAN | No abra la puerta: la carga líquida puede seguir caliente. Revise el suministro de aire comprimido, su válvula y el sensor de presión de cámara (calibración). | No estéril |
| CIC-24 | Contrapresión insuficiente en el enfriamiento | Insufficient counter-pressure during cooling | DESCOMPRESION modos 4/5 | ALARMA, FALLO, BLOQ | MAN | No abra la puerta: la carga líquida puede seguir caliente. Revise el suministro de aire comprimido, su válvula, el sensor de presión de cámara y la sonda Principal. | No estéril |
| CIC-25 | Contrapresión baja en el enfriamiento | Low counter-pressure during cooling | DESCOMPRESION modos 4/5 | AVISO, no bloq. (se despeja solo; si dura 60 s pasa a CIC-24) | AUTO | Revise el suministro de aire comprimido, su válvula y el sensor de presión de cámara. | Sin cambio |

Descripciones con valores (plantillas, es) de los CIC más provocables:
- CIC-04 (motivo `est_*`): «Temperatura alta: {temp} > {temp_limite}», «Temperatura baja: {temp} < {temp_limite}», «Presión alta/baja: …». Origen: debounce acumulado 5 s en 10 s en ESTERILIZACION (Principal, C-03, excursión de Referencia).
- CIC-12: «La presión de cámara corresponde a {tsat:.1f} °C de saturación, {dt:.1f} K por encima del sensor Principal ({temp:.1f} °C). El ciclo se abortó.»
- CIC-13: «El sensor Principal marca {temp:.1f} °C, {dt:.1f} K por encima de la saturación de la presión de cámara ({tsat:.1f} °C). El ciclo se abortó.»
- CIC-14: «{sensor} siguió fuera de la banda de esterilización por más de {minutos} min. El ciclo se abortó.»
- CIC-15: «La cámara siguió aislada por sobrepresión más de {minutos} min en la fase {fase} sin que la presión bajara del techo de control ({maximo:.1f} kPa). El ciclo se abortó.»
- CIC-19: «Sin lectura de {sensor} en la fase {fase}. En carga líquida la temperatura de la carga no se puede verificar. El ciclo se abortó.»
- CIC-11: «Las pausas por falta de datos del módulo E/S sumaron {segundos:.0f} s en la esterilización (máximo {maximo:.0f} s). El ciclo se abortó.»
- CIC-09 (aviso): «{sensor} está en {temp:.1f} °C, fuera del rango de esterilización ({minimo:.1f}–{maximo:.1f} °C). El ciclo sigue controlado por el sensor Principal.»

##### 2.2 SEN-xx, SUM-xx, PUE-xx, COM-xx, SIS-01, PRE-xx durante el ciclo

| Código | Título es | Title en | En ciclo | Nivel / efecto | Despeje | Acción (es) | Carga |
|---|---|---|---|---|---|---|---|
| SEN-01 | Lectura inválida de sensor | Invalid sensor reading | cualquiera | ALARMA, BLOQ | AUTO | Verifique la conexión del sensor. | — |
| SEN-02 | Sensor crítico sin lectura — No abrir la puerta | Critical sensor without reading — Do not open the door | cualquier fase: Principal sin lectura (SENSOR_AUSENTE) | FALLO_CRITICO (EMERGENCIA), FALLO, BLOQ | MAN | Verifique la conexión de los sensores antes de reiniciar. | No estéril |
| SEN-03 | Sensor de temperatura sin señal — No abrir la puerta | Temperature sensor without signal — Do not open the door | solo fuera de ciclo (bloquea INICIAR un programa que lo use) | ALARMA, no bloq. del equipo | AUTO | Verifique la conexión de la sonda o asígnele el rol No en uso. | — |
| SEN-04 | Sensor de presión de cámara sin lectura — No abrir la puerta | Chamber pressure sensor without reading — Do not open the door | cualquier fase | FALLO_CRITICO, FALLO (vapor cortado, descompresión solo por válvula lenta), BLOQ | MAN | No abra la puerta. Llame a servicio técnico para revisar el sensor de presión de cámara. | No estéril |
| SEN-05 | Sensor de presión de chaqueta sin lectura — No abrir la puerta | Jacket pressure sensor without reading — Do not open the door | cualquier fase | FALLO_CRITICO, FALLO, BLOQ | MAN | No abra la puerta hasta confirmar la cámara segura. Llame a servicio técnico… | No estéril |
| SEN-06 | (igual que SEN-04, fuera de ciclo) | — | no aplica en ciclo | ALARMA, BLOQ | AUTO | No abra la puerta… Llame a servicio técnico. | — |
| SEN-07 | Sensor de presión de chaqueta sin lectura (fuera de ciclo) | Jacket pressure sensor without reading | no aplica en ciclo | ALARMA, BLOQ | AUTO | Llame a servicio técnico… | — |
| SEN-08 | Sensor de presión de empaque sin lectura — No abrir la puerta | Gasket pressure sensor without reading — Do not open the door | cualquier fase (puertas con empaque) | FALLO_CRITICO, FALLO, BLOQ | MAN | No abra la puerta. Llame a servicio técnico para revisar el sensor de presión de empaque. | No estéril |
| SEN-09 | Reasignación de entradas y salidas sin verificar | Input and output reassignment not verified | fuera de ciclo | AVISO, BLOQ inicio | AUTO | El ingeniero debe verificar cada función en OPCIONES › Opciones avanzadas. | — |
| SEN-10 | Presión de cámara incoherente con la puerta abierta | Chamber pressure inconsistent with the open door | fuera de ciclo | ALARMA, BLOQ | AUTO | Calibración, presión atmosférica de referencia o sensor de puerta. Llame a servicio técnico. | — |
| SEN-11 | Sensor de referencia sin lectura | Reference sensor without reading | ESTERILIZACION (carga sólida; en líquida es CIC-19) | AVISO, NO bloqueante; el ciclo continúa y termina COMPLETADO con observación ámbar «Observación: {sensor} sin lectura desde las {hora} (fase {fase})» | MAN | Revise la conexión de la sonda de referencia. Valide la carga según su procedimiento antes de liberarla. | Ciclo exitoso con observaciones |
| SUM-01 | Corte eléctrico durante el ciclo | Power failure during the cycle | cualquier fase (SUMINISTRO) | FALLO_CRITICO, FALLO, BLOQ | MAN | Verifique la alimentación del equipo antes de reiniciar. | No estéril |
| SUM-02 | Sin suministro eléctrico | No power supply | fuera de ciclo | AVISO, BLOQ inicio | AUTO | Verifique la alimentación del equipo. | — |
| SUM-03 | Sin agua para la bomba de vacío | No water for the vacuum pump | fuera de ciclo; en ciclo omite/aborta vacío (p. ej. secado tras fallo) | AVISO, BLOQ inicio | AUTO | Abra la válvula de agua de la bomba y verifique la presión de la red. | — |
| SUM-04 | Sin agua para el generador | No water for the generator | fuera de ciclo | AVISO, BLOQ inicio | AUTO | Abra la válvula de agua del generador y verifique la presión de la red. | — |
| SUM-05 | Sin aire comprimido | No compressed air | fuera de ciclo (PREPARACION/PREPARADO); en ciclo se detecta indirectamente por CIC-23/24/25 | AVISO, BLOQ inicio | AUTO | Verifique el compresor y la válvula de aire. | — |
| SUM-06 | Sin suministro de vapor | No steam supply | cualquiera (chaqueta en espera) | AVISO, no bloq. | AUTO | Verifique el generador y la válvula de vapor. | — |
| PUE-02 | Puerta abierta durante el ciclo | Door opened during the cycle | cualquier fase | ALARMA, FALLO, BLOQ | MAN | Verifique el sensor de puerta cerrada y el cierre mecánico. | No estéril |
| PUE-03 | Presión de empaque insuficiente | Insufficient gasket pressure | cualquier fase | ALARMA, FALLO, BLOQ | MAN | Verifique el aire comprimido y el estado del empaque. | No estéril |
| SIS-01 | Paro de emergencia activado | Emergency stop activated | cualquier fase | FALLO_CRITICO (EMERGENCIA), aborta; resultado EMERGENCIA; al soltar exige «Confirmar paro» (`/safe-state/confirm`), disponible sin sesión | AUTO (la alarma); la confirmación es manual | Verifique que no haya riesgo y libere el botón de paro. | No estéril: «Antes de confirmar, verifique que no hay fugas de vapor ni de agua.» |
| COM-02 | Comunicación perdida durante el ciclo | Communication lost during the cycle | cualquier fase (CONEXION) | FALLO_CRITICO, FALLO, BLOQ | MAN | Verifique el cable de red y la alimentación del módulo E/S antes de reiniciar. | No estéril |
| COM-03 | Falla del módulo E/S durante el ciclo | I/O module failure during the cycle | cualquier fase (E/S); causa = código MODULO_ES_* | FALLO_CRITICO, FALLO, BLOQ | MAN | Verifique el módulo E/S antes de reiniciar. Llame a servicio técnico. | No estéril |
| PRE-01..06 | Presión de chaqueta baja/alta; Presión de cámara baja/alta; Agua residual en la cámara; Temperatura de drenaje alta | Low/High jacket pressure; Low/High chamber pressure; Residual water in the chamber; High drain temperature | fuera de ciclo (PREPARACION/PREPARADO/FALLA); desde la tanda 29 no se activan en CICLO | AVISO, BLOQ inicio | AUTO | ver §3 | — |

Cancelación por el operador: no es una alarma del catálogo; resultado CANCELADO (`ciclo.fin_causa_cancelado*`), deslizador de cancelar sin modal (tanda 34) y ticket «*** CARGA NO ESTÉRIL ***».

#### 3. Resto de alarmas (fuera de ciclo)

| Código | Texto es | Nivel / bloq. / despeje |
|---|---|---|
| SIS-02 | Historial de alarmas no disponible | AVISO, no bloq., MAN |
| SIS-03 | Respaldo del ciclo no disponible | AVISO, no bloq., MAN |
| SIS-04 | Mantenimiento vencido - Solicite servicio técnico | AVISO, no bloq., AUTO |
| SIS-05 | Impresora no conectada | AVISO, no bloq., AUTO |
| SIS-06 | Programa corregido al cargarlo | AVISO, no bloq., MAN |
| SIS-07 | Contraseña de fábrica vigente (solo técnico/ingeniero) | AVISO, no bloq., AUTO |
| PRE-01 | Presión de chaqueta baja | AVISO, BLOQ, AUTO |
| PRE-02 | Presión de chaqueta alta | AVISO, BLOQ, AUTO |
| PRE-03 | Presión de cámara baja | AVISO, BLOQ, AUTO |
| PRE-04 | Presión de cámara alta | AVISO, BLOQ, AUTO |
| PRE-05 | Agua residual en la cámara | AVISO, BLOQ, AUTO |
| PRE-06 | Temperatura de drenaje alta | AVISO, BLOQ, AUTO |
| PUE-01 | Puerta abierta («{puerta} está abierta. El ciclo no puede iniciar.») | AVISO, BLOQ, AUTO |
| PUE-04 / PUE-05 | Apertura / Cierre en modo seguro | AVISO, no bloq., AUTO |
| SUM-02..05 | Sin suministro eléctrico / Sin agua para la bomba de vacío / Sin agua para el generador / Sin aire comprimido | AVISO, BLOQ, AUTO |
| SUM-06 | Sin suministro de vapor | AVISO, no bloq., AUTO |
| SEN-03/06/07/09/10 | ver §2.2 | ALARMA/AVISO |
| COM-01 | Módulo E/S desconectado | ALARMA, BLOQ, AUTO |
| COM-04 | Salidas sin confirmar | ALARMA, BLOQ, AUTO |
| OPERANDO_SIN_BD | Operando sin base de datos | ALARMA, no bloq., MAN |
| CONFIGURACION_INVALIDA | Configuración inválida | ALARMA, BLOQ, MAN |
| TARJETA_* (se muestran como MODULO_ES_*, `codigo_visible()`) | SIN_TRAMA_VALIDA «El módulo E/S no envía datos válidos»; VERSION_INCOMPATIBLE «Firmware del módulo E/S incompatible»; SIN_ACK «El módulo E/S no confirma los comandos»; ALL_OFF_SIN_CONFIRMAR «El módulo E/S no confirmó el apagado de salidas»; CONFIG_SEGURIDAD «No se pudo verificar la configuración de seguridad de los módulos de E/S»; MODULOS_ORDEN «Orden de los módulos de E/S incorrecto o negociación pendiente»; SALIDAS_NO_APAGADAS «Salidas del módulo E/S no apagadas»; EXPANSOR_FUERA_DE_LINEA «Expansor del módulo E/S fuera de línea»; WATCHDOG «El módulo E/S apagó las salidas por falta de comunicación»; REINICIO «El módulo E/S se reinició»; DISCREPANCIA_SALIDAS (sin prefijo) «Las salidas del módulo E/S no coinciden con lo comandado» | ALARMA, BLOQ, AUTO (TARJETA_SIN_ACK, _ALL_OFF_SIN_CONFIRMAR y _REINICIO ya no se emiten) |
| ARR_* (arranque) | `ARR_SENSORES`, `ARR_SIN_INTERFAZ` y otros de la secuencia de arranque (CLAUDE.md, tanda 26); textos en `aviso_detalle.arranque.*` («Fallo de arranque» / «Startup failure») y `arranque.*` (18 claves). No están en `catalogo.py`; no se leyó su lista completa. | informativas/degradables |

Avisos sintéticos (no son del catálogo, los arma `ui_qml/domain/detalle_aviso.py`): `aviso_detalle.sin_conexion`, `modulo_es_desconectada`, `modulo_es_sin_datos`, `paro`, `estado_seguro_pendiente`, `no_abrir` (+`no_abrir_motivos.*`), `modo_prueba`, `arranque`, `abrir_puerta_descarga` (con ciclo de líquidos 4/5 confirmado).

#### 4. Prioridades IEC, colores y sonidos

Prioridad IEC 60601-1-8 (`ui_qml/bridge/ui_bridge.py`, `_PRIORIDAD_POR_NIVEL`; decisión de Cristian Cubides 2026-09-29): EMERGENCIA→**alta**, FALLA→**media**, ALERTA→**baja** (nivel desconocido→alta). Equivalencia con `Nivel` del catálogo: FALLO_CRITICO=alta, ALARMA=media, AVISO=baja.
Colores (`src/autoclave/ui_qml/qml/Tema/Colores.qml`, idénticos en claro y oscuro): `alarmaAlta` `#EE0000` (rojo), `alarmaMedia` `#FFCC00` (amarillo), `alarmaBaja` `#00CCFF` (cian). `FilaAlarma.qml` pinta la barra lateral de la fila según `prioridad` (alta por defecto). Texto sobre amarillo: `textoSobreAlarmaMedia` `#031225`. Ámbar para observaciones del fin de ciclo: `advertencia` (`#FF9933` claro / `#FF9F3A` oscuro). Los colores IEC están reservados solo para alarmas.

Sonidos:
- **En `dev` no hay ningún archivo .wav/.mp3/.ogg versionado** (`git ls-files` sin resultados). La UI QML no usa `QSoundEffect`/`QMediaPlayer`.
- El sonido en el equipo es un **buzzer físico** (salida DO 25 `buzer_alarma`, `devices/buzer/buzer.py`, patrones on/off): `BEEP_EMERGENCY` = 4 pulsos de 50 ms (paro de emergencia, `set_io.buzer_emergencia`); `BEEP_ALARMA` = 2 pulsos de 200 ms con pausas 200/500 ms; `BEEP_FALLO` = 2 pitidos 250 ms + 1 largo 800 ms, «cámara alcanzó condiciones seguras tras fallo/cancelación» (`set_io.buzer_fallo`). El buzzer se pausa en modo prueba y mientras el arranque no está liberado.
- Anuncios de voz: existen solo en la rama remota `origin/worktree-anuncios-voz` (worktree local `.claude/worktrees/anuncios-voz`, no unida a `dev`): `src/autoclave/assets/audio/es/*.wav` + `manifest.json` (30 eventos, solo español, voz sintetizada; prioridad 0 = emergencia ... 5 = sistema; cooldown 60 s). Eventos (archivo = `<clave>.wav`): prioridad 0 `emg_paro_emergencia` «Paro de emergencia activado.», `emg_fallo_electrico`, `emg_sensor_ausente` «Sensor critico ausente. Ciclo abortado.», `emg_puerta_1_atrapada`, `emg_puerta_2_atrapada`; prioridad 1 `fal_ciclo_abortado` «Ciclo abortado por fallo.», `fal_camara_segura` «Camara en condiciones seguras.», `fal_puerta_1_error`, `fal_puerta_2_error`; prioridad 2 `alr_sum_agua_bomba`, `alr_sum_agua_generador`, `alr_sum_aire_comprimido`, `alr_sum_electrico`, `alr_ai_pres_camara|chaqueta|empaque_1|empaque_2`, `alr_ai_temp_camara|2_camara|ref|chaqueta|drenaje_cam|drenaje` (p. ej. «Error en sensor de presion de camara.»); prioridad 3 `pta_1_abierta|cerrada`, `pta_2_abierta|cerrada`; prioridad 4 `cic_iniciado` «Ciclo iniciado.», `cic_completado` «Ciclo completado.», `equipo_preparado` «Equipo preparado.»; prioridad 5 `sys_bienvenida`, `sys_prueba_audio`. Para la demo, mejor sintetizar o usar `speechSynthesis`/WebAudio que depender de esa rama.
- No se encontró un sonido de alarma de la UI en `dev`: para la demo hay que generar un tono (ver recomendación).

#### 5. Recomendación: 10 fallos para la demo

Elegidos por variedad (fase, nivel, efecto, causa física clara):
1. **SIS-01 Paro de emergencia** (cualquier fase; EMERGENCIA, «Confirmar paro» sin sesión).
2. **SEN-02 Sensor Principal sin lectura** (cualquier fase; FALLO_CRITICO, «No abrir la puerta»).
3. **CIC-04 Fallo en esterilización por temperatura baja** (`est_temp_baja`: «Temperatura baja: 133.6 °C < 133.9 °C»).
4. **CIC-12 Aire o gases no condensables** (esterilización, sólidos; muestra Tsat vs Principal).
5. **CIC-02 / CIC-20 Fallo en prevacío** (bomba de vacío o descompresión sin terminar).
6. **CIC-06 Fallo en secado** (`sec_modo3_aire_alto`; carga puede salir húmeda; hoy dice «NO ESTÉRIL»).
7. **PUE-02 Puerta abierta durante el ciclo** (aborta, ALARMA).
8. **SUM-01 Corte eléctrico durante el ciclo** (FALLO_CRITICO) o **COM-02 Comunicación perdida**.
9. **SEN-11 Referencia sin lectura** (aviso no bloqueante: el ciclo termina COMPLETADO con observación ámbar; contraste con los demás).
10. **CIC-18 / CIC-25 aviso no bloqueante que se despeja solo** (p. ej. CIC-18 chaqueta en límite de control; o CIC-09 uniformidad térmica).
Opcional 11: **CIC-15 Sobrepresión de cámara sostenida** (modo chaqueta) y **CIC-07 Enfriamiento demorado + «Esperando cámara segura»** para mostrar la compuerta de entrega.

Cobertura: fallo crítico/rojo (1, 2, 8), alarma/amarillo con protocolo (3–7), aviso/cian que no aborta (9, 10), una cancelación/entrega para completar el flujo.

#### 6. Cómo cargar los textos

- Recomendado: **extraer un subconjunto**, no copiar los JSON completos. Motivo: son 194 KB + 171 KB con 61 secciones, la mayoría de administración (instalación, opciones, reportes, bitácora, usuarios, correo, respaldo, calibración…) irrelevantes para la demo.
- Subconjunto mínimo (secciones completas): `fases`, `estados`, `ciclo`, `progreso_fase`, `motivos_fase`, `sistema`, `aviso_detalle`, `alarma_detalle`, `ticket_ciclo`, `sensores_ciclo`, `abrev`, `acciones`, `operacion`, `descompresion_modos`, `modos_programa`, `ciclos_fabrica`, `estado_seguro_motivos`, `menu` (si se simula el menú principal) y de `alarmas` solo los códigos de las tablas §2 y §3 (`alarmas.CIC-*`, `SEN-*`, `SUM-*`, `PRE-*`, `PUE-*`, `SIS-*`, `COM-*`, `TARJETA_*`).
- Sensible: no hay contraseñas, claves, tokens ni correos reales. Hay **una dirección de red** (192.168.3.7, módulo E/S) dentro de `configurar_modulo` (línea ~2642 de `es.json`), y textos de ayuda sobre contraseñas/roles en `instalacion`, `sesion`, `usuarios`, `gestion_usuarios`, `ayuda_olvido_clave` (son rótulos, no secretos). Al extraer el subconjunto arriba se evita todo eso. Si se copiara el JSON completo, quitar `configurar_modulo` e `instalacion`.
- Implementación sugerida: script que cargue ambos JSON, filtre las secciones por la lista, y exporte `i18n_demo.json` = `{"es": {...}, "en": {...}}`; en la web replicar `t(clave, params)` con sustitución `{param}`. Mantener `%`-escapes: los textos usan `{nombre}`, no `%s`. Verificar tildes con UTF-8.
- Códigos visibles: aplicar `TARJETA_` → `MODULO_ES_` al mostrar (`catalogo.codigo_visible()`), sin cambiar la clave guardada.
- Lo que no verifiqué: el texto exacto de `plantilla` en inglés de cada CIC (solo `titulo`/`accion` leídos), la lista completa de `ARR_*`, y la clave i18n del motivo genérico «motivo detallado aún no se registra».

## Anexo A4

### A4. Tirilla, Historial, Reportes, Roles y Opciones del Software de Autoclave

Fuente: repo `C:\Users\tecni\Documents\codigo_autoclave`, rama `dev`, solo lectura. Rutas relativas a `src/autoclave/` salvo que se diga otra cosa. Catálogo de textos en español: `i18n/es.json` (claves citadas como `grupo.clave`; el volcado plano usado está en `scratchpad/inv/es_flat.txt`). Las tildes del ticket térmico van en cp437 (la consola de la prueba las mostró como "�", pero el texto real las lleva: "Instrumental 134°C", "CARGA NO ESTÉRIL"). No se copió ninguna contraseña, hash, IP, registro Modbus, token ni configuración de correo.

---------------------------------------------------------------------------
#### 1. TIRILLA (ticket de impresora térmica)

##### 1.1 Reglas generales
- Ancho del ticket de ciclo y del resumen: **24 columnas** (`services/domain/logging/ticket_formatter.py:351` `ANCHO_TICKET = 24`; `services/domain/reportes/resumen_periodo.py` `_ANCHO = 24`).
- Ticket de arranque: **48 columnas** (`devices/printer/startup_ticket.py:15` `_W = 48`). Tickets de Mantenimiento (página de prueba y ganancias): **32 columnas** (`services/domain/logging/ticket_mantenimiento.py` `ANCHO = 32`).
- No hay línea de "empresa" en la tirilla de ciclo. La empresa solo aparece en el PDF (`exportacion.empresa` = "Especifika S.A.S. · Autoclave {modelo} · Serie {serie}"; en automatización `exportacion.empresa_automatizacion` = "Automatizado por Especifika S.A.S. · {modelo} · Serie {serie}").
- La tirilla se arma en tres piezas, las mismas en vivo (`CycleLogger`) y en reimpresión (`format_ticket`, `ticket_formatter.py:687`): `format_header` (`:464`), `format_row` (`:535`, una por lectura) y `format_footer` (`:547`). Los rótulos salen de `i18n` `ticket_ciclo.*` (es/en); el ticket cambia de idioma y unidades (°C/°F; kPa/bar/mbar/psig) según Parámetros del equipo. Con idioma/unidades por defecto (es, °C, kPa) no se imprime la línea "Unidades".
- Cada ticket termina con la línea `------------------------` y **5 líneas en blanco** para cortar el papel.
- Si un valor de "Rótulo: valor" no cabe en 24 columnas, el rótulo queda solo y el valor pasa a la línea siguiente (`lineas_rotulo`, `:354`; para versión `lineas_version`, `:366`).

##### 1.2 Cabecera (línea a línea, `format_header`, `ticket_formatter.py:464-519`)
1. ` ` (una línea con un espacio)
2. `------------------------`
3. `Fecha: DD/MES/AAAA` (mes en 3 letras: ENE FEB MAR ABR MAY JUN JUL AGO SEP OCT NOV DIC; en inglés JAN... DEC)
4. `Hora:  HH:MM:SS` (hora de inicio; dos espacios tras los dos puntos)
5. `Num serie: <serie>` (fabricación). En equipo automatizado: `Num serie:` con la serie original, `Serial Especifika: SNAANNNN`, `Modelo:` original
6. `Modelo: <modelo>` (p. ej. `SPK-SAT 400H2`, formato `SPK-SAT <capacidad><V|H>[2][-LAB]`, `installation/modelo.py`)
7. `SoftW.: <versión>`; la versión larga (con commit, "1.0.0-beta.5 (f4a9aa9f)") pasa a la línea siguiente
8. `Ciclo No.: 000142` (número de ciclo con 6 dígitos)
9. Nombre del programa (en el idioma vigente; p. ej. `Instrumental 134°C`)
10. `(<tipo_ciclo>)` entre paréntesis (p. ej. `(134_instrumental)`)
11. `Temp. Ester.: 134.0 C`
12. `Tiempo Ester.: 3.5 min`
13. (solo si idioma o unidades distintos de los de fábrica) `Unidades: C, kPa abs` (con psi: `Unidades: C, psig (v=inHg vacio)`)
14. (solo si el programa tiene F0 activo, T29-07) `F0 activo · objetivo 12 min` (`ticket_ciclo.f0_activo`)
15. (solo ciclo sin BD) `SIN OPERADOR / SIN BD`
16. (solo reimpresión de un ciclo guardado NO CONFORME antiguo) `*** NO CONFORME ***`
17. Bloque CARGA (RCB-06, `lineas_carga` `:415`), solo si el ciclo tiene lote y `impresion_carga` ≠ `ninguna`:
    - `------------------------`
    - `CARGA`
    - `Lote: <lote>`
    - con `lote_elementos`: una entrada `Nx <nombre>` por elemento (o `Nx <código> (sin catálogo)`), partida por palabras al ancho de 24 con sangría; máximo 15 elementos (`MAX_ELEMENTOS_CARGA_TICKET`), luego `... y N más (ver reporte)`
    - `------------------------`
18. Encabezado de columnas: `  Hora      C      kPa` (la unidad de temperatura y presión vigentes)

##### 1.3 Filas de lecturas durante el ciclo
- Formato de fila (`format_row`, `:535`): `{fase} {HH:MM:SS} {temp:06.1f} {pres:06.1f}`; sin dato: ` -----`. HH:MM:SS = tiempo transcurrido desde el inicio del ciclo (`cycle_logger._fmt_elapsed`).
- Temperatura = sensor Principal de la cámara; presión = `pres_camara`.
- Código de fase (`services/domain/logging/cycle_logger.py:62-71` `_FASE_A_CODIGO`): `PH` precalentamiento, `PV` prevacío, `H` calentamiento, `S` esterilización, `E` completado/entrega, `F` cancelado/fallo/emergencia; DESCOMPRESION y SECADO no tienen código y salen con un espacio en blanco.
- Cuándo se imprime una fila (`cycle_logger._tick`, `:969-998`):
  - siempre al cambiar de fase y al cambiar de sub-estado interno (p. ej. cada cambio de pulso de vacío), como referencia;
  - periódica solo en `H` cada `intervalo_impresion` (defecto 60 s) y en `S` cada `intervalo_impresion_esterilizacion` (defecto 30 s) (Parámetros del equipo › Impresión, `config/global_params.json`); las fases `PH`, `PV`, blanco y `E` no tienen intervalo periódico propio.
- **Marca «E» (ENT-06/07/08, tanda 31):** la fila `E` se imprime en el instante del COMPLETADO (el resultado). Mientras se espera la entrega de la cámara se imprime una fila `E` cada `intervalo_impresion` (180 s si no hay parámetro, `cycle_logger.py:103-104`) y una fila `E` final al entregar o confirmar. Si el resultado no es COMPLETADO, justo tras su primera fila `E` se imprimen `Error de ciclo: <código - título>` y `F0 total` si hay F0 (`lineas_resultado`, `:597`).
- Observación: una fila con código `PH`/`PV` mide 25 caracteres (el código tiene 2 letras), una más que el ancho de 24.

##### 1.4 Líneas de eventos y avisos (van en el pie, `format_footer`, `:547-594`; `_linea_aviso` `:192`)
Orden del pie:
1. (solo ciclos NO CONFORME antiguos) `*** NO CONFORME ***` en la primera línea
2. `Temp. final: 70 C` (temperatura de la última lectura, sin decimales)
3. `Estado: <resultado>` (en español el código tal cual: COMPLETADO, CANCELADO, INTERRUMPIDO, EMERGENCIA, FALLO_<FASE>, SENSOR_AUSENTE...; en inglés traducido)
4. `Motivo: CIC-04 - Fallo en esterilización` (código visible y título del catálogo; si no hay catálogo, texto guardado)
5. `*** CARGA NO ESTÉRIL ***` cuando el resultado no es exactamente COMPLETADO (también ante resultado vacío)
6. `F0 total: 12.4 min` (solo si el ciclo tuvo F0 activo)
7. `Sin datos del módulo E/S: N s` (si hubo segundos sin datos del módulo)
8. Avisos del ciclo (uno por línea, columna `avisos_ticket`), por ejemplo:
   - `Aviso: <texto>` (genérico)
   - `Observación: <sensor> sin lectura desde HH:MM (<fase>)` (Referencia sin lectura, FC-08)
   - `Cancelado por: <usuario>`
   - `Aviso: Excursión de <sensor>: N s fuera de banda, mínima X C[, máxima Y C]`
   - `Aviso: Uniformidad termica fuera de rango: <sensor> <temp>`
   - `Presión de trabajo: Psat + d kPa`
   - `Aviso: Contrapresión baja en el enfriamiento a las HH:MM`
   - `Secado tras fallo: N s` (o `omitido (motivo)`, `cortado a los N s (motivo)`, `N s sin lograr vacío ...`)
   - `Confirmado sin condiciones seguras por <usuario>: <motivo>`
   - `Confirmado tras paro de emergencia, cámara sin verificar`
   - `Entrega de la cámara no registrada (corte de energía)`
9. `Hora fin: HH:MM:SS`
10. `Operador: <nombre>` o, sin operador, `Operador: ____________` (línea para firmar)
11. `------------------------` y 5 líneas en blanco

No existen líneas de "firmas" adicionales: la única firma es la línea `Operador: ____________` cuando no hay operador registrado.

##### 1.5 EJEMPLO completo — Instrumental 134 COMPLETADO (es, °C, kPa), generado con las funciones reales
(Datos de proceso ilustrativos; presiones absolutas a ~75 kPa de atmósfera; el equipo y el operador son ficticios. El carácter "°" y las tildes van en cp437. `Psat(134 °C) = 304,20 kPa`.)

```
 
------------------------
Fecha: 12/NOV/2026
Hora:  08:15:02
Num serie: SN260001
Modelo: SPK-SAT 400H2
SoftW.:
1.0.0-beta.5 (f4a9aa9f)
Ciclo No.: 000142
Instrumental 134°C
(134_instrumental)
Temp. Ester.: 134.0 C
Tiempo Ester.: 3.5 min
------------------------
CARGA
Lote: L-2611-07
2x Set de curacion
6x Pinza Kelly curva 14
   cm
1x X99 (sin catálogo)
------------------------
  Hora      C      kPa
PV 00:00:04 0026.4 0074.9
PV 00:02:41 0058.0 0030.2
PV 00:05:10 0075.6 0080.1
PV 00:07:32 0052.3 0030.0
H 00:15:07 0096.8 0095.4
H 00:16:07 0109.9 0141.0
H 00:17:07 0121.0 0204.6
H 00:18:07 0130.1 0271.5
H 00:18:52 0133.8 0302.9
S 00:19:30 0134.2 0305.3
S 00:20:00 0134.1 0304.6
S 00:20:30 0134.3 0305.8
S 00:21:00 0134.2 0305.1
S 00:21:30 0134.1 0304.9
S 00:22:00 0134.2 0305.0
S 00:22:30 0134.3 0305.6
  00:23:00 0134.0 0304.2
  00:31:40 0098.6 0096.0
E 00:44:15 0074.3 0075.4
E 00:45:15 0070.2 0075.2
Temp. final: 70 C
Estado: COMPLETADO
Hora fin: 09:00:44
Operador: Maria Lopez
------------------------
(5 líneas en blanco)
```
(Las dos filas sin código, `  00:23:00` y `  00:31:40`, corresponden a DESCOMPRESION y SECADO. La esterilización de 3,5 min equivale a las filas `S` de 00:19:30 a 00:22:30 con muestreo de 30 s.)

##### 1.6 Variante: ciclo con FALLO (extracto real del pie)
Tras la primera fila `E`/`F` del instante del resultado:
```
Error de ciclo: CIC-04 - Fallo en esterilización
F0 total: 7.3 min
...filas...
Temp. final: 101 C
Estado: FALLO_ESTERILIZACION
Motivo: CIC-04 - Fallo en esterilización
*** CARGA NO ESTÉRIL ***
F0 total: 7.3 min
Hora fin: 09:00:44
Operador: ____________
------------------------
```
Con F0 activo la cabecera añade `F0 activo · objetivo 12 min` justo después de `Tiempo Ester.`.

##### 1.7 Tirilla de arranque (existe) — `devices/printer/startup_ticket.py`, `format_startup_ticket` (`:97`)
Ancho 48. Se imprime una vez al encender el equipo, tras la intro de arranque (`devices/printer/arranque_equipo.py`: espera hasta 15 s a que el módulo E/S tenga datos; sin perfil de instalación no imprime). Contenido (es):
```
================================================
            ESPECIFIKA -- AUTOCLAVE
================================================
Modelo:         SPK-SAT 400H2
Serie:          SN260001
Clase:          Hospitalario
Software:       v1.0.0-beta.5 (f4a9aa9f)
------------------------------------------------
ENCENDIDO       2026-11-12  07:58:10
APAGADO         2026-11-11  19:03:27     (o "Primer encendido")
------------------------------------------------
Backend:        OK
Módulo E/S:     OK                        (FALLO / Sin datos)
------------------------------------------------
                 Sistema listo            (o "** FALLO EN ARRANQUE **")
================================================
(5 líneas en blanco)
```
Rótulos es/en en `_TXT` (`startup_ticket.py:22-33`). "Clase" sale de `equipo.clase_*` (Hospitalario, Laboratorio, Mesa N, Mesa B, Mesa B laboratorio). En automatización: modelo y serie originales y una línea `Serial Especifika: SNAANNNN`.

##### 1.8 Otras tirillas que imprime el equipo
- **Resumen de ciclos del periodo** (`services/domain/reportes/resumen_periodo.py`, 24 columnas; botón «Imprimir resumen» de Reportes): `RESUMEN DE CICLOS`, `Desde: DD/MM/AAAA`, `Hasta:`, `Num serie:`, `Modelo:`, `Impreso: DD/MM/AAAA`, `Hora:  HH:MM:SS`, `Total: N`, `Completados: N (x%)`, `Fallo: N (x%)`, `Cancelados: N (x%)`, `Sin cierre: N (x%)`, y si hay datos `POR PROGRAMA` (`NN <nombre>` / `  Total: N  Compl.: N` / `  Fallo: N  Cancel.: N` / `  Sin cierre: N`) y `CAUSAS DE FALLO` (`<causa>: N`).
- **Página de prueba de impresora** y **Ganancias y compensaciones** (32 columnas, `ticket_mantenimiento.py`): cabecera con `=`, `PAGINA DE PRUEBA` (juego de caracteres) y `GANANCIAS Y COMPENSACIONES` (por sensor de temperatura/presión: ganancia, compensación o «polinomio»; `P. atm. ref.: N kPa abs`, `Calibrada:`).

---------------------------------------------------------------------------
#### 2. REPORTES (dashboard) E HISTORIAL

##### 2.1 Reportes — pantalla completa `ui_qml/qml/Pantallas/Reportes.qml` (solo lectura, visible sin sesión)
Título «REPORTES» (`reportes.titulo_pantalla`). Textos y geometría los arma `ui_qml/domain/reporte_dashboard.py`; el servicio puro es `services/domain/reportes/dashboard.py`. Rutas sin token en `backend/rutas/reportes.py`: `GET /report/dashboard` (`:373`), `/report/calendar` (`:383`), `/report/day-cycles` (`:394`), `/report/summary`, `/report/failures` (causas paginadas), `POST /report/summary/print`.

**Selector de periodo** (`reportes.periodo_*`): Día, Semana, Mes, Año (`PERIODOS = dia, semana, mes, anio`, `dashboard.py:17`). Semana de lunes a domingo (`periodo_anterior`, `:142`). Subtítulo del periodo: `dash_titulo_dia` «{dia} {d} de {mes}», `dash_titulo_semana` «Semana del {desde} al {hasta}».

**Secciones en el orden de `Reportes.qml`** (`reportes.seccion_*`):
1. **Indicadores** (`indicadores`, `reporte_dashboard.py:292`): cuatro tarjetas con comparación contra el periodo anterior del mismo tipo (flecha arriba/abajo/igual, «Comparado con {periodo}», «Sin datos del periodo anterior») y mini-serie:
   - Ciclos (total) · Éxito (% = completados/total, entero; pie «{n} de {total} completados») · Fallos (pie «{cancelados} cancelados · {sin_cierre} sin cierre») · Duración media (min; solo ciclos COMPLETADOS con 0 < duración ≤ 24 h; «{n} ciclos excluidos por fecha inválida», DR-H03, `dashboard.py:66`).
2. **Resultado de los ciclos** (dona, `dona`, `:351`): Completados / Con fallo / Cancelados / Sin cierre; «Sin ciclos en el periodo».
3. **Ciclos por día** (serie, `serie`, `:215`): gráfica de área con total y completados, puntos con fallo marcados; día = 24 horas, semana/mes = un punto por día, año = un punto por mes; eje Y entero con paso «bonito» (máx. 4 intervalos).
4. **Por programa** (`programas`, `:370`): por programa total, completados, fallos, cancelados, sin cierre («{n} con fallo», «{n} cancelados», «Sin incidencias»); barra verde desde 95 % de éxito (`UMBRAL_EXITO_PROGRAMA`).
5. **Calendario de ejecución** (`calendario`, `:528`; componente `CalendarioEjecucion.qml`): selector de programa; vista mes (semanas) o, en periodo Año, doce meses en miniatura (`MesMiniatura.qml`, «Ver año») con resumen por mes («Sin datos», «Sin novedad», «{n} con fallo previo», «{n} sin éxito o faltó»); contadores por estado. Al tocar un día se abre el panel de ese día.
6. **Causas de fallo** (lista de causa + cantidad «ciclos»; tocar una causa lleva a la lista de ciclos con ese fallo, paginada: `ciclos_con_fallo`, «Volver al resumen», «Página {n} de {total}»); «Sin fallos en el periodo».
7. **Mantenimiento** (`mantenimiento`, `:603`): anillo «Ciclos desde el último preventivo» (N / intervalo), «Próximo en {n} ciclos» o «Vencido por {n} ciclos», «Último preventivo: {fecha} · {técnico}» o «Sin preventivo registrado», «Correctivos en el periodo» y «Repuestos anotados en el periodo» (sin sesión de técnico estos dos quedan sin dato).
8. **Alarmas** (`alarmas`, `:394`): hasta 8 códigos agrupados (`MAX_ALARMAS = 8`), nivel «Fallo crítico / Alarma / Aviso / Informativo», cantidad; «Total de alarmas», «Ver todas» abre «Alarmas del periodo»; «Sin alarmas en el periodo». Cada fila abre el detalle de alarma.
9. **Operadores** (`operadores`, `:442`): hasta 5 operadores con cantidad de ciclos, «Sin operador», «Otros ({n})».
10. **Acciones**: «Imprimir resumen» (tirilla 1.8), «Enviar resumen» (PDF por correo), «Enviar consolidado» (PDF con portada, índice y una página por ciclo; confirma si es grande: «Consolidado grande», umbral 0,1 MB/ciclo con 300 ciclos). Destinatarios: `SelectorDestino` (sin sesión solo los guardados; con sesión también «Otro correo…», REP-13).
Barra inferior: botones «Inicio» y «Salir».

**Estados del calendario por programa** (`dashboard.py:19-28`, `estado_dia` `:166`; aspecto en `reporte_dashboard.py:44-53`; rótulo `reportes.estado_*`, explicación `reportes.expl_*`):
| Estado | Rótulo | Aspecto | Explicación |
|---|---|---|---|
| `exito` | Con éxito (ciclo completado) | relleno verde claro, borde verde | El ciclo del programa terminó completado ese día |
| `exito_fallo_previo` | Con éxito tras un fallo previo | relleno verde + punto rojo | Terminó completado tras uno o más intentos sin éxito ese día |
| `sin_exito` | Sin éxito | sólido rojo | Ningún intento terminó completado ese día |
| `falto` | Faltó | borde rojo grueso | «No se ejecutó Bowie & Dick. El equipo realizó {n} ciclos de otros programas ese día.» (solo el programa 01) |
| `no_ejecutado` | No ejecutado | gris | El programa no se ejecutó ese día; hubo ciclos de otros programas |
| `sin_operacion` | Sin operación | punteado | El equipo no realizó ciclos ese día |
| `en_curso` | En curso | azul | El ciclo del programa está en curso |
| `futuro` | Por venir | deshabilitado | Día que aún no ocurre |
Reglas: un ciclo activo no cuenta como intento; un éxito es COMPLETADO y no NO CONFORME; un no exitoso posterior al último éxito no cambia el estado. **Leyenda fija** (`reportes.cal_leyenda`): «Muestra el resultado del ciclo. La lectura de la hoja de prueba no se registra en el equipo.» Ningún texto `reportes.*` dice «conforme» ni «apto» (DR-H01, vigilado por `tests/test_rep_textos_prohibidos.py`).

**Vista de día** (`panel_dia`, `:581`): título «{dia} {d} de {mes} {año}», estado con su rótulo y explicación, y la lista de intentos del programa ese día en orden de inicio («Sin ciclos de este programa ese día», «Cargando ciclos del día…»), cada uno con la forma de una fila de Historial.

##### 2.2 Historial — dentro de `ui_qml/qml/Pantallas/MenuPrincipal.qml` (ventana «HISTORIAL») + `Componentes/ListaCiclos.qml`, `DetalleCiclo.qml`
- Filtro de periodo: Diario, Semanal, Mensual (`menu.filtro_*`; la ruta acepta también año). `GET /cycle/list?periodo&fecha` (`backend/rutas/historial.py:39`, hasta 2000, «Se muestran solo los ciclos más recientes»).
- Columnas de la lista: Ciclo, Fecha, Hora, Programa, Resultado, Operador (`menu.col_*`). El resultado muestra Completado / Fallo / Cancelado (o «NO CONFORME» en ciclos antiguos).
- Búsqueda por lote o código de elemento (`registro_carga.buscar*`, `GET /cycle/history?carga=`: coincidencia exacta, hasta 500; «Quitar búsqueda»).
- Selección múltiple («seleccionados») para **IMPRIMIR** (`POST /cycle/history/print`: reimprime la tirilla de cada ciclo; no se imprime con ciclo en curso) y **ENVIAR POR CORREO** (elegir destino, «Otro correo…», PDF por ciclo; «Correo no configurado», «Enviando…»). Un ciclo sin `fecha_fin` (espera de entrega) no ofrece PDF ni correo.
- Detalle de un ciclo (`DetalleCiclo.qml`): Fecha de inicio, Programa, Resultado, Operador, gráfica del ciclo (`GET /cycle/history/{id}/graph`; «Gráfica no disponible»), botón «Ver carga»/«Ver gráfica» (lote y elementos, `registro_carga.*`), «Volver al listado». `GET /cycle/history/{id}/ticket` entrega la tirilla guardada.
- **PDF de ciclo** (`ui_qml/exportacion/pdf_ciclo.py`, datos armados en `ui_qml/bridge/acciones_ciclos.py:600-619`): línea de empresa (`exportacion.empresa`), título «Ciclo número {numero} · {programa}», campos Inicio, Fin, Resultado, Lote (si hay), Unidades, Motivo (si falló), sección «Carga del ciclo» (Cantidad/Elemento/Código/Observación, nota «La carga solo se libera si el resultado del ciclo es Completado», línea «CARGA NO ESTÉRIL: el ciclo no terminó Completado.» cuando aplica), gráfica (ejes «Tiempo (min)», °C, kPa) y «Registro del ciclo» (el texto de la tirilla). PDF consolidado/resumen: `pdf_consolidado.py`, `pdf_resumen.py`. Correo: asunto «Ciclos del autoclave {serie}: {ciclos}», cuerpo «Se adjuntan los ciclos de autoclave seleccionados en formato PDF, con su gráfica y su registro.» (`exportacion.*`). En el simulador basta con mostrar el visor del PDF; no se necesita el envío real.

##### 2.3 Resumen del Sistema (Menú principal)
Tarjetas: CICLOS TOTALES DEL EQUIPO, PRÓXIMO MANTENIMIENTO (ventana: Fecha del último preventivo, Ciclos para el próximo mantenimiento, VENCIDO / Próximo vencimiento), CICLOS HOY (lista de «CICLOS DE HOY»), ÚLTIMO CICLO (Fecha de inicio, Programa, Resultado, Operador, gráfica). Botones de menú con su descripción: Iniciar sesión, Historial, Reportes, Información del equipo y del sistema, Opciones (con sesión) (`menu.*`, `MenuPrincipal.qml:208-270`).

---------------------------------------------------------------------------
#### 3. ROLES

##### 3.1 Roles (`auth/roles.py`)
Tres roles guardados en `usuarios.rol` (valor en minúscula): `admin` «Admin», `tecnico` «Técnico», `ingeniero` «Ingeniero» (`:14-22`, `i18n roles.*`). Un rol desconocido o vacío no ve nada en Opciones. Quién crea a quién (`ROLES_CREABLES`, `:40`): ingeniero crea admin, técnico e ingeniero; admin crea admin y técnico; técnico no crea.

##### 3.2 Sin sesión
- Visible y usable: Menú principal con Resumen del Sistema, **Historial**, **Reportes** (solo lectura; correo solo a destinatarios guardados), Información del equipo y del sistema, y el flujo de ciclo (Preciclo → iniciar ciclo → Ciclo en curso, cancelar/confirmar). T30-01: si hay operadores activos y no hay sesión, iniciar un ciclo pide elegir un operador activo (`ModalOperador`).
- Opciones no está disponible sin sesión (hay que iniciar sesión: «Inicio de sesión», `sesion.*`; usuario bloqueado por intentos fallidos con mensaje de tiempo; la contraseña temporal obliga a cambiarla al ingresar).

##### 3.3 Secciones de Opciones por rol (`ui_qml/domain/permisos_opciones.py:52-84`, orden de la navegación lateral)
| Sección (`opciones.secciones.*`) | Admin | Técnico | Ingeniero |
|---|---|---|---|
| Parámetros del ciclo | no | sí | sí |
| Parámetros del equipo | solo lectura | sí | sí |
| Entradas / Salidas | no | sí | sí |
| Mantenimiento | no | sí | sí |
| Opciones avanzadas (Manejo de ciclos; Reasignación solo ingeniero) | no | sí (solo Manejo de ciclos) | sí (Manejo + Reasignación) |
| Usuarios | sí (modifica) | ve con controles deshabilitados | sí (modifica) |
| Conectividad | sí | solo lectura | sí |
| Fecha y hora (solo lectura) | sí | sí | sí |
| Información del sistema (solo lectura) | sí | sí | sí |
| Bitácora de auditoría (solo lectura) | sí | sí | sí |
| Respaldo | no | sí | sí |
| Catálogo de carga | sí | no | sí |
Sección inicial al entrar: la primera que el rol puede editar (el admin aterriza en Usuarios).

##### 3.4 Qué puede editar cada rol (`permisos_opciones.py`, el backend es la autoridad)
- **Edición general** (Parámetros del ciclo, etc.): técnico solo en estados PREPARACION, PREPARADO o FALLA (`edicion_permitida`, `:98`; con ciclo en curso: «Edición bloqueada: ciclo en curso»); **ingeniero en cualquier estado** (un cambio con ciclo en curso rige desde la fase activa). Admin en Parámetros del equipo: solo lectura («Solo lectura: su rol puede ver esta sección pero no modificarla»). Secciones de solo lectura para todos: fecha y hora, información del sistema, bitácora. El catálogo de carga se edita en cualquier estado.
- **Parámetros del equipo:** cambiar parámetros: técnico e ingeniero fuera de CICLO; **idioma y tema: admin e ingeniero** (también en ciclo); **unidades: solo ingeniero** y fuera de ciclo.
- **Entradas/Salidas:** modo prueba: técnico e ingeniero en PREPARACION/PREPARADO/FALLA. Calibrar sensor: técnico fuera de CICLO; ingeniero también en CICLO (`puede_calibrar`, `:140`).
- **Opciones avanzadas:** Manejo de ciclos (crear, duplicar, habilitar, deshabilitar, borrar programas): técnico e ingeniero, solo fuera de ciclo (también el ingeniero); Reasignación de E/S: solo ingeniero.
- **Conectividad:** destinatarios, interruptor de envío y correo de prueba: admin e ingeniero fuera de CICLO; técnico lo ve en solo lectura.
- **Usuarios y operadores:** crear, desactivar, reactivar, restablecer contraseña, eliminar (borrado lógico), cambiar rol y agregar operador: admin e ingeniero, con `ROLES_CREABLES` sobre el usuario objetivo; nadie sobre sí mismo (desactivar/eliminar/cambiar rol); las cuentas del sistema no se desactivan, borran, renombran ni cambian de rol (su contraseña sí se restablece); el equipo no puede quedar sin un ingeniero activo. «Cambiar mi contraseña» está disponible para todos los roles.
- **Mantenimiento:** registrar mantenimiento, intervalos, calibración atmosférica, impresiones de prueba: técnico e ingeniero (el admin no ve la sección).
- **Respaldo:** técnico e ingeniero.
- **Catálogo de carga:** alta, edición, baja, reactivación, importación CSV: ingeniero y admin.

##### 3.5 Acciones con reautenticación (contraseña del propio usuario)
Reasignación de E/S: aplicar, restaurar de fábrica y verificar (rol ingeniero; además escribir el nombre de la función de seguridad, `backend/server_reasignacion.py:580,596,618`); «Confirmar sin condiciones seguras» al terminar un ciclo (solo ingeniero, `backend/rutas/ciclo.py:726`, textos `ciclo.modal_forzar_*`, «Contraseña de Ingeniero»). Cambiar el rol o eliminar a un usuario pide confirmación modal (no contraseña).

---------------------------------------------------------------------------
#### 4. OPCIONES — árbol completo

Pantalla `Pantallas/Opciones.qml` (título «OPCIONES»; encabezado con usuario/rol y cerrar sesión; riel lateral con las secciones visibles según el rol; barra inferior con Inicio/Salir; aviso «Hay cambios sin guardar. ¿Salir y descartarlos?»). Cargador de cada sección en `Opciones.qml:488-626`.

```
OPCIONES
├─ Parámetros del ciclo         → OpcionesParametrosCiclo.qml   (controller parametros_ciclo_controller.py)
├─ Parámetros del equipo        → OpcionesParametrosEquipo.qml  (parametros_equipo_controller.py)
├─ Entradas / Salidas           → OpcionesEntradasSalidas.qml   (entradas_salidas_controller.py)
│    └─ Calibrar un sensor      → OpcionesCalibracionSensor.qml
├─ Mantenimiento                → OpcionesMantenimiento.qml     (mantenimiento_controller.py)
│    └─ Calibrar presión atmosférica → OpcionesCalibracionAtm.qml (calibracion_atm_controller.py)
├─ Opciones avanzadas           → OpcionesAvanzadas.qml (selector de 2 segmentos)
│    ├─ Manejo de ciclos        → OpcionesManejoCiclos.qml      (manejo_ciclos_controller.py)
│    └─ Reasignación de entradas y salidas → OpcionesReasignacion.qml (reasignacion_controller.py) [solo ingeniero]
├─ Usuarios                     → OpcionesUsuarios.qml (pestañas Usuarios / Operadores; Nuevo usuario = NuevoUsuario.qml; CambioClave.qml)
├─ Conectividad                 → OpcionesConectividad.qml      (conectividad_controller.py)
├─ Fecha y hora                 → OpcionesFechaHora.qml         (fecha_hora_controller.py)
├─ Información del sistema      → OpcionesInfoSistema.qml       (info_sistema_controller.py)
├─ Bitácora de auditoría        → OpcionesBitacora.qml          (bitacora_controller.py)
├─ Respaldo                     → OpcionesRespaldo.qml          (respaldo_controller.py)
└─ Catálogo de carga            → OpcionesCatalogoCarga.qml     (catalogo_carga_controller.py)
```

##### 4.1 Parámetros del ciclo (`OpcionesParametrosCiclo.qml`)
- Selector de programa desplegable (`SelectorPrograma`; abre en el programa seleccionado) y, si es de fábrica o dañado, aviso «Programa de fábrica o dañado: solo lectura» (`opciones.programa_no_editable`). Programa deshabilitado: «Programa deshabilitado: no se ofrece en Preciclo». Las altas/duplicados/borrados se hacen en Opciones avanzadas › Manejo de ciclos.
- Bloque «Sensores de temperatura»: «Asigne el rol de cada sensor para este ciclo» — Cámara 1 / Cámara 2 / Referencia, cada uno **Principal / Referencia / No en uso** (un Principal y hasta 2 Referencias; «Un nuevo Principal reemplaza al anterior, que pasa a No en uso»; «sin señal»).
- Bloque «Entradas mostradas»: elegir de 1 a 3 entradas mostradas en Preciclo y Ciclo (Entrada 1 obligatoria; sin repetir); se ofrecen las sondas instaladas, las «No en uso» con el rótulo «(monitoreo)».
- Cada parámetro es una fila con Actual / Por defecto / Mínimo / Máximo, marca `*` si difiere del defecto, «Última modificación: usuario · fecha», teclado numérico, botón «Por defecto», Guardar/Cancelar; «Rango permitido: min – max unidad». Rótulos `parametros.<sección>.<clave>`, descripciones `parametros_desc.*`. Los valores se muestran en las unidades del equipo (°C/°F, kPa/bar/mbar/psi).
- **Secciones** (`opciones.secciones_programa.*`): Generales, Precalentamiento, Vacío, Calentamiento, Esterilización, Descompresión, Secado, Finalización.
- **Parámetros y valores del programa de fábrica Instrumental 134°C** (`cycles/factory/instrumental_134.json`: valor | unidad | rango; otros programas traen valores propios):

**Generales** (`globals`): Cálculo de F0 (bool, no); F0 objetivo 12 min (0–60; solo equipos de laboratorio); Ciclos múltiples (bool, sí; sin efecto); Presión de chaqueta 300 kPa abs (0–400); Rango de presión de chaqueta 50 kPa (0–100); Margen de temperatura de chaqueta 1,5 °C (0–5); Margen de flujo de chaqueta 15 kPa (0–40); Tipo de carga «Sólido» (Sólido/Líquido); Registro de carga obligatorio (bool, no); Impresión de la carga «Lote y elementos» (Nada / Solo el lote / Lote y elementos).

**Precalentamiento**: Tiempo de precalentamiento 0 min (0–3600); Presión de precalentamiento 200 kPa abs (0–1000); Tiempo límite de precalentamiento 10 min (0–3600).

**Vacío** (prevacío; 4 pulsos A–D): por pulso — Número de pulsos (A=4, B/C/D=0; 0–100), Presión alta (A 80; B/C/D 160 kPa abs; 0–1000), Presión baja (A 30; B/C/D 110 kPa abs; 0–1000), Tiempo adicional en presión alta y en presión baja (0 s; 0–3600); además Tiempo límite para la presión baja 10 min y para la presión alta 10 min (0–3600), Presión para iniciar el vacío 10 kPa sobre la atmosférica (2–15), Tiempo límite de descompresión 5 min (1–30).

**Calentamiento**: Temperatura de calentamiento 134 °C (100–140); Presión adicional de calentamiento 11 kPa (0–100); Presión adicional de calentamiento para líquidos 15 kPa (0–30, 0 = desactivada); Histéresis de reapertura de cámara 3 kPa (1–10); Tiempo límite de calentamiento 60 min (1–999); Factor de calentamiento 50 % (0–100); Rango de aproximación de temperatura 2 °C y de presión 2 kPa (0–30); Tasa máxima de calentamiento 50 °C/min (0–100); Tasa máxima de subida de presión 100 kPa/min (0–300); Tiempo de estabilidad antes de esterilizar 3 s (0–180); Periodo de los pulsos de vapor 2 s (0–30); Escape lento abierto/cerrado 1/0 s y rápido abierto/cerrado 0/10 s (0–1000); Rango de temperatura de estabilización 1 °C (0–10); Tiempo límite de recuperación de la estabilidad 5 min (1–60).

**Esterilización**: Temperatura de esterilización 134 °C (100–140); Tiempo de esterilización 3,5 min (0–9999); Factor de esterilización 70 % (0–100); Presión adicional de esterilización 15 kPa (0–100); Histéresis de reapertura de cámara 3 kPa (1–10); Margen de chaqueta en esterilización 8 kPa (2–30); Periodo de los pulsos de vapor 3 s (0–30); Escape lento abierto/cerrado 1/0 s y rápido 0/400 s (0–1000); Margen de falla por temperatura alta 3 °C (0–50), por presión alta 30 kPa (0–100), por temperatura baja 0,1 °C (0–2), por presión baja 2 kPa (0–10); Margen de recuperación por temperatura 0,3 °C (0–2) y «sobre Psat» 1,5 kPa (0–20); Tiempo límite de excursión de Referencia 5 min (1–30); Reinicios máximos de la exposición 3 (0–10).

**Descompresión**: Modo de descompresión 1 (0–5): 0 Natural, 1 Rápida, 2 Lenta, 3 Lenta y rápida, 4 Con enfriamiento (líquidos), 5 Con enfriamiento y escape lento (`modos_programa.descompresion_*`; con carga sólida solo 0–3, con líquida solo 0, 4 y 5); Espera antes de descomprimir 0 s (0–3600); Presión de fin de descompresión 10 kPa sobre la atmosférica (2–20); Escape lento abierto/cerrado 1/0 s. Por modo: tiempo límite (modo 1: 10 min; modo 2: 30; modo 3: 30 + Presión de cambio al escape rápido 150 kPa abs; modo 4 y 5: 120 min, 1–3600). Modos 4 y 5 (líquidos): Presión de cámara durante el enfriamiento (0–500 kPa; defecto de fábrica de Líquidos 300), Temperatura de enfriamiento 80 °C (0–150), Presión de chaqueta despresurizada 20 kPa (5–50), Tiempo límite de despresurización de chaqueta 3 min (1–15), Tiempo límite de presurización para el enfriamiento 3 min (1–15), Margen de fallo de contrapresión sobre Psat 10 kPa (0–30); modo 5 además Descompresión lenta y luego rápida (bool) y Presión de cambio al escape rápido.

**Secado**: Modo de secado 1 (1–3: 1 Vacío continuo, 2 Vacío con entrada de aire, 3 Pulsos de vacío y aire); Tiempo de secado 2 min (0–120); Presión de chaqueta en secado 200 kPa (0–500); Rango de chaqueta en secado 30 kPa (0–100); Presión baja de secado 20 kPa (0–200); Presión alta de secado 80 kPa (0–300); Tiempo límite por pulso 10 s (1–600).

**Finalización**: Espera antes de abrir 60 s (0–3600); Temperatura máxima para abrir 80 °C (0–150); Tiempo límite de enfriamiento 30 min (1–120); Apertura automática de puerta (bool, no; no disponible con puertas simples).

Programas de fábrica (`cycles/factory/*.json`, nombres `ciclos_fabrica.*`): Bowie & Dick, Instrumental 121°C, Instrumental 134°C, Líquidos, Textiles, Prion 134°C (Prion se entrega deshabilitado; 30 min de esterilización y secado). Defectos del catálogo y migraciones en `core/managers/catalogo_parametros.py`. Coherencias al guardar: modo/tipo de carga, presión adicional vs alivio, contrapresión de enfriamiento vs alivio − 10, margen de recuperación vs presión adicional − 3 (`opciones.err_*`).

##### 4.2 Parámetros del equipo (`OpcionesParametrosEquipo.qml`, `config/global_params.json`)
Guía: «Los cambios solo se hacen sin ciclo en curso y se aplican sin reiniciar el equipo.» Cada parámetro muestra rango y defecto (`opciones.equipo_rango_defecto`). Grupos (`opciones.equipo_grupos.*`) y parámetros (valor de fábrica | unidad | rango):
- **Configuración de la máquina**: Idioma (Español/English, con confirmación), Tema (Claro/Oscuro), Unidades (Temperatura °C/°F; Presión kPa/bar/mbar/psi; «Absolutas; psi manométrico y vacío en inHg»; solo ingeniero), Número de serie y Modelo (solo lectura, «Se cambian reinstalando el perfil»), Impresora habilitada (Sí/No; con reinicio del software).
- **Puerta**: Tiempo límite de puerta 60 s (5–600).
- **Cámara segura**: Temperatura de apertura sin programa 80 °C (40–120); Brecha de presión atmosférica (±) 5 kPa (1–10); Secado tras fallo 60 s (0–300; 0 lo desactiva); Vacío sostenido del secado tras fallo 10 s (1–60).
- **Impresión**: Tasa de impresión general 60 s (10–3600); Tasa de impresión en esterilización 30 s (10–3600).
- **Drenaje**: Temperatura segura de drenaje 70 °C (40–90); Rango de temperatura de drenaje 5 °C (1–20).
- **Empaque**: Presión de empaque 300 kPa abs (100–400); Vacío de empaque 30 kPa abs (0–100).
- **Chaqueta** (límites de presión del equipo): Presión máxima de chaqueta (corte) 375 kPa (300–990); Tiempo límite de aislamiento de cámara 3 min (1–10); Aislamientos de cámara permitidos 6 (2–20); Ventana de conteo de aislamientos 15 min (5–60); Fondo de escala del transductor 400 kPa (100–1000); Presión de suministro de vapor 350 kPa (100–1000); Alivio de cámara 385 kPa y alivio de chaqueta 385 kPa (100–1000).
- **Sistema**: Suspensión (standby) 10 min (0–60; 0 la desactiva); Tiempo de estabilidad para alarma 5 s (1–60); Pausa máxima en esterilización 30 s (5–120); Espera sellada sin sonda 30 min (10–240); Presión atmosférica de referencia (solo lectura; la fija la calibración atmosférica, «Última calibración: {fecha} · {usuario}» / «Sin calibrar: valor de fábrica»; ejemplo de fábrica del archivo: 75 kPa).
Rótulos: `parametros_equipo.*`, descripciones `parametros_equipo_desc.*`.

##### 4.3 Entradas / Salidas (`OpcionesEntradasSalidas.qml`)
Título «ENTRADAS / SALIDAS»; estado del enlace «Enlace con el módulo E/S: activo · se actualiza cada 1 s» / «Sin enlace con el módulo E/S». Cuatro segmentos: **Entradas** (digitales, «ACTIVO»/«INACTIVO»), **Salidas** («ENCENDIDA»/«APAGADA», botones Activar/Apagar solo en modo prueba), **Temperatura** y **Presión** (lectura en las unidades del equipo, ADC, Ganancia, Desplazamiento, «De fábrica», «Última calibración», botón «Calibrar»; «Sin lectura válida: revise el cableado del sensor»). Banner «MODO PRUEBA ACTIVO» y botones «Habilitar modo prueba» / «Salir del modo prueba» (diálogo «MODO PRUEBA — PRECAUCIÓN»; las salidas se apagan al salir, al cerrar sesión o tras 5 minutos sin actividad); muestra la presión de cámara. Avisos de corte (`io.ui.aviso_*`) y protecciones del modo prueba (vapor con puerta abierta, abrir puerta con cámara presurizada, etc.). **Calibración de sensor** (`OpcionesCalibracionSensor.qml`): «CALIBRAR · {sensor}», lectura en vivo, actual/por defecto, punto bajo y alto, valor real de referencia, «Capturar», resultado, «Aplicar calibración», «Restaurar último», «Restaurar por defecto», confirmación si es fuera de rango.

##### 4.4 Mantenimiento (`OpcionesMantenimiento.qml`)
Botones: «Calibrar presión atmosférica» (→ pantalla de calibración atmosférica), «Página de prueba de impresora», «Imprimir ganancias y compensaciones» (tirillas 1.8). Datos: Próximo vencimiento (o VENCIDO), Fecha del último preventivo, Ciclos para el próximo mantenimiento. «Tipo de mantenimiento»: Preventivo / Correctivo (Calibración y Otro solo como histórico) con botón «Registrar» y confirmación («Se registrará un mantenimiento realizado hoy (tipo: …)»). «Intervalos de mantenimiento»: Por fecha (días) y Por ciclos (0 = no aplica) con «Guardar intervalos». **Calibración de presión atmosférica**: guía (2 minutos, una muestra cada 5 s), condiciones (puerta abierta, cámara por debajo de la temperatura límite, sin ciclo, lecturas válidas), muestras N de total, Promedio, Dispersión, Valor anterior, criterios de aceptación, «Iniciar calibración», «Aplicar nuevo valor», «Descartar».

##### 4.5 Opciones avanzadas (`OpcionesAvanzadas.qml`)
- **Manejo de ciclos** (`OpcionesManejoCiclos.qml`): lista de programas con número, nombre, origen (De fábrica / Personalizado / Dañado) y estado (Habilitado / «Deshabilitado: no se ofrece en Preciclo»); acciones Crear programa (elegir programa base y escribir el nombre, 1–40 caracteres), Duplicar, Habilitar, Deshabilitar, Borrar (solo personalizados; «Su número no se volverá a usar»); bloqueado con ciclo en curso.
- **Reasignación de entradas y salidas** (`OpcionesReasignacion.qml`, solo ingeniero): tabla Función / Puerto actual / Puerto nuevo / Tipo (RTD o AI) / Crítica; aviso «Use esta función solo si un puerto del módulo E/S está dañado»; «Aplicar cambios», «Descartar cambios», «Restaurar asignación de fábrica»; diálogos «ALERTA DE CRITICIDAD», «CONFIRMACIÓN REFORZADA» (escribir el nombre de la función), contraseña, «SE REINICIARÁ EL CONTROL»; «Verificación tras el último reinicio» por función («Verificar», lectura, prueba de salida). Bloqueada con ciclo, estado no permitido, modo prueba o apagando.

##### 4.6 Usuarios (`OpcionesUsuarios.qml`)
Pestañas «Usuarios» y «Operadores». Por usuario: nombre, usuario, rol, Activo/Desactivado, Último ingreso («nunca»); acciones Restablecer contraseña (contraseña temporal con confirmación), Desactivar/Reactivar, Eliminar, Cambiar rol; botón «+ Nuevo usuario» (`NuevoUsuario.qml`: Nombres y apellidos, contraseña, rol entre los creables). «Cambiar mi contraseña» (`CambioClave.qml`: actual, nueva, confirmar). Operadores: «+ Agregar operador», desactivar/reactivar, «No hay operadores registrados». Mensajes de motivo (`gestion_usuarios.motivo_*`) cuando el rol no puede modificar.

##### 4.7 Conectividad (`OpcionesConectividad.qml`)
Red (Wi-Fi: nombre y «señal N %», «Sin Wi-Fi conectado», «sin dirección IP», «Desconectado»; solo lectura: «Para cambiar la red Wi-Fi o la dirección IP se requiere soporte»). Correo de ciclos: Envío de correo (interruptor), Remitente, Servidor, Contraseña del servidor (solo «Configurada»/«No configurada»), Destinatarios (N de máx., nombre y correo; «+ Agregar destinatario», «Quitar»), «Enviar correo de prueba». Solo admin/ingeniero editan, fuera de ciclo.

##### 4.8 Fecha y hora (`OpcionesFechaHora.qml`, solo lectura)
Zona horaria, Fecha (AAAA-MM-DD) y hora, Fecha de instalación, Origen de la hora («Reloj del PC (Windows)»); aviso si el reloj es anterior a la instalación.

##### 4.9 Información del sistema (`OpcionesInfoSistema.qml`, solo lectura; `info_sistema.*`)
Grupos y filas:
- **Equipo**: Modelo, Tipo de equipo (Hospitalario/Laboratorio...), Capacidad nominal (L), Tipo de carga (Vertical (V)/Horizontal (H)), Número de serie (y «Serial Especifika» en automatización), Fecha de instalación, Fuente de vapor (Generador/Caldera/Mixta).
- **Software y módulo E/S**: Versión del software, Firmware del módulo E/S, ID del módulo E/S, Enlace de E/S («Modbus TCP»).
- **Uso y mantenimiento**: Ciclos realizados, Próximo mantenimiento, Ciclos restantes para mantenimiento.
- **Configuración vigente**: Idioma (Español/English), Unidades, Impresora (Lista/No instalada/Desconectada/Sin papel/Error/Deshabilitada/Desconocido), Red (Conectada/Sin red).
La ventana «Información del equipo» del menú (`PanelEquipo.qml`, `equipo.*`) añade: ID de máquina, Número de puertas, Tipo de puerta (Simple, Motorizada, Con bloqueo, Motorizada con bloqueo, Avanzada con empaque), Puerta de esta pantalla, Nivel de enfriamiento, Último ciclo, Último preventivo, Módulo E/S del equipo (Emparejado / No emparejado) y el botón «Apagar equipo» (con confirmación).

##### 4.10 Bitácora de auditoría (`OpcionesBitacora.qml`, solo lectura)
Filtros: **Usuario** (lista, «Todos»), **Tipo por categoría** (`bitacora.CATEGORIAS`, `core/runtime/bitacora.py:115`: Seguridad, Configuración, Usuarios y sesión, Mantenimiento y calibración, Sistema; «Todos»), **Desde** y **Hasta** (calendario táctil, formato AAAA-MM-DD; «La fecha Desde no puede ser posterior a la fecha Hasta»). Lista paginada («‹ Anterior», «Página {n} de {m}», «Siguiente ›», «Sin registros»); cada fila: fecha y hora a la izquierda y, a la derecha, el usuario en negrita seguido de la frase del evento (`bitacora.ev.<evento>` con valores anterior → nuevo, p. ej. «cambió {entidad}: {anterior} → {nuevo}», «inició un ciclo; operador: {nuevo}», «inició sesión»). `GET /audit_log?categoria=`. Eventos con texto (`bitacora.tipo.*`): inicio y bloqueo de sesión, cambio de contraseña, alta/baja/rol de usuarios y operadores, parámetros del equipo y del ciclo, idioma, unidades, impresora, mantenimiento, calibración atmosférica, correo, respaldo, modo prueba, reasignación de E/S, programas (crear, duplicar, habilitar, borrar), catálogo de carga, ciclo iniciado/cancelado/confirmado sin entrega, apagado, equipo instalado, etc.

##### 4.11 Respaldo (`OpcionesRespaldo.qml`)
Estado de la USB («USB detectada: {unidad} ({libre} libres)», «No se detecta ninguna USB...», «Actualizar»). **Exportar a USB** con casillas: Perfil y calibración, Parámetros y programas, Usuarios (sin contraseñas legibles), Historial de ciclos (opcional). **Respaldos en la USB**: lista con Serie y fecha, Válido/Rechazado (motivos: De otro equipo, Versión de software incompatible, Formato desconocido, Respaldo dañado); «Restaurar seleccionado» con confirmación; solo se restauran respaldos del mismo número de serie; reiniciar el software para aplicar calibración y programas.

##### 4.12 Catálogo de carga (`OpcionesCatalogoCarga.qml`, ingeniero y admin)
«Código y nombre de los elementos que se leen con el lector»; resumen «{total} elementos · {activos} activos · {baja} de baja»; búsqueda por código o nombre; columnas Código, Nombre, Estado (Activo/De baja), Cantidad; acciones Alta (leer o escribir el código y escribir el nombre; código 1–64 caracteres sin «|» ni tildes, nombre 1–60), Editar nombre, Dar de baja, Reactivar, **Importar CSV** desde USB (encabezado `codigo;nombre`, UTF-8, hasta 5000 filas, vista previa con altas, cambios de nombre, reactivados, sin cambio, líneas rechazadas, «Aplicar»).

---------------------------------------------------------------------------
#### 5. USUARIOS SEMILLA (solo qué cuentas existen; sin contraseñas, hashes ni PIN)
`services/domain/logging/db_manager.py:136-163` (`_USUARIOS_SEMILLA`):
- Cuenta `Admin` (nombre «Admin»), rol `admin`.
- Cuenta `Ingeniero` (nombre «Ingeniero»), rol `ingeniero`.
Ambas nacen como «cuentas del sistema» (no se desactivan, borran, renombran ni cambian de rol; su contraseña sí se restablece) y con cambio de contraseña obligatorio; el asistente de instalación obliga a fijar sus contraseñas. No existe cuenta semilla de técnico: el técnico lo crean admin o ingeniero. La bitácora usa además los nombres reservados `sistema` y `semilla` (no son cuentas de acceso, `core/runtime/nombre_usuario.py:22`). Para la demo: crear dos usuarios de rol admin e ingeniero y, para ejercitar todos los roles, un técnico y algunos operadores ficticios.

---------------------------------------------------------------------------
#### 6. NOMBRES DE SENSORES, SALIDAS Y ENTRADAS (sin direcciones Modbus ni IPs)
Fuente: `i18n/es.json` `io.di.*`, `io.do.*`, `io.ai.*`, `ciclo.entrada_corta_*`; conjunto habilitado de un equipo de 2 puertas en `config/instances/ACV-2026-001.yaml` (`io_enabled`). Numeración visible: RTD 01–06 (temperatura) y AI 01–16 (presión), DI 01–16, DO 01–32.

**Entradas digitales (14)**: Aire comprimido; Presión de agua; Puerta 1 cerrada; Puerta 1 abierta; Puerta 2 cerrada; Puerta 2 abierta; Atrapamiento puerta 1; Atrapamiento puerta 2; Agua bomba; Agua generador; Paro de emergencia; Agua cámara; Suministro de vapor; Suministro eléctrico.

**Salidas digitales (23)**: Vapor generador; Vapor caldera; Vapor chaqueta; Vapor cámara; Descompresión rápida; Descompresión lenta; Descompresión chaqueta; Vacío cámara; Desbloqueo puerta 1; Desbloqueo puerta 2; Bloqueo puerta 1; Bloqueo puerta 2; Aire comprimido cámara; Aire atmosférico cámara; Agua chaqueta; Agua intercambiador; Agua bomba; Bomba de vacío; Abrir puerta 1; Abrir puerta 2; Cerrar puerta 1; Cerrar puerta 2; Zumbador de alarma. (En modo prueba, `abrir_puerta_N`, `cerrar_puerta_N` y `bomba_vacio` son interruptores sin tope; encender abrir apaga cerrar y viceversa.)

**Sensores de temperatura (RTD)**: Temperatura cámara (`temp_camara`, rol por defecto Principal); Temperatura cámara 2 (`temp_2_camara`); Temperatura referencia (`temp_referencia`); Temperatura drenaje (`temp_drenaje`); Temperatura drenaje de cámara (`temp_drenaje_camara`). En Parámetros del ciclo los tres roles asignables aparecen como «Cámara 1», «Cámara 2» y «Referencia».

**Sensores de presión (AI)**: Presión cámara (`pres_camara`); Presión chaqueta (`pres_chaqueta`); Presión empaque 1; Presión empaque 2.

**Información del equipo / del sistema** (filas por nombre, ver 4.9): Modelo, Serie, ID de máquina, Clase de equipo, Número de puertas, Tipo de puerta, Puerta de esta pantalla, Nivel de enfriamiento, Fecha de instalación, Ciclos realizados, Último ciclo, Último preventivo, Ciclos restantes para el mantenimiento, Versión de software, Versión del módulo E/S, ID del módulo E/S, Módulo E/S del equipo (Emparejado), Enlace de E/S, Apagar equipo (`equipo.*`).

**Funciones reasignables mencionadas en Reasignación**: Vapor caldera, Descompresión lenta, Aire comprimido cámara, Agua chaqueta, Zumbador de alarma, Temperatura cámara 2, Suministro eléctrico, más el resto de las de la lista de entradas, salidas y sensores anteriores (`reasignacion.funcion_*`).
