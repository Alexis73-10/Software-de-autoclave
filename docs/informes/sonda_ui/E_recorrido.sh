#!/usr/bin/env bash
# docs/informes/sonda_ui/E_recorrido.sh
#
# Etapa E de sonda_ui: recorrido en vivo con la propia sonda, solo por la CLI
# (tools/sonda_ui/cli.py), con la sesión de dos puertas offscreen. Las
# condiciones se preparan solo con el mando del M31 simulado. Cada línea
# «## paso» separa los pasos del informe E_verificacion.md.
#
#   bash docs/informes/sonda_ui/E_recorrido.sh > docs/informes/sonda_ui/E_salida.txt
set -u
C="python tools/sonda_ui/cli.py"
paso() { echo; echo "## $*"; }
cob() { echo "cobertura p$1 $2: $($C cobertura puerta=$1 maximo=15)"; }

paso "0 sesión"
$C iniciar | cut -c1-160
$C buscar puerta=1 objectName=introArranque | cut -c1-300
sleep 40
$C buscar puerta=1 objectName=introArranque | cut -c1-300

paso "1 condiciones con el M31 simulado: suministros, chaqueta 350 kPa, empaques 300 kPa"
for c in 1 2 9 10 13 14; do $C m31 tipo=di canal=$c valor=true | cut -c1-90; done
$C m31 tipo=ai canal=2 kpa=350 | cut -c1-90
$C m31 tipo=ai canal=3 kpa=300 | cut -c1-90
$C m31 tipo=ai canal=4 kpa=300 | cut -c1-90
$C esperar campo=machine_state igual=PREPARADO tope=20
$C backend_status

paso "2 arranque: Reposo o Preciclo en las dos puertas"
$C instantanea puerta=1
cob 1 reposo_o_preciclo
$C buscar puerta=1 nombre="Tocar para continuar" | cut -c1-200
$C tocar_en puerta=1 x=600 y=960
$C tocar_en puerta=2 x=600 y=960
$C esperar puerta=1 objectName=tarjetaPreciclo tope=10
$C esperar puerta=2 objectName=tarjetaPreciclo tope=10
cob 1 preciclo
cob 2 preciclo

paso "3 buzón (SUI-06): instantánea y toque del engranaje por archivos"
$C instantanea puerta=1 tope=6 --buzon | cut -c1-400
$C buscar puerta=1 nombre=OPCIONES --buzon | cut -c1-300

paso "4 login con la cuenta de prueba del worktree"
REF=$($C buscar puerta=1 nombre=OPCIONES | python -c "import json,sys; print(json.loads(sys.stdin.read())['r'][0]['ref'])")
$C tocar ref=$REF --buzon
$C esperar puerta=1 objectName=tituloMenu tope=5
cob 1 menu
$C tocar puerta=1 objectName=tarjetaIniciarSesion
$C esperar puerta=1 objectName=tarjetaLogin tope=5
$C tocar puerta=1 objectName=campoUsuario
$C esperar puerta=1 objectName=tecladoAlfanumerico tope=5
cob 1 login_teclado
$C teclear puerta=1 texto=sondaing
$C tocar puerta=1 objectName=teclaConfirmar
$C tocar puerta=1 objectName=campoClave
$C esperar puerta=1 objectName=tecladoAlfanumerico tope=5
$C teclear puerta=1 texto=sonda1234
$C tocar puerta=1 objectName=teclaConfirmar
$C esperar puerta=1 objectName=pantallaOpciones tope=3
$C buscar puerta=1 objectName=botonIniciarSesion | cut -c1-200
$C tocar puerta=1 objectName=botonIniciarSesion
$C esperar puerta=1 objectName=pantallaOpciones tope=8
cob 1 opciones
$C avisos_qml puerta=1 | cut -c1-600

paso "5 Preciclo en la puerta 1 y selección de programa"
$C tocar puerta=1 objectName=botonInicio
$C esperar puerta=1 objectName=tarjetaPreciclo tope=5
$C tocar puerta=1 objectName=zonaProgramaTocable
$C esperar puerta=1 objectName=ventanaSelectorCiclo tope=5
cob 1 selector_programa
FILA=$($C buscar puerta=1 nombre="Instrumental 134" | python -c "import json,sys; print(json.loads(sys.stdin.read())['r'][0]['ref'])")
$C tocar ref=$FILA
$C esperar puerta=1 objectName=ventanaSelectorCiclo ausente=true tope=5
$C buscar puerta=1 objectName=zonaProgramaTocable | cut -c1-250

paso "6 ventana de carga: abrir y cerrar"
$C tocar puerta=1 objectName=botonCargaPreciclo
$C esperar puerta=1 objectName=ventanaCarga tope=5
cob 1 ventana_carga
LISTO=$($C buscar puerta=1 nombre=Listo | python -c "import json,sys; print(json.loads(sys.stdin.read())['r'][-1]['ref'])")
$C tocar ref=$LISTO
$C esperar puerta=1 objectName=ventanaCarga ausente=true tope=5
$C captura puerta=1 nombre=preciclo_listo | cut -c1-260

paso "7 iniciar con el deslizador"
MANIJA=$($C buscar puerta=1 objectName=manijaDeslizadorInicio | python -c "import json,sys; print(json.loads(sys.stdin.read())['r'][0]['ref'])")
$C arrastrar ref=$MANIJA dx=315
$C esperar puerta=1 objectName=modalOperador tope=2
$C esperar campo=machine_state igual=CICLO tope=15
$C esperar puerta=1 objectName=tarjetaCicloEnCurso tope=15

paso "8 Ciclo en curso visto también desde la puerta 2"
$C esperar puerta=2 objectName=tarjetaCicloEnCurso tope=15
sleep 15
$C instantanea puerta=2
cob 1 ciclo_en_curso
cob 2 ciclo_en_curso
$C captura puerta=2 nombre=ciclo_en_curso_p2 | cut -c1-260

paso "9 zoom de dos dedos en la gráfica (puerta 1) y lupa"
$C buscar puerta=1 objectName=lupaZoomGrafica | cut -c1-200
GRAF=$($C buscar puerta=1 objectName=toqueGraficaMultitactil | python -c "import json,sys; print(json.loads(sys.stdin.read())['r'][0]['ref'])")
# la gráfica tiene menos de 2 min de datos: el zoom en X no baja de 2 min
# (ZOM), así que se pellizca en el eje Y (mínimo 10 % de la escala)
$C dos_dedos ref=$GRAF sep0=100 sep1=400 eje=y
$C esperar puerta=1 objectName=lupaZoomGrafica tope=3
$C captura puerta=1 nombre=grafica_con_zoom | cut -c1-260
LUPA=$($C buscar puerta=1 objectName=lupaZoomGrafica | python -c "import json,sys; r=json.loads(sys.stdin.read())['r']; print(r[0]['ref'] if r else '')")
[ -n "$LUPA" ] && $C tocar ref=$LUPA
$C esperar puerta=1 objectName=lupaZoomGrafica ausente=true tope=3

paso "10 cancelar con el deslizador de cancelar (puerta 1)"
$C buscar puerta=1 nombre="cancelar el ciclo" | cut -c1-300
CAN=$($C buscar puerta=1 objectName=manijaDeslizadorInicio | python -c "import json,sys; r=json.loads(sys.stdin.read())['r']; print(r[0]['ref'] if r else '')")
$C buscar puerta=1 objectName=manijaDeslizadorInicio | cut -c1-300
$C arrastrar ref=$CAN dx=200
$C esperar campo=fase_ciclo igual=CANCELADO tope=15
$C backend_status
sleep 5
cob 1 fin_de_ciclo
$C instantanea puerta=1

paso "11 confirmar (tras el secado tras fallo A13 y la entrega de la cámara)"
for i in 1 2 3 4 5 6 7 8; do
  R=$($C esperar puerta=1 texto=CONFIRMAR tope=30); echo "$R"
  echo "$R" | grep -q '"cumplida":true' && break
done
$C backend_status
CONF=$($C buscar puerta=1 texto=CONFIRMAR | python -c "import json,sys; r=json.loads(sys.stdin.read())['r']; print(r[-1]['ref'] if r else '')")
$C buscar puerta=1 texto=CONFIRMAR | cut -c1-400
$C tocar ref=$CONF
$C esperar puerta=1 objectName=tarjetaModalConfirmacion tope=5
cob 1 modal_confirmar
$C tocar puerta=1 objectName=botonAccionModal
$C esperar campo=machine_state distinto=CICLO tope=15
$C esperar puerta=1 objectName=tarjetaPreciclo tope=10
$C esperar puerta=2 objectName=tarjetaPreciclo tope=10
$C backend_status

paso "12 avisos QML y cierre"
$C avisos_qml puerta=1 maximo=30
$C avisos_qml puerta=2 maximo=30
$C detener
